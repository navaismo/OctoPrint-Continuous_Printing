import copy
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from octoprint_continuous_printing.core.compiler import compile_job
from octoprint_continuous_printing.core.manifest import validate_manifest
from octoprint_continuous_printing.core.parser import ValidationError
from test_core import PROFILE, segments


class ManifestTests(unittest.TestCase):
    def test_unresolved_symbolic_transition(self):
        segs = segments()
        segs[0] = replace(segs[0], advance_after_mm=None, transition={'physically_verified': False})
        output, manifest, report = compile_job(PROFILE, segs)
        plan = manifest['segments'][0]['symbolic_transition']
        self.assertFalse(plan['executable'])
        self.assertIsNone(plan['policy']['physical_advance_mm'])
        self.assertFalse(report['live_execution_eligible'])
        self.assertEqual(len(plan['steps']), 10)

    def test_manifest_integrity_and_tampering(self):
        with tempfile.TemporaryDirectory() as d:
            segs = []
            for i, seg in enumerate(segments()):
                p = Path(d) / ('s%d.gcode' % i)
                p.write_bytes(Path(seg.path).read_bytes())
                segs.append(replace(seg, path=str(p)))
            output, manifest, _ = compile_job(PROFILE, segs)
            source_paths = {'s1': segs[0].path, 's2': segs[1].path}
            self.assertTrue(validate_manifest(manifest, output, source_paths))
            with self.assertRaises(ValidationError):
                validate_manifest(manifest, output + b'changed', source_paths)
            for mutate in ('schema_version', 'segments', 'compiled', 'checkpoints', 'validation_status'):
                bad = copy.deepcopy(manifest)
                del bad[mutate]
                with self.subTest(field=mutate), self.assertRaises(ValidationError):
                    validate_manifest(bad, output, source_paths)
            bad = copy.deepcopy(manifest)
            bad['checkpoints'][0]['segment'] = 2
            with self.assertRaises(ValidationError):
                validate_manifest(bad, output, source_paths)
            bad = copy.deepcopy(manifest)
            bad['segments'][1]['id'] = 's1'
            with self.assertRaises(ValidationError):
                validate_manifest(bad, output, source_paths)
            Path(segs[1].path).write_text('tampered')
            with self.assertRaisesRegex(ValidationError, 'source hash mismatch'):
                validate_manifest(manifest, output, source_paths)


if __name__ == '__main__':
    unittest.main()
