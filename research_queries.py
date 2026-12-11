"""Combine independently retrieved case lists and retain their query evidence."""

from collections import Counter
import re


HAN = re.compile(r"[\u3400-\u9fff]+")


def han_pairs(text):
    for match in HAN.finditer(text):
        for offset in range(len(match[0]) - 1):
            yield match.start() + offset, match[0][offset:offset + 2]


def partial_matches(catalog, topic):
    query = list(han_pairs(topic))
    if len(query) < 3:
        return []
    rows = []
    frequency = Counter()
    for case in catalog:
        capability = " ".join([case["title"], case["action"],
                               *[row["use"] for row in case.get("research_terms", [])]])
        pairs = {pair for _, pair in han_pairs(capability)}
        rows.append((case["id"], pairs))
        frequency.update(pairs)

    matches = []
    for case_id, pairs in rows:
        seen = set()
        last_position = -2
        for position, pair in query:
            if (position > last_position + 1 and pair in pairs and pair not in seen
                    and frequency[pair] <= max(2, len(catalog) // 4)):
                seen.add(pair)
                last_position = position
        if len(seen) >= 3:
            score = sum(1 / frequency[pair] for pair in sorted(seen))
            matches.append((score, case_id, sorted(seen)))
    matches.sort(key=lambda row: (-row[0], row[1]))
    return [{"id": case_id, "fragments": fragments} for _, case_id, fragments in matches[:3]]


def fuse_routes(routes):
    # Cormack et al. (SIGIR 2009). Keep the original query's list at twice
    # the weight of each alternative, as in QMD's structured-query path.
    scores = Counter()
    for route in routes:
        for rank, hit in enumerate(route["hits"], 1):
            scores[hit["id"]] += route["weight"] / (60 + rank)
    return sorted(scores, key=lambda case_id: -scores[case_id])
