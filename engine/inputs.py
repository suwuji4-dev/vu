"""Read immutable source records and validate human-editable JSON conditions."""

import json
import math
from collections import defaultdict
from pathlib import Path


def object_with_keys(value, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError("需要 JSON 对象")
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise ValueError(f"缺少字段 {sorted(missing)}，未识别字段 {sorted(extra)}")


def string(value):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError("需要非空字符串，且不能含 NUL")
    return value


def items(value):
    if not isinstance(value, list):
        raise ValueError("需要 JSON 数组")
    return value


def strings(value):
    result = [string(item) for item in items(value)]
    if len(set(result)) != len(result):
        raise ValueError(f"数组中有重复的值 {result}")
    return result


def choice(value, *allowed):
    if value not in allowed:
        raise ValueError(f"{value!r} 须为 {allowed} 中的一项")
    return value


def number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def scalar_key(value):
    if isinstance(value, str):
        string(value)
    elif not (isinstance(value, bool) or number(value)):
        raise ValueError(f"{value!r} 须为字符串、布尔值或有限数值")
    if type(value) is float and value.is_integer():
        value = int(value)
    return json.dumps(value, ensure_ascii=False)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 键重复 {key!r}")
        result[key] = value
    return result


def read_json(path):
    with Path(path).open(encoding="utf-8-sig") as file:
        return json.load(file, object_pairs_hook=unique_pairs)


def referenced(key, records, label):
    if string(key) not in records:
        raise ValueError(f"{label} {key!r} 不存在")


def add_sources(target, supplied):
    if not isinstance(supplied, dict):
        raise ValueError("sources 须为以来源 ID 为键的对象")
    for key, source in supplied.items():
        string(key)
        if key in target:
            raise ValueError(f"来源 ID 重复 {key!r}")
        object_with_keys(source, ("title", "ref"), ("context",))
        for value in source.values():
            string(value)
        target[key] = source


class Inputs:
    def __init__(self, data, narrative):
        object_with_keys(data, ("sources", "objects", "evidence"), ("known_relations", "values", "depth"))
        object_with_keys(
            narrative, ("narrative",),
            ("insights", "sources", "evidence", "scope", "search", "candidate_set",
             "view", "evaluate", "relations", "value_view", "depth_view"),
        )
        self.narrative = narrative
        string(narrative["narrative"])
        for insight in items(narrative.get("insights", [])):
            string(insight)

        self.sources = {}
        add_sources(self.sources, data["sources"])
        add_sources(self.sources, narrative.get("sources", {}))
        self.objects = {}
        for obj in items(data["objects"]):
            object_with_keys(obj, ("id", "title", "kind", "text", "source"))
            for value in obj.values():
                string(value)
            self._add(self.objects, obj)
            referenced(obj["source"], data["sources"], "原始对象的来源")

        self.evidence = {}
        self.by_field = defaultdict(list)
        for evidence_set, allowed_sources, default_origin in (
            (data["evidence"], data["sources"], "annotation"),
            (narrative.get("evidence", []), self.sources, "insight"),
        ):
            for fact in items(evidence_set):
                self._add_fact(fact, allowed_sources, default_origin)

        self.known = items(data.get("known_relations", []))
        for relation in self.known:
            object_with_keys(relation, ("left", "right", "relation", "source", "note"))
            referenced(relation["left"], self.objects, "左端对象")
            referenced(relation["right"], self.objects, "右端对象")
            referenced(relation["source"], data["sources"], "来源")
            string(relation["relation"])
            string(relation["note"])
        self._validate_conditions()

    @staticmethod
    def _add(records, record):
        key = string(record["id"])
        if key in records:
            raise ValueError(f"ID 重复 {key!r}")
        records[key] = record

    def _add_fact(self, fact, sources, default_origin):
        object_with_keys(fact, ("id", "object", "field", "value", "source", "note"),
                         ("origin", "polarity"))
        referenced(fact["object"], self.objects, "证据对象")
        referenced(fact["source"], sources, "证据来源")
        string(fact["field"])
        string(fact["note"])
        scalar_key(fact["value"])
        origin = choice(fact.get("origin", default_origin), "annotation", "record", "insight")
        polarity = choice(fact.get("polarity", "support"), "support", "oppose")
        fact = dict(fact, origin=origin, polarity=polarity)
        self._add(self.evidence, fact)
        self.by_field[fact["object"], fact["field"]].append(fact)

    def _validate_conditions(self):
        config = self.narrative
        scope = config.get("scope", {})
        object_with_keys(scope, (), ("kinds", "include", "exclude", "restore"))
        for group, values in scope.items():
            for value in strings(values):
                if group != "kinds":
                    referenced(value, self.objects, "范围中的对象")
        mode = choice(config.get("candidate_set", "scope"), "scope", "hits")
        if mode == "hits" and "search" not in config:
            raise ValueError("candidate_set 为 hits 时需要 search")
        if "search" in config:
            search = config["search"]
            object_with_keys(search, ("terms",), ("limit", "coverage"))
            if not strings(search["terms"]):
                raise ValueError("search.terms 至少需要一个词")
            if "limit" in search and (type(search["limit"]) is not int or search["limit"] < 1):
                raise ValueError("search.limit 须为正整数")
            if "coverage" in search:
                string(search["coverage"])
        if "view" in config:
            object_with_keys(config["view"], ("fields",))
            strings(config["view"]["fields"])
        if "evaluate" in config:
            axes = []
            for axis in items(config["evaluate"]):
                object_with_keys(axis, ("field", "direction"))
                axes.append(axis["field"])
                choice(axis["direction"], "min", "max")
            if not strings(axes):
                raise ValueError("evaluate 至少需要一个评价维度")
        rule_ids = []
        for rule in items(config.get("relations", [])):
            object_with_keys(rule, ("id", "left", "right"), ("conditions", "note"))
            rule_ids.append(rule["id"])
            if "note" in rule:
                string(rule["note"])
            for side in ("left", "right"):
                object_with_keys(rule[side], ("kind", "field"))
                string(rule[side]["kind"])
                string(rule[side]["field"])
            for condition in items(rule.get("conditions", [])):
                object_with_keys(condition, ("side", "field", "value"))
                choice(condition["side"], "left", "right")
                string(condition["field"])
                scalar_key(condition["value"])
        strings(rule_ids)
