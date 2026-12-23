'use strict';
// 6.2.7: with a Polish user every finding title, description and recommendation
// is Polish. The integration's texts come from audit.py, the card's own from
// running its audit until every findings.push() site has been used.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { test } = require('node:test');
const { JSDOM, VirtualConsole } = require('jsdom');

const { supervisorApps } = require('./helpers/supervisor-627.cjs');

const root = path.resolve(__dirname, '..');
const card = fs.readFileSync(path.join(root, 'ha-config-auditor.js'), 'utf8');
const PUSH = /findings(?:\.(?:critical|warning|info|pass)|\[[^\]\n]+\])\.push\(\{/g;
let sites = 0;
const instrumented = card.replace(PUSH, match => `${match} __site: ${++sites},`);

// Measured values of the fixtures: names, versions, addresses, entity IDs.
const DATA = [
  /\b(?:Alpha|Beta|Gamma|Delta|Epsilon|SSH|Samba|HACS|Mosquitto) fixture\b/g,
  /Fixture (?:Name|owner|second)/g,
  /[a-z-]+\.(?:duckdns\.org|example\.test)(?::\d+)?/g,
  /https?:\/\/\S+/g,
  /(?:shell_command)\.[a-z_]+/g,
  /fixture\/[a-z]+/g,
  /configuration\.yaml:\d+ \(password\)/g,
  /ValueError|homeassistant(?![a-z])|(?:\d+\.){3}\d+\/\d+/g,
  /\d+(?:\.\d+)*(?:\/tcp)?/g,
  /vm\b/g,
  /SYS_ADMIN/g,
];
const strip = text => DATA.reduce((rest, pattern) => rest.replace(pattern, ''), text);
// English words that must not survive in a Polish sentence.
const ENGLISH = /(?<![\p{L}_])(?:the|and|are|is|not|with|of|for|be|can|more|none|addons?|you|your|from|this|was|were|have|has|check|enabled|disabled|update|values?|started|stopped)(?![\p{L}_])/iu;

// The text as the card shows it for one finding.
function shown(window, element, id, field, text) {
  const box = window.document.createElement('div');
  const finding = { id, title: '-', desc: '-', fix: '-', [field === 'detail' ? 'desc' : field]: text };
  box.innerHTML = element._renderFinding(finding, 'info');
  const node = box.querySelector({ title: '.finding-title', detail: '.finding-desc', fix: '.finding-fix' }[field]);
  return node.textContent.replace(/^\u{1F4A1} /u, '');
}

function problems(window, element, rows) {
  const out = [];
  for (const { id, field, text } of rows) {
    if (!/[a-z]{2}/i.test(strip(text))) continue; // only measured values
    const polish = shown(window, element, id, field, text);
    // Configuration keys, product names and file names stay as they are.
    const rest = strip(polish)
      .replace(/homeassistant: auth_providers|trusted_networks|allow_bypass_login|trusted_proxies|ip_ban_enabled|login_attempts_threshold|legacy_api_password|secrets\.yaml|!secret|http:|purge_keep_days|configuration\.yaml|allow_anonymous|include\/exclude|X-Forwarded-For|command_line|Home Assistant Cloud|Home Assistant|Nabu Casa|Cloudflare Tunnel|Let's Encrypt|Frigate Privacy/g, '');
    if (polish === text || ENGLISH.test(rest)) out.push(`${id}.${field}: ${text}  =>  ${polish}`);
  }
  return [...new Set(out)];
}

function open() {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  dom.window.eval(instrumented);
  const element = dom.window.document.createElement('ha-config-auditor');
  element.setConfig({});
  dom.window.document.body.append(element);
  return { dom, element };
}

test('every finding of the integration has a Polish text', () => {
  const rows = JSON.parse(execFileSync('python3', [path.join(__dirname, 'helpers/server-finding-texts.py')], { encoding: 'utf8' }));
  assert.ok(rows.length > 60, 'the extractor found the findings');
  const { dom, element } = open();
  try {
    element._hass = { language: 'pl' };
    element._lang = 'pl';
    assert.deepEqual(problems(dom.window, element, rows), []);
  } finally { dom.window.close(); }
});

const addon = (name, extra = {}) => ({ name: `${name} fixture`, slug: name.toLowerCase(), version: '1.0', version_latest: '2.0', state: 'started', update_available: false, ...extra });
const states = (count, extra = {}) => Object.fromEntries([
  ...Array.from({ length: count }, (_, i) => [`shell_command.run_${i}`, {}]),
  ...Array.from({ length: count }, (_, i) => [`automation.a_${i}`, { attributes: { description: 'webhook' } }]),
  ...Array.from({ length: count }, (_, i) => [`script.s_${i}`, {}]),
  ...Array.from({ length: count }, (_, i) => [`camera.c_${i}`, {}]),
  ...Array.from({ length: count }, (_, i) => [`media_player.m_${i}`, {}]),
  ...Array.from({ length: count }, (_, i) => [`person.p_${i}`, {}]),
  ...Array.from({ length: count }, (_, i) => [`sensor.webhook_${i}`, {}]),
  ...Array.from({ length: 11 }, (_, i) => [`sensor.template_${i}`, {}]),
  ['recorder.fixture', {}],
  ['sensor.hacs', { attributes: { custom_repositories: Array.from({ length: count }, () => 'fixture/repo') } }],
  ...Object.entries(extra),
]);

function scenario({ count = 3, days = 60, info, addons = [], users, tokens, backups = [], mqtt, config = {}, supervisor = true, server }) {
  const components = Object.assign(['cors'], { recorder: { purge_keep_days: days } });
  return {
    states: states(count),
    config: { components, ...config },
    ws: async message => {
      const endpoint = message.endpoint || '';
      if (message.type === 'supervisor/api') {
        if (!supervisor) throw new Error('unavailable');
        if (endpoint === '/addons') return supervisorApps(addons, endpoint);
        if (endpoint === '/backups') return { backups };
        if (endpoint.startsWith('/addons/')) {
          const app = supervisorApps(addons, endpoint);
          if (mqtt === 'error' && endpoint.includes('mosquitto')) throw new Error('unavailable');
          return endpoint.includes('mosquitto') ? { ...app, options: mqtt || {} } : app;
        }
        const key = endpoint.split('/')[1];
        if (info?.[key]) return info[key];
        throw new Error('unavailable');
      }
      if (message.type === 'config/auth/list') { if (!users) throw new Error('unavailable'); return users; }
      if (message.type === 'auth/refresh_tokens') { if (tokens === undefined) throw new Error('unavailable'); return Array.from({ length: tokens }, () => ({ type: 'long_lived_access_token' })); }
      if (message.type === 'config_entries/get') return [];
      if (server && message.type === 'ha_config_auditor/audit') throw Object.assign(new Error(server), { code: server });
      throw new Error('unavailable');
    },
  };
}

const person = (name, extra = {}) => ({ id: name, name, is_active: true, ...extra });
const mosquitto = (slug = 'core_mosquitto', extra = {}) => addon('Mosquitto', { slug, ...extra });
const risky = count => Array.from({ length: count }, (_, i) => addon(['Alpha', 'Beta', 'Gamma', 'Delta', 'Epsilon'][i], {
  update_available: true, host_network: true, protected: false, auto_update: false, privileged: ['SYS_ADMIN'],
  network: { '80/tcp': 80, '81/tcp': null }, webui: 'http://[HOST]:80', ingress: false, devices: ['/dev/ttyUSB0'],
}));

const SCENARIOS = [
  scenario({
    info: { host: { chassis: 'vm' }, os: { version: '1.0', version_latest: '2.0', update_available: true },
      supervisor: { version: '1.0', version_latest: '2.0', debug: true, debug_block: true }, core: { version: '1.0', version_latest: '2.0' } },
    addons: [...risky(5), addon('SSH'), addon('Samba'), mosquitto(), addon('HACS', { update_available: true })],
    users: [person('Fixture owner', { is_owner: true, local_only: true }), person('Fixture second', { is_owner: true, local_only: true })],
    tokens: 6, backups: [{ protected: false }, { protected: false }], mqtt: { anonymous: true },
    config: { external_url: 'https://home.duckdns.org:8123', internal_url: 'https://home.example.test' },
  }),
  scenario({
    count: 1, days: 31,
    info: { host: {}, os: { version: '2.0', update_available: false }, supervisor: { version: '2.0', version_latest: '2.0' }, core: { version: '2.0', version_latest: '2.0' } },
    addons: [...risky(1).map(a => ({ ...a, auto_update: true })), addon('HACS'), addon('SSH', { state: 'stopped' }), mosquitto()],
    users: [person('Fixture owner', { local_only: true })], tokens: 1, backups: [{ protected: false }], mqtt: { anonymous: false },
    config: { external_url: 'http://home.example.test' },
  }),
  scenario({
    info: { os: {}, supervisor: { version: '2.0' }, core: { version: '2.0' } },
    addons: [addon('Alpha', { update_available: undefined }), addon('Beta', { auto_update: false }), addon('Gamma', { auto_update: false }), addon('Delta', { auto_update: false }), addon('Epsilon', { auto_update: false }), mosquitto()],
    mqtt: { customize: { active: false } }, config: { external_url: 'https://home.example.test' },
  }),
  scenario({ info: { core: {} }, addons: [addon('Alpha', { update_available: true }), addon('Beta', { update_available: null })], users: [], tokens: 0 }),
  scenario({ info: { core: {} }, addons: [addon('Alpha'), addon('SSH', { state: 'error' })], mqtt: 'error' }),
  scenario({ info: { core: {} }, addons: [mosquitto()], mqtt: 'error', tokens: 2 }),
  scenario({ info: { core: {} }, addons: [mosquitto()], mqtt: { customize: { active: true } } }),
  scenario({ info: { core: {} }, addons: [mosquitto('a0d7_mosquitto')], mqtt: {} }),
  scenario({ supervisor: false }),
  scenario({ supervisor: false, server: 'not_loaded' }),
];

test('every finding of the card has a Polish text', async () => {
  assert.ok(sites > 45, 'the findings were instrumented');
  const { dom, element } = open();
  const seen = new Set(), rows = [];
  try {
    for (const [index, data] of SCENARIOS.entries()) {
      const hass = { language: 'pl', user: { id: 'qa', is_admin: true }, themes: {}, connection: { connected: true }, states: data.states, config: data.config, callWS: data.ws };
      if (index === 0) element.hass = hass; else { element._hass = hass; await element._runAudit(true); }
      for (let i = 0; i < 200 && (element._loading || !element._auditData); i++) await new Promise(r => setImmediate(r));
      assert.equal(element._auditData.error, undefined, `scenario ${index}`);
      for (const finding of Object.values(element._auditData.findings).flat()) {
        seen.add(finding.__site);
        for (const [field, text] of [['title', finding.title], ['detail', finding.desc], ['fix', finding.fix]]) {
          if (text) rows.push({ id: finding.id, field, text });
        }
      }
    }
    const missed = Array.from({ length: sites }, (_, i) => i + 1).filter(site => !seen.has(site));
    assert.deepEqual(missed, [], 'every findings.push() site of the card was exercised');
    assert.deepEqual(rows.filter(row => row.text.includes("''")), [], 'no doubled apostrophes in English');
    assert.deepEqual(problems(dom.window, element, rows), []);
  } finally { dom.window.close(); }
});
