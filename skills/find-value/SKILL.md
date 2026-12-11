---
name: find-value
description: Use VU and source-backed cases to evaluate a code decision, find a reusable capability, or continue a saved research path.
---

# Find value

Start with the person's actual problem and what an observation could change. Keep the original wording. When useful, add up to two local alternatives that express a mechanism, a condition that could cause failure, or an overlooked objective. Pass your wording with `--model-variant`; reserve `--variant` for wording the user supplied.

From the VU checkout, choose an entry for the work at hand.

```text
python -B research.py "<original intent>" --model-variant "<other framing>" --offline --evidence study.json --output study.md
python -B research.py "<original intent>" --search github --evidence public-study.json --output public-study.md
python -B research.py "<actual question>" --offline --material path/to/acquired-source.txt
python -B research.py revisit study.json --output study-revisited.md
python -B research.py compare --help
```

Use the [README](../../README.md) for runtime setup and the GitHub API proxy option. If public search fails, obtain the original through your GitHub connector, browser or Git, record its version, and pass the local text to VU. Use public wording for online queries. Keep private source and private questions in offline research.

For a local Java or GDScript definition, or a named JavaScript or TypeScript definition in the development checkout, use `--source path --symbol name`. Inspect the line numbers and the independent source-derived query route. A match suggests where to read next. In stateful work, check which choices are legal, which were attempted, what happened through the normal entry point, and what remained visible at the next decision. Record a contrast or an exhausted search when it materially changes the conclusion.

When starting from a local image fragment, use `research.py visual discover` with a documented local image manifest. Look at the projected region and the complete originals before reading any saved interpretation. A verified correspondence in the image links a detail to an impression or another scan of a work. Catalogue metadata and recorded questions about how a work was made can then suggest different works. Save the visual evidence and keep the origin of each association. Use the two-image `visual` command when independently choosing a pair or revisiting a stored observation.

Open the specific source behind a useful result. Say which material actually supports the claim, what it demonstrated under its own conditions, and what still needs a real run. A historical case can supply a method, failure example or counterexample. A relationship is a reason to inspect another original source.

If a source suggests an overlooked possibility, give it a concrete consequence to investigate. Compare plausible uses before narrowing to one. When the same recorded outputs can answer a revised question, return to the saved evidence before commissioning another run. Report what the chosen evidence changed in the work.
