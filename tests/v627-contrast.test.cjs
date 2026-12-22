'use strict';
// 6.2.7: status text, links and button labels are readable (WCAG AA, 4.5:1) on
// the card and on their own tint, in the light and in the dark theme.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '..', 'ha-config-auditor.js'), 'utf8');
const hex = v => [1, 3, 5].map(i => parseInt(v.slice(i, i + 2), 16));
const lum = c => c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; })
  .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
const over = (tint, alpha, back) => tint.map((v, i) => v * alpha + back[i] * (1 - alpha));
const KINDS = ['primary', 'success', 'warning', 'error'];
const tokens = kind => [...source.matchAll(new RegExp(`--${kind}-text: ([^;]+);`, 'g'))].map(m => m[1]);
const fills = kind => [...source.matchAll(new RegExp(`--bento-${kind}: +(#[0-9a-fA-F]{6});`, 'g'))].map(m => m[1]);

test('text colours have at least 4.5:1 on the light card and on a 10% tint', () => {
  for (const kind of KINDS) {
    const [light] = tokens(kind);
    assert.match(light || '', /^#[0-9a-f]{6}$/, `${kind} has its own text colour`);
    for (const back of ['#ffffff', '#fafafa'].map(hex)) {
      for (const on of [back, over(hex(fills(kind)[0]), 0.1, back)]) {
        assert.ok(ratio(hex(light), on) >= 4.5, `${kind}: ${ratio(hex(light), on).toFixed(2)}`);
      }
    }
  }
});

test('the dark theme has its own text colours with at least 4.5:1', () => {
  for (const kind of KINDS) {
    const dark = tokens(kind)[1];
    assert.ok(dark, `${kind} has a dark text colour`);
    const color = hex(dark.startsWith('#') ? dark : fills(kind)[1]);
    const back = hex('#1c1c1c');
    for (const on of [back, over(color, 0.15, back)]) assert.ok(ratio(color, on) >= 4.5, `${kind}: ${ratio(color, on).toFixed(2)}`);
  }
});

test('white button text sits on a fill with at least 4.5:1', () => {
  for (const [, fill] of source.matchAll(/--bento-primary-hover: (#[0-9a-fA-F]{6});/g)) {
    assert.ok(ratio(hex('#ffffff'), hex(fill)) >= 4.5, fill);
  }
  // The page buttons are the only filled buttons the card shows; the other .btn rules are unused.
  assert.doesNotMatch(source, /\.pagination-btn:hover[^{]*\{ background: var\(--bento-primary\)/);
});

test('badges, states and the error text use the readable text colours', () => {
  const badge = { critical: 'error', warning: 'warning', info: 'info', pass: 'success' };
  for (const [name, kind] of Object.entries(badge)) {
    assert.match(source, new RegExp(`\\n\\.badge-${name} \\{ background: rgba\\([^)]*\\); color: var\\(--${kind}-text\\); \\}`));
  }
  assert.ok(ratio(hex(tokens('info')[0]), over([3, 169, 244], 0.1, [234, 242, 254])) >= 4.5, 'info badge in a hovered row');
  assert.doesNotMatch(source, /style="[^"]*(?<![-\w])color: ?(?:\$\{[^}]*)?'?#(?:4caf50|f44336|ff9800|9e9e9e)/);
  assert.match(source, /\.scan-info \{ font-size: 12px; color: var\(--bento-text-secondary\)/);
  assert.match(source, /\.intro-headline \{[^}]*linear-gradient\(135deg, #4f46e5, #be185d\)/);
  assert.match(source, /code \{ color: color-mix\(in srgb, var\(--error-color, #ef4444\) 70%/);
});

test('shared result labels are readable on a hovered light row, also in the export dialog', () => {
  for (const kind of ['success', 'partial', 'unconfirmed', 'error']) {
    const color = hex(source.match(new RegExp(`:host\\(:not\\(\\.bento-dark\\)\\) \\.ht-result-state--${kind}\\{color:(#[0-9a-f]{6})\\}`))[1]);
    const back = over(color, 0.1, [234, 242, 254]);
    assert.ok(ratio(color, back) >= 4.5, `${kind}: ${ratio(color, back).toFixed(2)}`);
  }
  assert.match(source, /createUiV3:_caReadableUi/);
});
