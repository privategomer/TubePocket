"use strict";

const byId = id => document.getElementById(id);
const permission = {permissions: ["tabs"]};
const selected = new Set();
let rows = [];
let controls = [];
let generation = 0;
let busy = false;

function clearOutput() {
  byId("output").value = "";
  byId("manual").hidden = true;
}

function reset(message) {
  generation++;
  busy = false;
  rows = [];
  selected.clear();
  controls = [];
  byId("inventory").replaceChildren();
  byId("copy").disabled = true;
  byId("grant").hidden = false;
  clearOutput();
  byId("status").textContent = message;
}

browser.permissions.onRemoved.addListener(change => {
  if (change.permissions.includes("tabs")) reset("Tab access was revoked. Allow access to list pages again.");
});

async function allowed(token) {
  const granted = await browser.permissions.contains(permission);
  if (token !== generation) return false;
  if (!granted) reset("Allow tab access to list pages.");
  return granted;
}

function pageAddress(url) {
  if (typeof url !== "string" || safeRecoveryPage(url) !== url) return false;
  // The helper accepts DNS labels only. A trailing dot could otherwise hide a local suffix.
  return /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$/.test(new URL(url).hostname);
}

function eligible(tab) {
  return tab.incognito === false && pageAddress(tab.url);
}

async function normalTabs() {
  const windows = await browser.windows.getAll({populate: true, windowTypes: ["normal"]});
  return windows.filter(win => win.incognito === false).flatMap(win => win.tabs.filter(eligible));
}

function syncControls() {
  for (const {input, members} of controls) {
    const count = members.filter(row => selected.has(row.id)).length;
    input.checked = count === members.length;
    input.indeterminate = count > 0 && !input.checked;
  }
  byId("copy").disabled = !selected.size || busy;
}

function checkbox(text, members) {
  const label = document.createElement("label");
  const input = document.createElement("input");
  input.type = "checkbox";
  input.autocomplete = "off";
  label.append(input, document.createTextNode(text));
  controls.push({input, members});
  input.onchange = () => {
    generation++;
    busy = false;
    clearOutput();
    for (const row of members) {
      if (input.checked) selected.add(row.id);
      else selected.delete(row.id);
    }
    syncControls();
    byId("status").textContent = selected.size + " tabs selected.";
  };
  return label;
}

function groupBy(items, key) {
  const groups = new Map();
  for (const item of items) {
    if (!groups.has(item[key])) groups.set(item[key], []);
    groups.get(item[key]).push(item);
  }
  return groups;
}

function button(text, handler) {
  const node = document.createElement("button");
  node.textContent = text;
  node.onclick = handler;
  return node;
}

function render() {
  const list = byId("inventory");
  list.replaceChildren();
  controls = [];
  for (const [windowId, tabs] of groupBy(rows, "windowId")) {
    const section = document.createElement("section");
    const title = document.createElement("h2");
    title.append(checkbox("Window " + windowId, tabs));
    section.append(title);
    for (const [groupId, members] of groupBy(tabs, "groupId")) {
      const heading = document.createElement("h3");
      heading.append(checkbox(groupId >= 0 ? "Group " + groupId : "Ungrouped", members));
      section.append(heading);
      for (const row of members) {
        const article = document.createElement("article");
        const label = checkbox(row.title || row.url, [row]);
        const address = document.createElement("small");
        address.textContent = (row.discarded ? "Discarded" : "Loaded") + " · " + row.url;
        label.append(address);
        article.append(label, button("Focus", () => run(token => focusRow(row, token))),
          button("Reopen if missing", () => run(token => reopen(row, token))));
        section.append(article);
      }
    }
    list.append(section);
  }
  syncControls();
}

async function run(action) {
  if (busy) return;
  busy = true;
  const token = generation;
  clearOutput();
  syncControls();
  try {
    if (await allowed(token)) await action(token);
  } catch {
    if (token === generation) byId("status").textContent = "Tab action unavailable. Check tab access and refresh.";
  } finally {
    if (token === generation) {
      busy = false;
      syncControls();
    }
  }
}

async function refresh(token) {
  const tabs = await normalTabs();
  if (!await allowed(token)) return;
  rows = tabs.map(({id, windowId, groupId, title, url, discarded}) =>
    ({id, windowId, groupId, title, url, discarded}));
  selected.clear();
  byId("grant").hidden = true;
  render();
  byId("status").textContent = rows.length + " eligible tabs. Select the pages to copy.";
}

function matches(row, tab) {
  return tab && row.id === tab.id && row.windowId === tab.windowId && row.url === tab.url;
}

function stale() {
  byId("status").textContent = "A tab moved, navigated or closed. Refresh and select again, or reopen a missing address.";
}

async function copy(token) {
  const chosen = rows.filter(row => selected.has(row.id));
  const current = new Map((await normalTabs()).map(tab => [tab.id, tab]));
  if (!await allowed(token)) return;
  if (!chosen.length || !chosen.every(row => matches(row, current.get(row.id)))) return stale();
  const value = [...new Set(chosen.map(row => row.url))].join("\n");
  try {
    await navigator.clipboard.writeText(value);
    if (token === generation) byId("status").textContent = "Copied. Choose Paste links in TubePocket.";
  } catch {
    if (!await allowed(token)) return;
    byId("output").value = value;
    byId("manual").hidden = false;
    byId("output").focus();
    byId("output").select();
    byId("status").textContent = "Clipboard unavailable. Press Ctrl+C to copy the selected text.";
  }
}

async function focusRow(row, token) {
  const tabs = await normalTabs();
  if (!await allowed(token)) return;
  if (!tabs.some(tab => matches(row, tab))) return stale();
  const active = await browser.tabs.update(row.id, {active: true});
  if (!await allowed(token)) return;
  if (!eligible(active) || !matches(row, active)) return stale();
  await browser.windows.update(row.windowId, {focused: true});
  if (token === generation) byId("status").textContent = "Focused the selected tab.";
}

async function reopen(row, token) {
  if (!rows.includes(row) || !pageAddress(row.url)) return stale();
  const win = await browser.windows.getCurrent();
  if (token !== generation) return;
  if (win.incognito !== false || win.type !== "normal") {
    byId("status").textContent = "Open the companion in a normal window to reopen this page.";
    return;
  }
  const tabs = await normalTabs();
  if (!await allowed(token)) return;
  if (tabs.some(tab => tab.url === row.url)) {
    byId("status").textContent = "This address is already open. Refresh and focus the desired tab.";
    return;
  }
  await browser.tabs.create({windowId: win.id, url: row.url, active: true});
  if (token === generation) byId("status").textContent = "Reopened the missing address in this window.";
}

byId("grant").onclick = async () => {
  const token = generation;
  try {
    const granted = await browser.permissions.request(permission);
    if (token !== generation) return;
    if (granted) await run(refresh);
    else reset("Tab access was denied. Choose Allow tab access to try again.");
  } catch {
    if (token === generation) reset("Tab access unavailable. Check the extension in Firefox Add-ons Manager.");
  }
};
byId("refresh").onclick = () => run(refresh);
byId("copy").onclick = () => run(copy);
window.addEventListener("pagehide", () => reset("Refresh to list pages."));
window.addEventListener("pageshow", event => {
  if (event.persisted) run(refresh);
});
run(refresh);
