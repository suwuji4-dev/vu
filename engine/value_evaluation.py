"""Evidence-backed value views over existing search, comparison and relation results."""

from collections import defaultdict

from inputs import choice, items, object_with_keys, referenced, scalar_key, string, strings


CONFIDENCE = ("observed", "grounded", "tentative")
RELATION_GRADES = ("useful", "promising", "surface")


def records(value):
    if not isinstance(value, dict):
        raise ValueError("价值记录须为以 ID 为键的对象")
    for key, record in value.items():
        yield string(key), record


def cited_sources(source_ids, sources):
    if not strings(source_ids):
        raise ValueError("价值判断需要可追溯来源")
    for source in source_ids:
        referenced(source, sources, "评价来源")


def scale_records(scales, sources=None):
    for key, scale in records(scales):
        required = ("title", "context", "levels")
        object_with_keys(scale, required + (("source",) if sources is not None else ()))
        string(scale["title"])
        string(scale["context"])
        if len(strings(scale["levels"])) != 3:
            raise ValueError("评价尺度需要三个可辨别的参照")
        if sources is not None:
            referenced(scale["source"], sources, "尺度来源")
        yield key, scale


def level(value):
    if type(value) is not int or not 1 <= value <= 3:
        raise ValueError("价值等级须为 1、2 或 3")
    return value


def personal_note(value):
    if value != "":
        string(value)


def relation_key(record):
    return record["rule"], record["left"], record["right"], scalar_key(record["bridge"])


def relation_records(rows, objects, *, personal=False, sources=None):
    result = {}
    required = ("rule", "left", "right", "bridge", "grade")
    for row in items(rows):
        if personal:
            object_with_keys(row, required + ("note",))
            choice(row["grade"], "useful", "surface")
            personal_note(row["note"])
        else:
            object_with_keys(row, required + ("claim", "conditions", "alternative", "confidence", "sources"))
            choice(row["grade"], *RELATION_GRADES)
            choice(row["confidence"], *CONFIDENCE)
            for field in ("claim", "conditions", "alternative"):
                string(row[field])
            cited_sources(row["sources"], sources)
        string(row["rule"])
        referenced(row["left"], objects, "关系左端")
        referenced(row["right"], objects, "关系右端")
        key = relation_key(row)
        if row["left"] == row["right"] or key in result:
            raise ValueError("关系评价重复或指向同一个对象")
        result[key] = row
    return result


class ValueView:
    def __init__(self, data, settings, objects, sources):
        object_with_keys(data, ("scales", "objects", "relationships"))
        object_with_keys(settings, (), ("type", "scale", "axes", "scales", "personal", "preferences"))
        self.settings = settings
        self.base_scales = dict(scale_records(data["scales"], sources))
        custom_scales = dict(scale_records(settings.get("scales", {})))
        if self.base_scales.keys() & custom_scales.keys():
            raise ValueError("个人尺度不能覆盖基准尺度")
        self.scales = self.base_scales | custom_scales
        self.objects = dict(records(data["objects"]))
        self.base_relations = relation_records(data["relationships"], objects, sources=sources)
        self.preferences = relation_records(settings.get("preferences", []), objects, personal=True)
        self.base_levels = {}
        self.types = []
        for key, profile in self.objects.items():
            referenced(key, objects, "评价对象")
            object_with_keys(profile, ("summary", "why", "next", "claims"))
            for field in ("summary", "why", "next"):
                string(profile[field])
            for claim in items(profile["claims"]):
                self.add_claim(key, claim, sources)
        if "type" in settings:
            referenced(settings["type"], self.types, "价值类型")
        if "axes" in settings and "scale" in settings:
            raise ValueError("单一尺度与多尺度设置请选其一")
        self.axes = strings(settings.get("axes", [settings["scale"]] if "scale" in settings else []))
        for axis in self.axes:
            referenced(axis, self.scales, "比较尺度")
        self.personal = {}
        for judgment in items(settings.get("personal", [])):
            object_with_keys(judgment, ("object", "scale", "level", "note"))
            referenced(judgment["object"], objects, "个人评价对象")
            referenced(judgment["scale"], self.scales, "个人评价尺度")
            level(judgment["level"])
            personal_note(judgment["note"])
            key = judgment["object"], judgment["scale"]
            if key in self.personal:
                raise ValueError("同一人对同一对象及尺度只能保留一项当前评价")
            self.personal[key] = judgment

    def add_claim(self, key, claim, sources):
        object_with_keys(claim, ("type", "claim", "confidence", "basis", "sources"), ("scale", "level"))
        category = string(claim["type"])
        if category not in self.types:
            self.types.append(category)
        string(claim["claim"])
        choice(claim["confidence"], *CONFIDENCE)
        choice(claim["basis"], "human", "model")
        cited_sources(claim["sources"], sources)
        if "level" in claim and "scale" not in claim:
            raise ValueError("价值等级需要明确尺度")
        if "scale" in claim:
            referenced(claim["scale"], self.base_scales, "基准评价尺度")
        if "level" in claim:
            target = key, claim["scale"]
            level(claim["level"])
            # Keep differing supported judgments and expose the conflict in comparisons.
            self.base_levels.setdefault(target, []).append(claim)

    def search_text(self, key):
        profile = self.objects.get(key)
        if not profile:
            return ""
        parts = [profile[field] for field in ("summary", "why", "next")]
        for claim in profile["claims"]:
            parts.extend((claim["type"], claim["claim"]))
        return "\n".join(parts)

    def cell(self, key, axis):
        claims = self.base_levels.get((key, axis), [])
        evidence = sorted({source for claim in claims for source in claim["sources"]})
        supported = {claim["level"] for claim in claims if claim["confidence"] != "tentative"}
        personal = self.personal.get((key, axis))
        if personal:
            result = {"state": "supported", "value": personal["level"], "evidence": evidence, "personal": True}
            if len(supported) == 1:
                result["base"] = next(iter(supported))
            return result
        if len(supported) == 1:
            return {"state": "supported", "value": next(iter(supported)), "evidence": evidence}
        return {"state": "conflicted" if supported else "unknown", "evidence": evidence}

    def assessed_relation(self, edge):
        key = relation_key(edge)
        baseline = self.base_relations.get(key)
        personal = self.preferences.get(key)
        result = dict(edge, grade="unknown")
        if baseline:
            result.update({field: baseline[field] for field in ("claim", "confidence", "sources", "alternative")})
            result.update(value_conditions=baseline["conditions"], baseline_grade=baseline["grade"])
        if personal:
            result["personal"] = {"grade": personal["grade"], "note": personal["note"]}
        if edge["state"] == "eligible":
            if personal:
                result["grade"] = personal["grade"]
            elif baseline:
                result["grade"] = baseline["grade"]
        return result

    def present(self, scope, hits, search_active, edges, compare_rows):
        selected_type = self.settings.get("type")
        order = {key: index for index, key in enumerate(self.objects)}
        ranking = hits if search_active else sorted(scope, key=lambda key: order.get(key, len(order)))
        facets = defaultdict(list)
        for key in ranking:
            for category in dict.fromkeys(claim["type"] for claim in self.objects.get(key, {}).get("claims", [])):
                facets[category].append(key)
        if selected_type:
            ranking = facets[selected_type]
        comparison = None
        if self.axes:
            rows = {key: {axis: self.cell(key, axis) for axis in self.axes} for key in ranking}
            comparison = compare_rows(rows, [{"field": axis, "direction": "max"} for axis in self.axes])
            leading, unknown = set(comparison["front"]), set(comparison["unknown"])
            ranking = sorted(ranking, key=lambda key: (key not in leading, key in unknown))

        # Take one distinct representative per value type. No cross-type grade or total is used.
        featured = []
        available = set(ranking)
        for category in ([selected_type] if selected_type else self.types):
            members = set(facets[category]) & available
            first = next((key for key in ranking if key in members and key not in featured), None)
            if first is not None:
                featured.append(first)
            if len(featured) == 4:
                break
        if not featured:
            featured = ranking[:4]
        explore = [key for key in scope if key not in featured and not any(
            claim["confidence"] != "tentative" for claim in self.objects.get(key, {}).get("claims", [])
        )][:2]

        relationships = [self.assessed_relation(edge) for edge in edges]
        focus = available if search_active or selected_type else set(scope)
        recommended = [edge for edge in relationships if edge["grade"] in ("useful", "promising")
                       and (edge["left"] in focus or edge["right"] in focus)]
        recommended.sort(key=lambda edge: (edge["grade"] != "useful", edge.get("confidence") == "tentative"))
        result = {
            "objects": self.objects, "scales": self.scales, "types": self.types, "axes": self.axes,
            "ranking": ranking, "featured": featured, "explore": explore,
            "relationships": relationships, "recommended": recommended,
            "personal": list(self.personal.values()), "preferences": list(self.preferences.values()),
        }
        if comparison is not None:
            result["comparison"] = comparison
        return result
