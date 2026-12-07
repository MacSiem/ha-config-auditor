// 6.2.1: the visual editor is Home Assistant's own ha-form with the shared card
// layout schema (size, title, tabs, appearance, interactions). Home Assistant's
// form keeps focus and selection itself; the editor must keep the same form
// node across config echoes and keep every key it does not own.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');

for (const source of ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js']) {
  function fixture(config = {
    type: 'custom:ha-config-auditor', title: 'Before', show_support: false, storage_key: 'kitchen', compact: true,
    future_setting: { enabled: true, names: ['retained'] },
  }) {
    const dom = new JSDOM('<!doctype html><body></body>', { runScripts: 'dangerously', url: 'http://qa.invalid/', pretendToBeVisual: true, virtualConsole: new VirtualConsole() });
    dom.window.eval(readFileSync(path.join(__dirname, '..', source), 'utf8'));
    const editor = dom.window.document.createElement('ha-config-auditor-editor');
    editor.setConfig(config);
    dom.window.document.body.append(editor);
    const events = [];
    dom.window.document.body.addEventListener('config-changed', event => events.push(event.detail.config));
    return { dom, editor, form: () => editor.shadowRoot.querySelector('ha-form'), events };
  }
  const change = (f, value) => f.form().dispatchEvent(new f.dom.window.CustomEvent('value-changed', { detail: { value }, bubbles: true, composed: true }));

  test(`${source}: the editor is one ha-form that survives config echoes`, () => {
    const f = fixture();
    try {
      const form = f.form();
      assert.ok(form, 'ha-form');
      assert.equal(form.data.title, 'Before');
      assert.deepEqual(JSON.parse(JSON.stringify(form.data.tabs)), ['overview', 'critical', 'addons', 'network', 'users', 'tips'], 'defaults shown as values');
      const names = JSON.stringify(form.schema);
      for (const name of ['variant', 'title', 'tabs', 'default_tab', 'show_header', 'appearance', 'tap_target', 'quick_actions']) assert.match(names, new RegExp(`"${name}"`));
      assert.equal(form.computeLabel({ name: 'variant' }), 'Card size');
      change(f, { ...form.data, title: 'After' });
      assert.equal(f.events.length, 1);
      f.editor.setConfig({ ...f.events[0] });
      assert.equal(f.form(), form, 'the same form node, so Home Assistant keeps focus and selection');
      assert.equal(f.form().data.title, 'After');
      f.editor.remove(); f.dom.window.document.body.append(f.editor);
      change(f, { ...f.form().data, title: 'Again' });
      assert.equal(f.events.length, 2, 'one listener after a reconnect');
    } finally { f.dom.window.close(); }
  });

  test(`${source}: keys the form does not own are kept and defaults are not written`, () => {
    const f = fixture();
    try {
      change(f, { ...f.form().data, title: 'After' });
      const config = f.events[0];
      assert.equal(config.title, 'After');
      assert.equal(config.show_support, false);
      assert.equal(config.storage_key, 'kitchen');
      assert.equal(config.compact, true);
      assert.deepEqual(JSON.parse(JSON.stringify(config.future_setting)), { enabled: true, names: ['retained'] });
      for (const key of ['tabs', 'default_tab', 'show_header', 'show_help', 'appearance', 'accent', 'tap_target', 'quick_actions']) assert.equal(key in config, false, key);
      change(f, { ...f.form().data, variant: 'tile' });
      assert.equal(f.events[1].variant, 'tile');
      const { variant, ...cleared } = f.form().data;
      change(f, cleared);
      assert.deepEqual(JSON.parse(JSON.stringify(f.events[2])), JSON.parse(JSON.stringify(config)), 'clearing the size restores the YAML');
    } finally { f.dom.window.close(); }
  });

  test(`${source}: labels follow the Home Assistant language`, () => {
    const f = fixture();
    try {
      f.editor.hass = { language: 'pl' };
      assert.equal(f.form().computeLabel({ name: 'variant' }), 'Rozmiar karty');
      assert.match(JSON.stringify(f.form().schema), /Wyniki/);
    } finally { f.dom.window.close(); }
  });
}
