const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const fixtures = JSON.parse(fs.readFileSync(path.join(__dirname, "filename_contract.txt")));
const source = fs.readFileSync(path.join(__dirname, "../pocket.template.js"), "utf8");
const start = source.indexOf("const fields = ");
const end = source.indexOf("function showFilenameError(", start);
assert(start >= 0 && end > start);

const controls = {metadata: {checked: false}, nameLimit: {value: 0}};
const snapshot = {destination: {maxBytes: 255}};
const context = {
  TextEncoder, TextDecoder, snapshot,
  chosenFile: row => row.best,
  editedTags: () => undefined,
  routing: () => false,
  $: name => controls[name]
};
vm.runInNewContext(source.slice(source.indexOf("function videoDate("), source.indexOf("function inspectPage(")) +
  source.slice(start, end), context);

for(const fixture of fixtures.valid){
  controls.nameLimit.value = fixture.limit ?? 0;
  const row = {info: fixture.info, best: {height: 1080, ext: "mp4"}};
  const result = context.preview(row, fixture.pattern);
  assert.equal(result.filename, fixture.stem + ".mp4", fixture.name);
  assert.deepEqual(Array.from(result.missing), fixture.missing ?? [], fixture.name);
  assert.deepEqual(Array.from(result.omitted), fixture.omitted ?? [], fixture.name);
}

for(const pattern of [...fixtures.invalid, "{title}" + "あ".repeat(174)]){
  const row = {info: {title: "Time"}, best: {height: 1080, ext: "mp4"}};
  assert.equal(context.preview(row, pattern), "Check the filename pattern", pattern);
}

console.log(`PASS: ${fixtures.valid.length} filename preview cases and ${fixtures.invalid.length + 1} invalid patterns`);
