"""Directly-follows counts for explicitly identified, ordered traces."""

from collections import Counter
from itertools import pairwise


def directly_follows(paths):
    return (
        Counter(edge for path in paths for edge in pairwise(path)),
        Counter(path[0] for path in paths),
        Counter(path[-1] for path in paths),
    )


def project_cases(cases, projection):
    paths = [case["events"] for case in cases.values()]
    if projection == "visits_only":
        return [[event for event in path if event.startswith("visit_")] for path in paths]
    if projection == "identity_withdrawn":
        return [[event] for path in paths for event in path]
    return paths


def describe_projection(paths):
    edges, starts, ends = directly_follows(paths)
    return {
        "paths": len(paths),
        "events": sum(map(len, paths)),
        "edges": [{"from": left, "to": right, "count": count} for (left, right), count in sorted(edges.items())],
        "starts": dict(sorted(starts.items())),
        "ends": dict(sorted(ends.items())),
    }
