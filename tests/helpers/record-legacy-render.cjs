'use strict';
// Records tests/fixtures/legacy-render-6.2.0.json from the 6.2.0 card.
// Usage: git show fc01600:ha-config-auditor.js > /tmp/card.js && node tests/helpers/record-legacy-render.cjs /tmp/card.js
process.env.TZ = 'Europe/Warsaw'; // the fixture shows local times
const fs = require('node:fs');
const path = require('node:path');
const { SCENARIOS, renderCard } = require('./legacy-render.cjs');
(async () => {
  const source = fs.readFileSync(process.argv[2], 'utf8');
  const out = {};
  for (const scenario of SCENARIOS) out[scenario.name] = await renderCard(source, scenario);
  fs.writeFileSync(path.join(__dirname, '../fixtures/legacy-render-6.2.0.json'), JSON.stringify(out, null, 1) + '\n');
})();
