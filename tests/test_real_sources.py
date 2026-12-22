"""Optional read-only regression against the supplied 2.3.1 files."""
import hashlib
import json
import math
import os
import unittest
from pathlib import Path
from octoprint_continuous_printing.core.slicers.orca import inspect

ROOT = Path(os.environ.get('OCP_REAL_GCODE_DIR', '/nonexistent/ocp-real-fixtures'))
INVENTORY = Path(__file__).parent.parent / 'docs/evidence/source-inventory.json'
LOCAL_HASHES = json.loads(INVENTORY.read_text()) if INVENTORY.is_file() else {}
EXPECTED = {
    'Part1.gcode': (LOCAL_HASHES.get('Part1.gcode', {}).get('sha256'), 5, 248, 5246, 1199),
    'Part2.gcode': (LOCAL_HASHES.get('Part2.gcode', {}).get('sha256'), 17, 241, 22436, 993),
}


class RealSourceTests(unittest.TestCase):
    @unittest.skipUnless(all((ROOT / n).is_file() for n in EXPECTED) and INVENTORY.is_file() and (Path(__file__).parent.parent / 'docs/evidence/arc-analysis.json').is_file(), 'local real source files or evidence unavailable')
    def test_sources_and_review_candidates(self):
        for name, (sha, layers, start, end, insertion) in EXPECTED.items():
            with self.subTest(name=name):
                path = ROOT / name
                before = path.read_bytes()
                self.assertEqual(hashlib.sha256(before).hexdigest(), sha)
                e = inspect(before.decode('utf-8'))
                self.assertEqual((len(e.layer_lines), e.proposed_startup_end, e.proposed_body_end, e.insertion_after_line), (layers, start, end, insertion))
                self.assertEqual(len(e.thumbnails), 2)
                self.assertTrue(e.requires_review)
                arcs = json.loads((Path(__file__).parent.parent / 'docs/evidence/arc-analysis.json').read_text())[name]['arcs']
                self.assertEqual(len(arcs), layers - 1)
                source_lines = before.decode('utf-8').splitlines()
                for arc in arcs:
                    self.assertTrue(source_lines[arc['line'] - 1].startswith('G3 '))
                    self.assertEqual(arc['p'], 1)
                    self.assertAlmostEqual(arc['xy_extents'][2] - arc['xy_extents'][0], 2 * arc['radius_mm'])
                self.assertEqual(before, path.read_bytes())


if __name__ == '__main__':
    unittest.main()
