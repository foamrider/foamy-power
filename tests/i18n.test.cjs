const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const I = require('./i18n.cjs');
const Model = require('../Model.js');
const kit = require('../kit/node-loader.cjs');

const root = path.join(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const tokens = s => [...s.matchAll(/%[1-9][0-9]*|\{\w+\}/g)].map(m => m[0]).sort();
const hasEntry = key => Object.hasOwn(I.en, key);

test('English is the source and Norwegian has every key with the same placeholders', () => {
  for (const [key, value] of Object.entries(I.en)) {
    if (typeof value === 'object') {
      assert.equal(value.other, key, `English plural source key: ${key}`);
      assert.ok(typeof I.no[key] === 'object', `Norwegian plural for ${key}`);
      for (const form of ['one', 'other']) {
        assert.notEqual(I.no[key][form] ?? '', '', `Norwegian ${form} form for ${key}`);
        assert.deepEqual(tokens(I.no[key][form]), tokens(key), key);
      }
      continue;
    }
    assert.equal(value, key, `English source key: ${key}`);
    assert.ok(Object.hasOwn(I.no, key), `Norwegian translation for ${key}`);
    // An empty entry falls back to English, and nothing else would fail.
    assert.notEqual(I.no[key], '', `Norwegian translation for ${key} is empty`);
    assert.deepEqual(tokens(I.no[key]), tokens(value), key);
  }
});

// The literal keys in the first argument of each FoamyI18n.t/tn call and
// of the views' t() wrappers (`t("…")`, `root.t(cond ? "…" : "…")`). Only
// a literal at the start of the argument or right after `?` or `:` is a key;
// one compared with `===` is a state value.
function literalKeys(source) {
  const keys = [];
  for (const call of source.matchAll(/(?:FoamyI18n\.tn?|\bt)\(/g)) {
    const start = call.index + call[0].length;
    let depth = 0;
    let end = start;
    for (; end < source.length; end++) {
      const c = source[end];
      if (c === '"') {
        end = source.indexOf('"', end + 1);
        // -1 would restart the scan at the start of the file and never end.
        if (end < 0) throw new Error(`unterminated string after t( at ${call.index}`);
      } else if (c === '(' || c === '[') depth++;
      else if ((c === ')' || c === ']') && depth-- === 0) break;
      else if (c === ',' && depth === 0) break;
    }
    for (const m of source.slice(start, end).matchAll(/(?:^|[?:])\s*"((?:[^"\\]|\\.)*)"/g))
      keys.push(JSON.parse(`"${m[1]}"`));
  }
  return keys;
}

test('every literal string the plugin asks FoamyI18n for has a catalog entry', () => {
  const used = new Set();
  for (const file of fs.readdirSync(root).filter(f => /\.(qml|js)$/.test(f)))
    for (const key of literalKeys(read(file))) used.add(key);
  // A pattern that stops matching would find too little and pass.
  assert.ok(used.size >= 30, `literal FoamyI18n strings found: ${used.size}`);
  for (const key of ['Reading battery…', 'Charging at', 'Time to full', 'Show percentage in the bar'])
    assert.ok(used.has(key), `the scan finds "${key}"`);
  for (const key of used) assert.ok(hasEntry(key), `catalog entry for ${key}`);
});

test('labels from Model.js that the popup and settings translate have catalog entries', () => {
  for (const state of ['charging', 'discharging', 'holding', 'charged', 'connected', 'unknown'])
    assert.ok(hasEntry(Model.statusLabel(state)), `catalog entry for the ${state} label "${Model.statusLabel(state)}"`);
  for (const profile of [...Model.PROFILES, 'unknown'])
    assert.ok(
      hasEntry(Model.profileLabel(profile)),
      `catalog entry for the ${profile} label "${Model.profileLabel(profile)}"`,
    );
});

test('error texts that reach FoamyI18n.t as data have catalog entries', () => {
  // Panel.qml translates the service's errors and the settings queue's error.
  const Native = kit.load('FoamyNative');
  const Prefs = kit.load('FoamyPrefs');
  const queue = [...read('kit/FoamyPrefsQueue.qml').matchAll(/\berror = "([^"]+)"/g)].map(m => m[1]);
  assert.equal(queue.length, 1, `non-empty error texts in FoamyPrefsQueue.qml: ${JSON.stringify(queue)}`);
  const code = read('PowerService.qml')
    .split('\n')
    .filter(line => !/^\s*\/\//.test(line))
    .join('\n');
  const service = [...new Set([...code.matchAll(/"([A-Z][^"]* [^"]*\.)"/g)].map(m => m[1]))];
  assert.equal(service.length, 2, `error sentences in PowerService.qml: ${JSON.stringify(service)}`);
  for (const message of [Native.UNAVAILABLE_TEXT, Prefs.NOT_ALLOWED, Prefs.NO_ENTRY, ...queue, ...service])
    assert.ok(hasEntry(message), `catalog entry for "${message}"`);
});

test('every message the native helper can reply with has a Norwegian translation', () => {
  // The helper's fixed messages, and each `{program}` template for every
  // program it runs (a closed set), reach Panel.qml's FoamyI18n.t().
  const helper = read('native/src/main.rs').split('#[cfg(test)]')[0];
  const programs = [...new Set([...helper.matchAll(/\brun\(\s*"([^"]+)"/g)].map(m => m[1]))];
  const templates = [...helper.matchAll(/format!\(\s*"([^"]*\{program\}[^"]*)"/g)].map(m => m[1]);
  const fixed = [...helper.matchAll(/(?:failure\(\s*"[A-Z_]+",\s*|const [A-Z_]+: &str = )"([A-Z][^"{}]*\.)"/g)].map(
    m => m[1],
  );
  assert.deepEqual(programs.sort(), ['busctl', 'omarchy-powerprofiles-set'], 'programs the helper runs');
  assert.equal(templates.length, 2, 'helper message templates');
  assert.ok(fixed.length >= 10, `fixed helper messages: ${fixed.length}`);
  const replies = [...fixed, ...templates.flatMap(t => programs.map(p => t.replace('{program}', p)))];
  for (const message of replies) {
    assert.ok(hasEntry(message), `catalog entry for the helper's "${message}"`);
    assert.notEqual(I.text(message, 'no'), message, `Norwegian for the helper's "${message}"`);
  }
});
