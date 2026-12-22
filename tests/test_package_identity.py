"""Keep OctoPrint's installation matching and display name compatible."""
import re
import unittest
from pathlib import Path

import octoprint_continuous_printing


class PackageIdentityTests(unittest.TestCase):
    def test_distribution_name_matches_pip_normalization(self):
        project = (Path(__file__).resolve().parent.parent / 'pyproject.toml').read_text()
        name = re.search(r'^name\s*=\s*"([^"]+)"', project, re.M).group(1)
        normalized = re.sub(r'[-_.]+', '-', name).lower()
        self.assertEqual(name, normalized)
        self.assertEqual(octoprint_continuous_printing.__plugin_name__, 'Continuous Printing')
        self.assertIn('continuous_printing = "octoprint_continuous_printing"', project)
