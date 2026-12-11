# VU

An experimental tool for discovering, understanding, and reusing the value of code.

VU gives you a local code exploration desk. Search curated cases in a Chinese-language interface, follow links to the upstream code, and rerun a text generation experiment that combines Tracery's scoped bindings with separately addressed random streams.

## Run locally

You need Python 3.10+ with SQLite FTS5 and its trigram tokenizer, Node.js 22+ with npm, and a recent browser. No Python packages or model service are required. From the repository root:

```sh
npm ci --ignore-scripts
python -B serve.py
```

On Windows, use `py -3 -B serve.py` if Python is installed through the launcher. Open <http://127.0.0.1:8765/>. Use `--port 8766` if the default port is busy. npm downloads the pinned Tracery dependency at setup. The app runs on the loopback interface, and uses browser storage for the evidence you choose to remember.

## Four questions to try

1. **How good is it?** Search for `缓存` (cache) and inspect the measured benefits and costs in the CPython case.
2. **Where does the value come from?** Open a case's source link and compare the implementation with the evidence and boundary on the card.
3. **Can I reuse it?** In the lab, run the default weather insertion with seed 12 and 32 samples. Compare whole-story and per-paragraph random streams.
4. **What else might be valuable?** Select a witness, try adding a fixed sentence or a one-rule tag, and compare per-paragraph and per-sentence streams. Include the number of sampling addresses as a second criterion to see the trade-off.

The [experiment example](examples/random-streams.md) gives the expected counts and steps to repeat the comparison.

The [code discovery examples](examples/code-discovery.md) compare SQLite snapshot methods, review the same change with several Git diff algorithms, and test what CPython's sequence matcher preserves. The SQLite and Git examples pass measured evidence through VU's existing comparison engine.

## Research a topic or source

Use the local research command to prepare a Chinese Markdown report. It needs Python and reuses the case catalog and SQLite search. Node and npm are only needed for the browser lab.

```sh
python -B research.py "Python resource cleanup" --search github --output research-report.md --evidence research-evidence.json
python -B research.py "游戏存档" --offline --material path/to/local-code --output local-report.md
python -B research.py "资源清理" --asset exitstack --material https://github.com/python/cpython/blob/v3.14.7/Lib/contextlib.py
```

Use `py -3 -B` in place of `python -B` on Windows if using the Python launcher. `--asset` selects a catalog ID from [the case catalog](web/catalog.json). Repeat `--material` for up to four local paths or public HTTPS links. GitHub repository inputs use a small file sample pinned to the resolved commit. For an exact file, a GitHub permalink is preferred. The command reads UTF-8 text and plain HTML; provide an exported text copy of other document formats or of pages that need sign-in. Use new filenames for the report and optional evidence JSON.

Search is optional. `--search github` sends the typed topic and related public catalog terms to GitHub's anonymous search API. Results and access failures are recorded. An online topic without supplied material follows a small number of returned repository leads. The default mode reads links you explicitly supply and gives search suggestions. `--offline` disables network requests. Source text and local paths stay on the machine, and fetched code is never run.

The report shows where to look, static source observations, relevant prior measurements, and a next comparison. Python source receives syntax-based observations. Other languages and text provide source locations and visible document leads. Performance, correctness in use, and applicability require runtime or human evidence.

## Compare two text implementations

The optional comparison command runs locally with Python 3.11+. It compares two Python functions that can each be called with one string and return a string. Tell VU what both functions are intended to do and what inputs to consider. If the output must avoid certain characters, or shorter output matters, state that explicitly. Hypothesis supplies examples and shrinks differences. Griffe reads declarations and author descriptions, and the report explains the observed behavior against your conditions.

```powershell
py -3 -m venv .vu-research-env
.\.vu-research-env\Scripts\python.exe -m pip install --only-binary=:all: --require-hashes -r research-requirements.txt
.\.vu-research-env\Scripts\python.exe -B research.py compare "Write text into a quoted attribute" --left html:escape --right xml.sax.saxutils:escape --alphabet 'a&<>"' --avoid '"' --output compare.md --evidence compare.json
```

Use new output paths. Public-source browsing and search keep their existing commands and need no optional packages. They never pass a discovered repository to the comparison runner. The runner accepts Python-source functions in the installed standard library, and reviewed, self-contained local Python files as `path.py:function` only if you explicitly add `--trusted-local`. It starts a separate process in a temporary directory, passes a limited environment, restricts network requests and writes with Python auditing, and enforces a timeout. These checks help contain trusted experiments. Use an actual OS sandbox for untrusted code. Compare currently handles two objects, bounded text inputs, and deterministic outputs. It makes no performance, semantic equivalence, or exhaustive claims.

## Limits

Search matches the bundled catalog's text. The browser lab compares a fixed text generation experiment with user-selected criteria. The command-line examples use small, purpose-built samples. Automated repository ingestion, general code quality assessment, and arbitrary source-code analysis are outside this baseline.

VU's original work is distributed under the [MIT License](LICENSE). See [changes](CHANGELOG.md) and [third-party notices](THIRD_PARTY_NOTICES.md). Report observed results, failed assumptions, or reuse ideas in Issues. Pull requests can include a runnable example or evidence that changes a case's conclusion.

## 中文

VU 是一个早期代码价值发现工具。运行后可检索代码案例、打开固定版本的原件，并比较不同取样方式下的文本改动。新案例可复跑 SQLite 快照对照、Git 差异与调用身份，以及重复事件的配对边界。
