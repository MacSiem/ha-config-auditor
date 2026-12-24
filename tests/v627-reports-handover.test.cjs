'use strict';
// 6.2.7, second review: which reports of this browser still go to Home
// Assistant, in every order of answers, with two browsers and a full storage;
// disabled result entities; a file name with "and"; the names of apps.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM, VirtualConsole } = require('jsdom');

const root = path.resolve(__dirname, '..');
const SOURCE = fs.readFileSync(process.env.CA_CARD || path.join(root, 'ha-config-auditor.js'), 'utf8');
const D = 'ha_config_auditor', IMPORT = `${D}/reports/import`, LIST = `${D}/reports/list`, CLEAR = `${D}/reports/clear`;
const KEY = 'ha-config-auditor:manual-reports:v1:qa:default', MARKER = 'ha-config-auditor:manual-reports-imported:v1:qa:default';
const turns = async (n = 15) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };
const error = code => Object.assign(new Error('raw'), { code });
const ENT = { errors: 'sensor', warnings: 'sensor', not_checked: 'sensor', last_audit: 'sensor', problem: 'binary_sensor', run_audit: 'button' };
const ROLE = { errors: 'fail', warnings: 'warning', not_checked: 'skipped' };

function browser(before = '') {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  dom.window.ResizeObserver = class { observe() {} disconnect() {} };
  dom.window.eval(before + SOURCE);
  return dom;
}
// Home Assistant: keeps reports by ID like manual_reports.py. `gate[type]` decides each answer.
function server() {
  const ha = { reports: new Map(), gate: {}, calls: [], n: 0, components: ['http', D] };
  const act = message => {
    if (message.type === IMPORT) { for (const r of message.reports) ha.reports.set(r.id, r); return { imported: 1, total: ha.reports.size }; }
    if (message.type === CLEAR) { ha.reports.clear(); return { removed: 1 }; }
    if (message.type === LIST) return { reports: [...ha.reports.values()] };
    if (message.type.includes('/audit')) return { version: '6.2.7', generated_at: new Date(Date.now() - 3600000 + ++ha.n * 1000).toISOString(), findings: [], report_source: { confirmed: false } };
    if (message.type === 'config_entries/get') return [{ domain: D, disabled_by: null, state: 'loaded', source: 'user' }];
    throw error('unknown_command');
  };
  ha.callWS = async message => {
    message = JSON.parse(JSON.stringify(message)); ha.calls.push(message);
    const gate = ha.gate[message.type];
    return gate ? gate(message, () => act(message)) : act(message);
  };
  return ha;
}
function hassOf(ha, { language = 'en', values = {}, admin = true } = {}) {
  const entities = {}, states = {};
  for (const [object, domain] of Object.entries(ENT)) {
    const value = { errors: '0', warnings: '0', not_checked: '0', last_audit: '2026-12-23T07:00:00+00:00', problem: 'off', run_audit: 'unknown', ...values }[object];
    if (value === null) continue; // disabled entity
    const id = `${domain}.config_auditor_${object}`;
    entities[id] = { entity_id: id, platform: D, translation_key: ROLE[object] ? object === 'not_checked' ? 'skipped' : ROLE[object] : object };
    states[id] = { state: value, attributes: {} };
  }
  return { language, themes: {}, entities, states, services: { button: { press: {} } }, user: { id: 'qa', is_admin: admin, is_active: true },
    config: { components: ha.components, state: 'RUNNING' }, connection: { connected: true, addEventListener() {}, removeEventListener() {} }, callWS: ha.callWS };
}
async function open(dom, hass, config = {}) {
  const card = dom.window.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor', show_support: false, ...config });
  card.hass = hass; dom.window.document.body.append(card); card.hass = hass;
  await turns(40);
  return card;
}
const save = async card => { card.shadowRoot.querySelector('.report-save').click(); await turns(); };
const refresh = async card => { await card._runAudit(true); await turns(40); };
const notice = card => card.shadowRoot.querySelector('#report-tools > p[role]');
const local = dom => JSON.parse(dom.window.localStorage.getItem(KEY) || '{"reports":[]}').reports.map(r => r.id);
const full = dom => { const real = dom.window.Storage.prototype.setItem; dom.window.Storage.prototype.setItem = () => { throw new Error('QuotaExceededError'); }; return () => { dom.window.Storage.prototype.setItem = real; }; };
const REFUSALS = ['not_loaded', 'storage_error', 'limit_reached', 'unauthorized', 'storage_damaged', 'lost_answer'];
const refusal = code => (message, act) => { if (code === 'lost_answer') { act(); throw new Error('connection lost'); } throw error(code); };

for (const next of ['audit', 'save', 'new page']) for (const code of REFUSALS) test(`a report Home Assistant refused (${code}) is handed over after the next ${next}, once`, async () => {
  const ha = server(), dom = browser();
  try {
    let card = await open(dom, hassOf(ha));
    ha.gate[IMPORT] = refusal(code);
    await save(card);
    const [first] = local(dom);
    assert.equal(notice(card).getAttribute('role'), 'alert');
    ha.gate = {};
    if (next === 'new page') { card.remove(); card = await open(dom, hassOf(ha)); } else await refresh(card);
    if (next === 'save') await save(card);
    assert.deepEqual([...ha.reports.keys()].sort(), local(dom).sort());
    assert.ok(ha.reports.has(first));
    if (next === 'audit') assert.equal(notice(card).textContent, 'Report saved in Home Assistant and in this browser.');
    const sent = ha.calls.filter(call => call.type === IMPORT).length;
    await refresh(card); await refresh(card);
    assert.equal(ha.calls.filter(call => call.type === IMPORT).length, sent, 'and not again after that');
    assert.equal(card._savedReports.length, local(dom).length);
  } finally { dom.window.close(); }
});

test('a save hands over the earlier report too, without waiting for an audit', async () => {
  const ha = server(), dom = browser();
  try {
    const card = await open(dom, hassOf(ha));
    ha.gate[IMPORT] = refusal('storage_error'); await save(card);
    ha.gate[LIST] = refusal('storage_error'); await refresh(card);
    ha.gate = {}; await save(card);
    assert.equal(ha.reports.size, 2);
  } finally { dom.window.close(); }
});

test('a report that failed while older ones were on their way is still handed over', async () => {
  const ha = server(), dom = browser();
  try {
    ha.components = ['http'];
    let card = await open(dom, hassOf(ha)); await save(card); card.remove();
    ha.components = ['http', D];
    let answer; let n = 0;
    ha.gate[IMPORT] = (message, act) => ++n === 1 ? new Promise(resolve => { answer = () => resolve(act()); }) : (() => { throw error('storage_error'); })();
    card = await open(dom, hassOf(ha));
    await refresh(card); await save(card);
    assert.equal(local(dom).length, 2);
    answer(); await turns(30);
    assert.equal(notice(card).getAttribute('role'), 'alert', 'the failed save is not called saved');
    assert.match(notice(card).textContent, /only in this browser/);
    ha.gate = {}; await refresh(card);
    assert.deepEqual([...ha.reports.keys()].sort(), local(dom).sort());
  } finally { dom.window.close(); }
});

test('two browsers at once: nothing lost, nothing doubled, a clear is not undone by the other one', async () => {
  const ha = server(), a = browser(), b = browser();
  try {
    const one = await open(a, hassOf(ha)), two = await open(b, hassOf(ha));
    await Promise.all([save(one), save(two)]);
    assert.equal(ha.reports.size, 2);
    ha.gate[IMPORT] = refusal('storage_error'); await refresh(one); await save(one); ha.gate = {};
    // The other browser clears everything; this one hands over only what was never there.
    for (const button of ['clear', 'clear-confirm']) { two.shadowRoot.querySelector(`.report-${button}`).click(); await turns(); }
    assert.equal(ha.reports.size, 0);
    const refused = JSON.parse(a.window.localStorage.getItem(MARKER));
    assert.equal(refused.length, 1);
    await refresh(one);
    assert.deepEqual([...ha.reports.keys()], refused);
    await refresh(two);
    assert.equal(new Set(two._savedReports.map(r => r.id)).size, two._savedReports.length);
  } finally { a.window.close(); b.window.close(); }
});

for (const language of ['en', 'pl']) test(`a full browser storage: Home Assistant gets the report and the card says where it is (${language})`, async () => {
  const ha = server(), dom = browser();
  try {
    const card = await open(dom, hassOf(ha, { language }));
    full(dom);
    await save(card);
    assert.equal(ha.reports.size, 1);
    assert.equal(notice(card).textContent, language === 'pl' ? 'Raport zapisany tylko w Home Assistant: w tej przeglądarce brakuje miejsca na kopię.' : 'Report saved only in Home Assistant: this browser has no room for a copy.');
    // Refused as well: kept nowhere, so it is not listed and can be saved again.
    await refresh(card); ha.gate[IMPORT] = refusal('storage_error');
    await save(card);
    assert.equal(card._savedReports.length, 1);
    assert.match(notice(card).textContent, language === 'pl' ? /^Raport nie został zapisany: w tej przeglądarce brakuje miejsca\. Home Assistant nie mógł/ : /^The report was not saved: this browser has no room for it\. Home Assistant could not/);
    assert.equal(notice(card).getAttribute('role'), 'alert');
    assert.equal(card.shadowRoot.querySelector('.report-save').disabled, false);
    ha.gate = {}; await save(card);
    assert.equal(ha.reports.size, 2);
  } finally { dom.window.close(); }
});
test('a full browser storage without the integration: the report is not saved and not listed', async () => {
  const ha = server(), dom = browser();
  try {
    ha.components = ['http'];
    const card = await open(dom, hassOf(ha));
    full(dom); await save(card);
    assert.equal(card._savedReports.length, 0);
    assert.equal(notice(card).getAttribute('role'), 'alert');
  } finally { dom.window.close(); }
});

// Where the browser can write x how Home Assistant answers x what comes next.
// Always: a report is either in Home Assistant or in the browser, or the card
// says it was not saved; at the end Home Assistant has each of them once.
const block = dom => { const proto = dom.window.Storage.prototype, real = { get: proto.getItem, set: proto.setItem, remove: proto.removeItem }; proto.getItem = proto.setItem = proto.removeItem = () => { throw new Error('SecurityError'); }; return () => { proto.getItem = real.get; proto.setItem = real.set; proto.removeItem = real.remove; }; };
for (const storage of ['ok', 'full', 'blocked']) for (const code of ['ok', ...REFUSALS]) for (const next of ['save again', 'audit', 'new page', 'another browser']) test(`table: browser storage ${storage}, Home Assistant ${code}, then ${next}`, async () => {
  const ha = server(), dom = browser(), other = browser();
  try {
    let card = await open(dom, hassOf(ha));
    const free = storage === 'full' ? full(dom) : storage === 'blocked' ? block(dom) : () => {};
    if (code !== 'ok') ha.gate[IMPORT] = refusal(code);
    await save(card);
    const text = notice(card).textContent, inBrowser = () => { try { return local(dom); } catch (_) { return []; } };
    const kept = new Set([...ha.reports.keys(), ...inBrowser()]);
    if (/^The report was not saved/.test(text)) assert.ok(storage !== 'ok' && code !== 'ok', text);
    else assert.equal(kept.size, 1, text);
    if (/only in this browser/.test(text)) assert.equal(inBrowser().length, 1);
    if (/only in Home Assistant|saved in Home Assistant and/.test(text)) assert.equal(ha.reports.size, 1);
    assert.equal(notice(card).getAttribute('role'), code === 'ok' ? 'status' : 'alert', text);
    ha.gate = {};
    let last = card;
    if (next === 'save again') { const button = card.shadowRoot.querySelector('.report-save'); if (!button.disabled) await save(card); }
    if (next === 'audit') await refresh(card);
    if (next === 'new page') { card.remove(); last = await open(dom, hassOf(ha)); }
    if (next === 'another browser') { last = await open(other, hassOf(ha)); await save(last); await refresh(card); }
    const ids = [...ha.reports.keys()];
    for (const id of inBrowser()) if (next !== 'save again') assert.ok(ids.includes(id), 'handed over');
    for (const id of kept) assert.ok(ids.includes(id) || inBrowser().includes(id), 'not lost');
    const audits = [...ha.reports.values()].map(report => report.timestamp);
    if (next !== 'another browser') assert.equal(new Set(audits).size, audits.length, 'one per audit');
    assert.equal(new Set(last._savedReports.map(report => report.id)).size, last._savedReports.length);
    if (next === 'another browser') assert.equal(ids.length, kept.size + 1);
    else assert.ok(ids.length <= 1, `doubled: ${ids}`);
    free();
  } finally { dom.window.close(); other.window.close(); }
});

for (const [answer, storage] of [['ok', 'ok'], ['storage_error', 'ok'], ['storage_error', 'full']]) test(`the state of a save belongs to its user (Home Assistant ${answer}, browser storage ${storage})`, async () => {
  const ha = server(), dom = browser();
  try {
    const hass = hassOf(ha), other = { ...hassOf(ha), connection: hass.connection, user: { id: 'other', is_admin: true, is_active: true } };
    const card = await open(dom, hass);
    if (storage === 'full') full(dom);
    let settle;
    ha.gate[IMPORT] = (message, act) => new Promise((resolve, reject) => { settle = () => answer === 'ok' ? resolve(act()) : reject(error(answer)); });
    await save(card);
    const said = () => notice(card)?.textContent || '';
    assert.match(said(), /^Saving/);
    card.hass = other; await turns(40);
    assert.doesNotMatch(said(), /Saving|saved in Home|only in/);
    assert.equal(card._savedReports.length, 0);
    settle(); ha.gate = {}; await turns(40);
    assert.doesNotMatch(said(), /Saving|saved in Home|only in|not saved/, 'not after the answer either');
    // Back to the first user: how their save ended, never an endless "Saving".
    ha.gate[LIST] = ha.gate[IMPORT] = () => new Promise(() => {});
    card.hass = hass; await turns(40);
    assert.match(said(), storage === 'full' ? /^The report was not saved/ : answer === 'ok' ? /^Report saved in Home Assistant and in this browser/ : /only in this browser/);
  } finally { dom.window.close(); }
});
for (const change of ['user', 'card scope', 'household member']) test(`Undo belongs to the one who cleared: another ${change} neither sees nor drops it`, async () => {
  const ha = server(), dom = browser('const real = window.setTimeout; window.__timers = []; window.setTimeout = (run, ms, ...rest) => { if (ms === 30000) window.__timers.push(run); return real(run, ms, ...rest); };');
  try {
    // Reports per user and scope, like Home Assistant keeps them.
    const hass = hassOf(ha), config = { type: 'custom:ha-config-auditor', show_support: false }, card = await open(dom, hass);
    const undo = () => card.shadowRoot.querySelector('.report-undo');
    const clear = async () => { for (const button of ['clear', 'clear-confirm']) { card.shadowRoot.querySelector(`.report-${button}`).click(); await turns(); } };
    const away = async () => {
      if (change === 'card scope') card.setConfig({ ...config, storage_key: 'second' });
      else card.hass = { ...hassOf(ha), connection: hass.connection, user: { id: 'other', is_admin: change === 'user', is_active: true } };
      await turns(40);
    };
    const back = async () => { if (change === 'card scope') card.setConfig(config); else card.hass = hass; await turns(40); };
    await save(card); const [id] = local(dom);
    await clear(); assert.ok(undo());
    await away();
    assert.equal(undo(), null, 'not offered here');
    if (change !== 'household member') {
      // What is saved and cleared here has its own Undo.
      await refresh(card); await save(card); await clear(); assert.ok(undo());
    }
    await back();
    assert.ok(undo(), 'still offered to the first one');
    undo().click(); await turns(40);
    assert.deepEqual(local(dom), [id]);
    assert.ok(ha.reports.has(id));
    // After 30 seconds it goes away, also when somebody else looks at the card.
    await clear(); assert.ok(undo());
    await away(); dom.window.__timers.at(-1)(); await back();
    assert.equal(undo(), null);
  } finally { dom.window.close(); }
});
test('two cards of one browser: what one cleared, a save in the other does not bring back', async () => {
  const ha = server(), dom = browser();
  try {
    const hass = hassOf(ha), one = await open(dom, hass), two = await open(dom, hass);
    await save(one); await refresh(two); await save(two);
    const before = local(dom); assert.equal(before.length, 2);
    for (const button of ['clear', 'clear-confirm']) { one.shadowRoot.querySelector(`.report-${button}`).click(); await turns(); }
    await refresh(two); await save(two);
    const now = local(dom);
    assert.equal(now.length, 1); assert.ok(!before.includes(now[0]));
    assert.deepEqual([...ha.reports.keys()], now);
    assert.deepEqual([...two._savedReports.map(report => report.id)], now, 'nor does its list show them');
    one.shadowRoot.querySelector('.report-undo').click(); await turns(40);
    assert.deepEqual(local(dom).sort(), [...before, ...now].sort());
  } finally { dom.window.close(); }
});
test('reports of another browser stay in the list after a save', async () => {
  const ha = server(), a = browser(), b = browser();
  try {
    await save(await open(a, hassOf(ha)));
    const card = await open(b, hassOf(ha)); await refresh(card); await save(card);
    assert.equal(card._savedReports.length, 2);
  } finally { a.window.close(); b.window.close(); }
});
test('a removed card leaves no Undo timer, also of the user before', async () => {
  const ha = server(), dom = browser('const real = window.setTimeout, off = window.clearTimeout; window.__open = new Set(); window.setTimeout = (run, ms, ...rest) => { const id = real(run, ms, ...rest); if (ms === 30000) window.__open.add(id); return id; }; window.clearTimeout = id => { window.__open.delete(id); off(id); };');
  try {
    const hass = hassOf(ha), card = await open(dom, hass);
    const clear = async () => { for (const button of ['clear', 'clear-confirm']) { card.shadowRoot.querySelector(`.report-${button}`).click(); await turns(); } };
    await save(card); await clear();
    card.hass = { ...hassOf(ha), connection: hass.connection, user: { id: 'other', is_admin: true, is_active: true } }; await turns(40);
    await refresh(card); await save(card); await clear();
    assert.equal(dom.window.__open.size, 2);
    card.remove(); await turns();
    assert.equal(dom.window.__open.size, 0);
  } finally { dom.window.close(); }
});
test('README: the way out when the restored file is damaged too', () => {
  assert.match(fs.readFileSync(path.join(root, 'README.md'), 'utf8').replace(/\s+/g, ' '), /Put a good file in its place, or restart Home Assistant/);
});
test('a card taken off the page during a save does not keep saying "Saving"', async () => {
  const ha = server(), dom = browser();
  try {
    const card = await open(dom, hassOf(ha));
    let settle; ha.gate[IMPORT] = (message, act) => new Promise(resolve => { settle = () => resolve(act()); });
    await save(card); card.remove(); settle(); ha.gate = {}; await turns();
    dom.window.document.body.append(card); await turns(); card._updateReportControls();
    assert.doesNotMatch(notice(card).textContent, /Saving/);
  } finally { dom.window.close(); }
});

// The second browser cannot tell a report cleared elsewhere from one that was in
// the lost file, so it sends nothing, and the README promises nothing else.
test('after a new list only the browser whose card said so sends its reports; README and CHANGELOG say that', async () => {
  const ha = server(), a = browser(), b = browser();
  try {
    const one = await open(a, hassOf(ha)); await save(one);
    let two = await open(b, hassOf(ha)); await refresh(two); await save(two); two.remove();
    ha.reports.clear(); ha.gate[LIST] = ha.gate[IMPORT] = refusal('storage_damaged');
    await one._syncIntegrationReports(); await turns();
    ha.gate = {}; await refresh(one);
    two = await open(b, hassOf(ha)); await refresh(two);
    assert.deepEqual([...ha.reports.keys()], local(a));
    assert.ok(local(b).every(id => two._savedReports.some(report => report.id === id)), 'still listed in its browser');
  } finally { a.window.close(); b.window.close(); }
  const text = name => fs.readFileSync(path.join(root, name), 'utf8').replace(/\s+/g, ' ');
  assert.doesNotMatch(text('README.md'), /the reports of your browsers are then handed over/);
  assert.match(text('README.md'), /does not send them to the new list/);
  assert.match(text('CHANGELOG.md'), /A report saved with 6\.2\.6 that Home Assistant did not accept/);
});

test('a damaged reports file: the card says how to go on, and a new list gets every report of this browser', async () => {
  const ha = server(), dom = browser();
  try {
    const card = await open(dom, hassOf(ha, { language: 'pl' }));
    await save(card);
    assert.equal(dom.window.localStorage.getItem(MARKER), '1');
    ha.reports.clear(); ha.gate[LIST] = ha.gate[IMPORT] = refusal('storage_damaged');
    await refresh(card); await save(card);
    assert.match(notice(card).textContent, /^Plik raportów w Home Assistant był uszkodzony i został odłożony, więc raport jest zapisany tylko w tej przeglądarce\. Przywróć plik z kopii zapasowej albo potwierdź zgłoszenie .* w menu Ustawienia → System → Problemy/);
    ha.gate = {}; await refresh(card);
    assert.equal(ha.reports.size, 2, 'the report that was in the lost file too');
  } finally { dom.window.close(); }
});

// errors, warnings, problem -> value and state of the small cards.
for (const [values, en, pl, state] of [
  [{ errors: null, problem: 'on' }, 'Problems found', 'Wykryto problemy', 'warn'],
  [{ warnings: null, problem: 'on' }, 'Problems found', 'Wykryto problemy', 'warn'],
  [{ errors: null, warnings: null, problem: 'on' }, 'Problems found', 'Wykryto problemy', 'warn'],
  [{ errors: null }, 'Unavailable', 'Niedostępny', 'idle'],
  [{ warnings: null }, 'Unavailable', 'Niedostępny', 'idle'],
  [{ errors: null, warnings: null, problem: null }, 'Unavailable', 'Niedostępny', 'idle'],
  [{ errors: null, warnings: '2', problem: 'on' }, '2 warnings', '2 ostrzeżenia', 'warn'],
  [{ errors: '1', warnings: null, problem: 'on' }, '1 error', '1 błąd', 'error'],
  [{ problem: null }, /no problems|Auto checks: OK/, /brak problemów|Kontrole auto: OK/, 'ok'],
  [{}, /no problems|Auto checks: OK/, /brak problemów|Kontrole auto: OK/, 'ok'],
]) test(`disabled result entities never look fine: ${JSON.stringify(values)}`, async () => {
  const ha = server(), dom = browser();
  try {
    for (const language of ['en', 'pl']) for (const admin of [true, false]) {
      for (const variant of ['button', 'tile', 'compact']) {
        const card = await open(dom, hassOf(ha, { language, values, admin }), { variant });
        const shown = card.shadowRoot.querySelector('.hat-l'), text = shown.textContent, label = `${language} ${variant} admin=${admin}: ${text}`;
        const want = language === 'pl' ? pl : en;
        assert.ok(want instanceof RegExp ? want.test(text) : text.includes(want), label);
        assert.equal(shown.dataset.state, state, label);
        if (['Unavailable', 'Problems found'].includes(en)) {
          const said = card.shadowRoot.querySelector('[data-hat-open]').getAttribute('aria-label');
          assert.match(said, language === 'pl' ? /Encje Config Auditor z wynikiem audytu są wyłączone/ : /entities with the audit result are disabled/);
          if (!admin) assert.doesNotMatch(said, /Settings|Ustawienia/);
        }
        card.remove();
      }
      if (admin) continue;
      const card = await open(dom, hassOf(ha, { language, values, admin })), text = card.shadowRoot.textContent;
      if (values.errors === null) assert.doesNotMatch(text, /0 błędów|0 errors/, 'a disabled counter is not zero');
      if (en === 'Problems found') assert.match(text, language === 'pl' ? /Kontrole automatyczne wykryły problemy/ : /The automatic checks found problems/);
      card.remove();
    }
  } finally { dom.window.close(); }
});

test('"Audit failed" goes away without the Last audit entity too', async () => {
  const ha = server(), dom = browser('window.__now = Date.now(); Date.now = () => window.__now;');
  try {
    for (const how of ['counts', 'time']) {
      const hass = hassOf(ha, { values: { last_audit: null } });
      hass.callService = async () => { throw new Error('x'); };
      const card = await open(dom, hass, { variant: 'tile' }), shown = () => card.shadowRoot.querySelector('.hat-l').textContent;
      await card._smallRunAudit(); card.hass = { ...hass };
      assert.match(shown(), /Audit failed/);
      if (how === 'time') { dom.window.__now += 11 * 60000; card.hass = { ...hass }; assert.match(shown(), /no problems|Auto checks: OK/); }
      else { card.hass = { ...hass, states: { ...hass.states, 'sensor.config_auditor_errors': { state: '2', attributes: {} } } }; assert.match(shown(), /2 errors/); }
      card.remove();
    }
  } finally { dom.window.close(); }
});

test('a file name with "and" or "more" is not read as a count', async () => {
  const ha = server(), dom = browser();
  try {
    const card = await open(dom, hassOf(ha, { language: 'pl' }));
    for (const [text, expected] of [
      ['Found in packages/lights and switches.yaml:3 (password), a.yaml:1 (token) and 5 more. Values are not shown.', 'Znaleziono w packages/lights and switches.yaml:3 (password), a.yaml:1 (token) oraz w 5 innych miejscach. Wartości nie są wyświetlane.'],
      ['Found in packages/x and 2 more.yaml:3 (password). Values are not shown.', 'Znaleziono w packages/x and 2 more.yaml:3 (password). Wartości nie są wyświetlane.'],
      ['Found in lights and switches.yaml:3 (key) and 1 more. Values are not shown. Scan incomplete; more findings may exist.', 'Znaleziono w lights and switches.yaml:3 (key) oraz w 1 innym miejscu. Wartości nie są wyświetlane. Skan jest niepełny; mogą istnieć kolejne wyniki.'],
    ]) assert.equal(card._msg(text), expected);
  } finally { dom.window.close(); }
});

test('add-ons are called apps, with the older name beside it', () => {
  const copy = SOURCE.slice(SOURCE.indexOf('const AUDIT_COPY_PL'), SOURCE.indexOf('const AUDIT_COPY_PATTERNS'));
  for (const [, key, value] of copy.matchAll(/^ {2}("(?:[^"\\]|\\.)*"): ("(?:[^"\\]|\\.)*"),?$/gm)) {
    if (/\badd-?ons?\b/i.test(key)) assert.match(key, /\bapps?\b|\bApps?\b/, key);
    if (/\bdodat(ki|ków|ku|ek)\b/i.test(value)) assert.match(value, /aplikacj/i, value);
  }
  assert.match(SOURCE, /addons: \{ en: 'Apps & integrations', pl: 'Aplikacje i integracje' \}/);
});
