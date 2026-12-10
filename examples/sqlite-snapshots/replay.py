"""Run the snapshot probe and compare the measured alternatives in VU."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from probe import find_candidates, logical_content, run


def compare(engine, directory, case, options, objectives):
    data = {
        "sources": {"probe": {"title": "Live SQLite snapshot probe", "ref": "probe.py"}},
        "objects": [
            {"id": method, "title": method, "kind": "snapshot method",
             "text": method, "source": "probe"}
            for method in options
        ],
        "evidence": [
            {"id": f"{method}-{metric}", "object": method, "field": metric, "value": value,
             "source": "probe", "origin": "record", "note": "Measured on the same fixture."}
            for method, measurements in options.items()
            for metric, value in measurements.items()
        ],
    }
    paths = []
    narratives = [
        {"narrative": question,
         "evaluate": [{"field": field, "direction": direction} for field, direction in axes]}
        for question, axes in objectives
    ]
    for filename, payload in zip(("data", "before", "after"), (data, *narratives)):
        path = directory / f"{case}-{filename}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        paths.append(path)
    result = subprocess.run(
        [sys.executable, "-B", str(engine), "compare", *map(str, paths), "--json"],
        check=True, capture_output=True, encoding="utf-8", timeout=15,
    )
    output = json.loads(result.stdout)
    return {
        "measurements": options,
        "before": {"question": objectives[0][0], "front": output["before"]["evaluation"]["front"]},
        "after": {"question": objectives[1][0], "front": output["after"]["evaluation"]["front"]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path,
                        default=Path(__file__).resolve().parents[2] / "engine/engine.py")
    args = parser.parse_args()
    sample = run()
    candidates = find_candidates(sample)
    print_result = {"sqlite": sample["sqlite"], "candidates": candidates}
    with TemporaryDirectory(prefix="vu-snapshot-evaluation-") as name:
        directory = Path(name)
        # Let the scheduled run supply the stage and methods, then revisit that stage
        # with a different question about the intended revision.
        stale_stages = sorted({c["stage"] for c in candidates if c["distinction"] == "stale-content"})
        for stage in stale_stages:
            observed = sample["stages"][stage]
            pinned_rows = observed["pinned_rows"]
            options = {
                method: {
                    "integrity": int(item["integrity"] == "ok"),
                    "latest_content": int(item["logical_match"]),
                }
                for method, item in observed["snapshots"].items()
            }
            print_result[stage] = compare(args.engine, directory, stage, options, [
                ("Does the copied database open with integrity?", [("integrity", "max")]),
                ("Does it also contain the latest committed data?", [("integrity", "max"), ("latest_content", "max")]),
            ])
            if pinned_rows is not None:
                pinned_content = logical_content(pinned_rows)
                pinned_options = {
                    method: {**options[method], "pinned_content": int(logical_content(item["rows"]) == pinned_content)}
                    for method, item in observed["snapshots"].items()
                }
                print_result[stage + "-pinned"] = compare(args.engine, directory, stage + "-pinned", pinned_options, [
                    ("Can I read the latest committed revision?", [("latest_content", "max")]),
                    ("Can I recover the reader's earlier pinned view?", [("pinned_content", "max")]),
                ])
        for table in sorted({c["table"] for c in candidates if c["stage"] == "compaction"}):
            options = {
                method: {"bytes": item["file_bytes"], "identity": int(item["identity_match"][table])}
                for method, item in sample["compaction"].items()
                if item["integrity"] == "ok" and item["logical_match"]
            }
            print_result["compaction-" + table] = compare(args.engine, directory, "compact-" + table, options, [
                ("Which copies keep the logical contents and use the fewest bytes?", [("bytes", "min")]),
                ("Which also keep the row addresses?", [("bytes", "min"), ("identity", "max")]),
            ])
    print(json.dumps(print_result, indent=2))


if __name__ == "__main__":
    main()
