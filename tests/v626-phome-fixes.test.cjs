'use strict';
// 6.2.6 P-HOME findings on a real Home Assistant:
// 1. The pagination helper was never called by any list (dead since the
//    first version that had it); it is removed and every row stays visible.
// 2. Overview counters: the premium stat-card padding (18px !important) left
//    a narrow counter about 60px for its label, so Polish labels ran past it.
// 3. Small cards count the server checks (audit entities), the full card adds
//    the checks run in the browser: the small card names its scope and the
//    Overview says how many results come from the server checks.
// 4. The full card's tab reads "Add-ons & integrations" like the card editor.
process.env.TZ = 'UTC';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');

const SOURCES = ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js'];
const turns = async (n = 10) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };

function shell(source) {
  const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  dom.window.ResizeObserver = class { observe() {} disconnect() {} };
  dom.window.eval(fs.readFileSync(path.join(__dirname, '..', source), 'utf8'));
  return dom;
}

const SERVER_FINDINGS = [
  { id: 'auth_admin_mfa', status: 'warning', title: 'Administrators without MFA', detail: 'd', fix: null },
  { id: 'trusted_proxies', status: 'warning', title: 'Trusted proxies are broad', detail: 'd', fix: null },
  { id: 'http_ip_ban', status: 'pass', title: 'IP ban enabled', detail: 'd', fix: null },
  { id: 'plaintext_secrets', status: 'skipped', title: 'Secrets not read', detail: 'd', fix: null },
];
const ADDONS = Array.from({ length: 40 }, (_, i) => ({ slug: `qa_${i}`, name: `Add-on ${i}`, version: '1.0', state: 'started', protected: true, auto_update: true, host_network: false }));

function hass(language, extra = {}) {
  return {
    language, themes: {}, states: {}, entities: {}, services: { button: { press: {} } },
    user: { id: 'qa-admin', is_admin: true, is_active: true },
    config: { components: ['http'], version: '2026.12.0' },
    callWS: async msg => {
      if (['ha_config_auditor/audit', 'ha_config_auditor/audit/cached'].includes(msg.type)) return { version: '6.2.6', generated_at: '2026-12-18T08:00:00+00:00', findings: SERVER_FINDINGS, report_source: { confirmed: false, instance: null } };
      if (msg.type === 'config/auth/list') return [
        { id: 'o1', name: 'Owner one', is_owner: true, is_active: true, group_ids: ['system-admin'] },
        { id: 'o2', name: 'Owner two', is_owner: true, is_active: true, group_ids: ['system-admin'] },
      ];
      if (msg.type === 'config_entries/get') return [];
      if (msg.type === 'supervisor/api' && msg.endpoint === '/addons') return { addons: ADDONS };
      throw Object.assign(new Error('Unavailable in synthetic fixture'), { code: 'unknown_command' });
    },
    callApi: async () => { throw new Error('Unavailable in synthetic fixture'); },
    callService: async () => {},
    connection: { connected: true, subscribeEvents: async () => () => {}, subscribeMessage: async () => () => {} },
    ...extra,
  };
}

async function fullCard(dom, language, config = {}) {
  const card = dom.window.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor', show_support: false, ...config });
  dom.window.document.body.append(card);
  card.hass = hass(language);
  for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(resolve => setTimeout(resolve, 5));
  assert.ok(card._auditData && !card._loading, 'audit settled');
  return card;
}

const openTab = async (card, id) => {
  const tab = card.shadowRoot.querySelector(`[role="tab"][data-tab="${id}"]`);
  assert.ok(tab, `tab ${id}`);
  tab.click();
  await turns();
};

for (const source of SOURCES) {
  const text = fs.readFileSync(path.join(__dirname, '..', source), 'utf8');

  test(`${source}: 1. no pagination code; every add-on row is shown on every tab`, async () => {
    assert.doesNotMatch(text, /_renderPagination|_paginateItems|_setupPaginationListeners|_currentPage|_pageSize|class="pagination/);
    const dom = shell(source);
    try {
      const card = await fullCard(dom, 'en');
      for (const id of ['overview', 'critical', 'addons', 'network', 'users', 'tips']) {
        await openTab(card, id);
        assert.equal(card.shadowRoot.querySelector('.pagination, .page-size-select, .pagination-btn'), null, `${id}: no pagination row`);
      }
      await openTab(card, 'addons');
      assert.equal(card.shadowRoot.querySelectorAll('[data-config-inventory="addons"] tbody tr').length, ADDONS.length, 'all 40 add-ons listed');
    } finally { dom.window.close(); }
  });

  test(`${source}: 2. Overview counters give their label the box width (no 18px padding), and a long label wraps`, async () => {
    const dom = shell(source);
    try {
      const card = await fullCard(dom, 'pl');
      // jsdom does not lay out: check the cascade of the card's own CSS.
      const css = Array.from(card.shadowRoot.querySelectorAll('style'), node => node.textContent).join('\n');
      const page = new JSDOM('<!doctype html><html><head></head><body></body></html>').window.document;
      const style = page.createElement('style'); style.textContent = css; page.head.append(style);
      const rules = [];
      const walk = list => { for (const rule of list) { if (rule.selectorText && !rule.parentRule?.media) rules.push(rule); else if (rule.cssRules && !rule.media) walk(rule.cssRules); } };
      walk(style.sheet.cssRules);
      const decl = (selector, property) => rules.filter(rule => rule.selectorText.split(',').map(s => s.trim()).includes(selector))
        .map(rule => ({ value: rule.style.getPropertyValue(property), important: rule.style.getPropertyPriority(property) === 'important' }))
        .filter(d => d.value);
      const generic = decl('.stat-card', 'padding').filter(d => d.important);
      assert.ok(generic.some(d => d.value === '18px'), 'the premium sheet forces 18px with !important');
      const counter = decl('.summary-grid .stat-card', 'padding').filter(d => d.important).pop();
      assert.ok(counter, 'the counter padding is !important so it wins over the premium 18px');
      const inline = Math.max(...counter.value.split(/\s+/).map(v => parseFloat(v)).slice(1, 2).concat(parseFloat(counter.value)));
      assert.ok(inline <= 8, `counter inline padding ${counter.value}`);
      assert.equal(decl('.summary-grid .stat-label', 'overflow-wrap').pop()?.value, 'break-word', 'a label longer than its box wraps instead of overflowing');
      const labels = Array.from(card.shadowRoot.querySelectorAll('.summary-grid .stat-label'), node => node.textContent);
      for (const label of ['Niezaliczone', 'Ostrzeżenia', 'Nie sprawdzono']) assert.ok(labels.includes(label), label);
    } finally { dom.window.close(); }
  });

  for (const language of ['en', 'pl']) {
    test(`${source}: 3. small card and Overview name their scope and agree on the server counts (${language})`, async () => {
      const dom = shell(source);
      try {
        const card = await fullCard(dom, language);
        const data = card._auditData;
        const serverWarnings = data.findings.warning.filter(f => f.id.startsWith('server_')).length;
        assert.equal(serverWarnings, 2);
        assert.ok(data.findings.warning.length > serverWarnings, 'the full card adds browser-side warnings');
        await openTab(card, 'overview');
        const note = card.shadowRoot.querySelector('[data-server-scope]');
        assert.ok(note, 'Overview names the server-check counts');
        const pl = language === 'pl';
        assert.match(note.textContent, pl ? /Kontrole serwera .*0 błędów, 2 ostrzeżenia, 1 niesprawdzona/ : /Server checks .*0 errors, 2 warnings, 1 not checked/);
        const counter = Array.from(card.shadowRoot.querySelectorAll('.summary-grid .stat-card')).find(node => /Warnings|Ostrzeżenia/.test(node.textContent));
        assert.equal(Number(counter.querySelector('.stat-value').textContent.trim()), data.findings.warning.length, 'the Overview counter is all warnings');

        const states = {
          'sensor.config_auditor_errors': { state: '0' }, 'sensor.config_auditor_warnings': { state: String(serverWarnings) },
          'sensor.config_auditor_not_checked': { state: '1' }, 'sensor.config_auditor_last_audit': { state: '2026-12-18T08:00:00+00:00' },
        };
        for (const variant of ['button', 'tile', 'compact']) {
          const small = dom.window.document.createElement('ha-config-auditor');
          small.setConfig({ type: 'custom:ha-config-auditor', variant });
          small.hass = hass(language, { states });
          dom.window.document.body.append(small);
          await turns();
          const value = small.shadowRoot.querySelector('.hat-l-value')?.textContent;
          assert.equal(value, pl ? 'Serwer: 2 ostrzeżenia' : 'Server: 2 warnings', `${variant} value names the server scope`);
          small.remove();
        }
      } finally { dom.window.close(); }
    });
  }

  for (const [language, name] of [['en', 'Add-ons & integrations'], ['pl', 'Dodatki i integracje']]) {
    test(`${source}: 4. the card tab and the editor share the name "${name}" (${language})`, async () => {
      const dom = shell(source);
      try {
        const card = await fullCard(dom, language);
        const tab = card.shadowRoot.querySelector('[role="tab"][data-tab="addons"]');
        assert.equal(tab.textContent.trim(), name);
        card._updateLocale();
        assert.equal(card.shadowRoot.querySelector('[role="tab"][data-tab="addons"]').textContent.trim(), name, 'after a language update');
        const editor = dom.window.document.createElement('ha-config-auditor-editor');
        editor.setConfig({ type: 'custom:ha-config-auditor', variant: 'full' });
        dom.window.document.body.append(editor);
        editor.hass = { language };
        const schema = JSON.stringify(editor.shadowRoot.querySelector('ha-form').schema);
        const option = JSON.parse(schema.match(/\{"value":"addons","label":"[^"]*"\}/)[0]);
        assert.equal(option.label, name, 'editor option');
        assert.doesNotMatch(text, /Addons & Integrations/);
      } finally { dom.window.close(); }
    });
  }
}
