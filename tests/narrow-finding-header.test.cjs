'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const card = fs.readFileSync(path.join(root, 'ha-config-auditor.js'), 'utf8');
const bundled = fs.readFileSync(path.join(root, 'custom_components/ha_config_auditor/www/ha-config-auditor.js'), 'utf8');

test('finding header wraps badges below the title on narrow screens', () => {
  const base = card.indexOf('.finding-header { display: flex;');
  const override = card.indexOf('.finding-header { flex-wrap: wrap;');
  assert.ok(base >= 0, 'base finding-header rule present');
  assert.ok(override > base, 'wrap override follows the base rule');
  assert.match(card, /\.finding-title \{ flex: 1 1 10rem; min-width: 0;/);
  assert.match(card, /\.finding-badge \{ flex-shrink: 0; white-space: nowrap; \}/);
});

test('integration status cell keeps its label on one line', () => {
  assert.match(card, /font-weight:600;white-space:nowrap"><span data-cell-state>\\u25CF/);
});

test('card and integration bundles stay identical', () => {
  assert.equal(card, bundled);
});
