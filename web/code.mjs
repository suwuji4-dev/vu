import {edits, firstRun, methods, nextRun, perturbations, sizes} from "/code/lab.mjs";

const $ = id => document.getElementById(id);
const storageKey = "vu.code.witness.v1";
let catalog = [];
let shown = [];
let latest;
let selected;
let busy = false;
let queryId = 0;

function element(tag, text, attributes = {}) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  for (const [name, value] of Object.entries(attributes)) result.setAttribute(name, value);
  return result;
}

function options(id, values) {
  $(id).replaceChildren(...Object.entries(values).map(([key, label]) => element("option", label, {value: key})));
}

async function calculate(data, narrative, before) {
  const response = await fetch("/api/calculate", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({data, narrative, ...(before ? {before: {data, narrative: before}} : {})}),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "计算未完成。");
  return body;
}

function showAsset(id) {
  const asset = shown.find(entry => entry.id === id);
  for (const button of $("assets").children) button.setAttribute("aria-pressed", String(button.dataset.asset === id));
  if (!asset) { $("asset").replaceChildren(); return; }
  const details = element("dl");
  for (const [label, property] of [["好在哪", "action"], ["实测到什么程度", "evidence"],
    ["成立条件与代价", "boundary"], ["可以接着做什么", "possibility"]]) {
    details.append(element("dt", label), element("dd", asset[property]));
  }
  const links = element("div", undefined, {class: "links"});
  for (const [label, href] of asset.links) links.append(element("a", label, {href, target: "_blank", rel: "noopener"}));
  if (["tracery", "random123"].includes(id)) links.append(element("a", "把两个做法放在一起试", {href: "#lab"}));
  $("asset").replaceChildren(element("h2", asset.title), element("p", asset.version, {class: "version"}), details, links);
}

function renderAssets(items) {
  shown = items;
  $("assets").replaceChildren(...items.map(asset => {
    const button = element("button", asset.title, {"data-asset": asset.id, type: "button"});
    button.addEventListener("click", () => showAsset(asset.id));
    return button;
  }));
  showAsset(items[0]?.id);
}

$("search").addEventListener("submit", async event => {
  event.preventDefault();
  if (!catalog.length) return;
  const request = ++queryId;
  const terms = [...new Set($("terms").value.split(/[,，、\n]/).map(word => word.trim()).filter(Boolean))];
  if (!terms.length) {
    $("search-status").textContent = "";
    renderAssets(catalog);
    return;
  }
  $("search-status").textContent = "正在检索…";
  const data = {
    sources: Object.fromEntries(catalog.map(asset => [asset.id, {title: asset.title, ref: asset.links[0][1]}])),
    objects: catalog.map(asset => ({id: asset.id, title: asset.title, kind: asset.kind, source: asset.id,
      text: [asset.kind, asset.action, asset.evidence, asset.boundary, asset.possibility].join("\n")})), evidence: [],
  };
  try {
    const {result} = await calculate(data, {narrative: "查找代码创造", search: {terms}});
    if (request !== queryId) return;
    const hits = result.search.hits.map(hit => catalog.find(asset => asset.id === hit.id));
    renderAssets(hits);
    $("search-status").textContent = hits.length ? `找到 ${hits.length} 件材料。` : "没有匹配的材料。可以换一个词，或清空搜索。";
  } catch (error) {
    if (request === queryId) $("search-status").textContent = error.message;
  }
});

function metricTable(summary, count) {
  const container = element("div", undefined, {class: "table-scroll"});
  const table = element("table");
  const columns = [["outside", "段外有变化"], ...("peer" in Object.values(summary)[0] ? [["peer", "段内原句有变化"]] : []),
    ["identity", "身份校验失败"], ["addresses", "取样地址数"]];
  const head = table.createTHead().insertRow();
  for (const heading of ["取样方式", ...columns.map(([, label]) => label)]) head.append(element("th", heading, {scope: "col"}));
  const body = table.createTBody();
  for (const [id, row] of Object.entries(summary)) {
    const tr = body.insertRow();
    tr.dataset.method = id;
    tr.append(element("th", methods[id], {scope: "row"}));
    for (const [key] of columns) tr.append(element("td", key === "addresses" ? row[key] : `${row[key]} / ${count}`, {"data-metric": key}));
  }
  container.append(table);
  return container;
}

function textPair(title, pair, target) {
  const detail = element("details");
  detail.append(element("summary", title));
  const columns = element("div", undefined, {class: "stories"});
  for (const [label, variant] of [["改动前", pair.before], ["改动后", pair.after]]) {
    const side = element("article");
    side.append(element("h4", `${label} · ${variant.role}`));
    for (const fragment of variant.parts) {
      const row = element("p", undefined, fragment.id === target ? {class: "changed"} : {});
      row.append(element("b", fragment.title), document.createTextNode(fragment.lines.map(line => line.text).join("")));
      side.append(row);
    }
    columns.append(side);
  }
  detail.append(columns);
  return detail;
}

function locate(witness) {
  return latest.rows.find(row => row.seed === witness.seed)?.fragment.after.parts.find(part => part.id === witness.target);
}

function choose(witness, focus = true) {
  selected = witness;
  $("follow").hidden = false;
  $("selected").textContent = `从「${edits[witness.edit]}」的种子 ${witness.seed} 继续。下一次只编辑「${locate(witness).title}」。`;
  $("follow-output").replaceChildren();
  if (focus) $("follow-title").focus();
}

function showFirst(run) {
  latest = run;
  selected = undefined;
  $("follow").hidden = true;
  const output = $("run-output");
  output.replaceChildren(metricTable(run.summary, run.count));
  const witnesses = element("div", undefined, {class: "witnesses"});
  const targets = new Set();
  for (const witness of run.cases) {
    if (targets.has(witness.target)) continue;
    targets.add(witness.target);
    const title = locate(witness).title;
    const button = element("button", `带上「${title}」的证据`, {type: "button", class: "secondary", "data-witness": witness.target});
    button.addEventListener("click", () => choose(witness));
    witnesses.append(button);
  }
  output.append(element("p", run.cases.length
    ? `发现 ${run.cases.length} 个「顺序取样变了、按段取样保住了」的种子与段落组合。选一段，看看编辑进入段内会怎样。`
    : "这组输入没有产生可带入下一次的证据。可以换改动或初始种子。", {"data-cases": run.cases.length}), witnesses);
  const sample = run.cases[0];
  const row = run.rows.find(item => item.seed === sample?.seed) || run.rows[0];
  for (const method of ["sequence", "fragment"]) {
    output.append(textPair(`种子 ${row.seed} · ${methods[method]}的原文对照`, row[method], sample?.target));
  }
}

async function compareAxes(run, includeAddresses = false) {
  const data = {sources: {live: {title: "当前浏览器实跑", ref: "/code/#lab"}}, objects: [], evidence: []};
  for (const [id, measures] of Object.entries(run.summary)) {
    data.objects.push({id, title: methods[id], text: "当前条件下的真实取样结果", kind: "取样方式", source: "live"});
    for (const field of ["outside", "identity", "peer", "addresses"]) {
      data.evidence.push({id: `${id}-${field}`, object: id, field, value: measures[field], source: "live", origin: "record",
        note: field === "addresses" ? "一次生成使用的独立取样地址数" : `${run.count} 个种子中出现该结果的次数`});
    }
  }
  const before = {narrative: "保留未编辑段落与角色", evaluate: [{field: "outside", direction: "min"}, {field: "identity", direction: "min"}]};
  const after = {narrative: "再检查被编辑段落里的原句", evaluate: [...before.evaluate, {field: "peer", direction: "min"}]};
  if (includeAddresses) after.evaluate.push({field: "addresses", direction: "min"});
  return calculate(data, after, before);
}

async function showNext(run) {
  const {witness} = run;
  const output = $("follow-output");
  output.replaceChildren(metricTable(run.summary, run.count));
  const row = run.rows.find(item => item.fragment.peer.length) || run.rows[0];
  const part = row.fragment.after.parts.find(item => item.id === witness.target);
  output.append(element("p", `种子 ${row.seed} 的新增短句「${part.lines[0].text}」实际取样 ${part.lines[0].draws} 次。`, {"data-added-draws": part.lines[0].draws}));
  for (const method of ["fragment", "clause"]) {
    output.append(textPair(`${methods[method]}的原文对照`, row[method], witness.target));
  }
  const axes = element("p", "", {id: "recomputed", role: "status"});
  const control = element("input", undefined, {type: "checkbox", id: "address-count"});
  const label = element("label", undefined, {class: "axis-option"});
  label.append(control, document.createTextNode("也把取样地址数列入比较"));
  output.append(label, axes);
  async function refresh() {
    control.disabled = true;
    const includeAddresses = control.checked;
    try {
      const {comparison} = await compareAxes(run, includeAddresses);
      const labels = snapshot => snapshot.evaluation.front.map(id => methods[id]).join("、");
      axes.textContent = `按段外稳定与身份比较，${labels(comparison.before)}位于前沿。再纳入段内原句${includeAddresses ? "和取样地址数" : ""}，前沿为${labels(comparison.after)}。`;
      axes.dataset.before = comparison.before.evaluation.front.join(",");
      axes.dataset.after = comparison.after.evaluation.front.join(",");
    } catch (error) { axes.textContent = error.message; }
    finally { control.disabled = false; }
  }
  control.addEventListener("change", refresh);
  await refresh();
}

async function work(callback) {
  if (busy) return;
  busy = true;
  $("lab-status").textContent = "正在运行…";
  const buttons = [...$("lab").querySelectorAll("button")];
  buttons.forEach(button => { button.disabled = true; });
  try { await callback(); $("lab-status").textContent = ""; }
  catch (error) { $("lab-status").textContent = error.message; }
  finally { buttons.forEach(button => { button.disabled = false; }); busy = false; }
}

$("experiment").addEventListener("submit", event => {
  event.preventDefault();
  work(async () => showFirst(await firstRun(globalThis.tracery, $("edit").value, $("seed").valueAsNumber, Number($("size").value))));
});
$("follow-form").addEventListener("submit", event => {
  event.preventDefault();
  work(async () => showNext(await nextRun(globalThis.tracery, selected, $("perturbation").value, latest.count, $("draft").value)));
});

$("find-boundary").addEventListener("click", () => work(async () => {
  const results = await Promise.all(Object.keys(perturbations).map(kind => nextRun(globalThis.tracery, selected, kind, latest.count, $("draft").value)));
  // Prefer a contrast with the smallest number of additional choices.
  const match = results.find(result => result.summary.fragment.peer > result.summary.clause.peer);
  const summary = element("p", results.map(result => `${perturbations[result.kind]} ${result.summary.fragment.peer}/${result.count}`).join("，") +
    "。这些是按段取样时原句受影响的样本数。", {id: "scan-summary"});
  if (match) {
    $("perturbation").value = match.kind;
    await showNext(match);
    $("follow-output").prepend(summary);
  } else {
    $("follow-output").replaceChildren(summary, element("p", "这组输入里没有观察到按句取样保住更多原句。"));
  }
}));

function memory() {
  try {
    const record = JSON.parse(localStorage.getItem(storageKey));
    return record && Object.hasOwn(edits, record.edit) && Object.hasOwn(perturbations, record.kind)
      && Number.isSafeInteger(record.seed) && sizes.includes(record.count) && record.witness ? record : null;
  } catch { return null; }
}

function showMemory() {
  const item = memory();
  $("memory").hidden = !item;
  $("memory-text").textContent = item ? `本机记住了「${edits[item.edit]}」的种子 ${item.witness.seed} 与后续改动。` : "";
}

$("remember").addEventListener("click", () => {
  try {
    const {edit, seed, count} = latest;
    localStorage.setItem(storageKey, JSON.stringify({edit, seed, count, witness: selected, kind: $("perturbation").value, draft: $("draft").value}));
    showMemory();
    $("lab-status").textContent = "已在此浏览器记住这条证据。";
  } catch { $("lab-status").textContent = "此浏览器未允许保存。当前实验仍可继续。"; }
});
$("forget").addEventListener("click", () => {
  try { localStorage.removeItem(storageKey); showMemory(); }
  catch { $("lab-status").textContent = "此浏览器未允许删除保存的数据。"; }
});
$("resume").addEventListener("click", () => work(async () => {
  const record = memory();
  if (!record) return;
  $("edit").value = record.edit;
  $("seed").value = record.seed;
  $("size").value = record.count;
  $("perturbation").value = record.kind;
  $("draft").value = record.draft || "";
  const run = await firstRun(globalThis.tracery, record.edit, record.seed, record.count);
  showFirst(run);
  const witness = run.cases.find(item => item.seed === record.witness.seed && item.target === record.witness.target);
  if (!witness) throw new Error("当前版本没有复现保存的候选。可以重新选择证据。");
  choose(witness);
  await showNext(await nextRun(globalThis.tracery, witness, record.kind, record.count, $("draft").value));
}));

$("follow-title").tabIndex = -1;
options("edit", edits);
options("size", Object.fromEntries(sizes.map(size => [size, size])));
$("size").value = "32";
options("perturbation", perturbations);
$("perturbation").value = "alias";
showMemory();

fetch("/code/catalog.json").then(response => {
  if (!response.ok) throw new Error("代码材料暂时无法读取。");
  return response.json();
}).then(items => { catalog = items; renderAssets(items); $("search").querySelector("button").disabled = false; })
  .catch(error => { $("search-status").textContent = error.message; });
