# VU

VU v0.6.0 is an experimental tool for discovering, understanding, and reusing the value of code and visual work.

| Entry point | Use it to |
| --- | --- |
| **Browser** | Search curated code cases, open upstream sources, and rerun the Tracery text experiment with separately addressed random streams. |
| **Research CLI** | Search public and local cases, follow evidence-backed relationships, and revisit saved evidence. The visual commands open their results in a local browser. |
| **Model-assisted research** | Give a model the [find-value guide](skills/find-value/SKILL.md) and use the same CLI on demand. |

## Run locally

The browser and CLI require Python 3.10+ with SQLite FTS5 and its trigram tokenizer. The browser also requires Node.js 22+ with npm and a recent browser. Start the browser desk from the repository root.

```sh
npm ci --ignore-scripts
python3 -B serve.py
```

On Linux, use `python3` in the commands below if `python` is unavailable. On Windows, use `py -3 -B serve.py` with the Python launcher. Open <http://127.0.0.1:8765/>. Use `--port 8766` if the default port is busy. npm downloads pinned Tracery during browser setup. The app binds to loopback and uses browser storage for the evidence you choose to remember. For the CLI alone, skip npm and the server. The basic CLI and browser require no model service.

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
python -B research.py "补丁重排后辨认旧评审对应到哪里" --offline
python -B research.py "怎么让程序在崩溃以后接着玩" --offline --variant "进程中断时，恢复最后提交的游戏进度" --output resume.md --evidence resume.json
python -B research.py revisit resume.json --output resume-revisited.md
```

Use `py -3 -B` in place of `python -B` on Windows if using the Python launcher. `--asset` selects an ID from the [case catalog](web/catalog.json) or the [research library](research-library.json). Use `--library path/to/cases.json` to include your own records. The file follows the research library's JSON format, and local original and relation references resolve relative to it. Case IDs must be unique across the loaded files. `--material` accepts up to four local paths or public HTTPS links. GitHub repository inputs use a sample pinned to the resolved commit. For an exact file, a GitHub permalink is preferred. Use new filenames for the report and optional evidence JSON.

Search is optional. `--search github` sends the typed topic and related public catalog terms to GitHub's anonymous search API. Results and access failures are recorded. An online topic without supplied material follows a small number of returned repository leads. The default mode reads links you explicitly supply and gives search suggestions. `--offline` disables network requests. Source text and local paths stay on the machine, and fetched code is never run.

### When GitHub access goes through a proxy

Direct HTTPS reading checks destination addresses, including redirected destinations. If your managed network resolves GitHub to a virtual address, use an HTTP CONNECT proxy you trust and supply its actual host and port. The example port is illustrative.

```sh
python -B research.py "Python resource cleanup" --search github --github-proxy http://127.0.0.1:7890
```

This option applies only to requests made to `api.github.com`, including GitHub repository and file samples. The proxy resolves the tunnel target. VU verifies TLS for GitHub and the API route does not follow redirects. The proxy setting accepts an HTTP address without credentials. Other public HTTPS links retain their direct address checks, and ambient proxy variables do not change the research reader.

If the environment provides only a connector or browser, or the request still fails, acquire the public source with GitHub, a browser, or Git. Save a UTF-8 source file, README, or exported text, and retain its source URL and revision in your notes. Then research it locally.

```sh
python -B research.py "trace the cleanup entry point" --offline --material path/to/exported-source.txt --output local.md --evidence local.json
```

The report shows why a case was retrieved and links to source-backed comparisons, prior measurements, and exceptions. Curated capability phrases are stronger retrieval signals than general text matches. Neither signal measures case quality. Research records can hold a source lead or an actual measurement with its conditions. The optional local library supplies local context without contributing titles or expansion terms to online queries. With `--search github`, the typed topic itself goes to GitHub.

`--variant` records a user-supplied local reformulation, and `--model-variant` records a model-supplied one. Both flags share the limit of two independently ranked alternatives. State an action, a failure condition, or another expression of the goal. Route results identify who supplied the wording. If a Chinese query returns no cases, VU can suggest cases sharing several distinct character pairs with capability text. These are lexical leads. Variant text and variant-derived cases stay out of online queries.

Use `python -B research.py revisit research-evidence.json --output revisited.md` to reopen a saved research result with the current report renderer. This reads the evidence file and preserves the original retrieval, materials, and cases. It performs no online requests and uses a new output file. The report identifies sampled material, historical case evidence, and related leads by their source.

Python source supplied as material receives syntax-based observations. Other read-only material formats provide source locations and visible document leads. Performance, correctness in use, and applicability require runtime or human evidence.

### Start from a named source definition

Install the optional parsers into a virtual environment with Python 3.10+ where compatible wheels are available. The bundle and binding provide Windows x64 and Linux wheels. CPython 3.12–3.14 x64 is the recommended setup. The core CLI has no parser dependency.

```sh
python -m pip install --only-binary=:all: -r source-requirements.txt
python -B research.py --source examples/source-discovery/RoomLayout.java --symbol build --evidence source-study.json
python -B research.py "Compare accepted and rejected actions" --source examples/source-discovery/ActionBoard.gd --symbol submit --output action-study.md
```

On Windows use the environment's `Scripts/python.exe`. On Linux use its `bin/python`. `--source` takes a UTF-8 local file of up to 512 KiB and a unique function or method name. The command runs offline automatically. The receipt keeps the input hash, source lines, syntax observations and any program-generated query routes. Calls and control structures are syntax observations. Read the retrieved references and compare visible outcomes in an actual test when possible. Use [the public source examples](examples/source-discovery/README.md) to reproduce both input paths.

Named JavaScript functions and TypeScript methods use the same optional dependencies. The [four-language example files](examples/source-discovery/README.md) show where to start. A retrieved case is a lead for review.

## Visual observation

Use `python research.py visual left.png right.png --title "Two presentation states" --output view.html` and open the file locally. Each original remains intact. Use `--aligned "Same viewport, scroll position and scale"` when both originals truly share pixel coordinates to enable the split and pixel readout. Use the default side-by-side view for different crops and layouts. The observation receipt stores the conditions, selected viewpoint and original hashes. Recover it with the same input files and `--reopen vu-visual-observation.json`.

For a new local image fragment, run `python research.py visual discover detail.png --library images.json --output discovery.html --evidence discovery.json`. Discovery needs Python 3.11+ and optional dependencies from `python -m pip install --only-binary=:all: -r visual-requirements.txt`. The library contains local raster files relative to the manifest, with `id`, `title` and `file` fields. Use optional `source` for an HTTPS record and `sha256` to verify each original. Catalogued `work` and `series` values, and researcher-supplied `motif` values, let readers follow documented associations after a match. The page shows rejected candidates and lets readers inspect originals before opening the researcher's interpretation. Generated HTML includes copies of the supplied images. Share the JSON if only receipt metadata is needed.

## Compare two text implementations

The optional comparison command runs locally with Python 3.11+. It compares two Python functions that can each be called with one string and return a string. Tell VU what both functions are intended to do and what inputs to consider. If the output must avoid certain characters, or shorter output matters, state that explicitly. Hypothesis supplies examples and shrinks differences. Griffe reads declarations and author descriptions, and the report explains the observed behavior against your conditions.

```powershell
py -3 -m venv .vu-research-env
.\.vu-research-env\Scripts\python.exe -m pip install --only-binary=:all: --require-hashes -r research-requirements.txt
.\.vu-research-env\Scripts\python.exe -B research.py compare "Write text into a quoted attribute" --left html:escape --right xml.sax.saxutils:escape --alphabet 'a&<>"' --avoid '"' --output compare.md --evidence compare.json
```

On Linux, create the environment with `python3 -m venv .vu-research-env`. Use `./.vu-research-env/bin/python` for both pip installation and the comparison command.

Use new output paths. Public-source browsing and search keep their existing commands and need no optional packages. They never pass a discovered repository to the comparison runner. The runner accepts Python-source functions in the installed standard library, and reviewed, self-contained local Python files as `path.py:function` only if you explicitly add `--trusted-local`. It starts a separate process in a temporary directory, passes a limited environment, restricts network requests and writes with Python auditing, and enforces a timeout. These checks help contain trusted experiments. Use an actual OS sandbox for untrusted code. Compare currently handles two objects, bounded text inputs, and deterministic outputs. It makes no performance, semantic equivalence, or exhaustive claims.

## Limits

The browser matches its curated catalog and runs a fixed text generation experiment with user-selected criteria. CLI rankings help locate cases by source, capability wording and related evidence. HyDE is a linked research case. General retrieval gains and gains in model creativity are open research questions.

VU's original work is distributed under the [MIT License](LICENSE). See [changes](CHANGELOG.md) and [third-party notices](THIRD_PARTY_NOTICES.md). Report observed results, failed assumptions, or reuse ideas in Issues. Pull requests can include a runnable example or evidence that changes a case's conclusion.

## 中文

VU 可以从代码、图像或既有记录开始研究。命令行可找案例、比较原图并回到保存过的观察位置。浏览器主页保留案例浏览与 Tracery 实验。
