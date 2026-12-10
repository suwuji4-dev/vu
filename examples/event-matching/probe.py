"""Measure identity preservation when comparing repeated event labels.

All events and edit histories are generated here. Identity is recorded before
projection, and the compared text never includes it unless explicitly selected.
"""

import argparse
from collections import Counter
from difflib import SequenceMatcher, ndiff, restore
from functools import cache
from itertools import combinations, product
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns


def labels(events):
    return tuple(event[1] for event in events)


def identities(events):
    return tuple(event[0] for event in events)


def matches(a, b, *, autojunk=True):
    matcher = SequenceMatcher(None, a, b, autojunk=autojunk)
    return tuple(
        (left + offset, right + offset)
        for left, right, size in matcher.get_matching_blocks()
        for offset in range(size)
    )


def best_text_pairings(a, b):
    """Enumerate every longest monotone alignment for these tiny traces."""

    @cache
    def visit(i, j):
        if i == len(a) or j == len(b):
            return frozenset({()})
        options = visit(i + 1, j) | visit(i, j + 1)
        if a[i] == b[j]:
            options |= {((i, j),) + rest for rest in visit(i + 1, j + 1)}
        longest = max(map(len, options))
        return frozenset(pairing for pairing in options if len(pairing) == longest)

    return visit(0, 0)


def cases():
    # One edit introduces no unknown correspondence. Permutations can still
    # make legitimate identities cross in a monotone display.
    for sequence in product(("gain", "wait"), repeat=5):
        before = tuple(enumerate(sequence))
        for i in range(len(before)):
            dropped = before[:i] + before[i + 1 :]
            yield ("drop", i), before, dropped
            inserted_label = sequence[i]
            yield ("insert", i), before, before[:i] + ((5, inserted_label),) + before[i:]
        for i, j in combinations(range(len(before)), 2):
            after = list(before)
            after[i], after[j] = after[j], after[i]
            yield ("swap", i, j), before, tuple(after)


def retained_identity(pairs, before, after):
    return sum(before[i][0] == after[j][0] for i, j in pairs)


def describe(case, before, after):
    a, b = labels(before), labels(after)
    forward = matches(a, b)
    reverse = tuple(sorted((i, j) for j, i in matches(b, a)))
    optimal_pairings = best_text_pairings(a, b)
    optimal_identities = [
        retained_identity(pairs, before, after) for pairs in optimal_pairings
    ]
    identity_pairing = matches(identities(before), identities(after))
    best_monotone_identity = len(
        next(iter(best_text_pairings(identities(before), identities(after))))
    )
    shared_identity = len(set(identities(before)) & set(identities(after)))
    return {
        "edit": case,
        "before": before,
        "after": after,
        "text_identical": a == b,
        "forward_pairs": forward,
        "reverse_pairs": reverse,
        "forward_true": retained_identity(forward, before, after),
        "reverse_true": retained_identity(reverse, before, after),
        "lcs_size": len(next(iter(optimal_pairings))),
        "lcs_choices": len(optimal_pairings),
        "lcs_identity_bounds": (min(optimal_identities), max(optimal_identities)),
        "identity_pairs": identity_pairing,
        "best_monotone_identity": best_monotone_identity,
        "shared_identity": shared_identity,
    }


def threshold_case(size):
    a = tuple("ABAC"[i % 4] for i in range(size - 1))
    b = ("NEW",) + a
    observations = {}
    for autojunk in (True, False):
        for name, left, right in (("forward", a, b), ("reverse", b, a)):
            matcher = SequenceMatcher(None, left, right, autojunk=autojunk)
            observations[f"{name}_{autojunk}"] = {
                "right_size": len(right),
                "excluded_as_anchor": sorted(matcher.bpopular),
                "matched": sum(block.size for block in matcher.get_matching_blocks()),
                "ratio": matcher.ratio(),
                "quick_ratio": matcher.quick_ratio(),
            }
    return observations


def identity_index_example():
    # Synthetic explicit addressing is an observer with stronger input than the
    # text algorithms. It identifies moved rows even if the display is monotone.
    before = ((0, "gain"), (1, "gain"), (2, "wait"))
    after = ((1, "gain"), (0, "gain"), (2, "wait"))
    next_positions = {key: index for index, (key, _) in enumerate(after)}
    pairs = tuple((i, next_positions[key]) for i, (key, _) in enumerate(before))
    return {
        "before": before,
        "after": after,
        "visible_before": labels(before),
        "visible_after": labels(after),
        "text_pairs": matches(labels(before), labels(after)),
        "indexed_pairs": pairs,
        "indexed_truth": retained_identity(pairs, before, after),
        "monotone_truth_ceiling": len(
            next(iter(best_text_pairings(identities(before), identities(after))))
        ),
    }


def authored_example():
    # The CPython source comment gives "ab" and "acab" and interprets the
    # edit as a leading insertion. Encode that intended history explicitly.
    before = ((0, "a"), (1, "b"))
    after = ((2, "a"), (3, "c"), *before)
    observation = describe(("insert-prefix",), before, after)
    # Check the consumer's separate promise to restore the compared text.
    delta = list(ndiff([c + "\n" for c in labels(before)], [c + "\n" for c in labels(after)]))
    observation["ndiff_delta"] = delta
    observation["ndiff_restore_both"] = [
        tuple(line.rstrip("\n") for line in restore(delta, which)) == labels(events)
        for which, events in ((1, before), (2, after))
    ]
    return observation


def sparse_anchor_case():
    """Let the threshold witness drive a second, different edit experiment."""
    length = 200
    ordinary = tuple((index, "ABAC"[index % 4]) for index in range(length))
    result = []
    for anchors in ((), (50,), (150,), (50, 150)):
        before = tuple(
            (index, f"CHECKPOINT-{index}" if index in anchors else label)
            for index, label in ordinary
        )
        # One prefix insertion and another inside the trace create two runs.
        updated = (
            (length, "NEW-HEAD"),
            *before[:100],
            (length + 1, "NEW-MIDDLE"),
            *before[100:],
        )
        pairs = matches(labels(before), labels(updated))
        result.append(
            {
                "anchors": anchors,
                "text_pairs": len(pairs),
                "identity_pairs": retained_identity(pairs, before, updated),
                "expected_true": [(i, i + 1 + (i >= 100)) for i in range(length)] == list(pairs),
            }
        )
    return result


def gnu_diff(diff, witness):
    """Run GNU diff on a selected witness, preserving unchanged row indexes."""
    original, updated = witness["before"], witness["after"]
    result = {}
    with TemporaryDirectory(prefix="vu-difflib-") as temp:
        root = Path(temp)
        first, second = root / "left.txt", root / "right.txt"
        for path, events in ((first, original), (second, updated)):
            path.write_bytes(("\n".join(labels(events)) + "\n").encode())
        for variant in ("normal", "minimal"):
            options = ["--minimal"] if variant == "minimal" else []
            run = subprocess.run(
                [
                    diff,
                    *options,
                    "--old-group-format=",
                    "--new-group-format=",
                    "--changed-group-format=",
                    "--unchanged-group-format=%df %dF %dn\n",
                    str(first),
                    str(second),
                ],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if run.returncode not in (0, 1):
                raise RuntimeError(run.stderr)
            groups = [tuple(map(int, line.split())) for line in run.stdout.splitlines()]
            pairs = tuple(
                (i + jump - 1, j + jump - 1)
                for i, j, size in groups
                for jump in range(size)
            )
            assert all(labels(original)[i] == labels(updated)[j] for i, j in pairs)
            assert len(pairs) == witness["lcs_size"] or variant == "normal"
            result[variant] = {
                "returncode": run.returncode,
                "text_pairs": pairs,
                "preserved_identity": retained_identity(pairs, original, updated),
            }
    return result


def sample_timing(size):
    # The short insertion is deliberately before the repeating run: context
    # matters here and a workload made of already identical lists is easier.
    a = tuple("ABAC"[i % 4] for i in range(size))
    b = ("NEW",) + a
    durations = {True: [], False: []}
    pairs = {}
    for _ in range(9):
        for autojunk in (True, False):
            start = perf_counter_ns()
            pairs[autojunk] = len(matches(a, b, autojunk=autojunk))
            durations[autojunk].append((perf_counter_ns() - start) / 1_000_000)
    return {
        "pairs": pairs,
        "median_ms": {key: median(values) for key, values in durations.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--gnu-diff", help="Path to GNU diff, activates mature control")
    args = parser.parse_args()

    results = [describe(*case) for case in cases()]
    predicates = {
        "same_projection_hides_identity_change": lambda row: row["text_identical"]
        and row["forward_true"] < len(row["forward_pairs"]),
        "direction_changes_pairing": lambda row: row["forward_pairs"] != row["reverse_pairs"],
        "same_text_count_direction_changes_usable_evidence": lambda row: len(row["forward_pairs"])
        == len(row["reverse_pairs"])
        and row["forward_true"] != row["reverse_true"],
        "greedy_returns_less_than_optimum": lambda row: len(row["forward_pairs"]) < row["lcs_size"],
        "longest_text_alignment_is_ambiguous": lambda row: row["lcs_choices"] > 1,
        "every_longest_text_alignment_sacrifices_identity": lambda row: row["lcs_identity_bounds"][1]
        < row["best_monotone_identity"],
    }
    selected = {
        name: [row for row in results if predicate(row)]
        for name, predicate in predicates.items()
    }
    witnesses = {name: subset[0] for name, subset in selected.items() if subset}
    authored = authored_example()
    receipt = {
        "python": sys.version,
        "counts_by_edit": Counter(row["edit"][0] for row in results),
        "cases": len(results),
        "counts": {name: len(subset) for name, subset in selected.items()},
        "first_witness": witnesses,
        "threshold": {size: threshold_case(size) for size in (198, 199, 200, 201, 202)},
        "explicit_identity": identity_index_example(),
        "authored_example": authored,
        "sparse_anchors_after_second_insertion": sparse_anchor_case(),
        "timings": {size: sample_timing(size) for size in (400, 800, 1600)},
    }
    if args.gnu_diff:
        version = subprocess.check_output([args.gnu_diff, "--version"], text=True, timeout=8)
        receipt["gnu_diff"] = {
            "version": version.splitlines()[0],
            "witness_runs": {
                name: gnu_diff(args.gnu_diff, row)
                for name, row in witnesses.items()
            },
            "authored_example": gnu_diff(args.gnu_diff, authored),
        }
    output = json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.write_text(output, encoding="utf-8")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
