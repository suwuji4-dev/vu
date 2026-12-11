"""Bounded offline comparison of two Python text transformations."""

import argparse
import contextlib
import hashlib
import importlib
from importlib.metadata import version
import inspect
from io import StringIO
import json
import os
from pathlib import Path
import random
import re
import runpy
import subprocess
import sys
import sysconfig
import tempfile
import tokenize


def target(spec, trusted_local):
    location, separator, symbol = spec.rpartition(":")
    if not separator or not symbol.isidentifier():
        raise ValueError("接口格式为 module:function 或 file.py:function")
    source_ref = ""
    if location.lower().endswith(".py"):
        if not trusted_local or "://" in location:
            raise ValueError("本地执行仅限已核查的单文件源码，须显式使用 --trusted-local")
        path = Path(location).resolve(strict=True)
        module = ""
    else:
        if not re.fullmatch(r"[\w.]+", location) or any(not part.isidentifier() for part in location.split(".")):
            raise ValueError("模块名无效")
        stdlib = Path(sysconfig.get_path("stdlib")).resolve()
        if location.split(".")[0] not in sys.stdlib_module_names:
            raise ValueError("模块执行仅支持本机 Python 标准库")
        module_path = stdlib.joinpath(*location.split("."))
        path = module_path.with_suffix(".py")
        if not path.is_file():
            path = module_path / "__init__.py"
        path = path.resolve(strict=True)
        if not path.is_relative_to(stdlib):
            raise ValueError("模块源码不在标准库目录")
        module = location
        source_ref = path.relative_to(stdlib).as_posix()
    if not path.is_file() or path.stat().st_size > 1_000_000:
        raise ValueError("只支持不超过 1 MB 的 Python 源文件")
    return {"label": f"{module or path.name}.{symbol}", "path": str(path), "module": module, "symbol": symbol, "source_ref": source_ref}


def audit_workspace():
    workspace = Path.cwd().resolve()
    denied = {"os.system", "os.exec", "os.spawn", "os.startfile", "os.kill", "os.killpg", "os.chdir",
              "os.chmod", "os.symlink", "os.link", "winreg.CreateKey", "winreg.SetValue", "winreg.DeleteKey",
              "winreg.DeleteValue"}
    mutations = {"os.mkdir", "os.rmdir", "os.remove", "os.rename"}

    def inside(value):
        return isinstance(value, (str, bytes, os.PathLike)) and Path(os.fsdecode(value)).resolve().is_relative_to(workspace)

    def guard(event, args):
        if event.startswith(("socket.", "subprocess.", "ctypes.")) or event in denied:
            raise PermissionError(f"比较进程禁止 {event}")
        if event in mutations:
            paths = args[:2] if event == "os.rename" else args[:1]
            if not all(inside(path) for path in paths):
                raise PermissionError("比较进程只允许修改自己的临时目录")
        if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            if not inside(args[0]):
                raise PermissionError("比较进程只允许写入自己的临时目录")

    sys.addaudithook(guard)


def load_pair(specs):
    from griffe import visit

    closures, evidence = [], []
    for spec in specs:
        path = Path(spec["path"])
        with tokenize.open(path) as file:
            api = visit(path.stem, path, file.read()).members.get(spec["symbol"])
        if api is None or not api.is_function:
            raise ValueError(f"{spec['label']} 没有可核查的 Python 函数声明")
        if spec["module"]:
            mod = importlib.import_module(spec["module"])
            func = getattr(mod, spec["symbol"])
        else:
            func = runpy.run_path(str(path))[spec["symbol"]]
        if inspect.getsourcefile(func) is None or Path(inspect.getsourcefile(func)).resolve() != path:
            raise ValueError(f"{spec['label']} 的实际函数来源与被分析源码不同")
        if inspect.iscoroutinefunction(func) or inspect.isgeneratorfunction(func):
            raise ValueError("仅支持同步返回字符串的函数")
        inspect.signature(func).bind("")
        closures.append(func)
        doc = api.docstring.value.split("\n\n", 1)[0] if api.docstring else ""
        evidence.append(spec | {"line": api.lineno, "signature": str(inspect.signature(func)),
                                "author": " ".join(doc.split()[:18]), "parameters": [p.name for p in api.parameters],
                                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return closures, evidence


def explore(inputs):
    from hypothesis import Phase, find, settings, strategies as st
    from hypothesis.errors import NoSuchExample

    funcs, sources = load_pair(inputs["sources"])
    strategy = st.text(alphabet=inputs["alphabet"], min_size=inputs["min_size"], max_size=inputs["max_size"])
    config = settings(max_examples=inputs["examples"], database=None, deadline=None,
                      phases=(Phase.generate, Phase.shrink))
    forbidden = set(inputs["avoid"])
    checked = {}

    def measure(text):
        if text not in checked:
            outputs = [func(text) for func in funcs]
            if any(type(value) is not str or len(value) > 512 for value in outputs):
                raise ValueError("输入域须产生至多 512 字符的字符串结果")
            checked[text] = {"input": text, "outputs": outputs,
                             "length": list(map(len, outputs)),
                             "avoid": [sum(char in forbidden for char in value) for value in outputs]}
        return checked[text]

    searches = {
        "difference": lambda x: x["outputs"][0] != x["outputs"][1],
        "agreement": lambda x: x["outputs"][0] == x["outputs"][1],
    }
    if forbidden:
        searches |= {
            "left_clear": lambda x: x["avoid"][0] == 0 < x["avoid"][1],
            "right_clear": lambda x: x["avoid"][1] == 0 < x["avoid"][0],
        }
    if inputs["shorter"]:
        searches |= {
            "left_short": lambda x: x["avoid"] == [0, 0] and x["length"][0] < x["length"][1],
            "right_short": lambda x: x["avoid"] == [0, 0] and x["length"][1] < x["length"][0],
        }
    witnesses = {}
    for label, condition in searches.items():
        try:
            example = find(strategy, lambda text: condition(measure(text)), settings=config, random=random.Random(0))
        except NoSuchExample:
            continue
        row = measure(example)
        if [func(example) for func in funcs] != row["outputs"]:
            raise ValueError("重复调用的结果不同，当前比较仅支持确定性文本函数")
        witnesses[label] = row
    return {"sources": sources, "witnesses": witnesses, "distinct_inputs": len(checked),
            "tools": {"python": sys.version.split()[0], "griffe": version("griffe"), "hypothesis": version("hypothesis")}}


def worker():
    request = json.load(sys.stdin)
    audit_workspace()
    try:
        with contextlib.redirect_stdout(StringIO()):
            result = explore(request)
    except (AttributeError, ImportError, KeyError, OSError, SyntaxError, TypeError, ValueError) as error:
        result = {"error": f"{type(error).__name__}: {error}"}
    print(json.dumps(result, ensure_ascii=True))


def run_worker(inputs):
    with tempfile.TemporaryDirectory(prefix="vu-comparison-") as scratch:
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
        env.update({"TEMP": scratch, "TMP": scratch, "TMPDIR": scratch})
        command = [sys.executable, "-I", "-B", str(Path(__file__).resolve())]
        result = subprocess.run(command, input=json.dumps(inputs), cwd=scratch, env=env, encoding="utf-8",
                                capture_output=True, timeout=35, check=False)
    if result.returncode:
        raise ValueError(f"离线比较进程失败，退出码 {result.returncode}。{result.stderr[-800:]}")
    report = json.loads(result.stdout)
    if "error" in report:
        raise ValueError(report["error"])
    return report


def main(argv):
    from research import pick_cases
    from research_compare_report import render, scale_rows

    parser = argparse.ArgumentParser(description="离线比较两个解决同一文本问题的 Python 函数。")
    parser.add_argument("purpose", help="两个实现共同要解决的实际任务")
    parser.add_argument("--left", required=True, help="module:function 或 file.py:function")
    parser.add_argument("--right", required=True, help="module:function 或 file.py:function")
    parser.add_argument("--alphabet", required=True, help="允许出现在输入中的字符")
    parser.add_argument("--min-size", type=int, default=1)
    parser.add_argument("--max-size", type=int, default=8)
    parser.add_argument("--examples", type=int, default=120)
    parser.add_argument("--avoid", default="", help="使用方希望输出中不出现的字符")
    parser.add_argument("--shorter", action="store_true", help="声明输出短对本用途有利")
    parser.add_argument("--asset", help="一个已有 VU 案例 ID，用于补充比较视角")
    parser.add_argument("--trusted-local", action="store_true", help="允许已核查的本地自包含 Python 源文件在独立子进程运行")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.purpose.strip() or len(args.purpose) > 160 or not 1 <= len(args.alphabet) <= 128:
        parser.error("请提供最多 160 字的共同用途及 1 至 128 个输入字符")
    if not 0 <= args.min_size <= args.max_size <= 32 or not 10 <= args.examples <= 500 or len(args.avoid) > 40:
        parser.error("输入长度须在 0 至 32，搜索预算 10 至 500，避免字符最多 40")
    if args.output.resolve() == args.evidence.resolve() or args.output.exists() or args.evidence.exists():
        parser.error("请使用两个不同且尚不存在的输出路径")
    try:
        specs = [target(item, args.trusted_local) for item in (args.left, args.right)]
        notes = []
        catalog = json.loads((Path(__file__).parent / "web/catalog.json").read_text(encoding="utf-8"))
        cases = pick_cases(catalog, [args.asset], "", notes) if args.asset else []
        inputs = {"purpose": args.purpose, "sources": specs, "alphabet": "".join(dict.fromkeys(args.alphabet)),
                  "min_size": args.min_size, "max_size": args.max_size, "examples": args.examples,
                  "avoid": "".join(dict.fromkeys(args.avoid)), "shorter": args.shorter}
        result = run_worker(inputs)
        result.update({"conditions": inputs, "cases": cases, "notes": notes})
        result["scales"] = {key: scale_rows(row, inputs) for key, row in result["witnesses"].items()}
        text = render(result)
        with args.output.open("x", encoding="utf-8", newline="\n") as output:
            output.write(text)
        with args.evidence.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(result, output, ensure_ascii=False, indent=2)
            output.write("\n")
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"比较未完成：{error}\n")


if __name__ == "__main__":
    worker()
