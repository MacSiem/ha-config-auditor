'use strict';
// 6.2.6: clearing saved reports can be undone for 30 seconds (one tap = one
// request), and a double tap on Save stores one report per audit.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');
const installDialogHarness = require('./helpers/native-dialog.cjs');

const SOURCES = ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js'];
const flush = async () => { for (let i = 0; i < 100; i++) await new Promise(r => setImmediate(r)); };

async function fixture(source, language = 'en') {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  installDialogHarness(dom.window);
  dom.window.Blob = globalThis.Blob; dom.window.AbortController = globalThis.AbortController;
  const timers = [];
  const realSetTimeout = dom.window.setTimeout.bind(dom.window);
  dom.window.setTimeout = (fn, ms, ...args) => { if (ms === 30000) { timers.push(fn); return timers.length; } return realSetTimeout(fn, ms, ...args); };
  dom.window.eval(fs.readFileSync(path.join(__dirname, '..', source), 'utf8'));
  const card = dom.window.document.createElement('ha-config-auditor'); card.setConfig({ title: 'QA' }); dom.window.document.body.append(card);
  const connection = new dom.window.EventTarget(); connection.connected = true;
  const calls = [];
  const hass = { language, connection, user: { id: 'qa-admin', is_admin: true }, states: {}, config: { components: ['ha_config_auditor'], version: '2026.10.0' }, themes: {},
    callWS: async m => {
      if (m.type.startsWith('ha_config_auditor/reports/')) { calls.push(JSON.parse(JSON.stringify(m))); return m.type.endsWith('list') ? { reports: [] } : {}; }
      if (m.type === 'config/auth/list' || m.type === 'config_entries/get' || m.type === 'auth/refresh_tokens') return [];
      if (['ha_config_auditor/audit', 'ha_config_auditor/audit/cached'].includes(m.type)) return { version: '6.2.6', report_source: null, findings: [{ id: 'http_ip_ban', status: 'pass', title: 't', detail: 'd' }] };
      throw Error('Unavailable');
    } };
  card.hass = hass; await flush();
  const q = sel => card.shadowRoot.querySelector(sel);
  return { dom, card, hass, calls, timers, q, cleanup: () => dom.window.close() };
}

for (const source of SOURCES) {
  test(`${source}: a double tap on Save stores one report for the audit`, async () => {
    const f = await fixture(source);
    try {
      f.q('.report-save').click(); f.q('.report-save').click();
      assert.equal(f.card._savedReports.length, 1);
      assert.equal(f.q('.report-save').disabled, true, 'Save is done for this audit');
      f.q('.audit-refresh').click(); await flush();
      assert.equal(f.q('.report-save').disabled, false, 'a new audit can be saved');
    } finally { f.cleanup(); }
  });

  test(`${source}: clearing saved reports can be undone once within 30 seconds`, async () => {
    const f = await fixture(source, 'pl');
    try {
      f.q('.report-save').click();
      const saved = JSON.parse(JSON.stringify(f.card._savedReports.map(r => r.id)));
      const key = f.card._reportsKey();
      f.q('.report-clear').click(); f.q('.report-clear-confirm').click();
      assert.equal(f.card._savedReports.length, 0);
      assert.equal(f.dom.window.localStorage.getItem(key), null);
      const undo = f.q('.report-undo');
      assert.ok(undo, 'Undo is offered');
      assert.match(undo.textContent, /Cofnij \(30 s\)/);
      const before = f.calls.length;
      undo.click(); undo.click();
      assert.deepEqual(JSON.parse(JSON.stringify(f.card._savedReports.map(r => r.id))), saved);
      assert.ok(f.dom.window.localStorage.getItem(key).includes(saved[0]));
      const imports = f.calls.slice(before).filter(c => c.type === 'ha_config_auditor/reports/import');
      assert.equal(imports.length, 1, 'one tap = one request');
      assert.deepEqual(imports[0].reports.map(r => r.id), saved);
      assert.equal(f.q('.report-undo'), null);
      assert.match(f.card.shadowRoot.textContent, /Przywrócono usunięte raporty/);
    } finally { f.cleanup(); }
  });

  test(`${source}: Undo disappears after 30 seconds and the reports stay removed`, async () => {
    const f = await fixture(source);
    try {
      f.q('.report-save').click();
      f.q('.report-clear').click(); f.q('.report-clear-confirm').click();
      assert.ok(f.q('.report-undo'));
      assert.equal(f.timers.length, 1);
      f.timers[0]();
      assert.equal(f.q('.report-undo'), null);
      assert.equal(f.card._savedReports.length, 0);
      assert.match(f.card.shadowRoot.textContent, /Local reports for this account and card were removed/);
    } finally { f.cleanup(); }
  });
}
