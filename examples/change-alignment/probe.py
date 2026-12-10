"""Compare Git's diff alignments on fixed CPython files without running their code."""

import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen


REVISIONS = ("v3.12.0", "v3.13.0", "v3.14.0")
FIRST = ("contextlib.py", "functools.py", "dataclasses.py", "inspect.py", "typing.py", "asyncio/tasks.py")
TRANSFER = ("ast.py", "difflib.py", "contextlib.py", "asyncio/tasks.py")
ALGORITHMS = ("myers", "minimal", "patience", "histogram")
HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def download(key):
    revision, filename = key
    url = f"https://raw.githubusercontent.com/python/cpython/{revision}/Lib/{filename}"
    with urlopen(url, timeout=30) as response:
        content = response.read()
    return key, content, {"url": url, "sha256": sha(content), "lines": len(content.splitlines())}


def git(directory, args, payload=None, allowed=(0,)):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("GIT_")
    }
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, LC_ALL="C")
    proc = subprocess.run(
        ["git", *args], input=payload, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=directory, env=env, timeout=30,
    )
    if proc.returncode not in allowed:
        raise RuntimeError(f"{args}: {proc.returncode}: {proc.stderr.decode(errors='replace')}")
    return proc.stdout


def git_diff(directory, algorithm, context):
    return git(directory, [
        "diff", "--no-index", "--no-prefix", "--no-ext-diff", "--no-textconv",
        "--no-color", f"--diff-algorithm={algorithm}", f"--unified={context}",
        "a/subject.py", "b/subject.py",
    ], allowed=(0, 1))


def positions(diff):
    hunks = []
    for line in diff.splitlines():
        match = HUNK.match(line)
        if match:
            hunks.append([int(part) if part is not None else 1 for part in match.groups()])
    return hunks


def changed(hunks, start_index):
    return {
        line
        for hunk in hunks
        for line in range(hunk[start_index], hunk[start_index] + hunk[start_index + 1])
    }


def public_definitions(source):
    names = {}
    lines = source.splitlines()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            names.setdefault(node.name, []).append((node.lineno, lines[node.lineno - 1]))
    return {name: definitions[0] for name, definitions in names.items() if len(definitions) == 1}


def signature_witnesses(old, new, selections):
    old_definitions, new_definitions = public_definitions(old), public_definitions(new)
    for name, (before_line, old_text) in old_definitions.items():
        if name not in new_definitions:
            continue
        after_line, new_text = new_definitions[name]
        if new_text != old_text or not new_text.rstrip().endswith(b":"):
            continue
        methods = {
            method: {
                "marks_old_line_deleted": before_line in removed,
                "marks_new_line_inserted": after_line in inserted,
            }
            for method, (removed, inserted) in selections.items()
        }
        labels = {(row["marks_old_line_deleted"], row["marks_new_line_inserted"]) for row in methods.values()}
        if len(labels) > 1:
            yield {"name": name, "before_line": before_line, "after_line": after_line, "methods": methods}


def compare_pair(root, old, new):
    (root / "a" / "subject.py").write_bytes(old)
    (root / "b" / "subject.py").write_bytes(new)
    result = {}
    selections = {}
    for algorithm in ALGORITHMS:
        patch = git_diff(root, algorithm, 3)
        hunks = positions(git_diff(root, algorithm, 0))
        removed = changed(hunks, 0)
        inserted = changed(hunks, 2)
        selections[algorithm] = removed, inserted
        record = {
            "hunks": len(hunks),
            "removed": len(removed),
            "inserted": len(inserted),
            "hunks0": hunks,
        }
        if patch:
            record["patch_id_stable"] = git(root, ["patch-id", "--stable"], patch).decode().split()[0]
            working = root / "apply" / "subject.py"
            working.write_bytes(old)
            git(root / "apply", ["apply", "--whitespace=nowarn", "-"], patch)
            if working.read_bytes() != new:
                raise AssertionError(f"{algorithm} failed byte-for-byte patch check")
            record["exact_target"] = True
        result[algorithm] = record
    base_old, base_new = selections["myers"]
    for algorithm, (removed, inserted) in selections.items():
        row = result[algorithm]
        row["old_line_positions_changed_vs_myers"] = sorted(removed ^ base_old)
        row["new_line_positions_changed_vs_myers"] = sorted(inserted ^ base_new)
        row["selection_disagreement"] = len(removed ^ base_old) + len(inserted ^ base_new)
    return result, list(signature_witnesses(old, new, selections))


def run_round(root, content, older, newer, names):
    result = []
    for filename in names:
        methods, witnesses = compare_pair(root, content[older, filename], content[newer, filename])
        result.append({
            "file": filename,
            "older": older,
            "newer": newer,
            "methods": methods,
            "unchanged_definition_line_witnesses": witnesses,
        })
    return result


async def probe_as_completed():
    async_task = asyncio.create_task(asyncio.sleep(0, result=42))
    plain_task = asyncio.create_task(asyncio.sleep(0, result=42))
    yielded_task = await anext(asyncio.as_completed([async_task]))
    yielded_awaitable = next(iter(asyncio.as_completed([plain_task])))
    return {
        "async_iteration_returns_original_task": yielded_task is async_task,
        "plain_iteration_returns_original_task": yielded_awaitable is plain_task,
        "async_result": await yielded_task,
        "plain_result": await yielded_awaitable,
    }


def main():
    spec = {(rev, name) for rev in REVISIONS[:2] for name in FIRST}
    spec |= {(rev, name) for rev in REVISIONS[1:] for name in TRANSFER}
    all_inputs = {}
    sources = {}
    with ThreadPoolExecutor(max_workers=4) as workers:
        for key, content, record in workers.map(download, sorted(spec)):
            all_inputs[key] = content
            sources["/".join(key)] = record
    with TemporaryDirectory(prefix="vu-diff-") as folder:
        root = Path(folder)
        for name in ("a", "b", "apply"):
            (root / name).mkdir()
        first = run_round(root, all_inputs, *REVISIONS[:2], FIRST)
        transfer = run_round(root, all_inputs, *REVISIONS[1:], TRANSFER)
        result = {
            "git": git(root, ["--version"]).decode().strip(),
            "python": sys.version.split()[0],
            "sources": sources,
            "round_1": first,
            "round_2": transfer,
        }
        # This candidate comes from the line-alignment disagreement, not from a predefined hunk.
        if any(
            witness["name"] == "as_completed"
            for row in first
            for witness in row["unchanged_definition_line_witnesses"]
        ):
            result["caller_probe"] = asyncio.run(probe_as_completed())
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
