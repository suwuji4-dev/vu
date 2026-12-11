"""Black-box checks for the prototype's public command line."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ENGINE = Path(__file__).resolve().with_name("engine.py")


def assertion(identifier, object_id, field, value, **metadata):
    return {
        "id": identifier,
        "object": object_id,
        "field": field,
        "value": value,
        "source": "record",
        "note": "可手算的测试输入",
        **metadata,
    }


def item(identifier, title, text, kind="work"):
    return {"id": identifier, "title": title, "kind": kind, "text": text, "source": "record"}


class EngineContractTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        (self.directory / "notes.txt").write_text("用于独立验证的合成证据。", encoding="utf-8")
        self.data = {
            "sources": {"record": {"title": "合成证据", "ref": "notes.txt"}},
            "objects": [
                item("a", "甲", "杉木试件用于结构研究"),
                item("b", "乙", "声谱记录用于还原过程"),
                item("c", "丙", "对照试件"),
                item("u", "未测", "还没有第二项数据"),
                item("z", "零值", "量测得到零"),
                item("tool", "工具", "保存步骤的仪器", "instrument"),
            ],
            "evidence": [
                assertion("a-x", "a", "x", 3), assertion("a-y", "a", "y", 1),
                assertion("b-x", "b", "x", 1), assertion("b-y", "b", "y", 3),
                assertion("c-x", "c", "x", 1), assertion("c-y", "c", "y", 1),
                assertion("u-x", "u", "x", 3),
                assertion("z-x", "z", "x", 3), assertion("z-y", "z", "y", 0),
                assertion("a-material", "a", "material", "杉木"),
                assertion("b-medium", "b", "medium", "原始记录"),
                assertion("a-need", "a", "need", "retained-cause"),
                assertion("tool-capability", "tool", "ability", "retained-cause"),
                assertion("tool-portable", "tool", "portable", True),
            ],
            "known_relations": [
                {"left": "c", "right": "tool", "relation": "mentions", "source": "record", "note": "测试边"}
            ],
        }
        self.rule = {
            "id": "leave-a-trace",
            "left": {"kind": "work", "field": "need"},
            "right": {"kind": "instrument", "field": "ability"},
            "conditions": [{"side": "right", "field": "portable", "value": True}],
        }

    def write_json(self, name, value):
        path = self.directory / name
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return path

    def invoke(self, command, *paths, restricted=False, structured=True):
        python = [sys.executable, "-B", "-S", "-X", "utf8"]
        arguments = [str(ENGINE), command, *map(str, paths)]
        if structured:
            arguments.append("--json")
        if restricted:
            harness = """
from pathlib import Path
import runpy
import sys

def deny_external_services(event, args):
    if event.startswith('socket.') or event in ('subprocess.Popen', 'os.system'):
        raise AssertionError(f'external service attempted: {event}')

sys.addaudithook(deny_external_services)
sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).parent))
runpy.run_path(sys.argv[0], run_name='__main__')
"""
            python += ["-c", harness]
        return subprocess.run(
            [*python, *arguments], cwd=self.directory, capture_output=True, encoding="utf-8", timeout=20
        )

    def output(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def run_case(self, scenario, data=None, restricted=False):
        input_path = self.write_json("data.json", self.data if data is None else data)
        scenario_path = self.write_json("scenario.json", scenario)
        before = (input_path.read_bytes(), scenario_path.read_bytes())
        result = self.invoke("run", input_path, scenario_path, restricted=restricted)
        self.assertEqual((input_path.read_bytes(), scenario_path.read_bytes()), before)
        return self.output(result)

    def compare(self, before, after):
        data = self.write_json("data.json", self.data)
        left = self.write_json("before.json", before)
        right = self.write_json("after.json", after)
        return self.output(self.invoke("compare", data, left, right))

    def test_changed_search_goal_enters_a_different_candidate(self):
        first = {"narrative": "我先查找杉木。", "search": {"terms": ["杉木"]}, "candidate_set": "hits"}
        second = {**first, "narrative": "我现在想找声谱。", "search": {"terms": ["声谱"]}}
        change = self.compare(first, second)
        self.assertEqual(change["before"]["candidates"], ["a"])
        self.assertEqual(change["after"]["candidates"], ["b"])
        self.assertEqual(change["entered"], ["b"])
        self.assertEqual(change["exited"], ["a"])
        self.assertEqual(change["after"]["narrative"], second["narrative"])
        self.assertEqual(change["after"]["conditions"]["search"], second["search"])

        prose_only = self.compare(first, {**first, "narrative": "我写下另一个仍待澄清的问题。"})
        self.assertEqual(prose_only["entered"], [])
        self.assertEqual(prose_only["exited"], [])
        self.assertEqual(prose_only["before"]["search"], prose_only["after"]["search"])

    def test_representation_changes_groups_with_candidates_held_fixed(self):
        scenario = {"narrative": "按材质看同一组记录。", "scope": {"include": ["a", "b"]}}
        compare = self.compare(
            {**scenario, "view": {"fields": ["material"]}},
            {**scenario, "narrative": "按记录媒介看。", "view": {"fields": ["medium"]}},
        )
        self.assertEqual(compare["entered"], [])
        self.assertEqual(compare["exited"], [])
        left_group = next(g for g in compare["before"]["view"]["groups"] if g["value"] == "杉木")
        right_group = next(g for g in compare["after"]["view"]["groups"] if g["value"] == "原始记录")
        self.assertEqual((left_group["field"], left_group["members"]), ("material", ["a"]))
        self.assertEqual((right_group["field"], right_group["members"]), ("medium", ["b"]))

    def test_frontier_change_and_unknown_vs_measured_zero(self):
        x = {"field": "x", "direction": "max"}
        y = {"field": "y", "direction": "max"}
        scope = {"kinds": ["work"], "exclude": ["b"]}
        first = {"narrative": "只比较 x。", "scope": scope, "evaluate": [x]}
        restored = {**first, "scope": {**scope, "restore": ["b"]}}
        second = {**restored, "narrative": "恢复乙，再比较 x 与 y。", "evaluate": [x, y]}
        change = self.compare(first, second)
        self.assertEqual(change["entered"], ["b"])
        self.assertEqual(set(change["before"]["evaluation"]["front"]), {"a", "u", "z"})
        evaluation = change["after"]["evaluation"]
        self.assertEqual(set(evaluation["front"]), {"a", "b"})
        self.assertEqual(set(evaluation["dominated"]["c"]), {"a", "b"})
        self.assertEqual(evaluation["unknown"], ["u"])
        self.assertIsNone(evaluation["rows"]["u"]["y"].get("value"))
        zero = evaluation["rows"]["z"]["y"]
        self.assertEqual(zero["value"], 0)
        self.assertEqual(zero["evidence"], ["z-y"])

        direction_change = self.run_case({**second, "evaluate": [x, {**y, "direction": "min"}]})
        self.assertEqual(direction_change["evaluation"]["front"], ["z"])

        insight = "找到此前漏录的第二项量测。"
        evolved = self.compare(second, {
            **second,
            "insights": [insight],
            "evidence": [assertion("recorded-y", "u", "y", 4, origin="insight")],
        })
        self.assertEqual(evolved["after"]["evaluation"]["front"], ["u"])
        self.assertEqual(evolved["after"]["evaluation"]["unknown"], [])
        self.assertEqual(evolved["after"]["insights"], [insight])
        self.assertEqual(evolved["after"]["evidence"]["recorded-y"]["origin"], "insight")

    def test_relation_computed_from_independent_ends_and_support_withdrawal(self):
        first = {"narrative": "只看已有人工边。"}
        second = {"narrative": "用需求和能力相等来找下一步。", "relations": [self.rule]}
        change = self.compare(first, second)
        self.assertEqual(change["before"]["known_relations"], change["after"]["known_relations"])
        self.assertEqual(len(change["before"]["known_relations"]), 1)
        self.assertEqual(len(change["after"]["relations"]), 1)
        found = change["after"]["relations"][0]
        self.assertEqual((found["left"], found["right"], found["bridge"]), ("a", "tool", "retained-cause"))
        self.assertEqual(found["state"], "eligible")
        self.assertTrue({"a-need", "tool-capability"}.issubset(found["evidence"]))
        self.assertEqual(found["conditions"][0]["evidence"], ["tool-portable"])

        without_capability = deepcopy(self.data)
        without_capability["evidence"] = [row for row in self.data["evidence"] if row["id"] != "tool-capability"]
        self.assertFalse(any(r["state"] == "eligible" for r in self.run_case(second, without_capability)["relations"]))

        without_condition = deepcopy(self.data)
        without_condition["evidence"] = [row for row in self.data["evidence"] if row["id"] != "tool-portable"]
        with_gap = self.run_case(second, without_condition)["relations"][0]
        self.assertEqual(with_gap["state"], "unknown")
        self.assertEqual(with_gap["conditions"][0]["state"], "unknown")

        oppose = assertion("portable-counterexample", "tool", "portable", True, polarity="oppose")
        without_condition["evidence"].append(oppose)
        rejected = self.run_case(second, without_condition)["relations"][0]
        self.assertEqual(rejected["state"], "blocked")
        self.assertEqual(rejected["conditions"][0]["state"], "opposed")
        self.assertEqual(rejected["conditions"][0]["evidence"], ["portable-counterexample"])

        conflict = self.run_case({**second, "evidence": [oppose]})["relations"][0]
        self.assertNotEqual(conflict["state"], "eligible")
        self.assertEqual(conflict["conditions"][0]["state"], "conflicted")
        self.assertEqual(set(conflict["conditions"][0]["evidence"]), {"tool-portable", "portable-counterexample"})

    def test_unseen_ids_and_complete_replacement_run_deterministically_offline(self):
        scenario = {"narrative": "找杉木。", "search": {"terms": ["杉木"]}, "candidate_set": "hits"}
        expanded = deepcopy(self.data)
        expanded["objects"].append(item("new-does-not-exist-in-fixtures", "丁", "杉木测量"))
        self.assertEqual(set(self.run_case(scenario, expanded)["candidates"]), {"a", "new-does-not-exist-in-fixtures"})

        replacement = {
            "sources": self.data["sources"],
            "objects": [item("other-domain", "戊", "观察海水盐度", "measurement")],
            "evidence": [],
        }
        different = {**scenario, "search": {"terms": ["盐度"]}}
        with_network_blocked = self.run_case(different, replacement, restricted=True)
        self.assertEqual(with_network_blocked["candidates"], ["other-domain"])
        self.assertEqual(with_network_blocked, self.run_case(different, replacement, restricted=True))

    def test_bad_input_fails_without_partial_result(self):
        invalid_data = deepcopy(self.data)
        invalid_data["evidence"].append(assertion("dangling", "absent", "x", 7))
        path = self.write_json("invalid.json", invalid_data)
        scenario = self.write_json("scenario.json", {"narrative": "引用了不存在的对象。"})
        result = self.invoke("run", path, scenario)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "")
        self.assertTrue(result.stderr.strip())


if __name__ == "__main__":
    unittest.main()
