'use strict';
// 6.2.7: a held Enter or Space acts once on every button of the card, of the window
// opened from a small card and of the export dialog. A browser turns each repeated
// Enter into another click unless the repeated keydown is cancelled. jsdom has no
// such default action, so the test checks the cancellation itself.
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
// Every button on the page now: a repeated key is cancelled, the first one is left to the browser.
// The first press is released again, as a person would.
function held(win, seen) {
  for (const node of deep(win.document).filter(item => item.matches('button, summary'))) {
    const name = node.getAttribute('data-export') || node.className || (node.hasAttribute('data-close') ? 'close' : node.localName);
    seen.add(name.replace(/ active$/, '').trim());
    for (const key of ['Enter', ' ']) {
      const first = new win.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, composed: true });
      node.dispatchEvent(first);
      assert.ok(!first.defaultPrevented, `${name} "${key}" first press`);
      node.dispatchEvent(new win.KeyboardEvent('keyup', { key, bubbles: true, cancelable: true, composed: true }));
      const repeat = new win.KeyboardEvent('keydown', { key, repeat: true, bubbles: true, cancelable: true, composed: true });
      node.dispatchEvent(repeat);
      assert.ok(repeat.defaultPrevented, `${name} "${key}" held`);
    }
  }
}

for (const [where, config] of [['the card', {}], ['the window of a small card', { variant: 'tile' }]]) {
  test(`a held Enter or Space acts once on every button of ${where}`, async () => {
    const { win } = await open(config), seen = new Set();
    if (config.variant) await press(win, '[data-hat-open]');
    await press(win, '.report-save'); held(win, seen);
    await press(win, '.report-export'); held(win, seen);
    await press(win, '[data-export="cancel"]');
    await press(win, '.report-clear'); held(win, seen);
    await press(win, '.report-clear-confirm'); held(win, seen);
    const expected = ['audit-refresh', 'tab-button', 'intro-dismiss', 'support-dismiss', 'summary', 'report-save', 'report-export', 'report-clear', 'report-clear-confirm', 'report-clear-cancel', 'report-undo', 'refresh', 'save', 'cancel'];
    if (config.variant) expected.push('close');
    for (const name of expected) assert.ok([...seen].some(item => item.split(' ').includes(name)), `${name} was on the page: ${[...seen]}`);
  });
}

test('a held key on a small card opens one window', async () => {
  const { win } = await open({ variant: 'tile' });
  assert.ok(await until(() => one(win, '[data-hat-open]')));
  const node = one(win, '[data-hat-open]');
  node.focus();
  node.dispatchEvent(new win.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, composed: true }));
  await delay(30);
  // The window takes the focus, so the repeats of the held key reach its button:
  // one that is not cancelled presses it and closes the window again.
  let focused = win.document.activeElement;
  while (focused?.shadowRoot?.activeElement) focused = focused.shadowRoot.activeElement;
  const target = focused?.matches('button') ? focused : one(win, '[data-close]');
  assert.ok(target, 'a button of the window');
  const repeat = new win.KeyboardEvent('keydown', { key: 'Enter', repeat: true, bubbles: true, cancelable: true, composed: true });
  target.dispatchEvent(repeat);
  assert.ok(repeat.defaultPrevented, 'the repeat on the window is cancelled');
  assert.equal(deep(win.document).filter(item => item.localName === 'dialog').length, 1);
});
