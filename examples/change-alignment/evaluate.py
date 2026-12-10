"""Compare review objectives using the real line selections from the Git probe."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def compare(engine, case, witness):
    choices = case["methods"]
    data = {
        "sources": {"selection": {"title": "Measured Git line alignment", "ref": "probe.py"}},
        "objects": [
            {"id": method, "title": method, "kind": "diff algorithm", "text": method, "source": "selection"}
            for method in choices
        ],
        "evidence": [],
    }
    for method, row in choices.items():
        selection = witness["methods"][method]
        measures = {
            "edit-lines": row["removed"] + row["inserted"],
            "declaration-lines-marked": sum(selection.values()),
        }
        for field, value in measures.items():
            data["evidence"].append({
                "id": f"{method}-{field}", "object": method, "field": field,
                "value": value, "source": "selection", "origin": "record",
                "note": "Same file, revisions and Git executable throughout.",
            })
    length = {"field": "edit-lines", "direction": "min"}
    declaration = {"field": "declaration-lines-marked", "direction": "min"}
    before = {"narrative": "Minimize displayed edit lines.", "evaluate": [length]}
    after = {"narrative": "Also keep the same public declaration visible as context.",
             "evaluate": [length, declaration]}
    with TemporaryDirectory(prefix="vu-alignment-review-") as folder:
        paths = []
        for name, payload in (("data", data), ("before", before), ("after", after)):
            path = Path(folder) / f"{name}.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            paths.append(str(path))
        receipt = subprocess.run([sys.executable, "-B", str(engine), "compare", *paths, "--json"],
                                 check=True, capture_output=True, encoding="utf-8", timeout=15)
    result = json.loads(receipt.stdout)
    return {phase: result[phase]["evaluation"] for phase in ("before", "after")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path, help="JSON produced by the Git alignment probe")
    parser.add_argument("--engine", type=Path,
                        default=Path(__file__).resolve().parents[2] / "engine/engine.py")
    args = parser.parse_args()
    observations = json.loads(args.observations.read_text(encoding="utf-8-sig"))
    output = []
    for part in ("round_1", "round_2"):
        for pair in observations[part]:
            for witness in pair["unchanged_definition_line_witnesses"]:
                output.append({
                    "round": part, "path": pair["file"], "revisions": [pair["older"], pair["newer"]],
                    "witness": witness["name"], "comparison": compare(args.engine, pair, witness),
                })
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
