"""Run a human-authored narrative against a read-only collection of evidence."""

import argparse
from collections import defaultdict
from contextlib import closing
import json
import sqlite3
import sys

from inputs import Inputs, number, read_json, scalar_key
from value_evaluation import ValueView


def select_scope(inputs):
    scope = inputs.narrative.get("scope", {})
    return [
        key for key, obj in sorted(inputs.objects.items())
        if ("kinds" not in scope or obj["kind"] in scope["kinds"])
        and ("include" not in scope or key in scope["include"])
        and (key not in scope.get("exclude", []) or key in scope.get("restore", []))
    ]


def proposition(facts, value):
    """Evaluate an assertion. Absence of evidence leaves the assertion open."""
    target = scalar_key(value)
    support, oppose = [], []
    for fact in facts:
        asserted = fact["polarity"] == "support"
        if scalar_key(fact["value"]) == target:
            (support if asserted else oppose).append(fact["id"])
        elif type(value) is bool and type(fact["value"]) is bool:
            (oppose if asserted else support).append(fact["id"])
    state = "unknown"
    if support and oppose:
        state = "conflicted"
    elif support:
        state = "supported"
    elif oppose:
        state = "opposed"
    return {"state": state, "evidence": sorted(support + oppose)}


def project(inputs, candidates, fields):
    groups = defaultdict(list)
    evidence = defaultdict(set)
    values = {}
    for field in fields:
        for key in candidates:
            facts = inputs.by_field[key, field]
            visible = [inputs.objects[key]["kind"]] if field == "kind" else [
                fact["value"] for fact in facts
                if fact["polarity"] == "support"
                and proposition(facts, fact["value"])["state"] == "supported"
            ]
            for value in visible or [None]:
                group = (field, scalar_key(value) if value is not None else "null")
                values[group] = value
                if not groups[group] or groups[group][-1] != key:
                    groups[group].append(key)
                if field != "kind" and value is not None:
                    evidence[group].update(proposition(facts, value)["evidence"])
    return [
        {"field": field, "value": values[field, token], "members": members,
         "evidence": sorted(evidence[field, token])}
        for (field, token), members in sorted(groups.items())
    ]


def discover(db, inputs, scope, config, value_view=None):
    db.execute("CREATE VIRTUAL TABLE corpus USING fts5(id UNINDEXED, body, tokenize='trigram')")
    bodies = []
    for key in scope:
        body = "{title}\n{text}".format(**inputs.objects[key])
        if value_view:
            body += "\n" + value_view.search_text(key)
        bodies.append((key, body.casefold()))
    db.executemany("INSERT INTO corpus VALUES (?, ?)", bodies)
    terms = list(dict.fromkeys(term.strip().casefold() for term in config["terms"]))
    phrases = ['"' + term.replace('"', '""') + '"' for term in terms if len(term) >= 3]
    ranked = {}
    if phrases:
        for key, rank in db.execute(
            "SELECT id, bm25(corpus) FROM corpus WHERE corpus MATCH ? ORDER BY 2, id",
            (" OR ".join(phrases),),
        ):
            ranked[key] = {"id": key, "bm25": rank, "short_matches": []}
    for term in (term for term in terms if len(term) < 3):
        for (key,) in db.execute("SELECT id FROM corpus WHERE instr(body, ?) > 0 ORDER BY id", (term,)):
            ranked.setdefault(key, {"id": key, "bm25": None, "short_matches": []})
            ranked[key]["short_matches"].append(term)

    hits = list(ranked.values())[:config.get("limit")]
    hit_ids = {hit["id"] for hit in hits}
    coverage = []
    if "coverage" in config:
        for group in project(inputs, scope, [config["coverage"]]):
            members = group["members"]
            representative = next((key for key in members if key not in hit_ids), members[0])
            coverage.append({
                "field": group["field"], "value": group["value"], "id": representative,
                "size": len(members), "already_hit": representative in hit_ids,
                "matched": representative in ranked,
            })
    return {"hits": hits, "matched": len(ranked), "coverage": coverage}


def numeric_observation(facts):
    values = {scalar_key(fact["value"]): fact["value"]
              for fact in facts if fact["polarity"] == "support"}
    evidence = sorted(fact["id"] for fact in facts)
    if len(values) > 1:
        return {"state": "conflicted", "evidence": evidence}
    if values:
        value = next(iter(values.values()))
        if number(value):
            observed = proposition(facts, value)
            if observed["state"] == "supported":
                return dict(observed, value=value)
            return observed
    return {"state": "unknown", "evidence": evidence}


def evaluate(inputs, candidates, axes):
    rows = {
        key: {axis["field"]: numeric_observation(inputs.by_field[key, axis["field"]])
              for axis in axes}
        for key in candidates
    }
    return compare_rows(rows, axes)


def compare_rows(rows, axes):
    comparable = {
        key: [row[axis["field"]]["value"] * (1 if axis["direction"] == "max" else -1)
              for axis in axes]
        for key, row in rows.items()
        if all(cell["state"] == "supported" for cell in row.values())
    }
    dominated = {}
    for key, values in comparable.items():
        dominators = [
            other for other, comparison in comparable.items()
            if all(a >= b for a, b in zip(comparison, values))
            and any(a > b for a, b in zip(comparison, values))
        ]
        if dominators:
            dominated[key] = sorted(dominators)
    return {
        "rows": rows,
        "front": sorted(comparable.keys() - dominated.keys()),
        "dominated": dominated,
        "unknown": sorted(rows.keys() - comparable.keys()),
    }


def connect(db, inputs, candidates, rules):
    db.execute("CREATE TABLE member(id TEXT PRIMARY KEY, kind TEXT)")
    db.execute("CREATE TABLE claim(object TEXT, field TEXT, token TEXT)")
    db.executemany("INSERT INTO member VALUES (?, ?)",
                   ((key, inputs.objects[key]["kind"]) for key in candidates))
    active = set(candidates)
    db.executemany(
        "INSERT INTO claim VALUES (?, ?, ?)",
        ((fact["object"], fact["field"], scalar_key(fact["value"]))
         for fact in inputs.evidence.values()
         if fact["object"] in active and fact["polarity"] == "support"),
    )
    found = []
    for rule in rules:
        left, right = rule["left"], rule["right"]
        for lhs, rhs, token in db.execute(
            """SELECT DISTINCT l.object, r.object, l.token
               FROM claim AS l JOIN claim AS r ON l.token = r.token AND l.object <> r.object
               JOIN member AS ml ON ml.id = l.object
               JOIN member AS mr ON mr.id = r.object
               WHERE ml.kind = ? AND l.field = ? AND mr.kind = ? AND r.field = ?
               ORDER BY 1, 2, 3""",
            (left["kind"], left["field"], right["kind"], right["field"]),
        ):
            value = json.loads(token)
            left_evidence = proposition(inputs.by_field[lhs, left["field"]], value)
            right_evidence = proposition(inputs.by_field[rhs, right["field"]], value)
            if left_evidence["state"] != "supported" or right_evidence["state"] != "supported":
                continue
            endpoints = {"left": lhs, "right": rhs}
            conditions = [
                dict(condition, **proposition(
                    inputs.by_field[endpoints[condition["side"]], condition["field"]],
                    condition["value"],
                ))
                for condition in rule.get("conditions", [])
            ]
            states = {condition["state"] for condition in conditions}
            state = "eligible"
            if "opposed" in states:
                state = "blocked"
            elif states - {"supported"}:
                state = "unknown"
            found.append({
                "rule": rule["id"], **endpoints, "bridge": value, "state": state,
                "evidence": sorted(set(left_evidence["evidence"] + right_evidence["evidence"])),
                "conditions": conditions,
            })
    return found


def run(data, narrative):
    inputs = Inputs(data, narrative)
    value_view = None
    if "values" in data:
        value_view = ValueView(data["values"], narrative.get("value_view", {}), inputs.objects, inputs.sources)
    elif "value_view" in narrative:
        raise ValueError("当前材料没有已准备的价值评价")
    scope = select_scope(inputs)
    result = {
        "narrative": narrative["narrative"],
        "insights": narrative.get("insights", []),
        "conditions": narrative,
        "scope": scope,
        "sources": inputs.sources,
        "objects": inputs.objects,
        "evidence": inputs.evidence,
    }
    with closing(sqlite3.connect(":memory:")) as db:
        if "search" in narrative:
            result["search"] = discover(db, inputs, scope, narrative["search"], value_view)
        candidates = scope
        if narrative.get("candidate_set") == "hits":
            candidates = [hit["id"] for hit in result["search"]["hits"]]
        result["candidates"] = candidates
        active = set(candidates)
        result["known_relations"] = [
            link for link in inputs.known if link["left"] in active and link["right"] in active
        ]
        if "view" in narrative:
            fields = narrative["view"]["fields"]
            result["view"] = {"fields": fields, "groups": project(inputs, candidates, fields)}
        if "evaluate" in narrative:
            result["evaluation"] = evaluate(inputs, candidates, narrative["evaluate"])
        if "relations" in narrative:
            result["relations"] = connect(db, inputs, candidates, narrative["relations"])
        if value_view is not None:
            result["value"] = value_view.present(
                scope, [hit["id"] for hit in result.get("search", {}).get("hits", [])],
                "search" in narrative, result.get("relations", []), compare_rows,
            )
    if "depth_view" in narrative:
        from depth import discover_depth

        result["depth"] = discover_depth(data, narrative, candidates, proposition, compare_rows)
    return result


def compare(data, before_narrative, after_narrative):
    before, after = run(data, before_narrative), run(data, after_narrative)
    result = {
        "changes": {
            key: {"before": before_narrative.get(key), "after": after_narrative.get(key)}
            for key in sorted(before_narrative.keys() | after_narrative.keys())
            if before_narrative.get(key) != after_narrative.get(key)
        },
        "entered": sorted(set(after["candidates"]) - set(before["candidates"])),
        "exited": sorted(set(before["candidates"]) - set(after["candidates"])),
        "before": before, "after": after,
    }
    old_hits = {hit["id"] for hit in before.get("search", {}).get("hits", [])}
    new_hits = {hit["id"] for hit in after.get("search", {}).get("hits", [])}
    result["hits_entered"], result["hits_exited"] = sorted(new_hits - old_hits), sorted(old_hits - new_hits)
    for field in ("front", "unknown"):
        previous = set(before.get("evaluation", {}).get(field, []))
        current = set(after.get("evaluation", {}).get(field, []))
        result[f"{field}_entered"] = sorted(current - previous)
        result[f"{field}_exited"] = sorted(previous - current)
    old_groups = before.get("view", {}).get("groups", [])
    new_groups = after.get("view", {}).get("groups", [])
    result["groups_entered"] = [group for group in new_groups if group not in old_groups]
    result["groups_exited"] = [group for group in old_groups if group not in new_groups]
    old_edges, new_edges = (
        {(edge["rule"], edge["left"], edge["right"], scalar_key(edge["bridge"])): edge
         for edge in snapshot.get("relations", [])}
        for snapshot in (before, after)
    )
    result["relationship_changes"] = [
        {"before": old_edges.get(key), "after": new_edges.get(key)}
        for key in sorted(old_edges.keys() | new_edges.keys())
        if old_edges.get(key) != new_edges.get(key)
    ]
    if "value" in after:
        old_value, new_value = before["value"], after["value"]
        prior = {(edge["rule"], edge["left"], edge["right"], scalar_key(edge["bridge"])): edge
                 for edge in old_value["recommended"]}
        current = {(edge["rule"], edge["left"], edge["right"], scalar_key(edge["bridge"])): edge
                   for edge in new_value["recommended"]}
        old_front = set(old_value.get("comparison", {}).get("front", []))
        new_front = set(new_value.get("comparison", {}).get("front", []))
        result["value_changes"] = {
            "featured_before": old_value["featured"], "featured_after": new_value["featured"],
            "recommended_entered": [current[key] for key in sorted(current.keys() - prior.keys())],
            "recommended_exited": [prior[key] for key in sorted(prior.keys() - current.keys())],
            "front_entered": sorted(new_front - old_front), "front_exited": sorted(old_front - new_front),
        }
    return result


STATE_LABELS = {
    "eligible": "条件有据的候选",
    "blocked": "条件遭反证",
    "unknown": "缺证或待查",
    "supported": "有支持",
    "opposed": "有反证",
    "conflicted": "证据冲突",
}
ORIGIN_LABELS = {"annotation": "人工标注", "record": "来源记录", "insight": "本轮新增认识"}


def display(result):
    def names(keys):
        return "、".join(f"{result['objects'][key]['title']} [{key}]" for key in keys) or "无"

    def explain(keys):
        for key in keys:
            fact = result["evidence"][key]
            source = result["sources"][fact["source"]]
            polarity = "支持" if fact["polarity"] == "support" else "反对"
            print(f"    [{key}] {ORIGIN_LABELS[fact['origin']]} · {polarity} · {fact['note']} · {source['ref']}")

    print(result["narrative"])
    for insight in result["insights"]:
        print(f"新认识  {insight}")
    if "value" in result:
        value = result["value"]
        for key in value["featured"]:
            profile = value["objects"].get(key)
            print(f"值得认识  {names([key])}")
            if profile:
                print(f"  {profile['summary']}\n  {profile['why']}")
        print(f"仍可探索  {names(value['explore'])}")
        if "comparison" in value:
            print(f"价值比较前列  {names(value['comparison']['front'])}")
            print(f"当前尺度待评价  {names(value['comparison']['unknown'])}")
        for edge in value["recommended"]:
            label = "值得比较" if edge["grade"] == "useful" else "值得试验"
            print(f"{label}  {names([edge['left'], edge['right']])} · {edge.get('claim', '')}")
    print(f"范围 {len(result['scope'])} 项 · 当前候选 {len(result['candidates'])} 项")
    print(f"  {names(result['candidates'])}")
    shown = set(result["candidates"])
    if "search" in result:
        search = result["search"]
        print(f"检索展示 {len(search['hits'])}/{search['matched']} 项")
        for hit in search["hits"]:
            rank = "" if hit["bm25"] is None else f"BM25 {hit['bm25']:.6g}"
            short = "短词 " + "、".join(hit["short_matches"]) if hit["short_matches"] else ""
            print(f"  {names([hit['id']])}  {rank} {short}".rstrip())
            shown.add(hit["id"])
        for entry in search["coverage"]:
            label = "已展示" if entry["already_hit"] else "补看"
            reason = "匹配搜索词" if entry["matched"] else "未匹配搜索词"
            print(f"  {label} · {entry['field']} = {group_value(entry)} · {names([entry['id']])}")
            print(f"    组内 {entry['size']} 项 · {reason}")
            shown.add(entry["id"])
    for group in result.get("view", {}).get("groups", []):
        print(f"分组 {group['field']} = {group_value(group)} · {names(group['members'])}")
        explain(group["evidence"])
    if "evaluation" in result:
        evaluation = result["evaluation"]
        print(f"当前前沿  {names(evaluation['front'])}")
        print(f"证据不足或冲突  {names(evaluation['unknown'])}")
        for key, row in evaluation["rows"].items():
            values = " · ".join(
                f"{field} = {cell.get('value', STATE_LABELS[cell['state']])}"
                for field, cell in row.items()
            )
            print(f"  {names([key])}  {values}")
            if key in evaluation["dominated"]:
                print(f"    当前尺度下被 {names(evaluation['dominated'][key])} 支配")
            explain(sorted({item for cell in row.values() for item in cell["evidence"]}))
    for link in result["known_relations"]:
        source = result["sources"][link["source"]]
        print(f"已有关系  {names([link['left'], link['right']])} · {link['relation']} · {source['ref']}")
    for link in result.get("relations", []):
        state = STATE_LABELS[link["state"]]
        print(f"计算关系  {names([link['left'], link['right']])} · {link['rule']} · {link['bridge']} · {state}")
        explain(link["evidence"])
        for condition in link["conditions"]:
            label = STATE_LABELS[condition["state"]]
            print(f"  {names([link[condition['side']]])} · {condition['field']} = {condition['value']} · {label}")
            explain(condition["evidence"])
    print("候选原件")
    for key in sorted(shown):
        obj = result["objects"][key]
        source = result["sources"][obj["source"]]
        print(f"  [{key}] {source['title']} · {source['ref']}")


def group_value(group):
    return group["value"] if group["value"] is not None else "未知"


def main():
    parser = argparse.ArgumentParser(description="VU 叙事驱动价值发现原型")
    subcommands = parser.add_subparsers(dest="command", required=True)
    for command, description in (("run", "执行叙事"), ("compare", "对照两轮叙事")):
        sub = subcommands.add_parser(command, help=description)
        sub.add_argument("data", help="材料 JSON")
        sub.add_argument("scenario", help="叙事 JSON")
        if command == "compare":
            sub.add_argument("after", help="修订后的叙事 JSON")
        sub.add_argument("--json", action="store_true", help="输出完整输入溯源及计算结果")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        data, scenario = read_json(args.data), read_json(args.scenario)
        if args.command == "compare":
            result = compare(data, scenario, read_json(args.after))
        else:
            result = run(data, scenario)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f"VU 无法运行：{error}\n")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    elif args.command == "run":
        display(result)
    else:
        print("变动条件  " + ("、".join(result["changes"]) or "无"))
        for field, label in (("entered", "候选加入"), ("exited", "候选退出"),
                             ("hits_entered", "检索加入"), ("hits_exited", "检索退出"),
                             ("front_entered", "进入前沿"), ("front_exited", "离开前沿"),
                             ("unknown_entered", "新待查项"), ("unknown_exited", "移出待查项")):
            if result[field]:
                print(f"{label}  {'、'.join(result[field])}")
        if result["relationship_changes"]:
            print(f"变化的计算关系  {len(result['relationship_changes'])} 项")
        for label, snapshot in (("原轮", result["before"]), ("修订轮", result["after"])):
            print(f"\n{label}")
            display(snapshot)


if __name__ == "__main__":
    main()
