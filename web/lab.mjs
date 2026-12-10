// Tracery expands every rule. This module only decides which stream serves each expansion.
export const sizes = [8, 32, 64];
export const edits = {
  insert: "插入一段天气", move: "交换两段途中场景", replace: "改写码头的景物",
};
export const perturbations = {
  literal: "直接写固定短句", alias: "用只有一条规则的标签", choice: "用有两条规则的标签",
};
export const methods = {
  sequence: "整篇顺序取样", fragment: "每段各自取样", clause: "每句各自取样",
};

const rules = {
  actor: ["信使", "测绘员", "学徒", "修表匠"],
  light: ["天刚亮", "薄暮里", "夜深了", "午后"],
  river: ["雾盖住水面", "河上亮着碎光", "船索轻响", "渡船贴着石阶"],
  market: ["摊主收起铜衡", "鸽群擦过屋脊", "街灯逐盏亮起", "石板上滚过一枚铜钱"],
  item: ["一张旧渡票", "一把缺齿的钥匙", "一张未寄出的便笺", "一颗玻璃珠"],
  finish: ["没有回头", "记住了水声", "往灯下走去", "收起了地图"],
  weather: ["雨沿檐落下", "又升起了一层雾", "屋瓦下过了一阵风", "云影从河上移开"],
  souvenir: ["一截红绳", "一片掉漆的路牌", "一枚木扣", "一张空白信封"],
  inner: ["#hero#把#item#压在木凳下。"],
  fixed: ["墙上留着一枚刻痕。"],
  alt: ["墙上留着一枚刻痕。", "墙上贴着一张告示。"],
};
const story = [
  {id: "landing", title: "码头", lines: [["arrival", "#light#，#hero#登岸。"], ["view", "#river#。"]]},
  {id: "market", title: "集市", lines: [["view", "#market#。"], ["find", "#hero#捡起#item#。"]]},
  {id: "workshop", title: "木工房", lines: [["memory", "#[hero:船匠]inner#"], ["find", "#hero#带走#souvenir#。"]]},
  {id: "departure", title: "离开", lines: [["farewell", "#hero##finish#。"], ["view", "背后#river#。"]]},
];

function changedStory(edit) {
  const [landing, market, workshop, departure] = story;
  if (edit === "insert") {
    return [landing, {id: "weather", title: "天气", lines: [["sky", "#weather#，#light#。"]]}, market, workshop, departure];
  }
  if (edit === "move") return [landing, workshop, market, departure];
  return [{...landing, lines: [landing.lines[0], ["view", "码头挂着#souvenir#，#light#。"]]}, market, workshop, departure];
}

const encoder = new TextEncoder();
async function stream(seed, address) {
  const digest = await crypto.subtle.digest("SHA-256", encoder.encode(JSON.stringify(["vu-story-1", seed, address])));
  let state = new DataView(digest).getUint32(0);
  return () => {
    // Same bounded deterministic stream as the archived Tracery comparison.
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

async function render(tracery, seed, fragments, mode, sceneRules = rules) {
  const roleAddress = mode === "sequence" ? "story" : "role";
  const addresses = fragments.flatMap(fragment => fragment.lines.map(([id]) => (
    mode === "sequence" ? "story" : mode === "fragment" ? fragment.id : `${fragment.id}/${id}`
  )));
  const unique = [...new Set([roleAddress, ...addresses])];
  const streams = new Map(await Promise.all(unique.map(async key => [key, await stream(seed, key)])));
  const grammar = tracery.createGrammar(sceneRules);
  let draws = 0;
  let current = roleAddress;
  let index = 0;
  // There is no await while Tracery's global RNG is changed.
  tracery.setRng(() => { draws++; return streams.get(current)(); });
  try {
    const role = grammar.flatten("#actor#");
    grammar.pushRules("hero", [role]);
    const parts = fragments.map(({id, title, lines}) => ({id, title, lines: lines.map(([key, rule]) => {
      current = addresses[index++];
      const start = draws;
      const text = grammar.flatten(rule);
      return {id: key, text, draws: draws - start};
    })}));
    const get = (fragment, line) => parts.find(part => part.id === fragment).lines.find(entry => entry.id === line).text;
    const identity = get("landing", "arrival").includes(`${role}登岸`)
      && get("workshop", "memory").startsWith("船匠") && get("workshop", "find").startsWith(role)
      && get("departure", "farewell").startsWith(role);
    return {role, identity, draws, addresses: unique.length, parts};
  } finally {
    tracery.setRng(Math.random);
  }
}

function differences(before, after, except = "") {
  const right = new Map(after.parts.map(part => [part.id, part]));
  return before.parts.filter(part => part.id !== except && right.has(part.id))
    .filter(part => part.lines.some(line => line.text !== right.get(part.id).lines.find(other => other.id === line.id)?.text))
    .map(part => part.id);
}

function validOptions(seed, count, maximum = 999999) {
  if (!Number.isSafeInteger(seed) || seed < 0 || seed > maximum || !sizes.includes(count)) {
    throw new Error("请选择有效种子和样本数。");
  }
}

export async function firstRun(tracery, edit, seed, count) {
  validOptions(seed, count);
  if (!Object.hasOwn(edits, edit)) throw new Error("请选择一种编辑。");
  const patched = changedStory(edit);
  const except = edit === "replace" ? "landing" : "";
  const rows = await Promise.all(Array.from({length: count}, async (_, offset) => {
    const actual = seed + offset;
    const results = await Promise.all(["sequence", "fragment"].map(async method => {
      const [before, after] = await Promise.all([render(tracery, actual, story, method), render(tracery, actual, patched, method)]);
      return {before, after, changed: differences(before, after, except)};
    }));
    return {seed: actual, sequence: results[0], fragment: results[1]};
  }));
  const cases = rows.flatMap(row => row.sequence.changed.filter(id => !row.fragment.changed.includes(id))
    .map(target => ({edit, seed: row.seed, target})));
  return {edit, seed, count, rows, cases, summary: summarize(rows, ["sequence", "fragment"])};
}

function summarize(rows, keys) {
  return Object.fromEntries(keys.map(key => {
    const samples = rows.map(row => row[key]);
    return [key, {
      outside: samples.filter(row => row.changed.length).length,
      identity: samples.filter(row => !row.before.identity || !row.after.identity).length,
      addresses: samples[0].after.addresses,
      ...(samples[0].peer === undefined ? {} : {peer: samples.filter(row => row.peer.length).length}),
    }];
  }));
}

export async function nextRun(tracery, witness, kind, count, draft = "") {
  const {edit, seed, target} = witness;
  validOptions(seed, count, 1000062);
  if (!Object.hasOwn(edits, edit) || !story.some(part => part.id === target) || !Object.hasOwn(perturbations, kind)) {
    throw new Error("请从实测候选中选择一条证据。");
  }
  if (typeof draft !== "string" || draft.length > 60 || /[#\[\]\\\x00-\x1F]/u.test(draft)) {
    throw new Error("请输入不超过 60 字的普通短句，不含井号、方括号、反斜杠或换行。");
  }
  const previous = changedStory(edit);
  const line = draft.trim() || rules.fixed[0];
  const sceneRules = {...rules, fixed: [line], alt: [line, "墙上贴着一张告示。"]};
  const text = {literal: line, alias: "#fixed#", choice: "#alt#"}[kind];
  const changed = previous.map(part => part.id === target ? {...part, lines: [["added", text], ...part.lines]} : part);
  const rows = await Promise.all(Array.from({length: count}, async (_, offset) => {
    const actual = seed + offset;
    const results = await Promise.all(["fragment", "clause"].map(async method => {
      const [before, after] = await Promise.all([render(tracery, actual, previous, method), render(tracery, actual, changed, method, sceneRules)]);
      const oldPart = before.parts.find(part => part.id === target);
      const newPart = after.parts.find(part => part.id === target);
      const peer = oldPart.lines.filter(line => line.text !== newPart.lines.find(entry => entry.id === line.id).text).map(line => line.id);
      return {before, after, changed: differences(before, after, target), peer};
    }));
    return {seed: actual, fragment: results[0], clause: results[1]};
  }));
  return {witness, kind, count, rows, summary: summarize(rows, ["fragment", "clause"])};
}
