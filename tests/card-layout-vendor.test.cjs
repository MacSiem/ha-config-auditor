'use strict';
// The shared card layout module is a byte copy of ha-tools-shared; both shipped
// cards carry its factory between markers and record the source hash.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const root = path.resolve(__dirname, '..');
const files = ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js'];

test('both card bundles carry the exact shared card layout factory and its hash', () => {
  const layout = fs.readFileSync(path.join(root, 'shared', 'ha-tools-card-layout.js'));
  const canonical = layout.toString('utf8').split('// Node tests use the canonical factory;')[0].trimEnd();
  const sha = crypto.createHash('sha256').update(layout).digest('hex');
  // 6.2.6: d057bff plus the name title of the button/tile variants (ha-tools-shared 1.0.4).
  assert.equal(sha, '45e4c96468c05c4225e7baae58ec27b3c5b5a34ce98ee563c569f4849acfed14', 'ha-tools-shared d057bff copy + name title');
  for (const file of files) {
    const source = fs.readFileSync(path.join(root, file), 'utf8');
    const start = '// HA_CARD_LAYOUT_START\n', end = '\n// HA_CARD_LAYOUT_END';
    assert.equal(source.split(start).length, 2, `${file}: one card layout marker`);
    assert.equal(source.split(start)[1].split(end)[0], canonical, `${file}: card layout must be the canonical factory`);
    const recorded = source.match(/^\/\/ Provenance: ha-tools-shared shared\/ha-tools-card-layout\.js 1\.0\.3 SHA256 ([0-9a-f]{64})\n\/\/ HA_CARD_LAYOUT_START$/m);
    assert.ok(recorded, `${file}: provenance line`);
    assert.equal(recorded[1], sha, `${file}: provenance hash`);
  }
});

test('the vendor check script confirms every vendored block', () => {
  const { execFileSync } = require('node:child_process');
  const out = execFileSync(process.execPath, [path.join(root, 'scripts/sync-report-vendors.cjs')], { encoding: 'utf8' });
  assert.match(out, /parity confirmed/);
});
