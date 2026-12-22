'use strict';
// 6.2.7: the add-on and user lists have pages; a not-loaded integration is
// named; the small cards have no state background of their own.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM, VirtualConsole } = require('jsdom');

const root = path.resolve(__dirname, '..');
const bundles = ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js'];
const settle = async card => { for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(r => setImmediate(r)); };

const addons = count => Array.from({ length: count }, (_, i) => ({ name: `Addon ${i + 1}`, slug: `a${i + 1}`, version: '1', state: 'started', update_available: false }));
const users = count => Array.from({ length: count }, (_, i) => ({ id: `u${i + 1}`, name: `User ${i + 1}`, is_active: true }));

async function open(bundle, { language = 'en', addonCount = 40, userCount = 23, failServer, narrow = false } = {}) {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  if (narrow) dom.window.ResizeObserver = class { constructor(cb) { this.cb = cb; } observe(target) { this.cb([{ target, contentRect: { width: 320 } }]); } disconnect() {} };
  dom.window.eval(fs.readFileSync(path.join(root, bundle), 'utf8'));
  const card = dom.window.document.createElement('ha-config-auditor');
  card.setConfig({});
  dom.window.document.body.append(card);
  const data = { addons: addons(addonCount), users: users(userCount) };
  const hass = { language, user: { id: 'qa', is_admin: true }, themes: {}, states: {}, config: { components: ['ha_config_auditor'] }, connection: { connected: true },
    callWS: async message => {
      if (message.type === 'supervisor/api' && message.endpoint === '/addons') return { addons: data.addons };
      if (message.type === 'config/auth/list') return data.users;
      if (message.type === 'config_entries/get') return [];
      if (message.type.startsWith('ha_config_auditor/')) {
        if (failServer) throw { code: failServer, message: 'x' };
        return message.type.endsWith('/reports/list') ? { reports: [] } : { findings: [] };
      }
      throw new Error('unavailable');
    } };
  card.hass = hass;
  await settle(card);
  const $ = selector => card.shadowRoot.querySelector(selector);
  const all = selector => [...card.shadowRoot.querySelectorAll(selector)];
  const tab = async name => { $(`button[data-tab="${name}"]`).click(); await settle(card); };
  return { dom, card, hass, data, $, all, tab };
}
const names = view => view.all('.entity-table tbody tr td:first-child').map(cell => cell.textContent);
const info = view => view.$('.pagination-info').textContent;

for (const bundle of bundles) for (const [kind, tabName, label, total] of [['addons', 'addons', 'Addon', 40], ['users', 'users', 'User', 23]]) {
  test(`${bundle}: the ${kind} list is paginated, keyboard usable and keeps its page on refresh`, async () => {
    const view = await open(bundle);
    try {
      await view.tab(tabName);
      assert.equal(names(view).length, 15);
      assert.equal(info(view), `1 / ${Math.ceil(total / 15)} (${total})`);
      const next = () => view.$(`[data-page-kind="${kind}"][data-page-action="next"]`);
      assert.equal(next().tagName, 'BUTTON');
      assert.equal(next().getAttribute('aria-label'), 'Next page');
      next().focus(); next().click();
      assert.equal(names(view)[0], `${label} 16`);
      assert.equal(info(view), `2 / ${Math.ceil(total / 15)} (${total})`);
      assert.equal(view.card.shadowRoot.activeElement, next().disabled ? view.$(`[data-page-action="prev"]`) : next(), 'focus stays on the pager');
      // New data: the same page, the new rows.
      view.data.addons = addons(41); view.data.users = users(24);
      const focused = view.card.shadowRoot.activeElement.dataset.pageAction;
      await view.card._runAudit(false); await settle(view.card);
      assert.equal(info(view), `2 / ${Math.ceil((total + 1) / 15)} (${total + 1})`);
      assert.equal(names(view)[0], `${label} 16`);
      assert.equal(view.card.shadowRoot.activeElement.dataset.pageAction, focused);
      // Fewer rows than the current page: the last page, not an empty one.
      view.data.addons = addons(12); view.data.users = users(12);
      await view.card._runAudit(false); await settle(view.card);
      assert.equal(info(view), '1 / 1 (12)');
      assert.equal(names(view).length, 12);
      const size = view.$('.page-size-select'); size.value = '10'; size.dispatchEvent(new view.dom.window.Event('change'));
      assert.equal(names(view).length, 10);
      assert.equal(view.$('.page-size-select').value, '10');
      // A short list has no pager.
      view.data.addons = addons(10); view.data.users = users(10);
      await view.card._runAudit(false); await settle(view.card);
      assert.equal(view.$('.pagination'), null);
    } finally { view.dom.window.close(); }
  });

  test(`${bundle}: the ${kind} pager works on a narrow card, in Polish, while an audit runs`, async () => {
    const view = await open(bundle, { language: 'pl', narrow: true });
    try {
      await view.tab(tabName);
      assert.equal(view.all('.ht-config-records > details').length, 15);
      assert.equal(view.$('.pagination-btn[data-page-action="next"]').textContent.trim(), 'Dalej ›');
      view.card._loading = true;
      view.$('.pagination-btn[data-page-action="next"]').click();
      view.card._loading = false;
      assert.equal(view.all('.ht-config-records > details summary strong')[0].textContent.startsWith(`${label} 16`), true);
    } finally { view.dom.window.close(); }
  });
}

for (const bundle of bundles) for (const [language, title, notice] of [
  ['en', 'Config Auditor is not loaded', 'Config Auditor is not loaded, so'],
  ['pl', 'Config Auditor nie jest załadowany', 'Config Auditor nie jest załadowany, więc'],
]) {
  test(`${bundle}: a not-loaded integration is named (${language})`, async () => {
    const view = await open(bundle, { language, failServer: 'not_loaded' });
    try {
      await view.card._runAudit(true); await settle(view.card);
      await view.tab('critical');
      assert.ok(view.all('.finding-title').some(node => node.textContent === title), view.all('.finding-title').map(n => n.textContent).join(' | '));
      await view.tab('overview');
      view.$('.report-save').click();
      view.$('.report-clear').click();
      view.$('.report-clear-confirm').click();
      await new Promise(r => setImmediate(r)); await new Promise(r => setImmediate(r));
      assert.match(view.$('#content, .card').parentNode.textContent, new RegExp(notice));
    } finally { view.dom.window.close(); }
  });
}

test('the small cards leave the warn and error background to the layout module', () => {
  for (const bundle of bundles) {
    const source = fs.readFileSync(path.join(root, bundle), 'utf8');
    const small = source.slice(source.indexOf('const CA_SMALL_CSS'), source.indexOf('CA_REPORTS_IMPORTED_PREFIX ='));
    assert.doesNotMatch(small, /data-state=(?:warn|error)/);
    assert.match(source, /\.hat-l\[data-state=warn\]\{--hat-l-tint:/);
  }
});
