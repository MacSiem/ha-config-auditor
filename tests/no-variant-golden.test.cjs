'use strict';
// A card without the new layout keys renders exactly like 6.2.0 (fixture
// recorded from origin/main fc01600). Named exception: the migration notice,
// which 6.2.1 replaces (card-only / double-load notices instead of the old
// unconditional banner), is removed from both sides before the comparison.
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

for (const file of ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js']) {
  for (const scenario of SCENARIOS) {
    test(`${file}: ${scenario.name} renders as 6.2.0 when no variant is set`, async () => {
      const current = await renderCard(fs.readFileSync(path.join(root, file), 'utf8'), scenario);
      const legacy = fixture[scenario.name];
      assert.equal(withoutNotice(current.html), withoutNotice(legacy.html));
      assert.deepEqual(JSON.parse(JSON.stringify(current.grid)), legacy.grid);
      assert.equal(current.size, legacy.size);
      assert.equal(current.compactAttr, legacy.compactAttr);
    });
  }
}
