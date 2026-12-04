"""One version everywhere: manifest, integration constant and both card copies."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/ha_config_auditor"


class VersionConsistency(unittest.TestCase):
    def test_constant_card_banner_and_changelog_match_manifest(self):
        version = json.loads((COMPONENT / "manifest.json").read_text())["version"]
        const = re.search(r'^VERSION: Final = "([^"]+)"', (COMPONENT / "const.py").read_text(), re.M).group(1)
        self.assertEqual(const, version)
        for card in (COMPONENT / "www/ha-config-auditor.js", ROOT / "ha-config-auditor.js"):
            source = card.read_text()
            self.assertIn(f"ha-config-auditor v{version}", source.splitlines()[0])
            self.assertIn(f"%c v{version} '", source)
        changelog = (ROOT / "CHANGELOG.md").read_text()
        self.assertTrue(changelog.startswith(f"## {version} ("))
        self.assertNotIn("Unreleased", changelog.split("\n## ", 2)[1].splitlines()[0])


if __name__ == "__main__":
    unittest.main()
