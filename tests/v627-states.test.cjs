'use strict';
// 6.2.7: what the card says when the integration is starting, not loaded,
// disabled, gone or silent; reports kept only in this browser; a failed Run
// audit; restart and reload; names in the comparison; long lists.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM, VirtualConsole } = require('jsdom');

const root = path.resolve(__dirname, '..');
const SOURCE = fs.readFileSync(process.env.CA_CARD || path.join(root, 'ha-config-auditor.js'), 'utf8');
const DOMAIN = 'ha_config_auditor';
const turns = async (n = 12) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };
const KEYS = { errors: ['sensor', 'fail'], warnings: ['sensor', 'warning'], not_checked: ['sensor', 'skipped'], last_audit: ['sensor', 'last_audit'], run_audit: ['button', 'run_audit'] };
const own = Object.fromEntries(Object.entries(KEYS).map(([object, [domain, key]]) => [`${domain}.config_auditor_${object}`, { entity_id: `${domain}.config_auditor_${object}`, platform: DOMAIN, translation_key: key }]));
const other = { 'light.lamp': { entity_id: 'light.lamp', platform: 'demo' } };
const states = value => Object.fromEntries(Object.keys(own).map(id => [id, value === null ? { state: 'unavailable', attributes: { restored: true } } : { state: id.endsWith('last_audit') ? value : '0', attributes: {} }]));
const error = code => Object.assign(new Error('raw english error'), { code });

function shell(before = '') {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  dom.window.ResizeObserver = class { observe() {} disconnect() {} };
  if (before) dom.window.eval(before);
  dom.window.eval(SOURCE);
  return dom;
}
// entry: null = no config entry, otherwise its fields; answers: per message type.
function home({ language = 'en', admin = true, entry = { state: 'loaded' }, entities = own, live = '2026-12-23T07:00:00+00:00', state = 'RUNNING', component = true, answers = {} } = {}) {
  const calls = [];
  const hass = { language, themes: {}, entities: { ...other, ...entities }, services: { button: { press: {} } }, states: { 'light.lamp': { state: 'on', attributes: {} }, ...(entities === own ? states(live) : {}) },
    user: { id: 'qa', is_admin: admin, is_active: true }, config: { components: ['http', ...(component ? [DOMAIN] : [])], state },
    connection: { connected: true, addEventListener() {}, removeEventListener() {} },
    callWS: async message => {
      calls.push(message);
      const answer = answers[message.type];
      if (answer) return typeof answer === 'function' ? answer(message) : answer;
      if (message.type === 'config_entries/get') return entry ? [{ domain: DOMAIN, disabled_by: null, source: 'user', ...entry }] : [];
      if (message.type.endsWith('/audit') || message.type.endsWith('/audit/cached')) return { version: '6.2.7', generated_at: '2026-12-23T07:00:00+00:00', findings: [], report_source: { confirmed: false } };
      if (message.type.endsWith('/reports/list')) return { reports: [] };
      if (message.type.startsWith(DOMAIN)) return {};
      throw error('unknown_command');
    } };
  return { hass, calls };
}
async function mount(dom, hass, config = {}) {
  const card = dom.window.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor', show_support: false, ...config });
  card.hass = hass;
  dom.window.document.body.append(card);
  card.hass = hass;
  for (let i = 0; i < 100 && card._loading && !config.variant && hass.user.is_admin; i++) await turns(3);
  await turns();
  return card;
}
const text = card => [...card.shadowRoot.querySelectorAll('.hat-l, .card')].map(node => node.textContent).join(' ').replace(/\s+/g, ' ');
const spoken = card => card.shadowRoot.querySelector('[data-hat-open]').getAttribute('aria-label') || '';

const NOT_LOADED = { entities: own, live: null, entry: { state: 'setup_error' } };
const GONE = { entities: {}, component: false };
const CASES = [
  ['starting', { ...NOT_LOADED, state: 'STARTING' }, /Home Assistant is starting/, /Home Assistant się uruchamia/],
  ['not loaded', NOT_LOADED, /not loaded/, /nie jest załadowany/],
  ['disabled', { ...GONE, entry: { state: 'not_loaded', disabled_by: 'user' } }, /disabled/, /wyłączon/],
  ['entities disabled', { entities: {}, entry: { state: 'loaded' } }, /entities.*disabled/, /Encje .*wyłączone/],
];
for (const [name, setup, en, pl] of CASES) test(`small cards and the member's card name the state: ${name}`, async () => {
  const dom = shell();
  try {
    for (const language of ['en', 'pl']) for (const admin of [true, false]) {
      for (const variant of ['button', 'tile', 'compact']) {
        const { hass } = home({ language, admin, ...setup });
        const card = await mount(dom, hass, { variant }), label = `${name} ${language} ${variant} admin=${admin}`;
        assert.match(spoken(card), language === 'pl' ? pl : en, label);
        assert.match(text(card), language === 'pl' ? /Niedostępny/ : /Unavailable/, label);
        assert.doesNotMatch(text(card), /No audit data|Brak danych audytu|Not audited yet|Jeszcze bez audytu/, label);
        assert.equal(card.shadowRoot.querySelectorAll('[data-hat-action]').length, 0, `${label}: nothing to press`);
        if (variant === 'compact') assert.match(card.shadowRoot.querySelector('.hat-l-notice').textContent, language === 'pl' ? pl : en, `${label}: whole sentence visible`);
        if (!admin) assert.doesNotMatch(spoken(card) + text(card), /Settings|Ustawienia/, `${label}: a member gets no administrator steps`);
        else if (name !== 'starting') assert.match(spoken(card), language === 'pl' ? /w menu Ustawienia → Urządzenia oraz usługi/i : /Settings → Devices & services/, label);
        card.remove();
      }
      if (!admin) {
        const card = await mount(dom, home({ language, admin, ...setup }).hass);
        assert.match(text(card), language === 'pl' ? pl : en, `${name}: full card of a member`);
        assert.doesNotMatch(text(card), /Settings|Ustawienia/);
        card.remove();
      }
    }
  } finally { dom.window.close(); }
});

test('why there are no entities is asked once for all cards, however often hass changes', async () => {
  const dom = shell();
  try {
    const { hass, calls } = home({ ...GONE, entry: { state: 'not_loaded', disabled_by: 'user' } });
    const cards = [];
    for (const variant of ['button', 'tile', 'compact']) cards.push(await mount(dom, hass, { variant }));
    for (let i = 0; i < 100; i++) { for (const card of cards) card.hass = { ...hass, states: { ...hass.states, 'light.lamp': { state: String(i), attributes: {} } } }; await turns(1); }
    assert.equal(calls.filter(call => call.type === 'config_entries/get').length, 1);
    assert.ok(cards.every(card => /disabled/.test(spoken(card))));
    // Enabled again: its entities are the answer, without a new question.
    for (const card of cards) card.hass = { ...hass, entities: { ...other, ...own }, states: states('2026-12-23T07:00:00+00:00') };
    await turns();
    assert.ok(cards.every(card => /no problems|Auto checks: OK/.test(text(card))));
    assert.equal(calls.filter(call => call.type === 'config_entries/get').length, 1);
  } finally { dom.window.close(); }
});
test('with its entities there, a small card asks nothing', async () => {
  const dom = shell();
  try {
    const { hass, calls } = home();
    const card = await mount(dom, hass, { variant: 'tile' });
    for (let i = 0; i < 20; i++) card.hass = { ...hass };
    await turns();
    assert.deepEqual(calls, []);
  } finally { dom.window.close(); }
});

const refuse = code => { const answer = () => { throw error(code); }; return { [`${DOMAIN}/audit`]: answer, [`${DOMAIN}/audit/cached`]: answer }; };
for (const [name, setup, en, pl] of [
  ['starting', { ...NOT_LOADED, state: 'STARTING', component: false, answers: refuse('unknown_command') }, 'Home Assistant is starting', 'Home Assistant się uruchamia'],
  ['not loaded', { ...NOT_LOADED, answers: refuse('not_loaded') }, 'Config Auditor is not loaded', 'Config Auditor nie jest załadowany'],
  ['failed set-up after a restart', { ...NOT_LOADED, component: false, answers: refuse('unknown_command') }, 'Config Auditor is not loaded', 'Config Auditor nie jest załadowany'],
  ['disabled', { ...GONE, entry: { state: 'not_loaded', disabled_by: 'user' }, answers: refuse('unknown_command') }, 'Config Auditor is disabled', 'Config Auditor jest wyłączony'],
  ['no permission', { answers: refuse('unauthorized') }, 'This account cannot run the server checks', 'To konto nie może uruchomić kontroli na serwerze'],
  ['audit failed', { answers: refuse('audit_failed') }, 'The server checks failed', 'Kontrole na serwerze się nie udały'],
  ['unknown answer', { answers: refuse('something_new') }, 'Config Auditor did not answer', 'Config Auditor nie odpowiedział'],
  ['no result yet', { answers: { [`${DOMAIN}/audit/cached`]: () => null } }, 'The automatic checks have no result yet', 'Kontrole automatyczne nie mają jeszcze wyniku'],
]) test(`the full card says why the server checks have no result: ${name}`, async () => {
  const dom = shell();
  try {
    for (const language of ['en', 'pl']) {
      const card = await mount(dom, home({ language, ...setup }).hass, { default_tab: 'critical' });
      const finding = [...card.shadowRoot.querySelectorAll('.finding.not-checked')].find(node => node.querySelector('.finding-title').textContent === (language === 'pl' ? pl : en));
      assert.ok(finding, `${name} ${language}: ${[...card.shadowRoot.querySelectorAll('.finding-title')].map(n => n.textContent).join(' | ')}`);
      for (const part of ['.finding-desc', '.finding-fix']) assert.ok(finding.querySelector(part).textContent.length > 10);
      if (language === 'pl') assert.doesNotMatch(finding.textContent, /\b(the|its|checks|again|Settings)\b/, 'all Polish');
      card.shadowRoot.querySelector('[data-tab="overview"]').click();
      assert.doesNotMatch(card.shadowRoot.textContent, /raw english error/);
      const line = card.shadowRoot.querySelector('.audit-status-line').textContent;
      if (/No problems found|Nie znaleziono problemów/.test(line)) assert.match(line, language === 'pl' ? /Kontrole automatyczne się nie wykonały/ : /The automatic checks did not run/);
      card.remove();
    }
  } finally { dom.window.close(); }
});

// The card holds no subscription that a restart could lose; what it must do is
// read again once the integration answers.
test('a card open during a restart reads the audit once the integration is ready', async () => {
  assert.doesNotMatch(SOURCE, /subscribe(Message|Events)\(/);
  const dom = shell();
  try {
    let loaded = false;
    const report = { version: '6.2.7', generated_at: '2026-12-23T07:00:00+00:00', findings: [], report_source: { confirmed: false } };
    const answer = message => { if (!loaded) throw error('unknown_command'); return message.type.endsWith('list') ? { reports: [] } : report; };
    // The states are the ones from before the restart: the entities look alive.
    const { hass } = home({ state: 'STARTING', component: false, entry: { state: 'not_loaded' },
      answers: { [`${DOMAIN}/audit`]: answer, [`${DOMAIN}/audit/cached`]: answer, [`${DOMAIN}/reports/list`]: answer } });
    const card = await mount(dom, hass);
    assert.equal(card._lastScanKind, 'auto');
    assert.match(card.shadowRoot.getElementById('content').textContent, /Home Assistant is starting/);
    loaded = true;
    const running = { ...hass, config: { ...hass.config, state: 'RUNNING', components: ['http', DOMAIN] } };
    card.hass = running; await turns(40);
    assert.equal(card._lastScanKind, 'server');
    assert.doesNotMatch(card.shadowRoot.getElementById('content').textContent, /Home Assistant is starting/);
    const seen = card._auditEpoch;
    for (let i = 0; i < 20; i++) card.hass = { ...running };
    await turns(20);
    assert.equal(card._auditEpoch, seen, 'read once, not on every change');
  } finally { dom.window.close(); }
});
test('a reload of the integration without a lost connection is noticed too', async () => {
  const dom = shell();
  try {
    let loaded = false;
    const answer = message => { if (!loaded) throw error('not_loaded'); return message.type.endsWith('list') ? { reports: [] } : { version: '6.2.7', generated_at: '2026-12-23T07:00:00+00:00', findings: [], report_source: { confirmed: false } }; };
    const { hass } = home({ ...NOT_LOADED, answers: { [`${DOMAIN}/audit`]: answer, [`${DOMAIN}/audit/cached`]: answer, [`${DOMAIN}/reports/list`]: answer } });
    const card = await mount(dom, hass);
    assert.match(card.shadowRoot.getElementById('report-tools').textContent, /Config Auditor is not loaded, so you see only the reports in this browser/);
    loaded = true;
    card.hass = { ...hass, states: { ...hass.states, ...states('unknown') } }; await turns(40);
    assert.equal(card._lastScanKind, 'server');
    assert.doesNotMatch(card.shadowRoot.textContent, /not loaded/);
  } finally { dom.window.close(); }
});

const IMPORT = `${DOMAIN}/reports/import`, CLEAR = `${DOMAIN}/reports/clear`;
const notice = card => card.shadowRoot.querySelector('#report-tools > p[role]');
for (const [name, setup, en, pl, role] of [
  ['kept in Home Assistant', {}, 'Report saved in Home Assistant and in this browser.', 'Raport zapisany w Home Assistant i w tej przeglądarce.', 'status'],
  ['not loaded', { answers: { [IMPORT]: () => { throw error('not_loaded'); } } }, 'Config Auditor is not loaded, so the report is saved only in this browser.', 'Config Auditor nie jest załadowany, więc raport jest zapisany tylko w tej przeglądarce.', 'alert'],
  ['disabled', { ...GONE, entry: { state: 'not_loaded', disabled_by: 'user' }, answers: refuse('unknown_command') }, 'Config Auditor is disabled, so the report is saved only in this browser.', 'Config Auditor jest wyłączony, więc raport jest zapisany tylko w tej przeglądarce.', 'alert'],
  ['file not writable', { answers: { [IMPORT]: () => { throw error('storage_error'); } } }, 'Home Assistant could not read or write its reports file, so the report is saved only in this browser.', 'Home Assistant nie mógł odczytać lub zapisać pliku raportów, więc raport jest zapisany tylko w tej przeglądarce.', 'alert'],
  ['limit', { answers: { [IMPORT]: () => { throw error('limit_reached'); } } }, 'Home Assistant already keeps reports for the maximum number of cards, so the report is saved only in this browser.', 'Home Assistant przechowuje już raporty dla największej możliwej liczby kart, więc raport jest zapisany tylko w tej przeglądarce.', 'alert'],
  ['no answer', { answers: { [IMPORT]: () => new Promise(() => {}) } }, 'Home Assistant did not answer, so the report is saved only in this browser.', 'Home Assistant nie odpowiedział, więc raport jest zapisany tylko w tej przeglądarce.', 'alert'],
  ['no integration', { ...GONE, entry: null, answers: refuse('unknown_command') }, 'Report saved in this browser.', 'Raport zapisany w tej przeglądarce.', 'status'],
]) test(`saving a report says where it is: ${name}`, async () => {
  // The 15-second limit for an answer is over at once.
  const dom = shell('{ const real = setTimeout; window.setTimeout = (f, ms, ...a) => real(f, ms === 15000 ? 5 : ms, ...a); }');
  try {
    for (const language of ['en', 'pl']) {
      dom.window.localStorage.clear();
      const card = await mount(dom, home({ language, ...setup }).hass);
      card.shadowRoot.querySelector('.report-save').click();
      if (name === 'no answer') { assert.equal(notice(card).textContent, language === 'pl' ? 'Zapisywanie raportu…' : 'Saving the report…'); await new Promise(resolve => setTimeout(resolve, 30)); }
      await turns();
      assert.equal(notice(card).textContent, language === 'pl' ? pl : en);
      assert.equal(notice(card).getAttribute('role'), role);
      assert.equal(card._savedReports.length, 1);
      // What Home Assistant did not get is handed over the next time.
      assert.equal(dom.window.localStorage.getItem('ha-config-auditor:manual-reports-imported:v1:qa:default') === '1', name === 'kept in Home Assistant');
      if (role === 'alert') assert.doesNotMatch(card.shadowRoot.getElementById('report-tools').textContent, /They are kept in Home Assistant|Raporty są zapisane w Home Assistant/);
      card.remove();
    }
  } finally { dom.window.close(); }
});
test('a clear that Home Assistant refused is not called done', async () => {
  const dom = shell();
  try {
    const card = await mount(dom, home({ language: 'pl', answers: { [CLEAR]: () => { throw error('storage_error'); } } }).hass);
    for (const button of ['save', 'clear', 'clear-confirm']) { card.shadowRoot.querySelector(`.report-${button}`).click(); await turns(); }
    assert.match(notice(card).textContent, /^Home Assistant nie mógł odczytać lub zapisać pliku raportów, więc zmiana dotyczy tylko raportów w tej przeglądarce\./);
    assert.equal(notice(card).getAttribute('role'), 'alert');
  } finally { dom.window.close(); }
});

const block = (start, end) => SOURCE.slice(SOURCE.indexOf(start), SOURCE.indexOf(end, SOURCE.indexOf(start)));
test('every check in the comparison of saved reports has a name in both languages', async () => {
  const reports = new Function(`${block('function createAuditReports() {', '// END HA CONFIG REPORTS V1')}; return createAuditReports();`)();
  const names = new Function(`${block('const CA_CHECK_NAMES = {', 'const caCheckName')}; return CA_CHECK_NAMES;`)();
  for (const { id } of reports.catalog) assert.ok(names[id]?.length === 2 && names[id].every(name => name && !/_[a-z]+_|^[a-z_]+$/.test(name)), id);
  assert.equal(Object.keys(names).length, reports.catalog.length, 'and no name is left over');
  const dom = shell();
  try {
    for (const language of ['en', 'pl']) {
      dom.window.localStorage.clear();
      let run = 0;
      const source = { schema: 1, source: 'core_uuid_readonly', confirmed: true, instance: `c-${'1'.repeat(32)}`, owner: `c-${'2'.repeat(32)}`, scope: `c-${'3'.repeat(32)}` };
      const audit = () => ({ version: '6.2.7', generated_at: new Date(Date.now() - 60000 + ++run * 1000).toISOString(), findings: [{ id: 'http_ip_ban', status: run > 1 ? 'pass' : 'warning', title: 'x', detail: 'y', category: 'security', evidence: {} }], report_source: source });
      const card = await mount(dom, home({ language, answers: { [`${DOMAIN}/audit`]: audit, [`${DOMAIN}/audit/cached`]: audit } }).hass);
      card.shadowRoot.querySelector('.report-save').click(); await turns();
      await card._runAudit(true); await turns();
      card.shadowRoot.querySelector('.report-save').click(); await turns();
      card._reportBaseline = card._savedReports[1].id; card._updateReportControls();
      const cells = [...card.shadowRoot.querySelectorAll('.report-comparison tbody td:first-child')].map(cell => cell.textContent);
      assert.ok(cells.includes(language === 'pl' ? 'Blokada po nieudanych logowaniach' : 'Ban after failed logins'), cells.join());
      assert.ok(cells.every(cell => !/_/.test(cell) || /command_line/.test(cell)), cells.join());
      card.remove();
    }
  } finally { dom.window.close(); }
});

test('a Run audit that failed stays on the small card until the next audit', async () => {
  const dom = shell();
  try {
    for (const variant of ['button', 'tile', 'compact']) {
      const { hass } = home({ language: 'pl' });
      hass.callService = async () => { throw new Error('raw english error'); };
      const card = await mount(dom, hass, { variant });
      let toast = ''; card.addEventListener('hass-notification', event => { toast = event.detail.message; });
      await card._smallRunAudit(); await turns();
      assert.equal(toast, 'Audyt konfiguracji się nie udał.');
      card.hass = { ...hass }; await turns();
      assert.match(text(card), /Audyt nieudany/, variant);
      assert.match(spoken(card), /sprawdź menu Ustawienia → System → Logi/, variant);
      if (variant === 'compact') assert.equal(card.shadowRoot.querySelector('.hat-l-notice').getAttribute('role'), 'alert');
      card.hass = { ...hass, states: states('2026-12-23T08:00:00+00:00') }; await turns();
      assert.match(text(card), /brak problemów|Kontrole auto: OK/, variant);
      hass.callService = async () => {}; card.hass = { ...hass }; await card._smallRunAudit();
      assert.equal(toast, 'Audyt konfiguracji zakończony.', 'the press returns when the audit is over');
      card.remove();
    }
  } finally { dom.window.close(); }
});
test('errors of the full card are Polish in Polish and announced', async () => {
  const dom = shell();
  try {
    const card = await mount(dom, home({ language: 'pl' }).hass);
    card._auditData = { error: 'x' }; card._updateContent();
    const box = card.shadowRoot.querySelector('#content .error');
    assert.equal(box.getAttribute('role'), 'alert');
    assert.match(box.textContent, /Audyt nie powiódł się: x\. Spróbuj ponownie przyciskiem „Odśwież”\./);
    card._renderError(new Error('y'));
    assert.equal(card.shadowRoot.querySelector('.error').getAttribute('role'), 'alert');
    assert.match(card.shadowRoot.textContent, /Nie udało się wyświetlić karty Config Auditor\./);
  } finally { dom.window.close(); }
});

test('Polish texts lead to menus with "w menu Ustawienia →" and current names', () => {
  const texts = [SOURCE, ...['README.md', `custom_components/${DOMAIN}/translations/pl.json`].map(file => fs.readFileSync(path.join(root, file), 'utf8'))];
  for (const value of texts) assert.doesNotMatch(value, /(?<!menu |\\u2192 |→ )\*{0,2}Ustawienia (→|\\u2192)/);
  assert.doesNotMatch(SOURCE, /Profile (→|\\u2192) Multi-factor|System Log\b/);
  assert.doesNotMatch(fs.readFileSync(path.join(root, 'CHANGELOG.md'), 'utf8'), /^(<{7}|={7}|>{7})/m);
});

test('5000 findings create no formatter or status helper per row', async () => {
  const dom = shell(`window.made = 0; for (const name of ['PluralRules', 'DateTimeFormat', 'NumberFormat']) { const Real = Intl[name]; Intl[name] = new Proxy(Real, { construct(target, args) { window.made++; return new target(...args); } }); }`);
  try {
    const findings = Array.from({ length: 5000 }, (_, i) => ({ id: `x${i}`, status: ['fail', 'warning', 'pass', 'info', 'skipped'][i % 5], title: `Finding ${i}`, detail: `Found in a${i} and 3 more. Values are not shown.`, category: 'security', evidence: {} }));
    const audit = { version: '6.2.7', generated_at: '2026-12-23T07:00:00+00:00', findings, report_source: { confirmed: false } };
    const card = await mount(dom, home({ language: 'pl', answers: { [`${DOMAIN}/audit/cached`]: audit } }).hass, { default_tab: 'critical' });
    assert.ok(card.shadowRoot.querySelectorAll('.finding').length >= 5000);
    assert.ok(dom.window.made < 20, `${dom.window.made} formatters`);
  } finally { dom.window.close(); }
});

test('a narrow compact card gives the room of the default name to the value', async () => {
  const dom = shell();
  try {
    const { hass } = home();
    const standard = await mount(dom, hass, { variant: 'compact' }), named = await mount(dom, hass, { variant: 'compact', title: 'House' });
    assert.ok(standard.shadowRoot.querySelector('.hat-l-name.ca-name-extra'));
    assert.equal(named.shadowRoot.querySelector('.ca-name-extra'), null, 'a name the user chose stays');
    assert.match(standard.shadowRoot.querySelector('style').textContent, /@container \(max-width:212px\)\{\.hat-l\[data-variant=compact\] \.ca-name-extra\{display:none\}\.ca-name-extra\+\.hat-l-line\{grid-column:1\/-1\}\}/);
  } finally { dom.window.close(); }
});

test('saved reports show their time in the same time zone as the rest of the card', async () => {
  const dom = shell();
  try {
    for (const [zone, clock] of [['Asia/Tokyo', '16:00'], ['America/New_York', '02:00']]) {
      dom.window.localStorage.clear();
      const { hass } = home();
      hass.config.time_zone = zone; hass.locale = { language: 'en', time_format: '24', time_zone: 'server' };
      const card = await mount(dom, hass);
      card.shadowRoot.querySelector('.report-save').click(); await turns();
      assert.match(card.shadowRoot.querySelector('#report-tools option[value]:not([value=""])').textContent, new RegExp(clock));
    }
  } finally { dom.window.close(); }
});

test('60 cards added and removed leave nothing behind on the connection or the window', async () => {
  // The set of cards behind a connection is private: every Set the card script creates is watched.
  const dom = shell('window.__sets = []; { const Real = Set; window.Set = class extends Real { constructor(...a) { super(...a); window.__sets.push(this); } }; }');
  try {
    const held = () => dom.window.__sets.reduce((n, set) => n + [...set].filter(item => item?.localName === 'ha-config-auditor').length, 0);
    for (const [config, admin] of [[{ variant: 'tile' }, true], [{ variant: 'button' }, false], [{}, false], [{}, true]]) {
      const { hass } = home({ admin, ...GONE, entry: null }), listeners = new Set(), label = JSON.stringify([config, admin]);
      hass.connection.addEventListener = (type, fn) => listeners.add(fn);
      hass.connection.removeEventListener = (type, fn) => listeners.delete(fn);
      const cards = [];
      for (let i = 0; i < 60; i++) cards.push(await mount(dom, hass, config));
      if (config.variant || !admin) assert.equal(held(), 60, `${label} waiting for the shared answer`);
      else assert.equal(listeners.size, 120, label);
      cards.forEach(card => card.remove());
      assert.equal(held(), 0, label);
      cards[0].hass = { ...hass };
      assert.equal(listeners.size, 0, label);
      assert.equal(held(), 0, label);
    }
  } finally { dom.window.close(); }
});

test('a card put back on the page is told the answer again', async () => {
  const dom = shell();
  try {
    const { hass } = home({ ...GONE, entry: { state: 'not_loaded', disabled_by: 'user' } }), ask = hass.callWS;
    let answer; hass.callWS = message => message.type === 'config_entries/get' ? new Promise(resolve => { answer = () => resolve(ask(message)); }) : ask(message);
    const card = await mount(dom, hass, { variant: 'compact' });
    card.remove(); dom.window.document.body.append(card); answer(); await turns();
    assert.match(text(card), /disabled/);
  } finally { dom.window.close(); }
});

test('the Polish texts name the menu item of Home Assistant for loading an integration again', () => {
  assert.doesNotMatch(SOURCE, /włącz albo przeładuj/);
  assert.equal(SOURCE.match(/włącz albo wybierz „Wczytaj ponownie”/g).length, 2);
});
