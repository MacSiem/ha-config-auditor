// 6.2.2: the button, tile and compact sizes render on the Dashboard install
// (no integration) as they do with it. Home Assistant sets hass before it
// connects a card; the small sizes used to wait for the next hass update and
// stayed empty when none came. A tap opens the full card, which runs the
// browser-side audit.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');
const installDialogHarness = require('./helpers/native-dialog.cjs');

const SOURCES = ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js'];
const turns = async (n = 10) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };

function shell(source) {
  const errors = [];
  const vc = new VirtualConsole();
  vc.on('jsdomError', error => errors.push(String(error?.message || error)));
  vc.on('error', (...args) => errors.push(args.map(String).join(' ')));
  const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/lovelace/0', virtualConsole: vc });
  const win = dom.window;
  win.ResizeObserver = class { observe() {} disconnect() {} };
  installDialogHarness(win);
  win.addEventListener('error', event => errors.push(String(event.message)));
  win.addEventListener('unhandledrejection', event => errors.push(String(event.reason)));
  win.eval(fs.readFileSync(path.join(__dirname, '..', source), 'utf8'));
  return { dom, win, doc: win.document, errors };
}

function cardOnlyHass({ admin, language = 'en' }) {
  return { language, themes: {}, states: {}, entities: {}, services: { button: { press: {} } },
    user: { id: admin ? 'qa-admin' : 'qa-member', is_admin: admin, is_active: true, name: admin ? 'QA Admin' : 'QA Member' },
    config: { components: ['lovelace', 'http'], version: '2026.12.0' },
    callWS: async msg => { if (String(msg?.type).startsWith('ha_config_auditor/')) { const e = new Error('Unknown command.'); e.code = 'unknown_command'; throw e; } return []; },
    callApi: async () => ({}), callService: async () => {},
    connection: { connected: true, subscribeEvents: async () => () => {}, subscribeMessage: async () => () => {} } };
}

for (const source of SOURCES) {
  test(`${source}: small sizes render without the integration, for administrators and household members, in Home Assistant's order`, async () => {
    const s = shell(source);
    try {
      for (const admin of [true, false]) for (const language of ['en', 'pl']) for (const variant of ['button', 'tile', 'compact']) {
        for (const order of ['hass-before-connect', 'connect-before-hass']) {
          const label = `${variant} admin=${admin} ${language} ${order}`;
          const card = s.doc.createElement('ha-config-auditor');
          card.setConfig({ type: 'custom:ha-config-auditor', variant });
          const hass = cardOnlyHass({ admin, language });
          if (order === 'hass-before-connect') { card.hass = hass; s.doc.body.append(card); }
          else { s.doc.body.append(card); card.hass = hass; }
          await turns();
          const open = card.shadowRoot.querySelector('[data-hat-open]');
          assert.ok(open, `${label}: summary rendered`);
          assert.ok(card.shadowRoot.querySelector(`.hat-l[data-variant="${variant}"]`), label);
          assert.ok(card.shadowRoot.querySelector('.hat-l ha-icon[icon], .hat-l-icon'), `${label}: icon`);
          const text = card.shadowRoot.querySelector('.hat-l').textContent;
          assert.match(text, /Config Auditor/, `${label}: name`);
          assert.match(text, language === 'pl' ? /Brak danych audytu/ : /No audit data/, `${label}: neutral state`);
          assert.equal(card.shadowRoot.querySelectorAll('[data-hat-action]').length, 0, `${label}: no action without the integration`);
          // Moved by the dashboard (disconnect and connect again): still rendered.
          card.remove(); s.doc.body.append(card); await turns();
          assert.ok(card.shadowRoot.querySelector('[data-hat-open]'), `${label}: rendered after a move`);
          card.remove();
        }
      }
      assert.deepEqual(s.errors, []);
    } finally { s.dom.window.close(); }
  });

  for (const admin of [true, false]) {
    test(`${source}: a tap on a small size opens the full card without the integration (admin=${admin})`, async () => {
      const s = shell(source);
      try {
        for (const variant of ['button', 'tile', 'compact']) {
          const card = s.doc.createElement('ha-config-auditor');
          card.setConfig({ type: 'custom:ha-config-auditor', variant });
          card.hass = cardOnlyHass({ admin });
          s.doc.body.append(card);
          await turns();
          card.shadowRoot.querySelector('[data-hat-open]').click();
          await turns(5);
          const all = []; const walk = root => { for (const el of root.querySelectorAll('*')) { all.push(el); if (el.shadowRoot) walk(el.shadowRoot); } }; walk(s.doc);
          const full = all.filter(el => el.localName === 'ha-config-auditor' && el !== card);
          assert.equal(full.length, 1, `${variant}: the full card in the dialog`);
          assert.equal(full[0]._raw.variant, 'full');
          for (let i = 0; i < 100 && admin && (full[0]._loading || !full[0]._auditData); i++) await new Promise(r => setTimeout(r, 10));
          await turns(20);
          assert.ok(full[0].shadowRoot.innerHTML.length > 0, `${variant}: full card rendered`);
          if (admin) {
            assert.ok(full[0]._auditData.findings.info.find(item => item.id === 'server_checks_unavailable'), `${variant}: browser-side audit, server checks named`);
            assert.ok(full[0].shadowRoot.querySelectorAll('.tab-button').length > 0, `${variant}: tabs`);
          } else {
            assert.match(full[0].shadowRoot.textContent, /administrator/, `${variant}: member sees the admin-only state`);
          }
          for (const dialog of all.filter(el => el.localName === 'dialog' && el.open)) dialog.close();
          for (const el of [...s.doc.body.children]) el.remove();
          await turns(5);
        }
        assert.deepEqual(s.errors, []);
      } finally { s.dom.window.close(); }
    });
  }
}
