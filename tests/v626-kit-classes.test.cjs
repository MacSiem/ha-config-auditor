'use strict';
// 6.2.6: the defect classes found by the kit in Device Health and Energy
// Optimizer, checked here before the kit checks Config Auditor.
// - a missing value reads "No data" / "Brak danych", never N/A or unknown;
// - a 12-hour clock shows "9:05 AM", not "09:05 AM";
// - Refresh and the saved-report buttons are styled card controls, and a
//   disabled one looks disabled;
// - a cut-off button/tile name keeps its full text in a title;
// - pagination keeps its arrows and page number on one row on a narrow card
//   and is translated in Polish.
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

function hass(language, extra = {}) {
  return {
    language, themes: {}, states: {}, entities: {}, services: { button: { press: {} } },
    user: { id: 'qa-admin', is_admin: true, is_active: true },
    config: { components: ['http'], version: '2026.12.0' },
    callWS: async msg => {
      if (['ha_config_auditor/audit', 'ha_config_auditor/audit/cached'].includes(msg.type)) return { version: '6.2.6', findings: [] };
      if (msg.type === 'config/auth/list') return [{ id: 'u1', name: 'Missing active', group_ids: [] }];
      if (msg.type === 'config_entries/get') return [{ entry_id: 'i1', title: 'Missing state', domain: 'qa', source: 'user' }, { entry_id: 'i2', title: 'Unknown state', domain: 'qa2', source: 'user', state: 'unknown' }];
      if (msg.type === 'network') return { adapters: [{ name: 'eth0', enabled: true, ipv4: [] }] };
      if (msg.type === 'supervisor/api' && msg.endpoint === '/addons') return { addons: [{ slug: 'qa', name: 'Missing fields', version: '1.0' }] };
      throw Object.assign(new Error('Unavailable in synthetic fixture'), { code: 'unknown_command' });
    },
    callApi: async () => { throw new Error('Unavailable in synthetic fixture'); },
    callService: async () => {},
    connection: { connected: true, subscribeEvents: async () => () => {}, subscribeMessage: async () => () => {} },
    ...extra,
  };
}

async function fullCard(dom, language) {
  const card = dom.window.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor', show_support: false });
  dom.window.document.body.append(card);
  card.hass = hass(language);
  for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(resolve => setTimeout(resolve, 5));
  assert.ok(card._auditData && !card._loading, 'audit settled');
  return card;
}

// Table cells and interface titles: where a value from Home Assistant is shown.
const values = (dom, html) => {
  const doc = new dom.window.DOMParser().parseFromString(`<body>${html}</body>`, 'text/html');
  return Array.from(doc.querySelectorAll('td, .finding-title, .finding-badge, .finding-desc span'), node => node.textContent.trim()).join(' | ');
};

for (const source of SOURCES) {
  for (const language of ['en', 'pl']) {
    test(`${source}: a missing value reads ${language === 'pl' ? 'Brak danych' : 'No data'}, never N/A or unknown (${language})`, async () => {
      const dom = shell(source);
      try {
        const card = await fullCard(dom, language);
        const data = card._auditData;
        const noData = language === 'pl' ? 'Brak danych' : 'No data';
        const tables = {
          addons: values(dom, card._renderAddonsSection(data)),
          integrations: values(dom, card._renderIntegrationsSection(data)),
          users: values(dom, card._renderUsers(data)),
          network: values(dom, card._renderNetwork(data)),
        };
        for (const [name, text] of Object.entries(tables)) {
          assert.doesNotMatch(text, /N\/A|\bunknown\b|\bunavailable\b|Nieznan/, `${name}: no raw missing value`);
        }
        assert.ok((tables.addons.match(new RegExp(noData, 'g')) || []).length >= 4, 'add-on state, protection, auto-update and host network');
        assert.ok((tables.integrations.match(new RegExp(noData, 'g')) || []).length >= 2, 'missing and unknown integration state');
        assert.match(tables.users, new RegExp(noData), 'missing active flag');
        assert.match(tables.network, new RegExp(`eth0 \\(${noData}\\)`), 'adapter without an interface type');
      } finally { dom.window.close(); }
    });
  }

  test(`${source}: the small card shows a 12-hour time without a leading zero`, async () => {
    const dom = shell(source);
    try {
      const now = new Date();
      const at = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), 9, 5)).toISOString();
      const states = {
        'sensor.config_auditor_errors': { state: '0' }, 'sensor.config_auditor_warnings': { state: '1' },
        'sensor.config_auditor_not_checked': { state: '0' }, 'sensor.config_auditor_last_audit': { state: at },
      };
      const cases = [
        ['en', {}, '9:05 AM'],
        ['en', { time_format: '24' }, '09:05'],
        ['pl', {}, '09:05'],
        ['pl', { time_format: '12' }, '9:05 AM'],
      ];
      for (const [language, locale, expected] of cases) {
        const card = dom.window.document.createElement('ha-config-auditor');
        card.setConfig({ type: 'custom:ha-config-auditor', variant: 'tile' });
        card.hass = hass(language, { states, locale: { language, ...locale } });
        dom.window.document.body.append(card);
        await turns();
        const time = card.shadowRoot.querySelector('.hat-l-secondary')?.textContent.replace(/\u202f/g, ' ');
        assert.equal(time, expected, `${language} ${JSON.stringify(locale)}`);
        card.remove();
      }
    } finally { dom.window.close(); }
  });

  test(`${source}: Refresh and saved-report buttons are styled card controls with a visible disabled state`, async () => {
    const dom = shell(source);
    try {
      const card = await fullCard(dom, 'en');
      // jsdom does not expose shadow-root style sheets: parse the card's own CSS in a page.
      const css = Array.from(card.shadowRoot.querySelectorAll('style'), node => node.textContent).join('\n');
      const page = new JSDOM('<!doctype html><html><head></head><body></body></html>').window.document;
      const style = page.createElement('style'); style.textContent = css; page.head.append(style);
      const rules = [];
      const walk = list => { for (const rule of list) { if (rule.selectorText) rules.push(rule); else if (rule.cssRules) walk(rule.cssRules); } };
      walk(style.sheet.cssRules);
      const ruleFor = (selector, property) => rules.filter(rule => rule.selectorText.split(',').map(s => s.trim()).includes(selector)).map(rule => rule.style.getPropertyValue(property)).filter(Boolean).pop();
      const parsed = rules.length > 0;
      assert.ok(parsed, 'card styles parse');
      const check = (selector, property, ...expected) => assert.ok(expected.includes(ruleFor(selector, property)), `${selector} ${property}: ${ruleFor(selector, property)}`);
      for (const selector of ['.audit-refresh', '.report-tools button']) {
        check(selector, 'border-radius', '999px');
        check(selector, 'background', 'var(--bento-card)');
        check(`${selector}:disabled`, 'opacity', '.5', '0.5');
      }
      assert.ok(card.shadowRoot.querySelector('.audit-refresh'), 'Refresh is on the card');
    } finally { dom.window.close(); }
  });

  test(`${source}: a cut-off button or tile name keeps its full text in a title`, async () => {
    const dom = shell(source);
    try {
      const name = 'Configuration audit for the whole house and garden';
      for (const variant of ['button', 'tile']) {
        const card = dom.window.document.createElement('ha-config-auditor');
        card.setConfig({ type: 'custom:ha-config-auditor', variant, title: name });
        card.hass = hass('en');
        dom.window.document.body.append(card);
        await turns();
        const node = card.shadowRoot.querySelector('.hat-l-name');
        assert.ok(node, `${variant}: name rendered`);
        assert.equal(node.getAttribute('title'), name, `${variant}: title holds the full name`);
        card.remove();
      }
    } finally { dom.window.close(); }
  });

  for (const language of ['en', 'pl']) {
    test(`${source}: pagination keeps arrows and page number together and is translated (${language})`, async () => {
      const dom = shell(source);
      try {
        const card = await fullCard(dom, language);
        const html = card._renderPagination('critical', 42);
        const doc = new JSDOM(`<body>${html}</body>`).window.document;
        const nav = doc.querySelector('.pagination > .pagination-nav');
        assert.ok(nav, 'arrows and page number share one row');
        assert.equal(nav.querySelectorAll('.pagination-btn').length, 2);
        assert.ok(nav.querySelector('.pagination-info'));
        assert.equal(doc.querySelector('.pagination > .page-size-select')?.parentElement, doc.querySelector('.pagination'), 'page size may move to the next row');
        const text = doc.body.textContent;
        if (language === 'pl') {
          assert.doesNotMatch(text, /Prev|Next|\/page/);
          assert.match(text, /Wstecz/); assert.match(text, /Dalej/); assert.match(text, /10 na stronę/);
        } else {
          assert.match(text, /Prev/); assert.match(text, /Next/); assert.match(text, /10\/page/);
        }
        for (const button of nav.querySelectorAll('.pagination-btn')) {
          assert.equal(button.getAttribute('type'), 'button');
          assert.ok(button.getAttribute('aria-label'));
        }
        const css = Array.from(card.shadowRoot.querySelectorAll('style'), node => node.textContent).join('\n');
        assert.match(css, /\.pagination\{flex-wrap:wrap/);
        assert.match(css, /\.pagination-nav\{display:flex;flex-wrap:nowrap/);
      } finally { dom.window.close(); }
    });
  }
}
