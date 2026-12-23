'use strict';
// Home Assistant 2026.12 calls the Add-ons page "Apps" (PL "Aplikacje"); 2025.2 still says
// "Add-ons" ("Dodatki"). Fixes name both, and the Polish keys of earlier audits still resolve.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');

const EN = 'Settings → Apps (Add-ons in older Home Assistant)';
const PL = 'Ustawienia → Aplikacje (w starszych wersjach: Dodatki)';
const SOURCES = ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js'];

async function audit(source, addons) {
  const dom = new JSDOM('<!doctype html><body></body>', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/', virtualConsole: new VirtualConsole() });
  dom.window.eval(fs.readFileSync(path.join(__dirname, '..', source), 'utf8'));
  const card = dom.window.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor' });
  dom.window.document.body.append(card);
  const conn = new dom.window.EventTarget(); conn.connected = true;
  const hass = { user: { id: 'synthetic-admin', is_admin: true }, language: 'en', states: {}, themes: { darkMode: false },
    config: { components: [], version: '2026.10.0' }, connection: conn,
    callWS: async msg => {
      if (msg.type === 'supervisor/api' && msg.endpoint === '/addons') return { addons };
      if (['ha_config_auditor/audit', 'ha_config_auditor/audit/cached'].includes(msg.type)) return { version: '6.1.0', findings: [] };
      if (msg.type === 'config/auth/list' || msg.type === 'config_entries/get' || msg.type === 'auth/refresh_tokens') return [];
      throw new Error('Fixture not available');
    },
    callApi: async () => { throw new Error('Fixture not available'); }, callService: async () => ({}) };
  card.hass = hass;
  for (let i = 0; i < 120 && (card._loading || !card._auditData); i++) await new Promise(r => setTimeout(r, 10));
  assert.ok(!card._loading && card._auditData && !card._auditData.error, 'audit completed');
  const en = card._renderFindings(card._auditData);
  card.hass = { ...hass, language: 'pl' };
  const pl = card._renderFindings(card._auditData);
  return { dom, card, en, pl };
}

for (const source of SOURCES) {
  for (const [name, addons, en, pl] of [
    ['known update', [{ name: 'Known', version: '1.0', version_latest: '1.1', update_available: true }],
      `Update addons via ${EN}`, `Zaktualizuj dodatki w menu ${PL}`],
    ['unknown update status', [{ name: 'A', update_available: null }],
      `Review add-on update status in ${EN} and refresh the audit.`, `Sprawdź dostępność aktualizacji w menu ${PL} i odśwież audyt.`],
  ]) {
    test(`${source}: ${name} names the Apps page for new and older Home Assistant`, async () => {
      const r = await audit(source, addons);
      try {
        assert.ok(r.en.includes(en), r.en);
        assert.ok(r.pl.includes(pl), r.pl);
        assert.doesNotMatch(r.en + r.pl, /Settings → Add-ons|Ustawienia → Dodatki/);
      } finally { r.dom.window.close(); }
    });
  }

  test(`${source}: Polish keys of earlier audits still resolve, to the new path`, async () => {
    const r = await audit(source, []);
    try {
      r.card._lang = 'pl';
      for (const [old, current, translated] of [
        ['Update addons via Settings → Add-ons', `Update addons via ${EN}`, `Zaktualizuj dodatki w menu ${PL}`],
        ['Review add-on update status in Settings → Add-ons and refresh the audit.', `Review add-on update status in ${EN} and refresh the audit.`, `Sprawdź dostępność aktualizacji w menu ${PL} i odśwież audyt.`],
        ['Update HACS addon from Settings → Add-ons', `Update HACS addon from ${EN}`, `Zaktualizuj HACS w menu ${PL}`],
      ]) {
        assert.equal(r.card._msg(old), translated, old);
        assert.equal(r.card._msg(current), translated, current);
      }
    } finally { r.dom.window.close(); }
  });

  test(`${source}: no finding points to Settings → Add-ons alone`, () => {
    const code = fs.readFileSync(path.join(__dirname, '..', source), 'utf8').replace(/\\u2192/g, '→');
    assert.doesNotMatch(code, /fix: '[^']*Settings → Add-ons/);
    assert.equal(code.split(`fix: 'Update HACS addon from ${EN}'`).length, 2);
  });
}
