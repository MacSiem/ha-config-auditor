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

const root = path.resolve(__dirname, '..');
const fixture = require('./fixtures/legacy-render-6.2.0.json');
const withoutNotice = html => html.replace(/<div class="migration-notice"[\s\S]*?<\/button><\/div>/g, '');
// Named exceptions 6.2.6: the Overview says what small cards and sensors show
// (only the automatic checks, with their counts), and the tab reads
// "Add-ons & integrations" like the card editor. Both are normalised here.
const withoutServerScope = html => html.replace(/<p class="audit-scope"[^>]*>[\s\S]*?<\/p>/g, '');
const withTabName = html => html.replace(/>Addons &amp; Integrations</g, '>Add-ons &amp; integrations<');
const normalise = html => withTabName(withoutServerScope(withoutNotice(html)));
// Named exception 6.2.6: the card-control styles (Refresh and saved-report
// buttons, Overview counters, automatic-checks line) are added after 6.2.0 and
// removed before hashing.
const controlCss = source => {
  const match = source.match(/\nconst _CA_CONTROL_CSS = `([\s\S]*?)`;\n/);
  assert.ok(match, 'card-control styles are a named constant');
  return match[1];
};

for (const file of ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js']) {
  for (const scenario of SCENARIOS) {
    test(`${file}: ${scenario.name} renders as 6.2.0 when no variant is set`, async () => {
      const source = fs.readFileSync(path.join(root, file), 'utf8');
      const current = await renderCard(source, scenario, { stripCss: [controlCss(source)] });
      const legacy = fixture[scenario.name];
      assert.ok(!/>Addons &amp; Integrations</.test(current.html), 'the tab uses the editor name');
      if (scenario.name === 'household') {
        // Named exception 6.2.6: the household state is an information card
        // (icon, heading, explanation) instead of a bare line.
        assert.match(legacy.html, /<div class="card" role="status">Configuration audit requires administrator permissions\.<\/div>/);
        assert.match(current.html, /<div class="card ca-household" role="status">/);
        assert.match(current.html, /Configuration audit requires administrator permissions\./);
      } else assert.equal(normalise(current.html), normalise(legacy.html));
      assert.deepEqual(JSON.parse(JSON.stringify(current.grid)), legacy.grid);
      assert.equal(current.size, legacy.size);
      assert.equal(current.compactAttr, legacy.compactAttr);
    });
  }
}
