'use strict';
// 6.2.7: what the third review found. Apps on the host network, SSH without an
// open port, results before slow apps, reasons without secrets, one press = one action.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');
const { supervisorApps } = require('./helpers/supervisor-627.cjs');
const installDialogHarness = require('./helpers/native-dialog.cjs');

const CARD = fs.readFileSync(path.resolve(__dirname, '..', 'ha-config-auditor.js'), 'utf8');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const until = async (check, ms = 4000) => { for (const end = Date.now() + ms; !check() && Date.now() < end;) await delay(10); return check(); };
const HOST = {
  '/core/info': { version: '2026.12.0', version_latest: '2026.12.0' }, '/host/info': {}, '/backups': { backups: [] },
  '/supervisor/info': { version: '1', version_latest: '1' }, '/os/info': { version: '18.0', version_latest: '18.0', update_available: false },
};
const app = (name, extra = {}) => ({ name, slug: name.toLowerCase().replace(/\W+/g, '_'), version: '1.0', version_latest: '1.0', update_available: false, state: 'started', ...extra });

async function open({ apps = [], answer, entries = [], language = 'en', config = {}, card: cardConfig = {}, wait = true, integration = true } = {}) {
  const calls = [], dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  const observers = [];
  dom.window.ResizeObserver = class { constructor(callback) { this.callback = callback; observers.push(this); } observe(target) { this.target = target; } disconnect() { this.target = null; } };
  installDialogHarness(dom.window);
  dom.window.eval(CARD);
  const card = dom.window.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor', ...cardConfig });
  const hass = {
    language, themes: {}, states: {}, entities: {}, services: {}, user: { id: 'qa', is_admin: true },
    config: { components: ['hassio'], version: '2026.12.0', external_url: null, internal_url: null, ...config },
    connection: { connected: true, subscribeEvents: async () => () => {}, addEventListener() {}, removeEventListener() {} },
    callWS: async message => {
      calls.push(message);
      if (message.type === 'supervisor/api') {
        const own = answer?.(message);
        if (own !== undefined) return own;
        const reply = HOST[message.endpoint] ?? supervisorApps(apps, message.endpoint);
        if (reply !== undefined) return reply;
      }
      if (message.type === 'config_entries/get') return entries;
      if (message.type.startsWith('ha_config_auditor/audit') && integration) return { version: '6.2.7', findings: [] };
      if (message.type.startsWith('ha_config_auditor/')) throw Object.assign(new Error('Unknown command.'), { code: 'unknown_command' });
      if (['config/auth/list', 'auth/refresh_tokens'].includes(message.type)) return [];
      throw new Error('unavailable');
    },
    callApi: async () => { throw new Error('unavailable'); },
  };
  card.hass = hass;
  dom.window.document.body.append(card);
  if (wait && cardConfig.variant) assert.ok(await until(() => card.shadowRoot.querySelector('[data-hat-open]')), 'small card');
  else if (wait) assert.ok(await until(() => !card._loading && card._auditData && !card._auditData.error, 15000), 'audit completed');
  return { dom, win: dom.window, card, hass, calls, root: card.shadowRoot, resize: width => { const observer = observers.findLast(o => o.target?.id === 'content'); observer.callback([{ target: observer.target, contentRect: { width } }]); } };
}
const find = (card, id) => Object.entries(card._auditData.findings).flatMap(([level, rows]) => rows.filter(f => f.id === id).map(f => ({ ...f, level })));
const infoReads = (calls, slug) => calls.filter(m => m.endpoint === `/addons/${slug}/info`).length;
const portsTable = async (language, apps) => {
  const { card, win } = await open({ language, apps });
  const box = win.document.createElement('div'); box.innerHTML = card._renderNetwork(card._auditData);
  return { text: box.textContent, rows: [...box.querySelectorAll('tbody tr')].map(row => [...row.cells].map(cell => cell.textContent.trim())), card };
};

test('an app on the host network is listed with "ports unknown", never as "no ports"', async () => {
  for (const [language, unknown, other, none] of [
    ['en', 'uses the host network, ports unknown', 'uses the host network, other ports unknown', 'No apps (add-ons) exposing ports'],
    ['pl', 'używa sieci hosta, porty nieznane', 'używa sieci hosta, pozostałe porty nieznane', 'Brak aplikacji (dodatków) udostępniających porty']]) {
    const { text, rows, card } = await portsTable(language, [app('Samba share', { host_network: true }), app('ESPHome', { host_network: true, network: { '6052/tcp': 6052 } }), app('Plain')]);
    assert.deepEqual(rows.map(row => [row[0], row[2]]), [['Samba share', unknown], ['ESPHome', `6052/tcp→6052 ${other}`]]);
    assert.ok(!text.includes(none));
    assert.match(card._renderFinding(find(card, 'host_network')[0], 'info'), language === 'pl' ? /Supervisor nie podaje portów/ : /Supervisor does not list the ports/);
    const quiet = await open({ language, apps: [app('Plain')] });
    quiet.root.querySelector('.tab-button[data-tab="network"]').click();
    assert.ok(quiet.root.getElementById('content').textContent.includes(none));
  }
});

test('a stopped app exposes no port; the table says when it does', async () => {
  const { rows, card } = await portsTable('pl', [app('Baza', { state: 'stopped', network: { '3306/tcp': 3306 } }), app('Nieznana', { state: 'unknown', network: { '1/tcp': 1 } })]);
  assert.deepEqual(find(card, 'port_exposure'), []); assert.deepEqual(find(card, 'exposed_addon_ports'), []);
  assert.deepEqual(rows.map(row => row[2]), ['3306/tcp→3306 tylko gdy aplikacja działa', '1/tcp→1']);
});

test('Ingress is advised only for apps with a web page', async () => {
  const broker = app('Mosquitto broker', { slug: 'core_mosquitto', network: { '1883/tcp': 1883 } });
  const one = await open({ apps: [broker] });
  assert.deepEqual(find(one.card, 'non_ingress_addons'), []);
  assert.doesNotMatch(find(one.card, 'port_exposure')[0].fix, /Ingress/);
  const two = await open({ apps: [broker, app('Panel', { webui: 'http://[HOST]:80', network: { '80/tcp': 80 } })] });
  assert.equal(find(two.card, 'non_ingress_addons')[0].desc, 'Panel');
  assert.match(find(two.card, 'port_exposure')[0].fix, /Ingress/);
});

test('SSH: a closed port is information, an unread state is not checked, the most open app counts', async () => {
  const ssh = (extra, name = 'Terminal & SSH') => app(name, { slug: name === 'Terminal & SSH' ? 'core_ssh' : 'a0d7_ssh', ...extra });
  const only = async (...apps) => { const { card } = await open({ apps }); const found = find(card, 'ssh_addon'); assert.equal(found.length, 1); return found[0]; };
  const closed = await only(ssh({ network: { '22/tcp': null } }));
  assert.equal(closed.level, 'info'); assert.equal(closed.title, 'SSH app (add-on) without an open port'); assert.equal(closed.resultState, undefined);
  assert.equal((await only(ssh({ network: { '22/tcp': 22 } }))).level, 'warning');
  assert.equal((await only(ssh({ network: { '22/tcp': null }, host_network: true }))).level, 'warning', 'the host network has every port');
  const unknown = await only(ssh({ state: 'unknown', network: { '22/tcp': 22 } }));
  assert.equal(unknown.level, 'info'); assert.equal(unknown.resultState, 'not_checked');
  const both = await only(ssh({ state: 'stopped' }), ssh({ network: { '22/tcp': 2222 } }, 'Advanced SSH'));
  assert.equal(both.level, 'warning'); assert.match(both.desc, /Advanced SSH/);
  const { card } = await open({ apps: [ssh({})], answer: m => { if (m.endpoint === '/addons/core_ssh/info') throw new Error('x'); } });
  assert.equal(find(card, 'ssh_addon')[0].level, 'warning', 'unread settings do not prove a closed port');
});

test('serial ports, full hardware access and Docker control are read; protection decides about the last two', async () => {
  const { card } = await open({ language: 'pl', apps: [app('Zigbee2MQTT', { uart: true }), app('Frigate', { full_access: true, protected: false }), app('Portainer', { docker_api: true, protected: false }), app('Advanced SSH', { docker_api: true, full_access: true, protected: true }), app('Plain')] });
  assert.deepEqual(find(card, 'bt_usb_addons').map(f => [f.level, f.desc]), [['info', 'Zigbee2MQTT']]);
  const rights = find(card, 'privileged_addons');
  assert.equal(rights.length, 1); assert.equal(rights[0].desc, 'Frigate: full_access; Portainer: docker_api');
  assert.match(card._renderFinding(rights[0], 'warning'), /Frigate: pełny dostęp do sprzętu; Portainer: sterowanie Dockerem/);
});

test('a reason that mentions a secret is not shown; others lose addresses with secrets and keep names', async () => {
  const s = 'Lato2024';
  const hidden = [`Invalid API key provided: sk-live-51Hxyz ${s}`, `klucz API ${s}-9988-xyz`, `password for user jan (${s}) is wrong`, `hasło do WiFi: ${s}`, `hasło użytkownika to ${s}`, `${s} to złe hasło`, `Haslo ${s}`, `dwa hasła, ${s}`, `zły sekret ${s}`,
    `Login failed for user anna with password ${s}`, `psk=${s}`, `pass: ${s}`, `{"access_token": "ab ${s}"}`, `client_secret=${s}`, `apiKey ${s}`, `apiKeyId ${s}`, `Bearer ${s}`, `Authorization: Basic ${s}`, `Cookie: a=1; sid=${s}`, `<password>${s}</password>`,
    `PIN ${s}`, 'x '.repeat(1500) + `password ${s}`, 'Invalid credentials', 'http://nas/api?token=' + s];
  const masked = [`rtsp://admin:pa/${s}@192.168.1.4/live`, `rtsp://admin:p@${s}@cam.lan`, `admin:${s}@192.168.1.4 refused`, `http://x/api/webhook/${s}`, `https://hooks.nabu.casa/${s}`, `https://api.telegram.org/bot12345:${s}/getMe`, `http://nas/api?sid=${s}`, `Digest ${s}`];
  const kept = ["KeyError: 'state'", 'Unknown keyboard layout', 'Bypassed by the passive scanner', 'Cannot connect to host my-synology-nas.example.com:5001 ssl:True',
    'Timeout connecting to homeassistant-very-long-hostname-2.local', 'shellyplus1pm-a8032abc1234.local offline', "No module named 'homeassistant.components.very_long_component_name'", 'aiohttp.client_exceptions.ClientConnectorDNSError: x'];
  for (const [language, note] of [['en', 'Reason hidden because it may contain a password or key; see the Home Assistant log.'], ['pl', 'Powód ukryty, bo może zawierać hasło lub klucz; zobacz log Home Assistant.']]) {
    const { card, win } = await open({ language, entries: [...hidden, ...masked, ...kept].map((reason, i) => ({ entry_id: 'e' + i, domain: 'qa' + i, title: 'Q' + i, source: 'user', state: 'setup_error', reason })) });
    const box = win.document.createElement('div'); box.innerHTML = card._renderIntegrationsSection(card._auditData);
    const shown = [...box.querySelectorAll('.ca-entry-reason')].map(node => node.textContent.trim());
    assert.deepEqual(shown.splice(0, hidden.length), hidden.map(() => note));
    assert.deepEqual(shown.splice(0, masked.length).filter(text => text.includes(s) || !text.includes('***')), []);
    assert.deepEqual(shown, kept);
  }
});

test('a local plain HTTP address has the information icon, a public one the warning icon', async () => {
  for (const [url, icon, style] of [['http://192.168.1.10:8123', '\u2139\uFE0F', 'info'], ['http://home.example.org', '\u26A0', 'warning']]) {
    const { card, win } = await open({ config: { external_url: url } });
    const box = win.document.createElement('div'); box.innerHTML = card._renderNetwork(card._auditData);
    const row = [...box.querySelectorAll('.finding')].find(node => node.querySelector('.finding-title')?.textContent === 'External URL configured for HTTP');
    assert.ok(row.classList.contains(style)); assert.equal(row.querySelector('.finding-icon').textContent, icon);
  }
});

test('on a narrow card the heading of an integration has its state alone', async () => {
  const f = await open({ language: 'pl', entries: [{ entry_id: 'e', domain: 'qa', title: 'Q', source: 'user', state: 'setup_error', reason: 'Timeout' }] });
  f.root.querySelector('.tab-button[data-tab="addons"]').click();
  f.resize(330);
  const record = f.root.querySelector('.ht-config-records[data-inventory="integrations"] > details');
  assert.doesNotMatch(record.querySelector('summary').textContent, /Timeout/);
  record.open = true; record.dispatchEvent(new f.win.Event('toggle')); await delay(10);
  assert.match(record.querySelector('dl').textContent, /Timeout/);
});

test('the other results do not wait for the settings of a slow app', async () => {
  let release;
  const f = await open({ language: 'pl', wait: false, apps: [app('Slow', { protected: false }), app('SSH')], answer: m => m.endpoint === '/addons/slow/info' ? new Promise(resolve => { release = () => resolve({ protected: false }); }) : undefined });
  assert.ok(await until(() => f.root.querySelector('[data-apps-reading]')), 'results are on the screen');
  assert.equal(f.card._loading, true);
  assert.match(f.root.querySelector('[data-apps-reading]').textContent, /^Czytam ustawienia aplikacji/);
  assert.deepEqual([...find(f.card, 'ssh_addon'), ...find(f.card, 'unprotected_addons')], [], 'nothing is said about the apps yet');
  assert.match(f.card._renderNetwork(f.card._auditData), /Czytam ustawienia aplikacji/);
  assert.doesNotMatch(f.card._renderAddonsSection(f.card._auditData), /Brak danych/);
  f.root.querySelector('.tab-button[data-tab="network"]').click();
  assert.match(f.root.getElementById('content').textContent, /INFORMACJE O SIECI|Informacje o sieci/i, 'tabs work meanwhile');
  release();
  assert.ok(await until(() => !f.card._loading));
  assert.equal(f.root.querySelector('[data-apps-reading]'), null);
  assert.equal(find(f.card, 'unprotected_addons')[0].level, 'critical');
  for (const endpoint of ['/core/info', '/backups', '/addons', '/addons/ssh/info']) assert.equal(f.calls.filter(m => m.endpoint === endpoint).length, 1, `${endpoint} asked once`);
});

test('without the integration an app that did not answer is asked again only by Refresh', async () => {
  const apps = [app('Broken'), app('Fine')];
  const f = await open({ apps, integration: false, answer: m => { if (m.endpoint === '/addons/broken/info') throw new Error('x'); } });
  assert.equal(infoReads(f.calls, 'broken'), 1);
  await f.card._runAudit(false);
  assert.equal(infoReads(f.calls, 'broken'), 1); assert.equal(infoReads(f.calls, 'fine'), 2);
  assert.equal(find(f.card, 'unprotected_addons').some(row => row.resultState === 'not_checked'), true, 'still said to be unchecked');
  apps[0].state = 'stopped';
  await f.card._runAudit(false);
  assert.equal(infoReads(f.calls, 'broken'), 2, 'a changed app is asked again');
  await f.card._runAudit(true);
  assert.equal(infoReads(f.calls, 'broken'), 3);
});

test('keyboard focus returns to Refresh, unless the user went elsewhere', async () => {
  const f = await open();
  const refresh = () => f.root.querySelector('.audit-refresh');
  // jsdom leaves the focus on a disabled button; a browser takes it away.
  const drop = () => { const other = f.win.document.body.appendChild(f.win.document.createElement('input')); other.focus(); other.remove(); };
  refresh().focus(); refresh().click();
  assert.equal(refresh().disabled, true); drop(); assert.equal(f.root.activeElement, null);
  assert.ok(await until(() => !f.card._loading)); await delay(20);
  assert.equal(f.root.activeElement, refresh());
  refresh().click(); drop();
  const tab = f.root.querySelector('.tab-button'); tab.focus();
  assert.ok(await until(() => !f.card._loading)); await delay(20);
  assert.equal(f.root.activeElement, tab);
});

test('a closed tip hands the focus to the next control', async () => {
  const f = await open();
  const dismiss = f.root.querySelector('.intro-dismiss'); assert.ok(dismiss);
  dismiss.focus(); dismiss.click();
  assert.equal(f.root.querySelector('.intro-dismiss'), null); assert.ok(f.root.activeElement);
});

const press = (win, node, type, init) => { const event = new win[type === 'keydown' ? 'KeyboardEvent' : 'MouseEvent'](type, { bubbles: true, cancelable: true, composed: true, ...init }); node.dispatchEvent(event); return event; };
test('a held Enter presses a button once, on the card and on a small card', async () => {
  for (const [config, selector] of [[{}, '.audit-refresh'], [{ variant: 'tile' }, '[data-hat-open]']]) {
    const f = await open({ card: config }), node = f.root.querySelector(selector);
    for (const key of ['Enter', ' ']) {
      // The small card opens on keydown itself and prevents the click that would follow.
      assert.equal(press(f.win, node, 'keydown', { key }).defaultPrevented, Boolean(config.variant));
      assert.equal(press(f.win, node, 'keydown', { key, repeat: true }).defaultPrevented, true, `${selector} "${key}"`);
    }
  }
});
test('a second tap on the same spot does nothing; a later one and the keyboard do', async () => {
  const f = await open(), audits = () => f.calls.filter(m => m.endpoint === '/addons').length;
  const at = { detail: 1, clientX: 50, clientY: 50 }, refresh = () => f.root.querySelector('.audit-refresh');
  const before = audits();
  press(f.win, refresh(), 'click', at); assert.ok(await until(() => !f.card._loading));
  press(f.win, refresh(), 'click', { ...at, detail: 2 }); await delay(30);
  assert.equal(audits(), before + 1);
  refresh().click(); assert.ok(await until(() => !f.card._loading)); assert.equal(audits(), before + 2, 'keyboard');
  await delay(750);
  press(f.win, refresh(), 'click', at); assert.ok(await until(() => !f.card._loading)); assert.equal(audits(), before + 3, 'a later tap');
});
test('the second tap on a small card does not close the window it opened', async () => {
  const f = await open({ card: { variant: 'tile' } });
  press(f.win, f.root.querySelector('[data-hat-open]'), 'click', { detail: 1, clientX: 300, clientY: 20 });
  assert.ok(f.card._fullDialog, 'window opened');
  const close = f.card._fullDialog.shadowRoot?.querySelector('[data-close]') || f.card._fullDialog.querySelector('[data-close]'); assert.ok(close);
  press(f.win, close, 'click', { detail: 1, clientX: 300, clientY: 20 }); await delay(20);
  assert.ok(f.card._fullDialog.isConnected && f.win.document.querySelector(f.card._fullDialog.localName));
});
test('both URL checks read an address without regard to case', async () => {
  const { card } = await open({ config: { external_url: 'HTTPS://home.example.org' } });
  assert.match(card._renderNetwork(card._auditData), /External URL configured for HTTPS/);
});
test('the state of an app keeps to one line in the lists', async () => {
  const { card, win } = await open({ language: 'pl', apps: [app('Broker', { network: { '1883/tcp': 1883 } })] });
  for (const html of [card._renderAddonsSection(card._auditData), card._renderNetwork(card._auditData)]) {
    const box = win.document.createElement('div'); box.innerHTML = html;
    assert.equal(box.querySelector('.status-dot').parentElement.style.whiteSpace, 'nowrap');
  }
});
test('the sample data of the README images has the shape of the real Supervisor', () => {
  const page = fs.readFileSync(path.resolve(__dirname, '../docs/screenshots/marketing/harness.html'), 'utf8');
  assert.doesNotMatch(page, /host_port|installed: true|ports: \{/);
  assert.match(page, /\/addons\/\$\{a\.slug\}\/info/);
});
