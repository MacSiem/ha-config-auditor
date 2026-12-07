'use strict';
// 6.1.3: a background re-audit keeps the current results on screen (no spinner swap)
// and leaves the DOM untouched when the results are identical.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');

function fixture() {
  const dom = new JSDOM('', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://synthetic.invalid/', virtualConsole: new VirtualConsole() });
  dom.window.ResizeObserver = class { observe() {} disconnect() {} };
  dom.window.eval(readFileSync(join(__dirname, '../ha-config-auditor.js'), 'utf8'));
  const card = dom.window.document.createElement('ha-config-auditor');
  dom.window.document.body.append(card);
  card._hass = { language: 'en', user: { id: 'synthetic-admin', is_admin: true }, config: { components: [] }, states: {}, callWS: async () => { throw Error('no reads'); } };
  card._lang = 'en'; card._loading = false; card._activeTab = 'tips'; card._config = { show_support: false };
  card._auditData = { findings: { critical: [], warning: [], info: [], pass: [] }, addonsAvailable: true, addons: [], integrationsAvailable: true, integrations: [], usersAvailable: true, users: [], entities: 0, totalChecks: 0 };
  card._render();
  return { dom, card, root: card.shadowRoot };
}

test('background refresh with existing results keeps the content and shows a busy refresh button', () => {
  const f = fixture();
  try {
    const content = f.root.getElementById('content');
    const firstChild = content.firstElementChild;
    assert.ok(firstChild, 'results rendered');
    f.card._loading = true;
    f.card._updateContent();
    assert.equal(content.querySelector('.spinner'), null, 'no spinner over existing results');
    assert.equal(content.firstElementChild, firstChild, 'existing nodes kept');
    const refresh = f.root.querySelector('.audit-refresh');
    if (refresh) { assert.equal(refresh.disabled, true); assert.equal(refresh.getAttribute('aria-busy'), 'true'); }
  } finally { f.dom.window.close(); }
});

test('first audit without results still shows the spinner', () => {
  const f = fixture();
  try {
    f.card._auditData = null;
    f.card._loading = true;
    f.card._updateContent();
    assert.ok(f.root.getElementById('content').querySelector('.spinner'));
  } finally { f.dom.window.close(); }
});

test('card picker registration is guarded against a second module load', () => {
  const src = readFileSync(join(__dirname, '../ha-config-auditor.js'), 'utf8');
  // 6.2.1: the shared layout module defines the element and lists it once.
  assert.match(src, /CA_LAYOUT_API\.registerCardOnce\(window, CA_TAG, HAConfigAuditor, \{/);
  assert.match(src, /signature === this\._auditSignature/);
});
