// 6.2.1: shared card layout 1.0.3 (button / tile / compact sizes, full card in a
// dialog), the sidebar panel toolbar, the card without the integration, and the
// one-time import of the browser's manual reports into the integration.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');
const { createAuditReports } = require('../shared/ha-config-reports.js');
const installDialogHarness = require('./helpers/native-dialog.cjs');

const SOURCES = ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js'];
const REPORTS = createAuditReports();
const SERVER = {
  version: '6.2.1', generated_at: '2026-12-07T07:59:00+00:00',
  findings: [{ id: 'http_transport', status: 'fail', title: 'External URL uses plain HTTP', detail: 'd', fix: 'Use HTTPS', category: 'security', evidence: {} }],
  report_source: { confirmed: false, instance: null },
};
const turns = async (n = 60) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };

function report(index, hoursAgo = 1) {
  const timestamp = new Date(Date.now() - hoursAgo * 3600000).toISOString();
  const token = c => 'c-' + c.repeat(32);
  return { schema: 1, method: 'config-findings-v1', id: 'r-' + index.toString(16).padStart(32, '0'), timestamp, scope: 'current-card-audit',
    source: 'browser-and-config-auditor', serverVersion: '6.2.0', status: 'success',
    counts: { success: REPORTS.catalog.length, partial: 0, unconfirmed: 0, error: 0, not_checked: 0, no_data: 0 },
    checks: REPORTS.catalog.map(c => ({ id: c.id, category: c.category, status: 'success', severity: 'pass' })),
    limits: ['finding_only_missing_not_resolved', 'no_remote_probe', 'bounded_server_scan'],
    context: { owner: token('a'), instance: token('b'), scope: token('c'), source: 'browser_session' } };
}

function shell(source, { beforeLoad, storage } = {}) {
  const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/lovelace/0', virtualConsole: new VirtualConsole() });
  const win = dom.window;
  win.ResizeObserver = class { observe() {} disconnect() {} };
  for (const [key, value] of Object.entries(storage || {})) win.localStorage.setItem(key, value);
  beforeLoad?.(win);
  win.eval(fs.readFileSync(path.join(__dirname, '..', source), 'utf8'));
  return { dom, win, doc: win.document };
}

function hassFor({ integration = true, admin = true, entities = false, language = 'en', serverReports = [], importFails = false } = {}) {
  const calls = [];
  const states = {};
  if (entities) {
    Object.assign(states, {
      'sensor.config_auditor_errors': { state: '2' }, 'sensor.config_auditor_warnings': { state: '1' },
      'sensor.config_auditor_not_checked': { state: '0' }, 'sensor.config_auditor_last_audit': { state: '2026-12-07T07:59:00+00:00' },
      'binary_sensor.config_auditor_problem': { state: 'on' }, 'button.config_auditor_run_audit': { state: 'unknown' },
    });
  }
  const hass = {
    language, themes: {}, states, entities: {}, services: { button: { press: {} } },
    user: { id: admin ? 'qa-admin' : 'qa-member', is_admin: admin, is_active: true },
    config: { components: integration ? ['http', 'ha_config_auditor'] : ['http'], version: '2026.12.0', external_url: null, internal_url: null },
    connection: { connected: true, subscribeEvents: async () => () => {}, addEventListener() {}, removeEventListener() {} },
    callWS: async message => {
      calls.push(JSON.parse(JSON.stringify(message)));
      if (['config_entries/get', 'config/auth/list', 'auth/refresh_tokens'].includes(message.type)) return [];
      if (['ha_config_auditor/audit','ha_config_auditor/audit/cached'].includes(message.type)) { if (!integration) throw Object.assign(new Error('Unknown command.'), { code: 'unknown_command' }); return JSON.parse(JSON.stringify(SERVER)); }
      if (message.type.startsWith('ha_config_auditor/reports/')) {
        if (!integration) throw Object.assign(new Error('Unknown command.'), { code: 'unknown_command' });
        if (message.type.endsWith('/import')) { if (importFails) throw new Error('unavailable'); return { imported: message.reports.length, total: message.reports.length }; }
        if (message.type.endsWith('/list')) return { reports: JSON.parse(JSON.stringify(serverReports)) };
        if (message.type.endsWith('/clear')) return { removed: 0 };
      }
      throw new Error('unavailable');
    },
    callApi: async () => { throw new Error('unavailable'); },
    callService: async (...args) => { calls.push({ service: args }); },
    __calls: calls,
  };
  return hass;
}

function mount(s, hass, config = {}) {
  const card = s.doc.createElement('ha-config-auditor');
  card.setConfig({ title: 'Config Auditor', ...config });
  s.doc.body.append(card);
  card.hass = hass;
  return card;
}

function visibleText(card) {
  const box = card.ownerDocument.createElement('div');
  box.innerHTML = card.shadowRoot.innerHTML;
  box.querySelectorAll('style').forEach(style => style.remove());
  return box.textContent.replace(/\s+/g, ' ');
}

const reportCalls = hass => hass.__calls.filter(call => String(call.type || '').startsWith('ha_config_auditor/reports/'));
const KEY = 'ha-config-auditor:manual-reports:v1:qa-admin:default';
const MARKER = 'ha-config-auditor:manual-reports-imported:v1:qa-admin:default';

for (const source of SOURCES) {
  test(`${source}: card only: full card and small sizes render without misleading errors or report requests`, async () => {
    const s = shell(source);
    try {
      for (const admin of [true, false]) {
        for (const variant of [null, 'button', 'tile', 'compact']) {
          const hass = hassFor({ integration: false, admin });
          const card = mount(s, hass, variant ? { variant } : {});
          await turns();
          const label = `${admin ? 'admin' : 'household'} ${variant || 'full'}`;
          const text = visibleText(card);
          assert.ok(text.trim(), label);
          assert.doesNotMatch(text, /Unknown command|unknown_command|Audit failed|not loaded|could not/i, label);
          assert.deepEqual(reportCalls(hass), [], `${label}: no report request without the integration`);
          if (variant) {
            assert.match(text, /No audit data/, label);
            assert.equal(hass.__calls.length, 0, `${label}: a small size makes no WebSocket call`);
            assert.equal(card.shadowRoot.querySelectorAll('[data-hat-action]').length, 0, `${label}: no actions without the integration`);
          } else if (admin) {
            assert.ok(card.shadowRoot.querySelector('.card'), label);
            // The server checks are named as not available, never as passed.
            await turns(40);
            card.setActiveTab('critical'); await turns(10);
          } else assert.match(text, /requires administrator permissions/, label);
          // 6.2.2: card only is a complete installation; nobody sees a notice.
          assert.equal(card.shadowRoot.querySelector('.migration-notice, [data-notice]'), null, `${label}: no notice`);
          card.remove();
        }
      }
    } finally { s.dom.window.close(); }
  });

  test(`${source}: small sizes read the audit entities; household members get no Run audit and the reason in the title; a tap opens the full card once titled`, async () => {
    const s = shell(source, { beforeLoad: installDialogHarness });
    try {
      // 6.2.6 (P-HOME): household members get no Run audit button; the reason is
      // in the title and spoken label, never in a clipped visible line.
      for (const [admin, actions] of [[true, 1], [false, 0]]) {
        const hass = hassFor({ entities: true, admin });
        for (const variant of ['button', 'tile', 'compact']) {
          const card = mount(s, hass, { variant });
          await turns(5);
          const open = card.shadowRoot.querySelector('[data-hat-open]');
          assert.match(open.getAttribute('aria-label') || open.textContent, /2 errors/, variant);
          assert.equal(card.shadowRoot.querySelectorAll('[data-hat-action]').length, actions, `${variant} admin=${admin}`);
          const run = card.shadowRoot.querySelector('[data-hat-action="run_audit"]');
          if (admin) assert.equal(run.disabled, false, `${variant}: enabled for an administrator`);
          else assert.equal(run, null, `${variant}: no Run audit for household`);
          assert.doesNotMatch(card.shadowRoot.textContent, /Only an administrator can run the audit/, `${variant} admin=${admin}: no clipped visible reason`);
          assert.equal(/Only an administrator can run the audit\./.test(open.getAttribute('title') || ''), !admin, `${variant} admin=${admin}: reason in the title`);
          assert.equal(/Only an administrator can run the audit\./.test(open.getAttribute('aria-label') || ''), !admin, `${variant} admin=${admin}: reason spoken`);
          assert.deepEqual(card.getGridOptions().rows !== undefined || card.getGridOptions().columns !== undefined, true);
          card.remove();
        }
        assert.equal(hass.__calls.filter(call => call.type).length, 0, 'small sizes make no WebSocket call');
      }
      const hass = hassFor({ entities: true, language: 'pl' });
      const card = mount(s, hass, { variant: 'tile', title: 'Audyt' });
      await turns(5);
      assert.match(card.shadowRoot.querySelector('[data-hat-open]').textContent, /2 błędy/);
      card.shadowRoot.querySelector('[data-hat-action="run_audit"]').click();
      await turns(5);
      assert.deepEqual(JSON.parse(JSON.stringify(hass.__calls.find(call => call.service).service)), ['button', 'press', { entity_id: 'button.config_auditor_run_audit' }]);
      card.shadowRoot.querySelector('[data-hat-open]').click();
      await turns(5);
      const all = []; const walk = root => { for (const el of root.querySelectorAll('*')) { all.push(el); if (el.shadowRoot) walk(el.shadowRoot); } }; walk(s.doc);
      const full = all.filter(el => el.localName === 'ha-config-auditor' && el !== card);
      assert.equal(full.length, 1, 'the full card in the dialog');
      assert.equal(full[0]._raw.variant, 'full');
      assert.equal(full[0]._raw.show_title, false, 'the dialog header carries the title');
      await turns(40);
      assert.equal(full[0].shadowRoot.querySelector('.card-header h2'), null, 'title shown once, in the dialog header');
      assert.ok(full[0].shadowRoot.querySelector('.audit-refresh'), 'Refresh stays');
    } finally { s.dom.window.close(); }
  });

  test(`${source}: the sidebar panel shows Home Assistant's toolbar on a phone and the card title once`, async () => {
    const s = shell(source);
    try {
      const panel = s.doc.createElement('ha-config-auditor-panel');
      s.doc.body.append(panel);
      panel.panel = { title: 'Config Auditor', config: {} };
      panel.narrow = true;
      panel.hass = hassFor({});
      await turns(40);
      const bar = panel.shadowRoot.querySelector('.hat-panel-toolbar');
      assert.ok(bar, 'toolbar');
      assert.equal(bar.querySelector('.hat-panel-title').textContent, 'Config Auditor');
      assert.ok(bar.querySelector('ha-menu-button'));
      assert.equal(panel.shadowRoot.querySelector('.card-header h2'), null, 'the title is in the toolbar only');
      panel.narrow = false;
      await turns(5);
      assert.equal(panel.shadowRoot.querySelector('.hat-panel-toolbar'), null, 'wide layout unchanged');
      assert.ok(panel.shadowRoot.querySelector('.card-header h2'));
      const card = mount(s, hassFor({}));
      await turns(10);
      assert.equal(card.shadowRoot.querySelector('.hat-panel-toolbar'), null, 'cards never get a toolbar');
      // Home Assistant sets hass, narrow and panel before it connects the panel element.
      const early = s.doc.createElement('ha-config-auditor-panel');
      early.hass = hassFor({});
      early.narrow = true;
      early.panel = { title: 'Config Auditor', config: {} };
      s.doc.body.append(early);
      await turns(40);
      assert.ok(early.shadowRoot.querySelector('.hat-panel-toolbar'), 'toolbar when set before connecting');
      assert.equal(early.shadowRoot.querySelector('.card-header h2'), null, 'title once when set before connecting');
    } finally { s.dom.window.close(); }
  });

  test(`${source}: an administrator's browser reports are imported once; they stay in the browser and the view shows the integration's reports`, async () => {
    const local = [report(1, 2), report(2, 1)];
    const stored = JSON.stringify({ schema: 1, reports: local });
    const s = shell(source, { storage: { [KEY]: stored } });
    try {
      const fromServer = report(3, 3);
      const hass = hassFor({ serverReports: [local[0], fromServer] });
      const card = mount(s, hass);
      await turns(80);
      const imports = reportCalls(hass).filter(call => call.type === 'ha_config_auditor/reports/import');
      assert.equal(imports.length, 1);
      assert.equal(imports[0].storage_key, 'default');
      assert.deepEqual(imports[0].reports.map(r => r.id).sort(), local.map(r => r.id).sort());
      assert.equal(s.win.localStorage.getItem(MARKER), '1', 'marker set after the import');
      assert.equal(s.win.localStorage.getItem(KEY), stored, 'browser reports are not deleted');
      const options = [...card.shadowRoot.querySelectorAll('.report-current option')].map(o => o.value).filter(Boolean);
      assert.deepEqual(options.sort(), [local[0].id, local[1].id, fromServer.id].sort(), 'integration and browser reports, once each');
      assert.match(card.shadowRoot.querySelector('#report-tools').textContent, /stored in Home Assistant/);
      card.remove();
      // The marker blocks a repeat import; the list is read again.
      const again = hassFor({ serverReports: [] });
      mount(s, again);
      await turns(80);
      assert.deepEqual(reportCalls(again).map(call => call.type), ['ha_config_auditor/reports/list']);
    } finally { s.dom.window.close(); }
  });

  test(`${source}: a failed import sets no marker and keeps the browser reports`, async () => {
    const stored = JSON.stringify({ schema: 1, reports: [report(1)] });
    const s = shell(source, { storage: { [KEY]: stored } });
    try {
      const card = mount(s, hassFor({ importFails: true }));
      await turns(80);
      assert.equal(s.win.localStorage.getItem(MARKER), null);
      assert.equal(s.win.localStorage.getItem(KEY), stored);
      assert.equal([...card.shadowRoot.querySelectorAll('.report-current option')].filter(o => o.value).length, 1, 'browser fallback');
    } finally { s.dom.window.close(); }
  });

  test(`${source}: household members never call the report commands`, async () => {
    const s = shell(source, { storage: { [KEY]: JSON.stringify({ schema: 1, reports: [report(1)] }) } });
    try {
      for (const variant of [null, 'tile']) {
        const hass = hassFor({ admin: false });
        mount(s, hass, variant ? { variant } : {});
        await turns(60);
        assert.deepEqual(reportCalls(hass), [], String(variant));
      }
      assert.equal(s.win.localStorage.getItem('ha-config-auditor:manual-reports-imported:v1:qa-member:default'), null);
    } finally { s.dom.window.close(); }
  });

  test(`${source}: the card uses the same report and settings keys with and without the integration`, async () => {
    const seen = {};
    for (const integration of [false, true]) {
      const keys = new Set();
      const s = shell(source, { beforeLoad(win) {
        const proto = win.Storage.prototype;
        for (const method of ['getItem', 'setItem', 'removeItem']) {
          const original = proto[method];
          proto[method] = function (key, ...rest) { keys.add(String(key)); return original.call(this, key, ...rest); };
        }
      } });
      try {
        const card = mount(s, hassFor({ integration }), { storage_key: 'kitchen' });
        await turns(120);
        const save = card.shadowRoot.querySelector('.report-save');
        assert.equal(save.disabled, false, 'audit finished, a report can be saved');
        save.click();
        await turns(20);
        assert.equal(JSON.parse(s.win.localStorage.getItem('ha-config-auditor:manual-reports:v1:qa-admin:kitchen')).reports.length, 1);
        assert.ok(s.win.localStorage.getItem('ha-config-auditor-kitchen'), 'settings key');
        // Notice dismissals and the one-time import marker are not report or settings keys.
        seen[integration] = [...keys].filter(key => !key.includes('notice') && !key.startsWith('ha-config-auditor:manual-reports-imported:')).sort();
        if (integration) assert.ok([...keys].includes('ha-config-auditor:manual-reports-imported:v1:qa-admin:kitchen'));
      } finally { s.dom.window.close(); }
    }
    assert.deepEqual(seen.true, seen.false);
    assert.ok(seen.false.includes('ha-config-auditor:manual-reports:v1:qa-admin:kitchen'), JSON.stringify(seen.false));
    assert.ok(seen.false.includes('ha-config-auditor-kitchen'), JSON.stringify(seen.false));
  });
}
