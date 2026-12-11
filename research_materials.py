"""Bounded reading of explicit local material and public HTTPS sources."""

import base64
from dataclasses import dataclass, field
import hashlib
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import re
import socket
import ssl
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


TEXT_SUFFIXES = {
    ".py", ".pyi", ".js", ".mjs", ".ts", ".rs", ".go", ".c", ".h", ".cpp",
    ".java", ".cs", ".gd", ".lua", ".rb", ".swift", ".kt", ".sh", ".sql",
    ".md", ".rst", ".txt", ".json", ".toml", ".yaml", ".yml",
}
DOCUMENTS = {".md", ".rst", ".txt", ".json", ".toml", ".yaml", ".yml"}
FILE_LIMIT = 160_000
REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
GITHUB_API_HOST = "api.github.com"
USER_AGENT = "VU-research/0.4.0"


@dataclass
class Material:
    title: str
    locator: str
    name: str
    text: str
    version: str
    origin: str
    license: str = ""
    project: str = ""
    document_links: list[str] = field(default_factory=list)


def https_parts(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.port not in (None, 443)
            or any(ord(char) < 32 or char.isspace() for char in url)):
        raise ValueError("仅支持无登录信息的公开 HTTPS 链接")
    return parts


def public_destination(url):
    host = https_parts(url).hostname
    if "." not in host and ":" not in host:
        raise ValueError("只读取公开网络地址")
    addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("只读取公开网络地址")


class PublicRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        public_destination(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def github_proxy_address(value):
    try:
        proxy = urlsplit(value)
        host, port = proxy.hostname, proxy.port
        if (proxy.scheme == "http" and host and port and proxy.path in ("", "/")
                and not (proxy.username or proxy.password or proxy.query or proxy.fragment)
                and "@" not in proxy.netloc and not any(char.isspace() or ord(char) < 32 for char in value)):
            return host, port
    except ValueError:
        pass
    raise ValueError("GitHub 代理需要可信的 HTTP CONNECT 地址 http://host:port，参数中不含凭据")


class PublicReader:
    def __init__(self, github_proxy=None):
        self.opener = build_opener(ProxyHandler({}), PublicRedirects())
        self.github_proxy = github_proxy_address(github_proxy) if github_proxy is not None else None

    def get(self, url, limit=FILE_LIMIT, accept="text/plain, text/html, application/json"):
        public_destination(url)
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
        with self.opener.open(request, timeout=8) as response:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError(f"材料超过本次读取上限（{limit} 字节）")
            return data, response.headers.get_content_type(), response.geturl()

    def github(self, path, parameters=None, limit=1_000_000):
        target = "/" + path
        if parameters:
            target += "?" + urlencode(parameters)
        if self.github_proxy is None:
            data, _, _ = self.get("https://" + GITHUB_API_HOST + target, limit, "application/vnd.github+json")
        else:
            data = self.github_through_proxy(target, limit)
        return json.loads(data)

    def github_through_proxy(self, target, limit):
        # Only the fixed API uses this transport. DNS for the tunnel target
        # belongs to the explicitly configured proxy and TLS still verifies GitHub.
        connection = HTTPSConnection(*self.github_proxy, timeout=8, context=ssl.create_default_context())
        connection.set_tunnel(GITHUB_API_HOST, 443)
        try:
            connection.request("GET", target, headers={
                "Host": GITHUB_API_HOST, "User-Agent": USER_AGENT, "Accept": "application/vnd.github+json",
            })
            with connection.getresponse() as response:
                if response.status != 200:
                    raise OSError(f"GitHub API 经代理返回 HTTP {response.status}")
                data = response.read(limit + 1)
                if len(data) > limit:
                    raise ValueError(f"材料超过本次读取上限（{limit} 字节）")
                return data
        except HTTPException as error:
            raise OSError("GitHub API 代理请求未完成") from error
        finally:
            connection.close()


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script", "template"}:
            self.hidden += 1
        elif not self.hidden and tag == "a" and len(self.links) < 200:
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)
        elif not self.hidden and tag in {"p", "br", "div", "li", "main", "article", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"style", "script", "template"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def text_of(data):
    if b"\x00" in data:
        raise ValueError("材料是二进制文件或使用了未支持的文本编码")
    return data.decode("utf-8-sig")


def material_order(name, terms):
    filename = PurePosixPath(name.casefold()).name
    surface = "文档" if PurePosixPath(filename).suffix in DOCUMENTS else "代码"
    hits = sum(term.casefold() in filename for term in terms)
    return (surface == "文档", -hits, "test" in filename, filename)


def can_read(name):
    path = PurePosixPath(name)
    return path.suffix.lower() in TEXT_SUFFIXES and not path.name.startswith(".")


def local_material(path, terms):
    path = Path(path).expanduser().resolve(strict=True)
    if path.is_file():
        paths = [path]
    elif path.is_dir():
        paths = []
        for index, (directory, subdirs, names) in enumerate(os.walk(path, followlinks=False)):
            if index == 40:
                break
            subdirs[:] = sorted(name for name in subdirs if not name.startswith(".")
                                and name not in {"node_modules", "vendor", "build", "dist", "__pycache__"}
                                and not (Path(directory) / name).is_symlink())
            paths.extend(Path(directory) / name for name in names if can_read(name))
        paths = sorted(paths, key=lambda item: material_order(item.name, terms))[:4]
    else:
        raise ValueError("只支持普通文本文件或目录")
    materials, issues = [], []
    for item in paths:
        try:
            if item.is_symlink() or not item.is_file():
                continue
            with item.open("rb") as stream:
                data = stream.read(FILE_LIMIT + 1)
            if len(data) > FILE_LIMIT:
                raise ValueError(f"文件超过 {FILE_LIMIT} 字节")
            materials.append(Material(item.name, str(item), item.name, text_of(data),
                                      "sha256 " + hashlib.sha256(data).hexdigest(), "用户提供的本地材料"))
        except (OSError, ValueError) as error:
            issues.append(f"{item}: {error}")
    if not materials and not issues:
        issues.append(f"{path}: 没有找到可读取的文本文件")
    return materials, issues


def github_target(url):
    parts = https_parts(url)
    if parts.hostname != "github.com":
        return None
    pieces = parts.path.rstrip("/").split("/")[1:]
    if len(pieces) < 2 or not all(REPO_NAME.fullmatch(piece) and piece not in {".", ".."} for piece in pieces[:2]):
        return None
    repo = "/".join(pieces[:2]).removesuffix(".git")
    if repo.endswith("/"):
        raise ValueError("缺少 GitHub 仓库名")
    if len(pieces) == 2:
        return repo, None, None
    if pieces[2] == "blob" and len(pieces) >= 5:
        path = unquote("/".join(pieces[4:]))
        if any(piece in {"", ".", ".."} for piece in path.split("/")):
            raise ValueError("GitHub 文件链接需要指向仓库中的普通文件")
        return repo, unquote(pieces[3]), path
    return None


def search_github(reader, query):
    response = reader.github("search/repositories", {"q": query, "per_page": 5})
    return {
        "query": query, "url": "https://github.com/search?" + urlencode({"q": query, "type": "repositories"}),
        "incomplete": bool(response.get("incomplete_results")),
        "results": [
            {"name": item["full_name"], "url": item["html_url"],
             "description": str(item.get("description") or "")[:140]}
            for item in response["items"]
        ],
    }


def read_repository(reader, target, terms):
    repo, ref, exact = target
    metadata = reader.github(f"repos/{repo}") if ref is None else {}
    rev = reader.github(f"repos/{repo}/commits/{quote(ref or metadata['default_branch'], safe='')}")
    sha = rev["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("GitHub 未返回可固定的提交")
    project = metadata.get("full_name", repo)
    license_label = (metadata.get("license") or {}).get("spdx_id", "")

    def content(path=""):
        return reader.github(f"repos/{repo}/contents/{quote(path, safe='/')}", {"ref": sha})

    def load(entry):
        path = entry["path"]
        data = base64.b64decode(entry["content"])
        if len(data) > FILE_LIMIT:
            raise ValueError(f"{path} 超过 {FILE_LIMIT} 字节")
        return Material(f"{project}/{path}", f"https://github.com/{project}/blob/{sha}/{quote(path, safe='/')}",
                        path, text_of(data), sha, "GitHub 固定提交", license_label, project)

    if exact:
        item = content(exact)
        if not isinstance(item, dict) or item.get("type") != "file":
            raise ValueError("请提供具体 GitHub 文件的永久链接")
        return [load(item)], []

    root = content()
    folders = [entry for entry in root if entry["type"] == "dir"]
    preferred = {"src", "lib", project.split("/")[-1].casefold().replace("-", "_")}
    pending = sorted((entry["path"] for entry in folders if entry["name"].casefold() in preferred),
                     key=lambda name: (name not in {"src", "lib"}, name))
    entries, issues = list(root), []
    for _ in range(3):
        if not pending:
            break
        path = pending.pop(0)
        try:
            children = content(path)
            entries.extend(children)
            pending.extend(sorted(child["path"] for child in children if child["type"] == "dir"
                                  and not child["name"].startswith(".")
                                  and child["name"] not in {"tests", "fixtures", "__pycache__"}))
        except (OSError, ValueError) as error:
            issues.append(f"{project}/{path}: {error}")
    eligible = [entry for entry in entries if entry["type"] == "file"
                and can_read(entry["path"]) and 0 < entry["size"] <= FILE_LIMIT]
    code = sorted((entry for entry in eligible if PurePosixPath(entry["path"]).suffix.lower() not in DOCUMENTS),
                  key=lambda entry: material_order(entry["path"], terms))
    docs = [entry for entry in eligible if "/" not in entry["path"]
            and (entry["name"].casefold().startswith("readme") or entry["name"] == "package.json")]
    selected = code[:2] + sorted(docs, key=lambda entry: entry["name"].casefold())[:2]
    materials = []
    for entry in selected:
        try:
            materials.append(load(content(entry["path"])))
        except (OSError, ValueError, KeyError) as error:
            issues.append(f"{project}/{entry['path']}: {error}")
    if not materials:
        issues.append(f"{project}: 当前抽样范围内没有可读文件，请提供源码永久链接或本地副本")
    return materials, issues


def read_material(reader, reference, terms):
    if not reference.startswith(("http://", "https://")):
        return local_material(reference, terms)
    if reader is None:
        return [], [f"{reference}: 离线模式未读取链接，可提供本地文本"]
    target = github_target(reference)
    if target:
        return read_repository(reader, target, terms)
    data, kind, final = reader.get(reference)
    text = text_of(data)
    links = []
    if kind == "text/html":
        page = VisibleText()
        page.feed(text)
        text = "\n".join(line.strip() for line in "".join(page.parts).splitlines() if line.strip())
        for href in page.links:
            try:
                url = urljoin(final, href)
                if https_parts(url).hostname in {"github.com", "doi.org"}:
                    links.append(url)
            except ValueError:
                continue
    elif not kind.startswith("text/") and kind not in {"application/json", "application/octet-stream"}:
        raise ValueError(f"暂不支持 {kind}，请提供导出的本地文本")
    filename = PurePosixPath(urlsplit(final).path).name or urlsplit(final).hostname
    return [Material(filename, final, filename if kind != "text/html" else "网页.txt", text,
                     "sha256 " + hashlib.sha256(data).hexdigest(), "用户提供的公开链接",
                     document_links=links)], []
