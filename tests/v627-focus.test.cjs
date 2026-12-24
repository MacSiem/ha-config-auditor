'use strict';
// 6.2.7: a button that redraws the card or the export window, or is disabled while
// it works, does not leave the keyboard focus on <body>.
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

// The focused element, through the shadow roots.
const focused = win => { let node = win.document.activeElement; while (node?.shadowRoot?.activeElement) node = node.shadowRoot.activeElement; return node; };
const name = node => node?.getAttribute('data-export') || node?.className || node?.localName;
const use = async (win, selector) => { assert.ok(await until(() => one(win, selector) && !one(win, selector).disabled), selector); one(win, selector).focus(); one(win, selector).click(); };
const on = async (win, expected) => {
  await until(() => name(focused(win)) === expected, 2000);
  assert.equal(name(focused(win)), expected);
  assert.ok(!focused(win).disabled);
};

for (const [where, config] of [['the card', {}], ['the window of a small card', { variant: 'tile' }]]) {
  test(`keyboard focus is never lost on the report buttons of ${where}`, async () => {
    const { win } = await open(config);
    if (config.variant) await press(win, '[data-hat-open]');
    await use(win, '.report-save'); await on(win, 'report-export');
    await use(win, '.report-export'); await on(win, 'filename');
    await use(win, '[data-export="refresh"]');
    assert.ok(!focused(win).disabled, 'not on a disabled button while the preview is built');
    await on(win, 'refresh');
    await use(win, '[data-export="save"]');
    assert.ok(!focused(win).disabled, 'not on a disabled button during the download');
    await on(win, 'refresh');
    await use(win, '[data-export="cancel"]'); await on(win, 'report-export');
    await use(win, '.report-clear'); await on(win, 'report-clear');
    await use(win, '.report-clear-confirm'); await on(win, 'report-save');
    await use(win, '.report-undo'); await on(win, 'report-clear');
  });
}

test('focus survives a redraw of the report section', async () => {
  const { win, card } = await open();
  await use(win, '.report-save'); await on(win, 'report-export');
  one(win, '.report-diagnostics summary').focus();
  card._updateReportControls();
  assert.equal(focused(win)?.localName, 'summary');
  // Closing the export window after the card redrew its buttons.
  await use(win, '.report-export'); await on(win, 'filename');
  card._updateReportControls();
  await use(win, '[data-export="cancel"]'); await on(win, 'report-export');
  // While the audit runs the button is disabled: the focus comes back afterwards.
  card._loading = true; card._updateReportControls();
  assert.ok(focused(win) && focused(win) !== win.document.body && !focused(win).disabled);
  card._loading = false; card._updateReportControls();
  await on(win, 'report-export');
});

test('audit refresh keeps the focus', async () => {
  const { win } = await open();
  await use(win, '.audit-refresh'); await delay(100); await on(win, 'audit-refresh');
});

// Somewhere else on the dashboard.
const elsewhere = win => { const field = win.document.createElement('input'); win.document.body.append(field); field.focus(); return field; };

test('a redraw does not take the focus of a user outside the card', async () => {
  const { win, card } = await open();
  await use(win, '.report-save'); await on(win, 'report-export');
  let field = elsewhere(win);
  card._updateReportControls();
  assert.equal(win.document.activeElement, field);
  // Held for a disabled button while the audit ran, then the user went elsewhere.
  await use(win, '.report-export'); await on(win, 'filename');
  await use(win, '[data-export="cancel"]'); await on(win, 'report-export');
  card._loading = true; card._updateReportControls();
  field = elsewhere(win);
  card._loading = false; card._updateReportControls();
  assert.equal(win.document.activeElement, field);
});

test('the file name field keeps the focus while the preview is built', async () => {
  const { win } = await open();
  await use(win, '.report-save'); await on(win, 'report-export');
  await use(win, '.report-export'); await on(win, 'filename');
  await use(win, '[data-export="refresh"]');
  one(win, '[data-export="filename"]').focus();
  await delay(200);
  assert.ok(await until(() => !one(win, '[data-export="save"]').disabled), 'the preview was built');
  assert.equal(name(focused(win)), 'filename');
});

test('closing the export window during an audit leaves the focus on an enabled button', async () => {
  const { win, card } = await open();
  await use(win, '.report-save'); await on(win, 'report-export');
  await use(win, '.report-export'); await on(win, 'filename');
  card._loading = true; card._invalidateReportContext(); card._updateReportControls();
  assert.ok(one(win, '.report-export').disabled);
  await use(win, '[data-export="cancel"]'); await delay(30);
  const node = focused(win);
  assert.ok(node && node !== win.document.body && node.localName === 'button' && !node.disabled, `focus on ${node?.localName} ${node?.className}`);
});
