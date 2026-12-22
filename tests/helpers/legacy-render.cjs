'use strict';
// Deterministic render of the card for the "no variant = 6.2 look" golden test.
// The fixture was recorded from the 6.2.0 card (origin/main fc01600) with
// record-legacy-render.cjs; the test renders the current card the same way.
const { JSDOM, VirtualConsole } = require('jsdom');
const hash = text => require('node:crypto').createHash('sha256').update(text).digest('hex');

const NOW = Date.parse('2026-12-06T08:00:00Z');
const SCENARIOS = [
  { name: 'admin-default', config: {} },
  { name: 'admin-options', config: { title: 'Audit <b>x</b>', default_tab: 'tips', show_support: false } },
  { name: 'admin-compact', config: { compact: true } },
  { name: 'admin-storage-unknown', config: { storage_key: 'kitchen', unknown: 'kept' } },
  { name: 'admin-pl-compact', config: { compact: true, title: 'Audyt' }, language: 'pl' },
  { name: 'household', config: {}, admin: false },
];
const SERVER = {
  version: '6.2.0', generated_at: '2026-12-06T07:59:00+00:00',
  findings: [
    { id: 'http_transport', status: 'fail', title: 'External URL uses plain HTTP', detail: 'detail', fix: 'Use HTTPS', category: 'security', evidence: {} },
    { id: 'auth_admin_mfa', status: 'warning', title: 'Administrators without MFA', detail: 'detail', fix: null, category: 'security', evidence: {} },
    { id: 'http_ip_ban', status: 'pass', title: 'IP ban enabled', detail: 'detail', fix: null, category: 'security', evidence: {} },
  ],
  report_source: { confirmed: false, instance: null },
};

async function renderCard(source, scenario, { stripCss = [], restoreCss = css => css } = {}) {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://golden.invalid/', virtualConsole: new VirtualConsole() });
  const win = dom.window;
  const RealDate = win.Date;
  win.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [NOW])); } static now() { return NOW; } };
  win.Math.random = () => 0.5;
  win.ResizeObserver = class { observe() {} disconnect() {} };
  win.crypto.getRandomValues = array => array.fill(7);
  win.eval(source);
  const card = win.document.createElement('ha-config-auditor');
  card.setConfig(JSON.parse(JSON.stringify(scenario.config)));
  win.document.body.append(card);
  const hass = {
    language: scenario.language || 'en', themes: {}, states: {}, entities: {}, services: {},
    user: { id: 'golden-admin', is_admin: scenario.admin !== false },
    config: { components: ['http'], version: '2026.10.1', external_url: null, internal_url: null },
    connection: { connected: true, subscribeEvents: async () => () => {}, addEventListener() {}, removeEventListener() {} },
    callWS: async message => {
      if (['config_entries/get', 'config/auth/list', 'auth/refresh_tokens'].includes(message.type)) return [];
      if (['ha_config_auditor/audit','ha_config_auditor/audit/cached'].includes(message.type)) return JSON.parse(JSON.stringify(SERVER));
      throw new Error('unavailable');
    },
    callApi: async () => { throw new Error('unavailable'); },
  };
  card.hass = hass;
  for (let i = 0; i < 200 && card._loading; i++) await new Promise(resolve => setImmediate(resolve));
  // Style blocks are large and identical across scenarios: keep their hash only.
  // Named CSS additions after 6.2.0 (stripCss) leave the hash of the rest;
  // restoreCss turns named changed rules back into the 6.2.0 ones.
  const html = card.shadowRoot.innerHTML.replace(/<style>([\s\S]*?)<\/style>/g, (_, css) => `<style sha256="${hash(restoreCss(stripCss.reduce((text, extra) => text.split(extra).join(''), css)))}"></style>`);
  const result = { html, grid: card.getGridOptions(), size: card.getCardSize(), compactAttr: card.hasAttribute('data-compact') };
  win.close();
  return result;
}

module.exports = { SCENARIOS, renderCard };
