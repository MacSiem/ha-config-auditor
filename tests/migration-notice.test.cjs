// 6.2.2: nothing to migrate. The Dashboard (card-only) install is a complete
// installation and the integration settles the card source by itself, so the
// card shows no migration, card-only or double-load notice to anyone, links to
// no README steps and writes no notice keys. Without the integration the server
// checks are named as not available, neutrally and without steps.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM, VirtualConsole } = require('jsdom');
const OWN = '/ha_config_auditor/ha-config-auditor.js?v=6.2.3';
const HACS = '/hacsfiles/ha-config-auditor/ha-config-auditor.js?hacstag=1181';
const CARD_ONLY = ['lovelace', 'http'];
const WITH_INTEGRATION = ['lovelace', 'http', 'ha_config_auditor'];
const ADMIN = { id: 'qa-admin', is_admin: true, is_active: true };
const MEMBER = { id: 'qa-member', is_admin: false };
const NOTICE_TEXT = /migrat|HACS installed only|HACS zainstalował tylko|Switch the Config Auditor resource|Przełącz zasób|also loads from|ładuje się też z|README/i;

function setup(source, { scripts = [], language = 'en', components, user = ADMIN } = {}) {
  const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>', { runScripts: 'dangerously', url: 'http://qa.invalid/lovelace/0', virtualConsole: new VirtualConsole() });
  const doc = dom.window.document;
  // Resource <script> elements as Home Assistant adds them (not executed by jsdom).
  for (const src of scripts) { const s = doc.createElement('script'); s.type = 'module-qa'; s.setAttribute('src', src); doc.head.append(s); }
  dom.window.performance.getEntriesByType = type => type === 'resource' ? scripts.map(name => ({ name: 'http://qa.invalid' + name })) : [];
  dom.window.eval(fs.readFileSync(source, 'utf8'));
  const hass = { language, themes: {}, states: {}, user, config: components ? { components, version: '2026.12.0' } : { version: '2026.12.0' },
    callWS: async msg => { if (['ha_config_auditor/audit','ha_config_auditor/audit/cached'].includes(msg.type)) { const e = new Error('Unknown command.'); e.code = 'unknown_command'; throw e; } return []; },
    callApi: async () => ({}), connection: { connected: true, subscribeEvents: async () => () => {}, subscribeMessage: async () => () => {} } };
  const mount = (config = {}) => { const card = doc.createElement('ha-config-auditor'); card.setConfig({ title: 'Example', show_support: false, ...config }); doc.body.append(card); card.hass = hass; return card; };
  return { dom, mount };
}

for (const source of ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js']) {
  test(source + ': no installation notice in any state, language or role', () => {
    for (const language of ['en', 'pl']) for (const components of [CARD_ONLY, WITH_INTEGRATION, undefined]) {
      for (const scripts of [[OWN], [HACS], [OWN, HACS], ['/local/ha-config-auditor.js']]) for (const user of [ADMIN, MEMBER, { ...ADMIN, is_active: false }]) {
        const f = setup(source, { scripts, language, components, user });
        const label = `${language} ${components ? components.join('+') : 'unknown'} ${scripts.join(',')} admin=${user.is_admin}`;
        try {
          for (const config of [{}, { variant: 'compact' }, { variant: 'tile' }, { variant: 'button' }]) {
            const root = f.mount(config).shadowRoot;
            assert.equal(root.querySelector('.migration-notice, .migration-dismiss, a.migration-link, [data-notice]'), null, label);
            assert.doesNotMatch(root.textContent, NOTICE_TEXT, label);
            assert.doesNotMatch(root.innerHTML, /github\.com\/MacSiem\/ha-config-auditor#/, label);
          }
          assert.deepEqual(Object.keys(f.dom.window.localStorage).filter(key => key.includes('notice')), [], label);
        } finally { f.dom.window.close(); }
      }
    }
    const code = fs.readFileSync(source, 'utf8');
    assert.doesNotMatch(code, /_migrationNotice|_caForeignCardCopy|migration-notice|card-only-notice|#migrating-from|#migracja-z/);
  });

  for (const language of ['en', 'pl']) {
    test(`${source}: card only names the server checks as not available, neutrally (${language})`, async () => {
      const f = setup(source, { language, components: CARD_ONLY, scripts: [HACS] });
      try {
        const card = f.mount();
        for (let i = 0; i < 100 && (card._loading || !card._auditData); i++) await new Promise(r => setTimeout(r, 10));
        const info = card._auditData.findings.info.find(item => item.id === 'server_checks_unavailable');
        assert.ok(info, 'the limitation is listed, never as passed');
        assert.equal(info.fix, 'The Config Auditor integration runs these checks on the server (Settings → Devices & services).');
        assert.equal(card._msg(info.fix), language === 'pl'
          ? 'Te kontrole wykonuje na serwerze integracja Config Auditor (menu Ustawienia → Urządzenia oraz usługi).' : info.fix);
        if (language === 'pl') assert.doesNotMatch(card._msg(info.fix), /Urządzenia i usługi/);
        assert.doesNotMatch(card._msg(info.fix), /Install|Zainstaluj|README/);
        card.setActiveTab('critical');
        await new Promise(r => setTimeout(r, 20));
        assert.doesNotMatch(card.shadowRoot.textContent, NOTICE_TEXT);
      } finally { f.dom.window.close(); }
    });
  }
}
