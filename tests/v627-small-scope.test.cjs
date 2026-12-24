'use strict';
// 6.2.7: the automatic checks do not look at apps (add-ons), so a small card
// without errors or warnings says what it covers and never a bare "No problems".
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');

const CARD = fs.readFileSync(process.env.CA_CARD || path.resolve(__dirname, '..', 'ha-config-auditor.js'), 'utf8');
const D = 'ha_config_auditor';
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const ENTITIES = { errors: ['sensor', '0', 'fail'], warnings: ['sensor', '0', 'warning'], not_checked: ['sensor', '0', 'skipped'],
  last_audit: ['sensor', '2026-12-23T07:00:00+00:00', 'last_audit'], problem: ['binary_sensor', 'off', 'problem'] };

async function small({ variant, language, admin = true, apps = 'unprotected', supervisor = true }) {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  const win = dom.window, calls = [];
  win.ResizeObserver = class { observe() {} disconnect() {} };
  win.eval(CARD);
  const entities = {}, states = {};
  for (const [object, [domain, state, key]] of Object.entries(ENTITIES)) {
    const id = `${domain}.config_auditor_${object}`;
    entities[id] = { entity_id: id, platform: D, translation_key: key };
    states[id] = { state, attributes: {} };
  }
  const hass = { language, themes: {}, entities, states, services: {}, user: { id: 'qa', is_admin: admin, is_active: true },
    config: { components: ['http', D, ...(supervisor ? ['hassio'] : [])], state: 'RUNNING' },
    connection: { connected: true, addEventListener() {}, removeEventListener() {} },
    callWS: async message => {
      calls.push(message);
      if (apps === 'unknown') throw new Error('unavailable');
      return { addons: [{ slug: 'qa', name: 'QA', state: 'started', protected: false }] };
    } };
  const card = win.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor', variant });
  card.hass = hass; win.document.body.append(card); card.hass = hass;
  await delay(20);
  const root = card.shadowRoot, hat = root.querySelector('.hat-l');
  const seen = { value: root.querySelector('.hat-l-value').textContent, said: root.querySelector('[data-hat-open]').getAttribute('aria-label'),
    state: hat.dataset.state, scoped: hat.classList.contains('ca-scoped'), css: root.querySelector('style').textContent, calls };
  win.close();
  return seen;
}

const TEXT = {
  en: { compact: 'Automatic checks: no problems · apps: see full card', short: 'Auto checks: OK · apps: full card',
    member: ['Automatic checks: no problems', 'Auto checks: OK'], said: /do not include apps \(add-ons\); check those in the full card/ },
  pl: { compact: 'Kontrole automatyczne: brak problemów · aplikacje: zobacz pełną kartę', short: 'Kontrole auto: OK · aplikacje: pełna karta',
    member: ['Kontrole automatyczne: brak problemów', 'Kontrole auto: OK'], said: /Nie obejmują aplikacji \(dodatków\); sprawdzisz je w pełnej karcie/ },
};

for (const [apps, what] of [['unprotected', 'an app with a critical finding'], ['unknown', 'apps that cannot be read']]) {
  test(`checks without findings and ${what}: the small card says what it covers`, async () => {
    for (const language of ['en', 'pl']) for (const variant of ['button', 'tile', 'compact']) {
      const seen = await small({ variant, language, apps }), label = `${language} ${variant}: ${seen.value}`;
      assert.equal(seen.value, TEXT[language][variant === 'compact' ? 'compact' : 'short'], label);
      assert.match(seen.said, TEXT[language].said, label);
      assert.equal(seen.state, 'idle', `${label}: not green`);
      assert.deepEqual(seen.calls, [], `${label}: a small card asks nothing`);
      // It wraps instead of being cut off with an ellipsis.
      assert.ok(seen.scoped, label);
      assert.match(seen.css, /\.hat-l\.ca-scoped \.hat-l-line\{white-space:normal;overflow:visible;text-overflow:clip/);
    }
  });
}

test('a household member gets the scope only, without a way to check apps', async () => {
  for (const language of ['en', 'pl']) for (const variant of ['button', 'tile', 'compact']) {
    const seen = await small({ variant, language, admin: false }), label = `${language} ${variant}: ${seen.value}`;
    assert.equal(seen.value, TEXT[language].member[variant === 'compact' ? 0 : 1], label);
    assert.doesNotMatch(seen.said, /full card|pełnej karcie/, label);
    assert.match(seen.said, language === 'pl' ? /Nie obejmują aplikacji/ : /do not include apps/, label);
    assert.deepEqual(seen.calls, [], label);
  }
});

test('without the Supervisor there are no apps to point to', async () => {
  for (const variant of ['button', 'tile', 'compact']) {
    const seen = await small({ variant, language: 'en', supervisor: false });
    assert.equal(seen.value, variant === 'compact' ? 'Automatic checks: no problems' : 'Auto checks: OK');
    assert.equal(seen.state, 'ok');
    assert.match(seen.said, /full audit in the panel checks more/);
  }
});
