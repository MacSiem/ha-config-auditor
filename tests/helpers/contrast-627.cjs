'use strict';
// 6.2.7: readable text colours (see the contrast test). Each changed CSS rule is
// checked, then turned back into the older one; the rest is compared with the 6.2.0 fixture.
// [now, before, how many times]
const RULES = [
  ["  --bento-info-border: rgba(6, 182, 212, 0.25);\n  /* Text needs 4.5:1 on the light tints; the fills and borders keep the bright colours. */\n  --primary-text: #1d4ed8;\n  --success-text: #047857;\n  --warning-text: #92400e;\n  --error-text: #b91c1c;\n  --info-text: #0369a1;\n  --note-text: color-mix(in srgb, var(--bento-text-secondary) 80%, var(--bento-text));",
    "  --bento-info-border: rgba(6, 182, 212, 0.25);", 1],
  ["    --bento-info-border:    rgba(34, 211, 238, 0.30);\n    --primary-text: var(--bento-primary);\n    --success-text: var(--bento-success);\n    --warning-text: var(--bento-warning);\n    --error-text: var(--bento-error);\n    --info-text: #03a9f4;",
    "    --bento-info-border:    rgba(34, 211, 238, 0.30);", 1],
  [".tab.active, .tab-btn.active, .tab-button.active, .dtab.active {\n  background: var(--bento-card) !important;\n  color: var(--primary-text) !important;",
    ".tab.active, .tab-btn.active, .tab-button.active, .dtab.active {\n  background: var(--bento-card) !important;\n  color: var(--bento-primary) !important;", 1],
  ["linear-gradient(135deg, #4f46e5, #be185d);  -webkit-background-clip: text; background-clip: text; color: transparent;  display",
    "linear-gradient(135deg, #6366f1, #ec4899);  -webkit-background-clip: text; background-clip: text; color: transparent;  display", 1],
  [".pagination-btn:hover:not(:disabled), .pag-btn:hover:not(:disabled) { background: var(--bento-primary-hover); color: white; border-color: var(--bento-primary-hover); }",
    ".pagination-btn:hover:not(:disabled), .pag-btn:hover:not(:disabled) { background: var(--bento-primary); color: white; border-color: var(--bento-primary); }", 2],
  ["table th:hover { background: rgba(59, 130, 246, 0.06); color: var(--primary-text); }",
    "table th:hover { background: rgba(59, 130, 246, 0.06); color: var(--bento-primary); }", 1],
  ["\n.badge-critical { background: rgba(244, 67, 54, 0.1); color: var(--error-text); }",
    "\n.badge-critical { background: rgba(244, 67, 54, 0.1); color: #f44336; }", 1],
  ["\n.badge-warning { background: rgba(255, 152, 0, 0.1); color: var(--warning-text); }",
    "\n.badge-warning { background: rgba(255, 152, 0, 0.1); color: #ff9800; }", 1],
  ["\n.badge-info { background: rgba(3, 169, 244, 0.1); color: var(--info-text); }",
    "\n.badge-info { background: rgba(3, 169, 244, 0.1); color: #03a9f4; }", 1],
  ["\n.badge-pass { background: rgba(76, 175, 80, 0.1); color: var(--success-text); }",
    "\n.badge-pass { background: rgba(76, 175, 80, 0.1); color: #4caf50; }", 1],
  ["color: var(--primary-text); margin-left: 6px;",
    "color: var(--bento-primary, #6366f1); margin-left: 6px;", 1],
  [".scan-info { font-size: 12px; color: var(--bento-text-secondary);",
    ".scan-info { font-size: 12px; color: var(--bento-text-muted);", 1],
];

function contrastBack(css, name) {
  for (const [now, before, times] of RULES) {
    if (css.split(now).length !== times + 1) throw new Error(`${name}: ${times} x expected: ${now}`);
    css = css.split(now).join(before);
  }
  return css;
}

module.exports = { contrastBack };
