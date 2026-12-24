'use strict';
// 6.2.7: a redraw from the background keeps the question of "Clear saved reports"
// and does not lose a press; a change of what it asks about takes it away.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');
const installDialogHarness = require('./helpers/native-dialog.cjs');

const CARD = fs.readFileSync(process.env.CA_CARD || path.resolve(__dirname, '..', 'ha-config-auditor.js'), 'utf8');
const D = 'ha_config_auditor';
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const until = async (check, ms = 8000) => { for (const end = Date.now() + ms; !check() && Date.now() < end;) await delay(10); return check(); };
const deep = (root, out = []) => { for (const node of root.querySelectorAll('*')) { out.push(node); if (node.shadowRoot) deep(node.shadowRoot, out); } return out; };

async function open(cardConfig = {}) {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  const win = dom.window, reports = new Map();
  let audits = 0;
  win.ResizeObserver = class { observe() {} disconnect() {} };
  installDialogHarness(win);
  win.URL.createObjectURL = () => 'blob:qa'; win.URL.revokeObjectURL = () => {};
  win.HTMLAnchorElement.prototype.click = () => {};
  win.eval(CARD);
  const hass = {
    language: 'en', themes: {}, states: {}, entities: {}, services: {}, user: { id: 'qa', is_admin: true },
    config: { components: ['http', D], state: 'RUNNING' },
    connection: { connected: true, subscribeEvents: async () => () => {}, addEventListener() {}, removeEventListener() {} },
    callWS: async sent => {
      const message = JSON.parse(JSON.stringify(sent));
      if (message.type === `${D}/reports/import`) { for (const report of message.reports) reports.set(report.id, report); return { imported: 1, total: reports.size }; }
      if (message.type === `${D}/reports/clear`) { reports.clear(); return { removed: 1 }; }
      if (message.type === `${D}/reports/list`) return { reports: [...reports.values()] };
      if (message.type.includes('/audit')) return { version: '6.2.7', generated_at: new Date(Date.now() - 3600000 + ++audits * 1000).toISOString(), findings: [], report_source: { confirmed: false } };
      if (message.type === 'config_entries/get') return [{ domain: D, disabled_by: null, state: 'loaded', source: 'user' }];
      throw Object.assign(new Error('unknown'), { code: 'unknown_command' });
    },
    callApi: async () => { throw new Error('unavailable'); },
  };
  const card = win.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor', ...cardConfig });
  card.hass = hass; win.document.body.append(card); card.hass = hass;
  return { win, card };
}
const one = (win, selector) => deep(win.document).find(node => node.matches(selector));
const press = async (win, selector) => { assert.ok(await until(() => one(win, selector) && !one(win, selector).disabled), selector); one(win, selector).click(); await delay(30); };

const confirm = win => one(win, '.report-clear-confirm');
async function armed() {
  const app = await open();
  await press(app.win, '.report-save');
  await press(app.win, '.report-clear');
  assert.ok(confirm(app.win));
  return app;
}
const count = card => card._savedReports.length;

test('a new audit in the background keeps the question', async () => {
  const { win, card } = await armed();
  await card._runAudit(false); await card._runAudit(); await delay(50);
  assert.ok(confirm(win), 'the question is still there');
  await press(win, '.report-clear-confirm');
  assert.equal(count(card), 0);
});

for (const [what, change] of [
  ['the account', card => { card.hass = { ...card._hass, user: { id: 'other', is_admin: true } }; }],
  ['the connection', card => { card.hass = { ...card._hass, connection: { ...card._hass.connection } }; }],
  ['the card scope', card => { card.setConfig({ type: 'custom:ha-config-auditor', storage_key: 'second' }); }],
  ['the list of saved reports', async (card, win) => { await card._runAudit(); await press(win, '.report-save'); }],
]) {
  test(`a change of ${what} takes the question away`, async () => {
    const { win, card } = await armed();
    await change(card, win); await delay(100);
    assert.ok(!confirm(win));
  });
}

const pointer = (win, node, type) => node.dispatchEvent(new win.MouseEvent(type, { button: 0, bubbles: true, composed: true, cancelable: true }));
const key = (win, node, type) => node.dispatchEvent(new win.KeyboardEvent(type, { key: ' ', bubbles: true, composed: true, cancelable: true }));

for (const [how, down, up] of [['a pointer', 'pointerdown', 'pointerup'], ['Space', 'keydown', 'keyup']]) {
  test(`a redraw between the press and the release of ${how} does not lose the click`, async () => {
    const { win, card } = await armed();
    const button = confirm(win), send = how === 'Space' ? key : pointer;
    send(win, button, down);
    card._updateReportControls();
    assert.ok(button.isConnected, 'the pressed button stays on the page');
    send(win, button, up); button.click();
    await delay(30);
    assert.equal(count(card), 0);
    assert.ok(!confirm(win));
  });
}

test('a press let go elsewhere draws what waited', async () => {
  const { win, card } = await armed();
  const button = confirm(win);
  pointer(win, button, 'pointerdown');
  card._updateReportControls();
  assert.ok(button.isConnected);
  pointer(win, win.document.body, 'pointerup');
  assert.ok(await until(() => !button.isConnected, 2000), 'drawn after the release');
  assert.ok(confirm(win));
});

// Pressed, a redraw waits, let go elsewhere, pressed again before the wait ends.
async function pressedAgain(selector) {
  const app = await armed();
  const first = confirm(app.win);
  pointer(app.win, first, 'pointerdown');
  app.card._updateReportControls();
  pointer(app.win, app.win.document.body, 'pointerup');
  await delay(100);
  const button = one(app.win, selector);
  pointer(app.win, button, 'pointerdown');
  return { ...app, button };
}

test('the same button pressed again after a release elsewhere keeps its click', async () => {
  const { win, card, button } = await pressedAgain('.report-clear-confirm');
  await delay(500);
  assert.ok(button.isConnected, 'the pressed button stays on the page');
  pointer(win, button, 'pointerup'); button.click();
  await delay(30);
  assert.equal(count(card), 0);
});

test('another button pressed after a release elsewhere keeps its click', async () => {
  const { win, card, button } = await pressedAgain('.report-clear-cancel');
  assert.ok(button.isConnected, 'the pressed button stays on the page');
  await delay(500);
  assert.ok(button.isConnected);
  pointer(win, button, 'pointerup'); button.click();
  await delay(30);
  assert.ok(!confirm(win), 'cancelled');
  assert.equal(count(card), 1);
});

test('what waited is drawn after the new press is let go elsewhere too', async () => {
  const { win, button } = await pressedAgain('.report-clear-cancel');
  pointer(win, win.document.body, 'pointerup');
  assert.ok(await until(() => !button.isConnected, 2000), 'drawn after the release');
});

// The card's timers run on a clock that only the test moves.
function stopClock(win) {
  const timers = new Map(), real = win.clearTimeout.bind(win);
  let now = 0, ids = 1e9;
  win.setTimeout = (fn, ms = 0) => { timers.set(++ids, { fn, at: now + ms }); return ids; };
  win.clearTimeout = id => { if (!timers.delete(id)) real(id); };
  return ms => {
    now += ms;
    for (const [id, timer] of [...timers].sort((a, b) => a[1].at - b[1].at)) if (timer.at <= now && timers.delete(id)) timer.fn();
  };
}

test('a release that never comes holds the redraw for 10 s at most', async () => {
  const { win, card } = await armed();
  const button = confirm(win), advance = stopClock(win);
  pointer(win, button, 'pointerdown');
  card._updateReportControls();
  advance(9999);
  assert.ok(button.isConnected, 'still waiting for the release');
  advance(1);
  assert.ok(!button.isConnected, 'drawn without a release');
  assert.ok(confirm(win));
});

test('a held Space is one press: its repeats do not restart the wait, and it acts once', async () => {
  const { win, card } = await armed();
  const button = confirm(win), advance = stopClock(win);
  const repeat = () => button.dispatchEvent(new win.KeyboardEvent('keydown', { key: ' ', repeat: true, bubbles: true, composed: true, cancelable: true }));
  key(win, button, 'keydown');
  card._updateReportControls();
  advance(9000);
  repeat(); repeat();
  assert.ok(button.isConnected, 'the pressed button stays on the page');
  advance(1000);
  assert.ok(!button.isConnected, 'the wait counts from the first keydown');
});

test('a held Space clears once when it is released', async () => {
  const { win, card } = await armed();
  const button = confirm(win);
  key(win, button, 'keydown');
  card._updateReportControls();
  for (let i = 0; i < 3; i++) button.dispatchEvent(new win.KeyboardEvent('keydown', { key: ' ', repeat: true, bubbles: true, composed: true, cancelable: true }));
  assert.ok(button.isConnected, 'the pressed button stays on the page');
  assert.equal(count(card), 1);
  key(win, button, 'keyup'); button.click();
  await delay(30);
  assert.equal(count(card), 0);
  assert.ok(!confirm(win));
});
