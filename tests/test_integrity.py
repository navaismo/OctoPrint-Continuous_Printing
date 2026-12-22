"""Stored files may be preprocessed while job markers and dry runs stay valid."""
from io import BytesIO
import unittest

from octoprint_continuous_printing.integrity import verify

JOB = (b'; OCP TOTAL_LAYERS 2\n; OCP SEGMENT 1\n@OCP_SEGMENT 1\n'
       b'; OCP GLOBAL_LAYER 1/2\n@OCP_LAYER 1 1\nG1 X10 E1\n'
       b'; OCP CHECKPOINT insert_1\n@pause\n; OCP SEGMENT 2\n@OCP_SEGMENT 2\n'
       b'; OCP GLOBAL_LAYER 2/2\n@OCP_LAYER 1 2\nM104 S200\nG1 X20 E1\n'
       b'; OCP CHECKPOINT reposition_1\n@pause\n; OCP CHECKPOINT insert_2\n@pause\n')
DRY = JOB.replace(b'G1 X10 E1', b'G1 X10').replace(b'G1 X20 E1', b'G1 X20').replace(b'M104 S200\n', b'')


class IntegrityTests(unittest.TestCase):
    def test_accepts_preprocessing_changes(self):
        candidates = (JOB, b'; arbitrary Dashboard metadata\n' + JOB + b'; end metadata\n',
                      JOB.replace(b'G1 X10 E1', b'G1 X11 E1\nM117 Processed'))
        for data in candidates:
            with self.subTest(data=data[:40]):
                self.assertTrue(verify(JOB, BytesIO(data))[0])

    def test_rejects_empty_missing_duplicate_or_reordered_markers(self):
        cases = (b'', JOB.replace(b'@pause\n', b'', 1),
                 JOB.replace(b'@pause\n', b'@pause\n@pause\n', 1),
                 JOB.replace(b'@OCP_SEGMENT 1', b'@OCP_SEGMENT 2', 1),
                 JOB.replace(b'; OCP GLOBAL_LAYER 1/2', b'; OCP GLOBAL_LAYER 2/2'))
        for data in cases:
            with self.subTest(data=data[:40]):
                self.assertFalse(verify(JOB, BytesIO(data))[0])

    def test_dry_run_checks_both_original_and_preprocessed_commands(self):
        self.assertTrue(verify(DRY, BytesIO(DRY + b'; Dashboard metadata\n'), True)[0])
        for command in (b'G1 E0.8\n', b'G1 X1E.8\n', b'N17 G1 E1\n', b'M104 S200\n',
                        b'M104S200\n', b'M190 S60\n', b'G10\n', b'G92E0\n'):
            with self.subTest(command=command):
                self.assertFalse(verify(DRY, BytesIO(DRY + command), True)[0])
                self.assertFalse(verify(DRY + command, BytesIO(DRY + command), True)[0])
