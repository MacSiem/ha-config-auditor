"""Print every title, detail and fix the integration's checks can produce.

Reads audit.py with ``ast`` (no Home Assistant needed), so a new finding is
picked up without touching the translation test.
"""
import ast
import itertools
import json
from pathlib import Path

AUDIT = Path(__file__).resolve().parents[2] / "custom_components/ha_config_auditor/audit.py"

# Sample values for the measured parts of a text.
NAMES = {
    "where": ["configuration.yaml:3 (password)"],
    "more": ["5"],
    "banned": ["2"],
    "result['files_skipped']": ["2"],
    "type(err).__name__": ["ValueError"],
}
JOINED = {"types": "homeassistant", "missing": "Fixture Name", "everyone": "0.0.0.0/0",
          "broad_public": "8.0.0.0/8", "listed": "172.30.32.0/23"}
FIELDS = ("title", "detail", "fix")


def variants(node):
    source = ast.unparse(node)
    if source in NAMES:
        return NAMES[source]
    if isinstance(node, ast.Constant):
        return [node.value] if node.value is not None else []
    if isinstance(node, ast.JoinedStr):
        parts = [variants(part.value) if isinstance(part, ast.FormattedValue) else variants(part)
                 for part in node.values]
        return ["".join(combo) for combo in itertools.product(*parts)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return [left + right for left in variants(node.left) for right in variants(node.right)]
    if isinstance(node, ast.IfExp):
        return variants(node.body) + variants(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [text for value in node.values for text in variants(value)]
    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_count":
        _number, one, other = node.args
        return [f"1 {variants(one)[0]}", f"3 {variants(other)[0]}"]
    if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "join":
        name = ast.unparse(node.args[0])
        if name in JOINED:
            return [JOINED[name]]
    raise SystemExit(f"audit.py line {node.lineno}: add a sample value for: {source}")


def main():
    rows = []
    for node in ast.walk(ast.parse(AUDIT.read_text(encoding="utf-8"))):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Finding"):
            continue
        keywords = {item.arg: item.value for item in node.keywords}
        args = dict(zip(("id", "status", *FIELDS), node.args)) | keywords
        finding = args["id"].value if isinstance(args["id"], ast.Constant) else "check_failed"
        for field in FIELDS:
            for text in variants(args[field]) if field in args else []:
                rows.append({"id": finding, "line": node.lineno, "field": field, "text": text})
    print(json.dumps(rows))


if __name__ == "__main__":
    main()
