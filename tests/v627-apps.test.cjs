'use strict';
// 6.2.7: app (add-on) checks on answers with the real shape of the Supervisor,
// local addresses, system accounts and the reason of a failed integration.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');
const { supervisorApps, LIST } = require('./helpers/supervisor-627.cjs');

const CARD = fs.readFileSync(process.env.CA_CARD || path.resolve(__dirname, '..', 'ha-config-auditor.js'), 'utf8');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const HOST = {
  '/core/info': { version: '2026.12.0', version_latest: '2026.12.0' }, '/host/info': {}, '/backups': { backups: [] },
  '/supervisor/info': { version: '1', version_latest: '1' }, '/os/info': { version: '18.0', version_latest: '18.0', update_available: false },
};

async function open({ apps = [], supervisor = {}, answer, ws = {}, config = {}, language = 'en', expose = '' } = {}) {
  const logs = [], calls = [], virtualConsole = new VirtualConsole();
  for (const level of ['log', 'info', 'debug', 'warn', 'error']) virtualConsole.on(level, (...args) => logs.push(args.map(String).join(' ')));
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole });
  dom.window.ResizeObserver = class { observe() {} disconnect() {} };
  dom.window.eval(expose ? CARD.replace('function caLocalUrl(url) {', `window.__qa = () => ${expose};\nfunction caLocalUrl(url) {`) : CARD);
  const card = dom.window.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor' });
  card.hass = {
    language, themes: {}, states: {}, entities: {}, services: {}, user: { id: 'qa', is_admin: true },
    config: { components: ['hassio'], version: '2026.12.0', external_url: null, internal_url: null, ...config },
    connection: { subscribeEvents: async () => () => {}, addEventListener() {}, removeEventListener() {} },
    callWS: async message => {
      calls.push(message);
      if (message.type === 'supervisor/api') {
        const own = answer?.(message);
        if (own !== undefined) return own;
        const reply = { ...HOST, ...supervisor }[message.endpoint] ?? supervisorApps(apps, message.endpoint);
        if (reply !== undefined) return reply;
      }
      if (Object.hasOwn(ws, message.type)) return ws[message.type];
      if (message.type.startsWith('ha_config_auditor/audit')) return { version: '6.2.7', findings: [] };
      if (['config_entries/get', 'config/auth/list', 'auth/refresh_tokens'].includes(message.type)) return [];
      throw new Error('unavailable');
    },
    callApi: async () => { throw new Error('unavailable'); },
  };
  dom.window.document.body.append(card);
  const start = Date.now();
  while ((card._loading || !card._auditData) && Date.now() - start < 15000) await delay(10);
  assert.ok(card._auditData && !card._auditData.error, 'audit completed');
  return { dom, card, logs, calls };
}
const find = (card, id) => Object.entries(card._auditData.findings).flatMap(([level, rows]) => rows.filter(f => f.id === id).map(f => ({ ...f, level })));
const app = (name, extra = {}) => ({ name, slug: name.toLowerCase().replace(/\W+/g, '_'), version: '1.0', version_latest: '1.0', update_available: false, state: 'started', ...extra });

test('the mocked list has no security field, like the real one', () => {
  for (const key of ['protected', 'auto_update', 'host_network', 'privileged', 'network', 'ports', 'ingress', 'devices', 'options']) assert.ok(!LIST.includes(key), key);
});

test('protection, ports, privileges, ingress and devices are read per app', async () => {
  const { card } = await open({ apps: [
    app('Open', { webui: 'http://[HOST]:8080', protected: false, host_network: true, privileged: ['NET_ADMIN', 'SYS_ADMIN'], network: { '80/tcp': 8080, '81/tcp': null }, devices: ['/dev/ttyUSB0'] }),
    app('Closed', { protected: true, network: { '22/tcp': null }, ingress: true }),
    app('Ingress', { network: { '99/tcp': 99 }, ingress: true }),
    app('Plain'),
  ] });
  const desc = id => find(card, id).map(f => [f.level, f.desc]);
  assert.deepEqual(desc('unprotected_addons'), [['critical', 'Open']]);
  assert.deepEqual(desc('host_network'), [['info', 'Open']]);
  assert.deepEqual(desc('privileged_addons'), [['warning', 'Open: NET_ADMIN, SYS_ADMIN']]);
  assert.deepEqual(desc('port_exposure'), [['info', 'Open: 80/tcp→8080; Ingress: 99/tcp→99']]);
  assert.deepEqual(desc('exposed_addon_ports'), [], 'the same ports are not reported twice');
  assert.deepEqual(desc('non_ingress_addons'), [['info', 'Open']]);
  assert.deepEqual(desc('bt_usb_addons'), [['info', 'Open']]);
  assert.equal(find(card, 'auto_update').length, 1);
  assert.equal(Object.values(card._auditData.findings).flat().some(f => f.resultState === 'not_checked'), false);
  const network = card._renderNetwork(card._auditData);
  assert.match(network, /80\/tcp→8080/);
  assert.doesNotMatch(network, /22\/tcp|81\/tcp/, 'a port that is not open on the host is not listed as exposed');
  const table = card._renderAddonsSection(card._auditData);
  assert.match(table, /✗ Off/); assert.match(table, /✓ On/); assert.doesNotMatch(table, /No data/);
});

test('only apps that could not be read are "not checked", with their number', async () => {
  for (const [language, text] of [['en', /Settings could not be read for 2 of 4 installed/], ['pl', /Nie udało się odczytać ustawień 2 z 4 zainstalowanych/]]) {
    const { card } = await open({ language, apps: ['A', 'B', 'C', 'D'].map(name => app(name)), answer: message => {
      if (['/addons/b/info', '/addons/c/info'].includes(message.endpoint)) throw new Error('unknown_error');
    } });
    const found = find(card, 'unprotected_addons');
    assert.equal(found.length, 1); assert.equal(found[0].resultState, 'not_checked');
    assert.match(card._renderFindings(card._auditData), text);
  }
});

test('one app that does not answer holds up neither the others nor the audit; at most 5 are asked at once', async () => {
  let open_ = 0, most = 0;
  const apps = Array.from({ length: 20 }, (_, i) => app(`App ${i}`, { protected: i !== 19 }));
  const { card, calls } = await open({ apps, answer: message => {
    if (message.endpoint === '/addons/app_0/info') return new Promise(() => {});
    if (!/^\/addons\/.+\/info$/.test(message.endpoint)) return undefined;
    most = Math.max(most, ++open_);
    return delay(5).then(() => { open_--; return supervisorApps(apps, message.endpoint); });
  } });
  assert.ok(most >= 2 && most <= 5, String(most));
  assert.equal(find(card, 'unprotected_addons').find(f => f.level === 'critical').desc, 'App 19');
  assert.match(find(card, 'unprotected_addons').find(f => f.level === 'info').desc, /for 1 of 20/);
  assert.ok(calls.filter(m => /^\/addons\/.+\/info$/.test(m.endpoint)).every(m => m.method === 'get' && m.timeout > 0));
});

test('the options of an app, which hold passwords, are not kept, shown, stored, reported or logged', async () => {
  const canary = 'QA-CANARY-7c1f', { supervisorApps: real } = require('./helpers/supervisor-627.cjs');
  const apps = [app('Mosquitto broker', { slug: 'core_mosquitto', options: { logins: [{ username: canary, password: canary }], customize: { active: false, folder: canary } }, schema: [{ name: canary }], translations: { en: canary }, privileged: ['NET_ADMIN', canary] }),
    app('Broken', { options: { password: canary } })];
  const { dom, card, logs, calls } = await open({ apps, answer: message => {
    if (message.endpoint === '/addons/broken/info') throw new Error(`bad options: ${canary}`);
    return real(apps, message.endpoint);
  } });
  assert.equal(find(card, 'mqtt_anonymous')[0].level, 'pass');
  assert.equal(calls.filter(m => m.endpoint === '/addons/core_mosquitto/info').length, 1, 'read once, also for MQTT');
  for (const id of ['overview', 'critical', 'addons', 'network', 'users']) { card._activeTab = id; card._updateContent(); assert.equal(card.shadowRoot.innerHTML.includes(canary), false, id); }
  card.shadowRoot.querySelector('.report-save')?.click();
  await delay(50);
  assert.equal(JSON.stringify(card._auditData).includes(canary), false);
  assert.equal(JSON.stringify(card._savedReports || []).includes(canary), false);
  assert.equal(JSON.stringify({ ...dom.window.localStorage }).includes(canary), false);
  assert.equal(JSON.stringify(calls).includes(canary), false);
  assert.equal(logs.join('\n').includes(canary), false);
});

test('MQTT: custom configuration and unreadable settings', async () => {
  const mqtt = options => app('Mosquitto broker', { slug: 'core_mosquitto', options });
  const custom = await open({ apps: [mqtt({ customize: { active: true } })] });
  assert.equal(find(custom.card, 'mqtt_anonymous')[0].resultState, 'not_checked');
  const other = await open({ apps: [{ ...mqtt({ anonymous: true }), slug: 'a0d7_mosquitto' }] });
  assert.equal(find(other.card, 'mqtt_anonymous')[0].level, 'critical');
  const failed = await open({ apps: [mqtt({})], answer: message => { if (message.endpoint.endsWith('/info') && message.endpoint.startsWith('/addons/')) throw new Error('x'); } });
  assert.equal(find(failed.card, 'mqtt_config')[0].resultState, 'not_checked');
});

test('Supervised without HA OS: no HA OS finding; an unreadable answer is still "not checked"', async () => {
  const supervised = await open({ supervisor: { '/os/info': { version: null, version_latest: '18.0', update_available: false, board: null } } });
  assert.deepEqual(find(supervised.card, 'os_update'), []);
  for (const os of [{}, { version: 'x', update_available: 'yes' }]) {
    const { card } = await open({ supervisor: { '/os/info': os } });
    assert.equal(find(card, 'os_update')[0].resultState, 'not_checked');
  }
});

test("Home Assistant's system accounts are neither owners nor local-only users", async () => {
  const users = [{ name: 'Anna', is_active: true, is_owner: true }, { name: 'Home Assistant Cloud', is_active: true, is_owner: true, local_only: true, system_generated: true }];
  const { card } = await open({ ws: { 'config/auth/list': users } });
  assert.deepEqual(find(card, 'multi_owner'), []);
  assert.deepEqual(find(card, 'local_only_users'), []);
});

test('SSH that is starting, failed or unknown is not called stopped, and app states are words', async () => {
  const words = { en: { startup: 'starting', stopping: 'stopping', error: 'failed', unknown: 'state not checked' }, pl: { startup: 'uruchamia się', stopping: 'zatrzymuje się', error: 'błąd', unknown: 'nie sprawdzono stanu' } };
  for (const language of ['en', 'pl']) for (const [state, word] of Object.entries(words[language])) {
    const { card } = await open({ language, apps: [app('Terminal & SSH', { slug: 'core_ssh', state, network: { '22/tcp': 22 } }), app('Samba share', { slug: 'core_samba', state })] });
    const [ssh] = find(card, 'ssh_addon');
    assert.doesNotMatch(ssh.title, /but stopped/);
    for (const f of [ssh, find(card, 'risky_services')[0]]) {
      // A state that was not read is neither stopped nor a warning.
      assert.equal(f.level, state === 'unknown' ? 'info' : 'warning'); assert.equal(f.resultState, state === 'unknown' ? 'not_checked' : undefined);
      const html = card._renderFinding(f, 'warning');
      if (f !== ssh || state !== 'unknown') assert.ok(html.includes(`(${word})`), `${language} ${state}: ${html}`);
    }
  }
  const { card } = await open({ apps: [app('Terminal & SSH', { slug: 'core_ssh', state: 'stopped' })] });
  assert.equal(find(card, 'ssh_addon')[0].level, 'info');
});

test('local addresses: the same table as the integration (audit.py)', async () => {
  const table = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures/local-addresses.json'), 'utf8'));
  const { dom } = await open({ expose: 'caLocalUrl' });
  const local = dom.window.__qa();
  assert.deepEqual(table.local.filter(url => !local(url)), []);
  assert.deepEqual(table.public.filter(url => local(url)), []);
});

test('sources of repeated sign-in and reconfiguration are words', async () => {
  const { card } = await open({ language: 'pl', ws: { 'config_entries/get': ['reauth', 'reconfigure'].map((source, i) => ({ domain: 'qa' + i, title: 'Q', source, state: 'loaded' })) } });
  assert.doesNotMatch(card._renderIntegrationsSection(card._auditData), />(reauth|reconfigure)</);
});

test('a failed integration shows its reason without secrets; a loaded one shows none', async () => {
  const secret = 'S3cr3tV4lue';
  const reasons = [
    [`Cannot connect to https://admin:${secret}@nas.local:5000/api?token=${secret}&x=1 now`, /Reason hidden because it may contain a password or key; see the Home Assistant log\./],
    [`Cannot connect to https://admin:${secret}@nas.local:5000/api?sid=${secret}&x=1 now`, /Cannot connect to https:\/\/\*\*\*@nas\.local:5000\/api\?\*\*\* now/],
    [`Login failed: {'username': 'anna', 'password': '${secret} two words'}`, /Reason hidden because it may contain a password or key; see the Home Assistant log\./],
    [`401 for api_key=${secret}, retrying`, /Reason hidden because it may contain a password or key; see the Home Assistant log\./],
    [`Authorization: Bearer ${secret} was refused`, /Reason hidden because it may contain a password or key; see the Home Assistant log\./],
    [`Header Bearer ${secret}`, /Reason hidden because it may contain a password or key; see the Home Assistant log\./],
    [`Key 0a1b2c3d4e5f60718293a4b5${secret} is not valid`, /Reason hidden because it may contain a password or key; see the Home Assistant log\./],
    [`Device 0a1b2c3d4e5f60718293a4b5${secret} is gone`, /Device \*\*\* is gone/],
    ['Status code: 503, message="Service Unavailable", host 192.168.1.20:8080', /Status code: 503, message=&quot;Service Unavailable&quot;, host 192\.168\.1\.20:8080/],
    ['<img src=x onerror=alert(1)>', /&lt;img src=x onerror=alert\(1\)&gt;/],
  ];
  const entries = reasons.map(([reason], i) => ({ entry_id: 'e' + i, domain: 'qa' + i, title: 'Q' + i, source: 'user', state: i % 2 ? 'setup_retry' : 'setup_error', reason }));
  entries.push({ entry_id: 'ok', domain: 'ok', title: 'Fine', source: 'user', state: 'loaded', reason: 'old reason' });
  const { card } = await open({ ws: { 'config_entries/get': entries } });
  const html = card._renderIntegrationsSection(card._auditData);
  assert.equal(html.includes(secret), false);
  assert.equal(html.includes('old reason'), false);
  const shown = [...html.matchAll(/<div class="ca-entry-reason"[^>]*>(.*?)<\/div>/gs)].map(match => match[1]);
  assert.equal(shown.length, reasons.length);
  reasons.forEach(([, pattern], i) => assert.match(shown[i], pattern));
});

test('a reason that names a code that opens something is hidden, other codes are shown (PL and EN)', async () => {
  const hidden = [
    'Bambu LAN access code 12345678 rejected', 'Invalid access_code 12345678', 'accessCode 1234 is wrong', 'Access-Code expired: 1234',
    'Alarm user code 4321 refused', 'Installer code 1590 is locked', 'Wrong OTP 123456', 'TOTP 123456 expired',
    'Błędny kod dostępu 12345678', 'Drukarka odrzuciła kodu dostepu 12345678', 'Zmień kodem dostępu 1234',
    'Rejected lanAccessCode=12345678', 'AccessCodeInvalid 12345678', 'raised UserCodeError: 4321', 'installerCodes=1590 rejected',
    'Setup code 123-45-678 rejected', 'Wrong pairing code 123456', 'Verification codes expired: 123456',
    'setupCode=12345678', 'Bad PairingCode 1234', 'verificationCode 5678 refused', 'pairing_code 1234',
    'Błędny kod parowania 123456', 'Kodem parowania 1234 nie połączono', 'Kod weryfikacyjny 123456 wygasł', 'Brak kodu weryfikacyjnego 1234',
    'one-time code 123456', 'Wrong one time code 1234', 'OneTimeCodeInvalid 123456', 'Kod jednorazowy 1234 wygasł', 'Błędny jednorazowy kod 1234',
    'pinCode=1234', 'PinCode 1234', 'otpCode 123456', 'authCode 1234', 'auth_code=abcd1234', 'securityCode 1234', 'Wrong security code 1234',
    'Activation code 1234', 'AuthCodeExpired 1234', 'Kod PIN 1234', 'Kod aktywacyjny 1234', 'Błędny kod zabezpieczający 1234',
    'lanaccesscode=12345678', 'LANACCESSCODE=1234', 'lanAccessCODE=1234', 'pairing  code 1234', 'HomeKit pairingcode 1234',
    'OAuth code 1234', 'oauthcode=abcd', 'OAuthCodeExpired 1234', 'Wrong confirmation code 1234', 'confirmationCode 1234', 'confirmationcode=1234',
    '2FA code 123456', '2faCode 123456', 'MFA code 123456', 'mfacode=123456', 'Master code 1234', 'masterCode 1234', 'mastercode=1234',
    'Admin code 1234', 'adminCode 1234', 'admincode=1234', 'authentication code 1234', 'accesscodeinvalid=1234', 'AccessCODEInvalid 1234', 'pincodewrong 1234',
    'Błędny kod użytkownika 1234', 'Kodem uzytkownika 1234', 'Kod instalatora 1590', 'Brak kodu instalatora', 'Kod bezpieczeństwa 1234', 'Kody bezpieczenstwa wygasły',
    'Kod autoryzacyjny 1234', 'Kodu autoryzacji 1234 nie przyjęto', 'Kod uwierzytelniający 1234', 'Kodem uwierzytelnienia 1234',
    'Kod potwierdzający 1234', 'Kody potwierdzenia wygasły', 'Kod główny 1234', 'Kodem glownym 1234', 'Kod administratora 1234',
    // Decided: the glued word is hidden in any spelling.
    'Superusercode 1234', 'SuperUserCode 1234',
  ];
  const shown = ['Unsupported access codec', 'Footpath sensor is offline', 'Error code 503 while accessing the device', 'Kod błędu 12, brak dostępu do urządzenia', 'Superuser codes are unknown',
    'Error code 503', 'Hotplug of the adapter failed', 'getUserCodec failed', 'AccessCodec is unsupported', 'Zipcode of the home is missing', 'Device setup failed, pairing mode is off',
    'Wrong alarm code', 'HTTP status code 500', 'exit code 1', 'QR code not found', 'Unknown country code', 'Unicode error', 'The barcode is unreadable',
    'Unknown zip code', 'Unknown postal code', 'Kod błędu 503', 'Nieznany kod pocztowy', 'Sensor runs one time only',
    'authentication failed', 'security update available', 'activation failed', 'Pinecone sensor offline', 'timecode 00:01', 'Opcode 0x12', 'Geocode failed', 'AccessCodecs are unsupported'];
  const entries = [...hidden, ...shown].map((reason, i) => ({ entry_id: 'c' + i, domain: 'qa' + i, title: 'Q' + i, source: 'user', state: 'setup_error', reason }));
  for (const [language, note] of [['en', 'Reason hidden because it may contain a password or key; see the Home Assistant log.'], ['pl', 'Powód ukryty, bo może zawierać hasło lub klucz; zobacz log Home Assistant.']]) {
    const { card } = await open({ language, ws: { 'config_entries/get': entries } });
    const html = card._renderIntegrationsSection(card._auditData);
    const texts = [...html.matchAll(/<div class="ca-entry-reason"[^>]*>(.*?)<\/div>/gs)].map(match => match[1]);
    assert.equal(texts.length, entries.length);
    hidden.forEach((reason, i) => assert.ok(texts[i].includes(note) && !texts[i].includes(reason), `${language}: hidden: ${reason} -> ${texts[i]}`));
    shown.forEach((reason, i) => assert.ok(texts[hidden.length + i].includes(reason), `${language}: shown: ${reason} -> ${texts[hidden.length + i]}`));
  }
});
