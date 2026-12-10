"""Compare grounded capabilities and join complementary roles within a stated task."""

from itertools import product

from inputs import Inputs, add_sources, choice, items, object_with_keys, referenced, string, strings
from process_projection import describe_projection, project_cases


def task_records(depth, sources):
    labels = depth["fields"]
    if not isinstance(labels, dict) or not isinstance(depth["tasks"], dict):
        raise ValueError("发现任务和观察项须用 ID 索引")
    for key, label in labels.items():
        string(key)
        string(label)
    for key, task in depth["tasks"].items():
        string(key)
        object_with_keys(task, ("title", "aim", "method"), ("references", "dimensions", "roles", "trial", "exercise"))
        string(task["title"])
        string(task["aim"])
        referenced(string(task["method"]), sources, "评价方法来源")
        if ("references" in task) == ("roles" in task):
            raise ValueError("每项任务使用比较参照或两项互补角色")
        groups = items(task.get("references", task.get("roles")))
        if not groups or ("roles" in task and len(groups) != 2):
            raise ValueError("组合须有两项角色及验证办法")
        if "roles" in task:
            string(task.get("trial"))
        if "exercise" in task:
            choice(task["exercise"], "repair")
        for field in strings(task.get("dimensions", [])):
            referenced(field, labels, "观察项")
        identifiers = []
        for group in groups:
            object_with_keys(group, ("id", "title", "requires"), ("hints",))
            identifiers.append(group["id"])
            string(group["title"])
            if not strings(group["requires"]):
                raise ValueError("每项参照或角色至少有一项可查条件")
            for field in strings(group["requires"] + strings(group.get("hints", []))):
                referenced(field, labels, "观察项")
        strings(identifiers)
    return depth["tasks"]


def rows_for(inputs, candidates, requirements, labels, proposition, method, hints=()):
    rows = []
    for key in candidates:
        cells = []
        for field in (*requirements, *hints):
            facts = inputs.by_field[key, field]
            cell = proposition(facts, True)
            if method == "matches":
                positive = [fact["id"] for fact in facts if fact["value"] is True and fact["polarity"] == "support"]
                cell = {"state": "supported" if positive else "unknown", "evidence": positive}
            cells.append({"field": field, "title": labels[field], "required": field in requirements, **cell})
        if not any(cell["evidence"] for cell in cells):
            continue
        states = {cell["state"] for cell in cells if cell["required"]}
        state = "supported" if states == {"supported"} else "unknown"
        if method == "matches" and any(cell["state"] == "supported" for cell in cells):
            state = "match"
        elif "opposed" in states:
            state = "opposed"
        elif "conflicted" in states:
            state = "conflicted"
        rows.append({"object": key, "state": state, "checks": cells})
    return rows


def discover_depth(data, narrative, candidates, proposition, compare_rows):
    view = narrative["depth_view"]
    object_with_keys(view, ("task",), ("reference", "method", "projection"))
    method = choice(view.get("method", "grounded"), "matches", "grounded")
    depth = data.get("depth")
    object_with_keys(depth, ("fields", "tasks", "sources", "evidence"), ("exercise",))
    sources = dict(data["sources"])
    add_sources(sources, depth["sources"])
    layered = Inputs({**data, "sources": sources,
                      "evidence": [*data["evidence"], *items(depth["evidence"])]}, narrative)
    tasks = task_records(depth, layered.sources)
    task_key = string(view["task"])
    referenced(task_key, tasks, "发现任务")
    task = tasks[task_key]
    projection = view.get("projection", "visits_only")
    if "projection" in view and "exercise" not in task:
        raise ValueError("这项任务没有日志读法")
    choice(projection, "visits_only", "full_transcription", "identity_withdrawn")
    response = {"task": task_key, "title": task["title"], "aim": task["aim"],
                "method": method, "reference_source": layered.sources[task["method"]]}
    labels = depth["fields"]

    if "references" in task:
        references = {row["id"]: row for row in task["references"]}
        selected = string(view.get("reference", next(iter(references))))
        referenced(selected, references, "比较参照")
        requirements = references[selected]["requires"]
        rows = rows_for(layered, candidates, requirements, labels, proposition, method,
                        references[selected].get("hints", []))
        eligible = [row["object"] for row in rows if row["state"] == "supported"]
        # Pareto compares the same observable predicates only; missing evidence stays outside.
        # Other reference predicates may distinguish multiple objects meeting this threshold.
        criteria = task.get("dimensions", [])
        if criteria and method == "grounded":
            observations = {}
            for row in rows_for(layered, eligible, criteria, labels, proposition, method):
                observations[row["object"]] = {
                    cell["field"]: ({"state": "supported", "value": int(cell["state"] == "supported")}
                                    if cell["state"] in {"supported", "opposed"} else cell)
                    for cell in row["checks"]
                }
            axes = [{"field": field, "direction": "max"} for field in criteria]
            response["comparison"] = {key: value for key, value in compare_rows(observations, axes).items()
                                      if key != "rows"}
        response.update(reference=selected, rows=rows)
    else:
        if "reference" in view:
            raise ValueError("组合任务没有比较参照")
        groups = [{"id": role["id"], "title": role["title"],
                   "rows": rows_for(layered, candidates, role["requires"], labels, proposition, method,
                                    role.get("hints", []))}
                  for role in task["roles"]]
        eligible = [{row["object"] for row in group["rows"] if row["state"] in {"supported", "match"}}
                    for group in groups]
        # Two independently supported roles, with different objects; no pair is prescribed.
        pairs = [[left, right] for left, right in product(*map(sorted, eligible)) if left != right]
        response.update(roles=groups, proposals=pairs, trial=task["trial"])

    if "exercise" in task and method == "grounded" and response.get("proposals") and "exercise" in depth:
        exercise = depth["exercise"]
        object_with_keys(exercise, ("cases", "event_labels", "views"))
        for field in ("cases", "event_labels", "views"):
            if not isinstance(exercise[field], dict) or not exercise[field]:
                raise ValueError(f"实例的 {field} 须为非空的 JSON 对象")
        for key, case in exercise["cases"].items():
            string(key)
            object_with_keys(case, ("title", "source", "identity_evidence", "observations", "events"))
            for name in ("title", "source", "identity_evidence", "observations"):
                string(case[name])
            for event in items(case["events"]):
                referenced(event, exercise["event_labels"], "事件名称")
            if not case["events"] or not case["events"][0].startswith("visit_"):
                raise ValueError("每案须有一次已报告的来访")
        referenced(projection, exercise["views"], "日志读法")
        paths = project_cases(exercise["cases"], projection)
        response["exercise"] = {**exercise, **describe_projection(paths), "projection": projection}
        if projection != "identity_withdrawn":
            response["exercise"]["case_paths"] = dict(zip(exercise["cases"], paths))

    # Send only the receipts cited in this view, including opposing observations.
    rows = response["rows"] if "rows" in response else [row for role in response["roles"] for row in role["rows"]]
    references = {key for row in rows for cell in row["checks"] for key in cell["evidence"]}
    response["evidence"] = {key: {**layered.evidence[key],
                                "citation": layered.sources[layered.evidence[key]["source"]]}
                            for key in sorted(references)}
    return response
