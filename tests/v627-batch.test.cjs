'use strict';
// 6.2.7: what could not be read is said, and a Container install or a local
// address raises no false alarm.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');

const CARD = fs.readFileSync(path.resolve(__dirname, '..', 'ha-config-auditor.js'), 'utf8');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const PASS = { version: '6.2.7', findings: [{ id: 'http_ip_ban', status: 'pass', title: 'Failed logins lead to an IP ban', detail: 'd', fix: null }] };

async function open({ config = {}, ws = {}, supervisor = {}, server = PASS, language = 'en', states = {}, entities = {}, card = {}, panel = false } = {}) {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  dom.window.ResizeObserver = class { observe() {} disconnect() {} };
  dom.window.eval(CARD);
  const element = dom.window.document.createElement(panel ? 'ha-config-auditor-panel' : 'ha-config-auditor');
  element.setConfig({ type: 'custom:ha-config-auditor', ...card });
  if (panel) element.panel = { config: {} };
  element.hass = {
    language, themes: {}, states, entities, services: {}, user: { id: 'qa', is_admin: true },
    config: { components: [], version: '2026.12.0', external_url: null, internal_url: null, ...config },
    connection: { subscribeEvents: async () => () => {}, addEventListener() {}, removeEventListener() {} },
    callWS: async message => {
      if (message.type === 'supervisor/api' && Object.hasOwn(supervisor, message.endpoint)) return supervisor[message.endpoint];
      if (Object.hasOwn(ws, message.type)) return ws[message.type];
      if (message.type.startsWith('ha_config_auditor/audit') && server) return server;
      if (['config_entries/get', 'config/auth/list', 'auth/refresh_tokens'].includes(message.type)) return [];
      throw Object.assign(new Error('unavailable'), { code: 'unknown_command' });
    },
    callApi: async () => { throw new Error('unavailable'); },
  };
  dom.window.document.body.append(element);
  for (let i = 0; i < 100 && !card.variant && (element._loading || !element._auditData); i++) await delay(20);
  await delay(20);
  return element;
}
const all = card => Object.values(card._auditData.findings).flat();
const level = (card, id) => Object.keys(card._auditData.findings).find(key => card._auditData.findings[key].some(f => f.id === id));
const status = card => card.shadowRoot.getElementById('audit-status').textContent;

const SUPERVISOR = {
  '/core/info': { version: '2026.12.0', version_latest: '2026.12.0' }, '/host/info': {},
  '/supervisor/info': { version: '1', version_latest: '1' }, '/os/info': { version: '18', version_latest: '18' },
};

test('Container: no HA OS finding, because there is no HA OS', async () => {
  const card = await open();
  assert.equal(all(card).some(f => f.id === 'os_update'), false);
});

test('Supervisor lists that cannot be read are "not checked", and the status line never says plain "No problems found"', async () => {
  for (const [language, pattern] of [['en', /No problems found in the checks that ran; \d+ not checked/], ['pl', /Nie znaleziono problemów w wykonanych kontrolach; nie sprawdzono: \d+/]]) {
    const card = await open({ language, config: { components: ['hassio'] }, supervisor: SUPERVISOR });
    for (const id of ['addon_updates', 'unencrypted_backups']) {
      assert.equal(all(card).find(f => f.id === id)?.resultState, 'not_checked', id);
    }
    assert.ok(card._auditData.notCheckedCount >= 2);
    assert.match(status(card), pattern);
  }
});

test('a Supervisor that answers nothing is "not checked"', async () => {
  const card = await open({ config: { components: ['hassio'] } });
  assert.equal(all(card).find(f => f.id === 'no_supervisor').resultState, 'not_checked');
});

test('without the integration the status line says the server checks were not part of it', async () => {
  const card = await open({ server: null });
  if (!card._auditData.notCheckedCount) assert.match(status(card), /server checks need the Config Auditor integration/);
  else assert.match(status(card), /not checked/);
});

test('add-ons listed without their protection setting are not taken for protected', async () => {
  const card = await open({ config: { components: ['hassio'] }, supervisor: { ...SUPERVISOR, '/addons': { addons: [{ name: 'A', slug: 'a', state: 'started' }] } } });
  assert.equal(all(card).find(f => f.id === 'unprotected_addons')?.resultState, 'not_checked');
});

test('a local HTTP address and a stopped file-sharing app are information, not warnings', async () => {
  const addons = { addons: [{ name: 'Samba share', slug: 'core_samba', state: 'stopped', protected: true }] };
  for (const url of ['http://homeassistant.local:8123', 'http://192.168.0.10:8123']) {
    const card = await open({ config: { components: ['hassio'], external_url: url }, supervisor: { ...SUPERVISOR, '/addons': addons } });
    assert.equal(level(card, 'ssl_external'), 'info', url);
    assert.equal(level(card, 'risky_services'), 'info');
    assert.doesNotMatch(card._renderNetwork(card._auditData), /finding warning/);
  }
  const card = await open({ config: { external_url: 'http://example.org' } });
  assert.equal(level(card, 'ssl_external'), 'warning');
});

test("Home Assistant's system accounts are not counted as users", async () => {
  const card = await open({ ws: { 'config/auth/list': [{ name: 'A', is_active: true }, { name: 'Home Assistant Content', is_active: true, system_generated: true }] } });
  const count = all(card).find(f => f.id === 'user_count');
  assert.equal(count.title, '1 active user');
  assert.equal(count.desc, 'Total registered: 1');
});

test('how an integration was added is said in words', async () => {
  const card = await open({ language: 'pl', ws: { 'config_entries/get': ['import', 'onboarding', 'system'].map((source, i) => ({ domain: 'qa' + i, title: 'Q', source, state: 'loaded' })) } });
  assert.doesNotMatch(card._renderIntegrationsSection(card._auditData), />(import|onboarding|system)</);
});

test('Home Assistant adapter list says which adapter it uses, not that a link is on or off', async () => {
  const card = await open({ language: 'pl', ws: { network: { adapters: [{ name: 'eth0', enabled: true, ipv4: [] }, { name: 'lo', enabled: false, ipv4: [] }] } } });
  const html = card._renderNetwork(card._auditData);
  assert.match(html, /Nieużywany przez Home Assistant/);
  assert.doesNotMatch(html, />Wyłączony</);
});

test('a small card with a disabled "Not checked" sensor does not promise no problems', async () => {
  const entities = {}, states = {};
  for (const [id, key, value] of [['sensor.e', 'fail', '0'], ['sensor.w', 'warning', '0'], ['sensor.t', 'last_audit', '2026-12-23T07:00:00+00:00'], ['binary_sensor.p', 'problem', 'unknown']]) {
    entities[id] = { entity_id: id, platform: 'ha_config_auditor', translation_key: key };
    states[id] = { state: value, attributes: {} };
  }
  const card = await open({ card: { variant: 'tile' }, entities, states, config: { components: ['ha_config_auditor'], state: 'RUNNING' } });
  assert.doesNotMatch(card.shadowRoot.querySelector('.hat-l').textContent, /no problems|checks: OK/i);
});

test('the selected tab is visible and the sidebar panel has margins', async () => {
  const card = await open({ panel: true });
  assert.ok(card.hasAttribute('data-panel'));
  const css = [...card.shadowRoot.querySelectorAll('style')].map(node => node.textContent).join('');
  assert.match(css, /:host\(\[data-panel\]\)\{[^}]*padding:12px/);
  assert.match(css, /\.tabs button\[data-tab\]\.active\{box-shadow:inset 0 -3px 0/);
});
