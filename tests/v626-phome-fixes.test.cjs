'use strict';
// 6.2.6 P-HOME findings on a real Home Assistant:
// 1. The pagination helper was never called by any list; it was removed.
//    6.2.7 pages the add-on and user lists only.
// 2. Overview counters: the premium stat-card padding (18px !important) left
//    a narrow counter about 60px for its label, so Polish labels ran past it.
// 3. Small cards count the automatic checks (audit entities); the full audit
//    checks more. The small card keeps the plain count, says "Automatic
//    checks" where there is room and holds the full sentence in its title and
//    spoken label; the Overview says what small cards and sensors show.
// 4. The full card's tab reads "Apps & integrations" like the card editor.
// 5. Household small cards: no Run audit button; the admin-only reason is in
//    the title and spoken label, and every clipped line has a full title.
// 6. Household full card: an information state with padding, an icon, the
//    automatic checks when available and no links to admin settings.
// 7. Plain language on the Overview: a status line says whether and when the
//    audit ran and what to do next; source confirmation, report status and
//    limits are folded into "Technical details"; the badge reads "Automatic check".
// 8. Audit time: the integration's generated_at, not the page load time, in
//    the status line, footer, reports and small cards; a day when not today.
// 9. Empty state: a check run only because the card opened is not an audit;
//    "Audit done" needs the integration's result or an audit the user started.
//    Without the integration the check at card open is the whole audit.
// 10. The integration's own audit (start-up, every 12 hours) is read as soon as
//    its Last audit entity changes: "not run yet" turns into "Audit done".
// 12. After a restart the integration is installed but still starting: the
//    check at card open is not an audit and claims no "no problems".
// 11. Counts read naturally: English singular or plural instead of "(s)",
//    Polish 1 / 2-4 / 5+ where the noun follows the number.
process.env.TZ = 'UTC';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');

const SOURCES = ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js'];
const turns = async (n = 10) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };

function shell(source) {
  const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
  dom.window.ResizeObserver = class { observe() {} disconnect() {} };
  dom.window.eval(fs.readFileSync(path.join(__dirname, '..', source), 'utf8'));
  return dom;
}

const SERVER_FINDINGS = [
  { id: 'auth_admin_mfa', status: 'warning', title: 'Administrators without MFA', detail: 'd', fix: null },
  { id: 'trusted_proxies', status: 'warning', title: 'Trusted proxies are broad', detail: 'd', fix: null },
  { id: 'http_ip_ban', status: 'pass', title: 'IP ban enabled', detail: 'd', fix: null },
  { id: 'plaintext_secrets', status: 'skipped', title: 'Secrets not read', detail: 'd', fix: null },
];
const ADDONS = Array.from({ length: 40 }, (_, i) => ({ slug: `qa_${i}`, name: `Add-on ${i}`, version: '1.0', state: 'started', protected: true, auto_update: true, host_network: false }));

function hass(language, extra = {}) {
  return {
    language, themes: {}, states: {}, entities: {}, services: { button: { press: {} } },
    user: { id: 'qa-admin', is_admin: true, is_active: true },
    config: { components: ['http'], version: '2026.12.0' },
    callWS: async msg => {
      if (['ha_config_auditor/audit', 'ha_config_auditor/audit/cached'].includes(msg.type)) return { version: '6.2.6', generated_at: '2026-12-18T08:00:00+00:00', findings: SERVER_FINDINGS, report_source: { confirmed: false, instance: null } };
      if (msg.type === 'config/auth/list') return [
        { id: 'o1', name: 'Owner one', is_owner: true, is_active: true, group_ids: ['system-admin'] },
        { id: 'o2', name: 'Owner two', is_owner: true, is_active: true, group_ids: ['system-admin'] },
      ];
      if (msg.type === 'config_entries/get') return [];
      if (msg.type === 'supervisor/api' && msg.endpoint === '/addons') return { addons: ADDONS };
      throw Object.assign(new Error('Unavailable in synthetic fixture'), { code: 'unknown_command' });
    },
    callApi: async () => { throw new Error('Unavailable in synthetic fixture'); },
    callService: async () => {},
    connection: { connected: true, subscribeEvents: async () => () => {}, subscribeMessage: async () => () => {} },
    ...extra,
  };
}

async function fullCard(dom, language, config = {}) {
  const card = dom.window.document.createElement('ha-config-auditor');
  card.setConfig({ type: 'custom:ha-config-auditor', show_support: false, ...config });
  dom.window.document.body.append(card);
  card.hass = hass(language);
  for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(resolve => setTimeout(resolve, 5));
  assert.ok(card._auditData && !card._loading, 'audit settled');
  return card;
}

const openTab = async (card, id) => {
  const tab = card.shadowRoot.querySelector(`[role="tab"][data-tab="${id}"]`);
  assert.ok(tab, `tab ${id}`);
  tab.click();
  await turns();
};

for (const source of SOURCES) {
  const text = fs.readFileSync(path.join(__dirname, '..', source), 'utf8');

  // 6.2.7: the add-on and user lists have pages; nothing else is cut.
  test(`${source}: 1. only the add-on and user lists are paged; all add-ons are reachable`, async () => {
    assert.doesNotMatch(text, /_setupPaginationListeners/);
    const dom = shell(source);
    try {
      const card = await fullCard(dom, 'en');
      for (const id of ['overview', 'critical', 'network', 'tips']) {
        await openTab(card, id);
        assert.equal(card.shadowRoot.querySelector('.pagination, .page-size-select, .pagination-btn'), null, `${id}: no pagination row`);
      }
      await openTab(card, 'addons');
      const rows = () => [...card.shadowRoot.querySelectorAll('[data-config-inventory="addons"] tbody tr')].map(row => row.dataset.inventoryKey);
      const seen = rows();
      for (let next; (next = card.shadowRoot.querySelector('[data-page-kind="addons"][data-page-action="next"]:not([disabled])'));) {
        next.click();
        seen.push(...rows());
      }
      assert.equal(new Set(seen).size, ADDONS.length, 'all 40 add-ons listed');
    } finally { dom.window.close(); }
  });

  test(`${source}: 2. Overview counters give their label the box width (no 18px padding), and a long label wraps`, async () => {
    const dom = shell(source);
    try {
      const card = await fullCard(dom, 'pl');
      // jsdom does not lay out: check the cascade of the card's own CSS.
      const css = Array.from(card.shadowRoot.querySelectorAll('style'), node => node.textContent).join('\n');
      const page = new JSDOM('<!doctype html><html><head></head><body></body></html>').window.document;
      const style = page.createElement('style'); style.textContent = css; page.head.append(style);
      const rules = [];
      const walk = list => { for (const rule of list) { if (rule.selectorText && !rule.parentRule?.media) rules.push(rule); else if (rule.cssRules && !rule.media) walk(rule.cssRules); } };
      walk(style.sheet.cssRules);
      const decl = (selector, property) => rules.filter(rule => rule.selectorText.split(',').map(s => s.trim()).includes(selector))
        .map(rule => ({ value: rule.style.getPropertyValue(property), important: rule.style.getPropertyPriority(property) === 'important' }))
        .filter(d => d.value);
      const generic = decl('.stat-card', 'padding').filter(d => d.important);
      assert.ok(generic.some(d => d.value === '18px'), 'the premium sheet forces 18px with !important');
      const counter = decl('.summary-grid .stat-card', 'padding').filter(d => d.important).pop();
      assert.ok(counter, 'the counter padding is !important so it wins over the premium 18px');
      const inline = Math.max(...counter.value.split(/\s+/).map(v => parseFloat(v)).slice(1, 2).concat(parseFloat(counter.value)));
      assert.ok(inline <= 8, `counter inline padding ${counter.value}`);
      assert.equal(decl('.summary-grid .stat-label', 'overflow-wrap').pop()?.value, 'break-word', 'a label longer than its box wraps instead of overflowing');
      const labels = Array.from(card.shadowRoot.querySelectorAll('.summary-grid .stat-label'), node => node.textContent);
      for (const label of ['Niezaliczone', 'Ostrzeżenia', 'Nie sprawdzono']) assert.ok(labels.includes(label), label);
    } finally { dom.window.close(); }
  });

  for (const language of ['en', 'pl']) {
    test(`${source}: 3. small card and Overview name their scope and agree on the server counts (${language})`, async () => {
      const dom = shell(source);
      try {
        const card = await fullCard(dom, language);
        const data = card._auditData;
        const serverWarnings = data.findings.warning.filter(f => f.id.startsWith('server_')).length;
        assert.equal(serverWarnings, 2);
        assert.ok(data.findings.warning.length > serverWarnings, 'the full card adds browser-side warnings');
        await openTab(card, 'overview');
        const note = card.shadowRoot.querySelector('[data-server-scope]');
        assert.ok(note, 'Overview says what small cards show');
        const pl = language === 'pl';
        assert.equal(note.textContent, pl
          ? 'Małe karty i czujniki pokazują tylko kontrole automatyczne: 0 błędów, 2 ostrzeżenia, 1 niesprawdzona. Pełny audyt sprawdza też aplikacje (dodatki), aktualizacje, kopie zapasowe, konta użytkowników i dostęp sieciowy.'
          : 'Small cards and sensors show only the automatic checks: 0 failed, 2 warnings, 1 not checked. The full audit also checks apps (add-ons), updates, backups, user accounts and network access.');
        assert.doesNotMatch(note.textContent, /serwer|server/i, 'no jargon');
        const counter = Array.from(card.shadowRoot.querySelectorAll('.summary-grid .stat-card')).find(node => /Warnings|Ostrzeżenia/.test(node.textContent));
        assert.equal(Number(counter.querySelector('.stat-value').textContent.trim()), data.findings.warning.length, 'the Overview counter is all warnings');

        const states = {
          'sensor.config_auditor_errors': { state: '0' }, 'sensor.config_auditor_warnings': { state: String(serverWarnings) },
          'sensor.config_auditor_not_checked': { state: '1' }, 'sensor.config_auditor_last_audit': { state: '2026-12-18T08:00:00+00:00' },
        };
        const value = pl ? '2 ostrzeżenia' : '2 warnings';
        const sentence = pl ? '2 ostrzeżenia z kontroli automatycznych. Pełny audyt w panelu sprawdza więcej.' : '2 warnings from the automatic checks. The full audit in the panel checks more.';
        for (const variant of ['button', 'tile', 'compact']) {
          const small = dom.window.document.createElement('ha-config-auditor');
          small.setConfig({ type: 'custom:ha-config-auditor', variant });
          small.hass = hass(language, { states });
          dom.window.document.body.append(small);
          await turns();
          assert.equal(small.shadowRoot.querySelector('.hat-l-value')?.textContent, value, `${variant}: plain count`);
          const helper = small.shadowRoot.querySelector(variant === 'compact' ? '.hat-l-summary' : '.hat-l-secondary')?.textContent || '';
          if (variant === 'tile') assert.doesNotMatch(helper, /Kontrole automatyczne|Automatic checks/, 'the narrow tile keeps its line short');
          else assert.match(helper, pl ? /^Kontrole automatyczne/ : /^Automatic checks/, `${variant}: helper line`);
          const open = small.shadowRoot.querySelector('[data-hat-open]');
          assert.equal(open.getAttribute('title'), sentence, `${variant}: title`);
          assert.match(open.getAttribute('aria-label'), new RegExp(sentence.replace(/[.]/g, '\\.')), `${variant}: spoken label`);
          small.remove();
        }
      } finally { dom.window.close(); }
    });
  }

  for (const [language, name] of [['en', 'Apps & integrations'], ['pl', 'Aplikacje i integracje']]) {
    test(`${source}: 4. the card tab and the editor share the name "${name}" (${language})`, async () => {
      const dom = shell(source);
      try {
        const card = await fullCard(dom, language);
        const tab = card.shadowRoot.querySelector('[role="tab"][data-tab="addons"]');
        assert.equal(tab.textContent.trim(), name);
        card._updateLocale();
        assert.equal(card.shadowRoot.querySelector('[role="tab"][data-tab="addons"]').textContent.trim(), name, 'after a language update');
        const editor = dom.window.document.createElement('ha-config-auditor-editor');
        editor.setConfig({ type: 'custom:ha-config-auditor', variant: 'full' });
        dom.window.document.body.append(editor);
        editor.hass = { language };
        const schema = JSON.stringify(editor.shadowRoot.querySelector('ha-form').schema);
        const option = JSON.parse(schema.match(/\{"value":"addons","label":"[^"]*"\}/)[0]);
        assert.equal(option.label, name, 'editor option');
        assert.doesNotMatch(text, /Addons & Integrations/);
      } finally { dom.window.close(); }
    });
  }

  const HOUSEHOLD_STATES = {
    'sensor.config_auditor_errors': { state: '0' }, 'sensor.config_auditor_warnings': { state: '2' },
    'sensor.config_auditor_not_checked': { state: '1' }, 'sensor.config_auditor_last_audit': { state: '2026-12-18T08:00:00+00:00' },
    'button.config_auditor_run_audit': { state: 'unknown' },
  };
  const household = (language, states = HOUSEHOLD_STATES) => {
    const calls = [];
    return { calls, hass: hass(language, { states, user: { id: 'qa-member', is_admin: false, is_active: true }, callWS: async msg => { calls.push(msg.type); throw new Error('household'); }, callService: async (...args) => { calls.push(args); } }) };
  };

  for (const language of ['pl', 'en']) {
    test(`${source}: 5. household small cards have no Run audit; the reason is in the title, clipped lines have full titles (${language})`, async () => {
      const dom = shell(source);
      try {
        const reason = language === 'pl' ? 'Audyt może uruchomić tylko administrator.' : 'Only an administrator can run the audit.';
        for (const variant of ['button', 'tile', 'compact']) {
          const { hass: member, calls } = household(language);
          const small = dom.window.document.createElement('ha-config-auditor');
          small.setConfig({ type: 'custom:ha-config-auditor', variant });
          small.hass = member;
          dom.window.document.body.append(small);
          await turns();
          assert.equal(small.shadowRoot.querySelectorAll('[data-hat-action], button').length, 0, `${variant}: no button for household`);
          assert.doesNotMatch(small.shadowRoot.textContent, new RegExp(reason.slice(0, 20)), `${variant}: reason not in a visible line`);
          const open = small.shadowRoot.querySelector('[data-hat-open]');
          assert.ok(open.getAttribute('title').endsWith(reason), `${variant}: title ${open.getAttribute('title')}`);
          assert.ok(open.getAttribute('aria-label').includes(reason), `${variant}: spoken label`);
          for (const node of small.shadowRoot.querySelectorAll('.hat-l-secondary, .hat-l-summary, .hat-l-value')) assert.equal(node.getAttribute('title'), node.textContent, `${variant}: full title for ${node.className}`);
          assert.deepEqual(calls, [], `${variant}: no calls`);
          small.remove();
        }
      } finally { dom.window.close(); }
    });

    test(`${source}: 6. household full card is an information state with the automatic checks, no admin links (${language})`, async () => {
      const dom = shell(source);
      try {
        const pl = language === 'pl';
        const STARTING = Object.fromEntries(Object.keys(HOUSEHOLD_STATES).map(id => [id, { state: 'unknown' }]));
        for (const [states, expectSummary] of [[HOUSEHOLD_STATES, true], [{}, false], [STARTING, false]]) {
          const { hass: member, calls } = household(language, states);
          const card = dom.window.document.createElement('ha-config-auditor');
          card.setConfig({ type: 'custom:ha-config-auditor' });
          dom.window.document.body.append(card);
          card.hass = member;
          await turns();
          const box = card.shadowRoot.querySelector('.card.ca-household[role="status"]');
          assert.ok(box, 'information state');
          assert.ok(box.querySelector('.ca-household-icon ha-icon'), 'icon');
          assert.equal(box.querySelector('h3').textContent, pl ? 'Pełny audyt uruchamia administrator' : 'An administrator runs the full audit');
          assert.match(box.textContent, pl ? /wymaga uprawnień administratora/ : /requires administrator permissions/);
          const summary = box.querySelector('.ca-household-summary');
          if (expectSummary) assert.match(summary.textContent, pl ? /^Kontrole automatyczne: 0 błędów, 2 ostrzeżenia, 1 niesprawdzona/ : /^Automatic checks: 0 errors, 2 warnings, 1 not checked/);
          else assert.equal(summary, null, 'no summary without the integration');
          // Installed, before its first audit: the checks run on their own, no administrator needed.
          if (states === STARTING) assert.match(box.textContent, pl ? /uruchamiają się same po starcie Home Assistant\. Wyniki pojawią się tutaj, gdy się zakończą\./ : /starts its automatic checks on its own after Home Assistant starts\. Results show here once they finish\./);
          if (Object.keys(states).length === 0) assert.match(box.textContent, pl ? /gdy administrator uruchomi audyt z integracją Config Auditor/ : /once an administrator runs the audit with the Config Auditor integration/);
          assert.equal(card.shadowRoot.querySelector('a, button'), null, 'no links or buttons');
          assert.doesNotMatch(card.shadowRoot.innerHTML, /\/config/, 'no admin settings paths');
          const css = card.shadowRoot.querySelector('style').textContent;
          assert.match(css, /\.ca-household\{display:flex;gap:14px;align-items:flex-start;padding:20px/);
          assert.deepEqual(calls, [], 'no calls');
          card.remove();
        }
      } finally { dom.window.close(); }
    });
  }

  const JARGON = /Potwierdzenie źródła|Source confirmation|potwierdził źródło|confirmed the HA source|Zweryfikowano na serwerze|Server-verified|niezweryfikowane kontrole|unverified checks|Częściowo|Partial|Sukces|Success|Niepotwierdzony|Unconfirmed/;
  for (const language of ['pl', 'en']) {
    test(`${source}: 7. the Overview reads in plain words; technical details are folded (${language})`, async () => {
      const dom = shell(source);
      try {
        const pl = language === 'pl';
        const card = await fullCard(dom, language);
        await openTab(card, 'overview');
        await turns(20);
        const visible = () => {
          const parts = [];
          const walk = node => {
            for (const child of node.childNodes) {
              if (child.nodeType === 3) parts.push(child.textContent);
              else if (child.nodeType === 1 && !['STYLE', 'SCRIPT'].includes(child.tagName)) {
                if (child.parentElement?.tagName === 'DETAILS' && child.tagName !== 'SUMMARY' && !child.parentElement.open) continue;
                if (child.hidden) continue;
                walk(child);
              }
            }
          };
          walk(card.shadowRoot);
          return parts.join(' ');
        };
        const text = visible();
        assert.doesNotMatch(text, JARGON, 'no jargon in the first view');
        assert.doesNotMatch(text, /origin|Retencja|Retention|surowych wyników|raw findings|zakresu karty|card scope/, 'reports note in plain words');
        assert.match(card.shadowRoot.querySelector('#report-tools').textContent, pl ? /Raport zapisujesz ręcznie\./ : /You save reports by hand\./);
        const saved = card._reportTime('2026-12-18T06:11:08.320Z');
        assert.doesNotMatch(saved, /T\d\d:|Z$|Sukces|Success/, `saved report named by local time: ${saved}`);
        assert.match(saved, /2026/);
        const line = card.shadowRoot.querySelector('.audit-status-line');
        assert.ok(line, 'status line');
        assert.match(line.textContent, pl ? /^Audyt wykonany \S.* na tym serwerze Home Assistant\. Zacznij od niezaliczonych kontroli i ostrzeżeń poniżej\.$/ : /^Audit done \S.* on this Home Assistant server\. Start with the failed checks and warnings below\.$/);
        const folded = [...card.shadowRoot.querySelectorAll('details.audit-diagnostics, details.report-diagnostics')];
        assert.equal(folded.length, 2, 'Overview and reports details');
        for (const node of folded) {
          assert.equal(node.open, false, 'closed by default');
          assert.equal(node.querySelector('summary').textContent, pl ? 'Szczegóły techniczne' : 'Technical details');
        }
        assert.match(folded.map(node => node.textContent).join(' '), pl ? /Potwierdzenie źródła/ : /Source confirmation/, 'source confirmation kept in details');
        // The status line is the first thing on the Overview, above Audit reports.
        const status = card.shadowRoot.getElementById('audit-status');
        const reports = card.shadowRoot.getElementById('report-tools');
        assert.ok(status.contains(line), 'status line in the block above reports');
        assert.ok(status.compareDocumentPosition(reports) & dom.window.Node.DOCUMENT_POSITION_FOLLOWING, 'status before Audit reports');
        assert.ok(line.compareDocumentPosition(reports) & dom.window.Node.DOCUMENT_POSITION_FOLLOWING, 'status line before Audit reports');
        const order = [...card.shadowRoot.querySelectorAll('.audit-status-line, #report-tools, #content')].map(node => node.id || node.className);
        assert.deepEqual(order, ['audit-status-line', 'report-tools', 'content']);
        // The not-run line names the Refresh button exactly as the header shows it.
        const refresh = card.shadowRoot.querySelector('.audit-refresh').textContent.trim();
        assert.equal(refresh, pl ? 'Odśwież' : 'Refresh');
        card._lastScan = null;
        assert.equal(new dom.window.DOMParser().parseFromString(card._auditStatusLine({ critCount: 0, warnCount: 0 }), 'text/html').body.textContent,
          pl ? `Audyt jeszcze nie był uruchomiony. Uruchom go przyciskiem „${refresh}”, żeby sprawdzić konfigurację.` : `The audit has not run yet. Run it with the “${refresh}” button to check your configuration.`);
        await openTab(card, 'critical');
        assert.equal(card.shadowRoot.getElementById('audit-status').textContent, '', 'the status line belongs to the Overview only');
        const badges = [...card.shadowRoot.querySelectorAll('.badge-verified')];
        assert.ok(badges.length > 0);
        for (const badge of badges) assert.equal(badge.textContent, pl ? 'Kontrola automatyczna' : 'Automatic check');
        assert.doesNotMatch(visible(), /Zweryfikowano na serwerze|Server-verified/);
      } finally { dom.window.close(); }
    });
  }

  const NOW = Date.parse('2026-12-18T07:39:00Z'); // 08:39 in Warsaw
  function clockShell() {
    const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>', { runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://qa.invalid/', virtualConsole: new VirtualConsole() });
    const RealDate = dom.window.Date;
    dom.window.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [NOW])); } static now() { return NOW; } };
    dom.window.ResizeObserver = class { observe() {} disconnect() {} };
    dom.window.eval(text);
    return dom;
  }
  const warsaw = (language, generated, extra = {}) => hass(language, {
    locale: { language, time_zone: 'server', ...extra }, config: { components: ['http'], version: '2026.12.0', time_zone: 'Europe/Warsaw' },
    callWS: async msg => {
      if (['ha_config_auditor/audit', 'ha_config_auditor/audit/cached'].includes(msg.type)) return { version: '6.2.6', generated_at: generated, findings: SERVER_FINDINGS, report_source: { confirmed: false, instance: null } };
      throw Object.assign(new Error('Unavailable in synthetic fixture'), { code: 'unknown_command' });
    },
  });
  for (const [language, expected] of [['pl', '06:49'], ['en', '6:49 AM']]) {
    test(`${source}: 8. the audit time is the cached generated_at, the same in panel and small card (${language})`, async () => {
      const dom = clockShell();
      try {
        const pl = language === 'pl';
        const card = dom.window.document.createElement('ha-config-auditor');
        card.setConfig({ type: 'custom:ha-config-auditor', show_support: false });
        dom.window.document.body.append(card);
        card.hass = warsaw(language, '2026-12-18T05:49:02Z');
        for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(resolve => setTimeout(resolve, 5));
        await turns(20);
        assert.equal(card._lastScan.toISOString(), '2026-12-18T05:49:02.000Z', 'audit time from generated_at, not now (07:39Z)');
        const line = card.shadowRoot.querySelector('.audit-status-line').textContent;
        assert.match(line, new RegExp(pl ? `^Audyt wykonany ${expected} na tym` : `^Audit done ${expected} on this`));
        assert.equal(card.shadowRoot.querySelector('.scan-info').textContent, (pl ? 'Ostatni audyt: ' : 'Last audit: ') + expected);
        assert.doesNotMatch(card.shadowRoot.textContent, /08:39|8:39/, 'never the page load time');
        const small = dom.window.document.createElement('ha-config-auditor');
        small.setConfig({ type: 'custom:ha-config-auditor', variant: 'tile' });
        const smallHass = warsaw(language, '2026-12-18T05:49:02Z');
        smallHass.states = { 'sensor.config_auditor_errors': { state: '0' }, 'sensor.config_auditor_warnings': { state: '2' }, 'sensor.config_auditor_not_checked': { state: '1' }, 'sensor.config_auditor_last_audit': { state: '2026-12-18T05:49:02+00:00' } };
        small.hass = smallHass;
        dom.window.document.body.append(small);
        await turns();
        assert.ok(small.shadowRoot.querySelector('.hat-l-secondary').textContent.replace(/\u202f/g, ' ').endsWith(' · ' + expected), 'the small card shows the same time');
      } finally { dom.window.close(); }
    });
  }

  test(`${source}: 8. an audit before today shows its day; 12-hour time has no leading zero`, async () => {
    const dom = clockShell();
    try {
      const card = dom.window.document.createElement('ha-config-auditor');
      const cases = [
        ['pl', '2026-12-17T05:49:02Z', {}, 'wczoraj 06:49'],
        ['en', '2026-12-17T05:49:02Z', {}, 'yesterday 6:49 AM'],
        ['pl', '2026-12-16T05:49:02Z', {}, '16.12, 06:49'],
        ['en', '2026-12-16T05:49:02Z', {}, '12/16, 6:49 AM'],
        ['pl', '2026-12-18T05:49:02Z', { time_format: '12' }, '6:49 AM'],
        ['en', '2026-12-18T05:49:02Z', { time_format: '24' }, '06:49'],
        ['en', '2026-12-17T23:30:00Z', {}, '12:30 AM'], // after midnight in Warsaw: today, not yesterday
      ];
      dom.window.document.body.append(card);
      for (const [language, iso, extra, expected] of cases) {
        card.setConfig({ type: 'custom:ha-config-auditor', show_support: false });
        card.hass = warsaw(language, iso, extra);
        for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(resolve => setTimeout(resolve, 5));
        await turns(20);
        const footer = card.shadowRoot.querySelector('.scan-info').textContent.replace(/\u202f/g, ' ');
        assert.equal(footer, (language === 'pl' ? 'Ostatni audyt: ' : 'Last audit: ') + expected, `${language} ${iso} ${JSON.stringify(extra)}`);
        card._auditData = null; card._lastScan = null;
      }
    } finally { dom.window.close(); }
  });

  test(`${source}: 8. without the integration the audit time is when this browser ran it`, async () => {
    const dom = clockShell();
    try {
      const card = dom.window.document.createElement('ha-config-auditor');
      card.setConfig({ type: 'custom:ha-config-auditor', show_support: false });
      dom.window.document.body.append(card);
      card.hass = hass('en', { callWS: async msg => { throw Object.assign(new Error('Unknown command'), { code: 'unknown_command' }); } });
      for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(resolve => setTimeout(resolve, 5));
      assert.equal(card._lastScan.getTime(), NOW, 'now, when this browser ran the audit');
    } finally { dom.window.close(); }
  });

  for (const language of ['pl', 'en']) {
    test(`${source}: 9. empty state: no cached result means "not run yet", Refresh makes it an audit (${language})`, async () => {
      const dom = clockShell();
      try {
        const pl = language === 'pl';
        for (const integration of [true, false]) {
          const calls = [];
          const member = warsaw(language, null);
          if (integration) member.config = { ...member.config, components: [...member.config.components, 'ha_config_auditor'] };
          member.callWS = async msg => {
            calls.push(msg.type);
            if (integration && msg.type === 'ha_config_auditor/audit/cached') return null;
            if (integration && msg.type === 'ha_config_auditor/audit') return { version: '6.2.6', generated_at: '2026-12-18T07:40:00Z', findings: SERVER_FINDINGS, report_source: { confirmed: false, instance: null } };
            throw Object.assign(new Error('Unavailable in synthetic fixture'), { code: 'unknown_command' });
          };
          const card = dom.window.document.createElement('ha-config-auditor');
          card.setConfig({ type: 'custom:ha-config-auditor', show_support: false });
          dom.window.document.body.append(card);
          card.hass = member;
          for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(resolve => setTimeout(resolve, 5));
          await turns(20);
          const label = `integration=${integration}`;
          assert.ok(!calls.includes('ha_config_auditor/audit'), `${label}: opening the card starts no audit`);
          const line = () => card.shadowRoot.querySelector('.audit-status-line').textContent.replace(/ /g, ' ');
          const quick = pl ? '08:39' : '8:39 AM';
          if (!integration) {
            // Card only: the check at card open is the whole audit the card can run.
            assert.match(line(), new RegExp(pl ? `^Audyt wykonany ${quick} ` : `^Audit done ${quick} `), label);
            assert.equal(card.shadowRoot.querySelector('.scan-info').textContent.replace(/ /g, ' '), (pl ? 'Ostatni audyt: ' : 'Last audit: ') + quick, label);
            card.remove();
            continue;
          }
          assert.equal(line(), pl
            ? `Audyt jeszcze nie był uruchomiony. Uruchom go przyciskiem „Odśwież”, żeby sprawdzić konfigurację. Wyniki poniżej pochodzą z szybkiego sprawdzenia przy otwarciu karty o ${quick}.`
            : `The audit has not run yet. Run it with the “Refresh” button to check your configuration. The results below come from a quick check when the card opened at ${quick}.`, label);
          assert.doesNotMatch(card.shadowRoot.textContent, /Audyt wykonany|Audit done/, `${label}: no audit claimed`);
          assert.equal(card.shadowRoot.querySelector('.scan-info'), null, `${label}: no "last audit" footer`);
          card._lastAuditTime = 0;
          card.shadowRoot.querySelector('.audit-refresh').click();
          for (let i = 0; i < 200 && card._lastScanKind !== (integration ? 'server' : 'manual'); i++) await new Promise(resolve => setTimeout(resolve, 5));
          for (let i = 0; i < 200 && card._loading; i++) await new Promise(resolve => setTimeout(resolve, 5));
          await turns(20);
          const done = integration ? (pl ? '08:40' : '8:40 AM') : quick;
          assert.match(line(), new RegExp(pl ? `^Audyt wykonany ${done} ` : `^Audit done ${done} `), `${label}: an audit the user ran`);
          assert.equal(card.shadowRoot.querySelector('.scan-info').textContent.replace(/ /g, ' '), (pl ? 'Ostatni audyt: ' : 'Last audit: ') + done, label);
          card.remove();
        }
      } finally { dom.window.close(); }
    });
  }
  for (const language of ['pl', 'en']) {
    test(`${source}: 10. the start-up audit of the integration replaces "not run yet" without a reload (${language})`, async () => {
      const dom = clockShell();
      try {
        const pl = language === 'pl';
        const calls = [];
        let cached = null;
        const member = warsaw(language, null);
        member.states = { 'sensor.config_auditor_last_audit': { state: 'unknown' } };
        member.config = { ...member.config, components: [...member.config.components, 'ha_config_auditor'] };
        member.callWS = async msg => {
          calls.push(msg.type);
          if (msg.type === 'ha_config_auditor/audit/cached') return cached;
          throw Object.assign(new Error('Unavailable in synthetic fixture'), { code: 'unknown_command' });
        };
        const card = dom.window.document.createElement('ha-config-auditor');
        card.setConfig({ type: 'custom:ha-config-auditor', show_support: false });
        dom.window.document.body.append(card);
        card.hass = member;
        for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(resolve => setTimeout(resolve, 5));
        await turns(20);
        const line = () => card.shadowRoot.querySelector('.audit-status-line').textContent.replace(/ /g, ' ');
        assert.match(line(), pl ? /^Audyt jeszcze nie był uruchomiony\./ : /^The audit has not run yet\./, 'before the start-up audit');
        // A state update without a new audit time reads nothing new.
        const before = calls.length;
        card.hass = { ...member, states: { ...member.states } };
        await turns(20);
        assert.equal(calls.length, before, 'no read without a new audit');
        // The integration finished its start-up audit: the entity has its time.
        cached = { version: '6.2.6', generated_at: '2026-12-18T07:40:00Z', findings: SERVER_FINDINGS, report_source: { confirmed: false, instance: null } };
        card.hass = { ...member, states: { 'sensor.config_auditor_last_audit': { state: '2026-12-18T07:40:00+00:00' } } };
        for (let i = 0; i < 200 && card._lastScanKind !== 'server'; i++) await new Promise(resolve => setTimeout(resolve, 5));
        for (let i = 0; i < 200 && card._loading; i++) await new Promise(resolve => setTimeout(resolve, 5));
        await turns(20);
        const done = pl ? '08:40' : '8:40 AM';
        assert.match(line(), new RegExp(pl ? `^Audyt wykonany ${done} ` : `^Audit done ${done} `));
        assert.equal(card.shadowRoot.querySelector('.scan-info').textContent.replace(/ /g, ' '), (pl ? 'Ostatni audyt: ' : 'Last audit: ') + done);
        assert.ok(!calls.includes('ha_config_auditor/audit'), 'only the cached result is read; no new audit');
        // Home Assistant restarts: the connection drops; the line claims nothing.
        card.hass = { ...member, connection: Object.assign(member.connection, { connected: false }) };
        await turns(20);
        const host = card.shadowRoot.getElementById('audit-status');
        assert.equal(host.textContent, '', 'no status line while disconnected');
        card.remove();
      } finally { dom.window.close(); }
    });
  }
  test(`${source}: 11. counts: no "(s)" in English, Polish forms for 1, 2-4 and 5+`, async () => {
    const text = fs.readFileSync(path.join(__dirname, '..', source), 'utf8');
    const titles = (text.match(/title: [^\n]*/g) || []).filter(line => line.includes('`'));
    assert.ok(titles.length > 10, 'finding titles found');
    for (const title of titles) assert.doesNotMatch(title, /\w\((s|ies|es)\)/, title);
    const dom = shell(source);
    try {
      const card = await fullCard(dom, 'en');
      const found = Object.values(card._auditData.findings).flat().map(f => `${f.title} ${f.desc || ''}`);
      assert.deepEqual(found.filter(t => /\w\((s|ies)\)/.test(t)), [], 'no "(s)" in findings');
      assert.ok(found.some(t => /^2 active users /.test(t)) && found.some(t => /^0 automations, 0 scripts /.test(t)), 'plural with the count');
      card._lang = 'pl';
      const pl = value => card._msg(value);
      assert.equal(pl('1 app (add-on) has an update'), 'Dostępne aktualizacje aplikacji (dodatków): 1');
      assert.equal(pl('3 apps (add-ons) have updates'), 'Dostępne aktualizacje aplikacji (dodatków): 3');
      assert.equal(pl('1 administrator without two-factor authentication'), 'Administratorzy bez uwierzytelniania dwuskładnikowego: 1');
      assert.equal(pl('2 administrators without two-factor authentication'), 'Administratorzy bez uwierzytelniania dwuskładnikowego: 2');
      assert.equal(pl('An address is banned after 1 failed login attempt. Banned addresses: 0.'), 'Adres jest blokowany po 1 nieudanej próbie logowania. Zablokowane adresy: 0.');
      assert.equal(pl('An address is banned after 5 failed login attempts. Banned addresses: 2.'), 'Adres jest blokowany po 5 nieudanych próbach logowania. Zablokowane adresy: 2.');
      for (const [n, word] of [[1, 'plik'], [3, 'pliki'], [5, 'plików'], [22, 'pliki'], [12, 'plików']]) {
        const en = `Scanned ${n} YAML ${n === 1 ? 'file' : 'files'} in the bounded configuration scope; no matching key/value line found. This does not prove all secrets use !secret.`;
        assert.match(pl(en), new RegExp(`^Przeskanowano ${n} ${word} YAML w ograniczonym`), en);
      }
      assert.equal(pl('Recorder keeping data for 1 day'), 'Recorder przechowuje dane przez 1 dzień');
      assert.equal(pl('Recorder keeping data for 10 days'), 'Recorder przechowuje dane przez 10 dni');
      assert.equal(pl('Scan incomplete: 1 file checked, 0 skipped; the scan limit was reached.'), 'Skan niepełny: sprawdzone pliki: 1, pominięte: 0; osiągnięto limit skanu.');
      assert.equal(pl('1 automation, 2 scripts'), 'Automatyzacje: 1, skrypty: 2');
      assert.equal(pl('1 entry'), 'Wpisy: 1');
      // Results of an older integration still read in Polish.
      assert.equal(pl('2 administrator(s) without two-factor authentication'), 'Administratorzy bez uwierzytelniania dwuskładnikowego: 2');
      card.remove();
    } finally { dom.window.close(); }
  });
  for (const language of ['pl', 'en']) {
    test(`${source}: 12. integration still starting after a restart: no "Audit done" or "No problems" until its result arrives (${language})`, async () => {
      const dom = clockShell();
      try {
        const pl = language === 'pl';
        let loaded = false;
        const member = warsaw(language, null);
        // Registry entries exist; the integration is not loaded yet (not in components), its entities are unavailable.
        member.entities = { 'sensor.config_auditor_last_audit': { entity_id: 'sensor.config_auditor_last_audit', platform: 'ha_config_auditor', translation_key: 'last_audit' } };
        member.states = { 'sensor.config_auditor_last_audit': { state: 'unavailable' } };
        member.callWS = async msg => {
          if (msg.type === 'ha_config_auditor/audit/cached' && loaded) return { version: '6.2.6', generated_at: '2026-12-18T07:40:00Z', findings: SERVER_FINDINGS, report_source: { confirmed: false, instance: null } };
          throw Object.assign(new Error('Unavailable in synthetic fixture'), { code: 'unknown_command' });
        };
        const card = dom.window.document.createElement('ha-config-auditor');
        card.setConfig({ type: 'custom:ha-config-auditor', show_support: false });
        dom.window.document.body.append(card);
        card.hass = member;
        for (let i = 0; i < 200 && (card._loading || !card._auditData); i++) await new Promise(resolve => setTimeout(resolve, 5));
        await turns(20);
        const line = () => card.shadowRoot.querySelector('.audit-status-line').textContent.replace(/ /g, ' ');
        assert.match(line(), pl ? /^Audyt jeszcze nie był uruchomiony\./ : /^The audit has not run yet\./);
        assert.doesNotMatch(card.shadowRoot.getElementById('audit-status').textContent, /Audyt wykonany|Audit done|Nie znaleziono problemów|No problems found/);
        assert.equal(card.shadowRoot.querySelector('.scan-info'), null, 'no "last audit" footer');
        // No made-up automatic-check counts (0 failed, 0 warnings...) before their first run.
        await openTab(card, 'overview');
        const scope = () => card.shadowRoot.querySelector('[data-server-scope]')?.textContent || '';
        assert.equal(scope(), pl ? 'Wynik kontroli automatycznych pojawi się po zakończeniu ich pierwszego przebiegu.' : 'The automatic checks\' result appears once their first run finishes.');
        assert.doesNotMatch(card.shadowRoot.textContent, /pokazują tylko kontrole automatyczne|show only the automatic checks/);
        // The integration finishes loading and its start-up audit lands.
        loaded = true;
        card.hass = { ...member, config: { ...member.config, components: [...member.config.components, 'ha_config_auditor'] }, states: { 'sensor.config_auditor_last_audit': { state: '2026-12-18T07:40:00+00:00' } } };
        for (let i = 0; i < 200 && card._lastScanKind !== 'server'; i++) await new Promise(resolve => setTimeout(resolve, 5));
        for (let i = 0; i < 200 && card._loading; i++) await new Promise(resolve => setTimeout(resolve, 5));
        await turns(20);
        assert.match(line(), new RegExp(pl ? '^Audyt wykonany 08:40 ' : '^Audit done 8:40 AM '));
        await openTab(card, 'overview');
        assert.match(scope(), pl ? /^Małe karty i czujniki pokazują tylko kontrole automatyczne: \d+ / : /^Small cards and sensors show only the automatic checks: \d+ /);
        card.remove();
      } finally { dom.window.close(); }
    });
  }
}
