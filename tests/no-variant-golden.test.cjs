'use strict';
// A card without the new layout keys renders exactly like 6.2.0 (fixture
// recorded from origin/main fc01600). Named exception: the migration notice of
// 6.2.0 (6.2.2 shows none) is removed from both sides before the comparison.
// The fixture shows local times; it was recorded in Europe/Warsaw.
process.env.TZ = 'Europe/Warsaw';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { SCENARIOS, renderCard } = require('./helpers/legacy-render.cjs');
const { contrastBack } = require('./helpers/contrast-627.cjs');

const root = path.resolve(__dirname, '..');
const fixture = require('./fixtures/legacy-render-6.2.0.json');
const withoutNotice = html => html.replace(/<div class="migration-notice"[\s\S]*?<\/button><\/div>/g, '');
// Named exceptions 6.2.6: the Overview says what small cards and sensors show
// (only the automatic checks, with their counts), and the tab reads
// "Add-ons & integrations" like the card editor. Both are normalised here.
const withoutServerScope = html => html.replace(/<p class="audit-scope"[^>]*>[\s\S]*?<\/p>/g, '');
const withTabName = html => html.replace(/>Addons &amp; Integrations</g, '>Add-ons &amp; integrations<');
// Named exception 6.2.6 (plain language): the Overview opens with a plain
// status line; report status, limits and source confirmation are folded into
// "Technical details"; the server badge reads "Automatic check". Unwrapped here.
// The reports note is rewritten in plain words (old text -> new text).
const REPORT_NOTES = [
  [
  "Raporty są zapisane tylko w tej przeglądarce dla tego konta i zakresu karty w danym origin. Retencja: maks. 20 zapisów z ostatnich 30 dni. Starsze zapisy są pomijane przy odczycie i usuwane przy następnym ręcznym zapisie. Zapis jest ręczny; nie przechowuje surowych wyników ani danych użytkowników.",
  "Raport zapisujesz ręcznie. Raporty zostają tylko w tej przeglądarce, dla Twojego konta i tej karty. Karta trzyma do 20 raportów z ostatnich 30 dni. Raport nie zawiera szczegółów wyników ani danych użytkowników."
  ],
  [
  "Reports are stored only in this browser for this account and card scope on this origin. Retention: at most 20 reports from the last 30 days. Older records are ignored on read and removed on the next manual save. Saving is manual; raw findings and user data are excluded.",
  "You save reports by hand. They stay only in this browser, for your account and this card. The card keeps up to 20 reports from the last 30 days. A report holds no finding details or user data."
  ],
  [
  "Raporty są zapisane w Home Assistant dla tego konta i zakresu karty, a ich kopia zostaje w tej przeglądarce. Retencja: maks. 20 zapisów z ostatnich 30 dni. Zapis jest ręczny; nie przechowuje surowych wyników ani danych użytkowników.",
  "Raport zapisujesz ręcznie. Raporty są zapisane w Home Assistant dla Twojego konta i tej karty, a kopia zostaje w tej przeglądarce. Karta trzyma do 20 raportów z ostatnich 30 dni. Raport nie zawiera szczegółów wyników ani danych użytkowników."
  ],
  [
  "Reports are stored in Home Assistant for this account and card scope, and a copy stays in this browser. Retention: at most 20 reports from the last 30 days. Saving is manual; raw findings and user data are excluded.",
  "You save reports by hand. They are kept in Home Assistant for your account and this card, and a copy stays in this browser. The card keeps up to 20 reports from the last 30 days. A report holds no finding details or user data."
  ]
  ];
const plainLanguage = html => REPORT_NOTES.reduce((text, [before, after]) => text.split(before).join(after), html)
  // The status line and the Overview's technical details sit above Audit
  // reports in their own block; 6.2.0 had the report status and limits at
  // the top of the Overview content. Both are removed before comparing.
  .replace(/<div class="audit-status"[^>]*>[\s\S]*?<\/div>\s*(?=<div class="report-tools")/g, '')
  .replace(/(<div id="content"[^>]*>)<span class="ht-result-state[^"]*"[^>]*><span aria-hidden="true">[^<]*<\/span>[^<]*<\/span><p>[^<]*<\/p>/g, '$1')
  .replace(/<details class="(?:audit|report)-diagnostics"[^>]*><summary>[^<]*<\/summary>([\s\S]*?)<\/details>/g, '$1')
  .replace(/title="Checked by the Config Auditor integration on the Home Assistant server">Server-verified</g, 'title="Checked automatically by the Config Auditor integration in Home Assistant">Automatic check<');
// Named exception 6.2.6: the footer shows when the integration ran the audit
// (generated_at, 07:59 UTC here) in the short audit-time format; 6.2.0 showed
// the page load time (08:00 UTC) with seconds. Checked here, then normalised.
// Named exception 6.2.7: two tips name the menus of the current Home Assistant.
const TIP_MENUS = [
  ['Go to Profile → Multi-factor Authentication.', 'Go to Profile → Security → Multi-factor authentication modules.'],
  ['Review the Logbook regularly for unexpected activity. Monitor login attempts through the System Log.', 'Review Activity (Logbook in older Home Assistant) regularly for unexpected changes. Check failed logins in Settings → System → Logs.'],
];
// Named exception 6.2.7: add-ons are called apps, as in Home Assistant 2026.12, with the older name beside it.
const APP_NAMES = require('./helpers/app-names-627.json');
const appNames = html => APP_NAMES.reduce((text, [before, after]) => text.split(before).join(after), html);
const tipMenus = html => TIP_MENUS.reduce((text, [before, after]) => text.split(before).join(after), html);
const auditFooter = html => html.replace(/<div class="scan-info"[^>]*>[^<]*<\/div>/g, '<div class="scan-info"></div>');
// Named exception 6.2.7: without a Supervisor there is no HA OS to check, so
// the false "HA OS update status not checked" finding (the only "Not checked"
// entry of the fixture) is gone and every counter of it is one result less.
const noOsOnContainer = html => html
  .replace(/<div class="section-title">(Not checked|Nie sprawdzono)<\/div><div class="finding info not-checked">(?:(?!<div class="scan-info")[\s\S])*?(HA OS update status not checked|Nie sprawdzono aktualizacji HA OS)(?:(?!<div class="scan-info")[\s\S])*(?=<div class="scan-info")/, '')
  .replace(/>1<\/div><div class="stat-label">(Not checked|Nie sprawdzono)</g, '>0</div><div class="stat-label">$1<')
  .replace(/>8<\/div>(<div [^>]*>)(Checks reviewed|Sprawdzone kontrole|Przejrzane kontrole)</g, '>7</div>$1$2<')
  .replace('8 checks reviewed.', '7 checks reviewed.').replace('Liczba przejrzanych kontroli: 8.', 'Liczba przejrzanych kontroli: 7.');
const normalise = html => noOsOnContainer(appNames(tipMenus(auditFooter(plainLanguage(withTabName(withoutServerScope(withoutNotice(html))))))));
// Named exception 6.2.6: the card-control styles (Refresh and saved-report
// buttons, Overview counters, automatic-checks line) are added after 6.2.0 and
// removed before hashing.
const controlCss = source => {
  const match = source.match(/\nconst _CA_CONTROL_CSS = `([\s\S]*?)`;\n/);
  assert.ok(match, 'card-control styles are a named constant');
  return match[1];
};
// Named addition 6.2.7: readable result labels.
const resultCss = source => source.match(/\nconst _CA_RESULT_CSS = `([\s\S]*?)`;\n/)[1];
// Named addition 6.2.7: visible selected tab and sidebar panel margins.
const shellCss = source => source.match(/\nconst _CA_SHELL_CSS = `([\s\S]*?)`;\n/)[1];

for (const file of ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js']) {
  for (const scenario of SCENARIOS) {
    test(`${file}: ${scenario.name} renders as 6.2.0 when no variant is set`, async () => {
      const source = fs.readFileSync(path.join(root, file), 'utf8');
      // Named exception 6.2.7: readable text colours (v627-contrast.test.cjs).
      const restoreCss = css => scenario.name === 'household' ? css : contrastBack(css, scenario.name);
      const current = await renderCard(source, scenario, { stripCss: [controlCss(source), resultCss(source), shellCss(source)], restoreCss });
      const legacy = fixture[scenario.name];
      assert.ok(!/>Addons &amp; Integrations</.test(current.html), 'the tab uses the editor name');
      if (scenario.name === 'household') {
        // Named exception 6.2.6: the household state is an information card
        // (icon, heading, explanation) instead of a bare line.
        assert.match(legacy.html, /<div class="card" role="status">Configuration audit requires administrator permissions\.<\/div>/);
        assert.match(current.html, /<div class="card ca-household" role="status">/);
        assert.match(current.html, /Configuration audit requires administrator permissions\./);
      } else {
        const footer = current.html.match(/<div class="scan-info"[^>]*>([^<]*)<\/div>/);
        if (footer) assert.equal(footer[1], scenario.language === 'pl' ? 'Ostatni audyt: 08:59' : 'Last audit: 8:59 AM', 'footer: the integration audit time');
        assert.equal(normalise(current.html), normalise(legacy.html));
      }
      assert.deepEqual(JSON.parse(JSON.stringify(current.grid)), legacy.grid);
      assert.equal(current.size, legacy.size);
      assert.equal(current.compactAttr, legacy.compactAttr);
    });
  }
}
