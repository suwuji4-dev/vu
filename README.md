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

## Limits

Search matches the bundled catalog's text. The browser lab compares a fixed text generation experiment with user-selected criteria. The command-line examples use small, purpose-built samples. Automated repository ingestion, general code quality assessment, and arbitrary source-code analysis are outside this baseline.

VU's original work is distributed under the [MIT License](LICENSE). See [changes](CHANGELOG.md) and [third-party notices](THIRD_PARTY_NOTICES.md). Report observed results, failed assumptions, or reuse ideas in Issues. Pull requests can include a runnable example or evidence that changes a case's conclusion.

## 中文

VU 是一个早期代码价值发现工具。运行后可检索代码案例、打开固定版本的原件，并比较不同取样方式下的文本改动。新案例可复跑 SQLite 快照对照、Git 差异与调用身份，以及重复事件的配对边界。
