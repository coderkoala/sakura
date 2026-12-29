import assert from "node:assert/strict";
import { test } from "node:test";
import { ALONE, Card, EARLY } from "../sakura.js";

const theme = { fg: (_color, text) => text, bold: (text) => text };
const later = (time) => new Promise((resolve) => setTimeout(resolve, time));

function card(more = {}) {
  const answers = [];
  let now = 0;
  const made = new Card({ lines: ["Delete the file"], full: ["everything"], stand: false, ...more }, theme, () => {}, (answer) => answers.push(answer), () => now);
  now = EARLY + 1;
  return { made, answers, at: (time) => { now = time; } };
}
async function press(key, more) {
  const { made, answers } = card(more);
  made.handleInput(key);
  await later(ALONE + 30);
  return answers;
}

test("q approves, w denies, e steers", async () => {
  assert.deepEqual(await press("q"), [{ yes: true }]);
  assert.deepEqual(await press("w"), [{ yes: false }]);
  assert.deepEqual(await press("e"), [{ yes: false, steer: true }]);
  assert.deepEqual(await press("\x1b"), [{ yes: false }]);
});
test("Enter, y and pasted text are no answer", async () => {
  for (const key of ["\r", "y", "qqq", " "]) assert.deepEqual(await press(key), []);
});
test("a key that was pressed before the card could be read does not count", async () => {
  const { made, answers, at } = card();
  at(EARLY - 1);
  made.handleInput("q");
  await later(ALONE + 30);
  assert.deepEqual(answers, []);
});
test("the first letter of a word is no approval", async () => {
  const { made, answers } = card();
  for (const key of "quick") made.handleInput(key);
  await later(ALONE + 30);
  assert.deepEqual(answers, []);
});
test("always is only there when Sakura offers it", async () => {
  assert.deepEqual(await press("a"), []);
  assert.deepEqual(await press("a", { stand: true }), [{ yes: true, always: true }]);
});
test("d shows everything and decides nothing", async () => {
  const { made, answers } = card();
  assert.ok(made.render(80).join("\n").includes("Delete the file"));
  made.handleInput("d");
  await later(ALONE + 30);
  assert.ok(made.render(80).join("\n").includes("everything"));
  assert.deepEqual(answers, []);
});
