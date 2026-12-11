import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {edits, firstRun, nextRun, perturbations} from "./lab.mjs";

const path = "../node_modules/tracery-grammar/tracery.js";
const sha256 = createHash("sha256").update(await readFile(new URL(path, import.meta.url))).digest("hex");
assert.equal(sha256, "614de52159ac4cd161503204bb4b79b3514e1fd7136a3aa34dec4178a596a5da");
const tracery = createRequire(import.meta.url)(path);
const evidence = {node: process.version, tracerySha256: sha256, first: {}, followup: {}};
for (const edit of Object.keys(edits)) {
  const run = await firstRun(tracery, edit, 12, 32);
  assert.ok(run.summary.sequence.outside > 0);
  assert.equal(run.summary.fragment.outside, 0);
  assert.equal(run.summary.fragment.identity, 0);
  assert.equal(run.summary.sequence.identity, 0);
  evidence.first[edit] = {summary: run.summary, count: run.count, witnesses: run.cases};
  if (edit === "insert") {
    for (const kind of Object.keys(perturbations)) {
      const result = await nextRun(tracery, run.cases[0], kind, run.count);
      assert.equal(result.summary.clause.peer, 0);
      assert.equal(result.summary.fragment.outside, 0);
      assert.equal(result.summary.clause.identity, 0);
      if (kind === "literal") assert.equal(result.summary.fragment.peer, 0);
      else assert.ok(result.summary.fragment.peer > 0);
      const row = result.rows.find(entry => entry.fragment.peer.length) || result.rows[0];
      const added = row.fragment.after.parts.find(part => part.id === result.witness.target).lines[0];
      assert.equal(added.draws, Number(kind !== "literal"));
      evidence.followup[kind] = {witness: result.witness, count: result.count, summary: result.summary, example: row};
    }
  }
}
const alternate = await firstRun(tracery, "replace", 304, 8);
const witness = alternate.cases.find(item => item.target === "departure");
assert.ok(witness);
const result = await nextRun(tracery, witness, "alias", 8, "潮水吞掉了最后一道脚印。");
assert.ok(result.summary.fragment.peer > 0);
assert.equal(result.summary.clause.peer, 0);
assert.equal(result.rows[0].fragment.after.parts.find(part => part.id === "departure").lines[0].text, "潮水吞掉了最后一道脚印。");
await assert.rejects(nextRun(tracery, witness, "literal", 8, "#actor#"), /普通短句/);
evidence.alternate = {witness, count: result.count, summary: result.summary};
console.log(JSON.stringify(evidence, null, 2));
