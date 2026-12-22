"""Checks for generated transition clearance and review-only pause scripts."""
import unittest
import tempfile
from pathlib import Path
from octoprint_continuous_printing.core.parser import ValidationError
from octoprint_continuous_printing.virtual_compiler import disabled_pause_scripts
from octoprint_continuous_printing.workflow import compile_job


class ClearanceStandbyTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parent / 'fixtures' / 'virtual'
        self.paths = [root / 'segment1.gcode', root / 'segment2.gcode']
        self.config = {'manual_alignment': True, 'limits': [[0,220],[0,220],[0,250]],
                       'parking_xy': [0,220], 'z_lift_mm': 50, 'fixture_height_mm': 4.32,
                       'transition_clearance_z': 10}

    def compile(self):
        return compile_job(self.paths, [p.name for p in self.paths], self.config, True)

    def test_absolute_clearance_and_dry_run_offset(self):
        result = self.compile()
        transition = result['report']['checkpoints'][1]
        self.assertEqual(transition['transition_travel_z'], 10)
        job = result['job'].decode()
        start = job.index('; OCP CHECKPOINT reposition_1')
        finish = job.index('; OCP SEGMENT 2', start)
        block = job[start:finish]
        self.assertLess(block.index('G1 Z10 F600'), block.index('G1 X30 Y30 F3000'))
        self.assertLess(block.index('G1 X30 Y30 F3000'), block.index('G1 Z0.4 F600'))
        dry = result['dry_run'].decode()
        block = dry[dry.index('; OCP CHECKPOINT reposition_1'):dry.index('; OCP SEGMENT 2')]
        self.assertIn('G1 Z20 F600', block)
        self.assertNotIn('M109 ', '\n'.join(x for x in dry.splitlines() if not x.startswith(';')))

    def test_no_lowering_for_already_high_toolhead(self):
        self.config.update(fixture_height_mm=0.1, transition_clearance_z=0.2)
        result = self.compile()
        self.assertEqual(result['report']['checkpoints'][1]['transition_travel_z'], 0.4)

    def test_source_above_clearance_keeps_its_height_for_xy_travel(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for source in self.paths:
                path = Path(directory) / source.name
                text = source.read_text().replace('Z0.2', 'Z12.0').replace('Z0.4', 'Z12.2').replace(';Z:0.2', ';Z:12.0').replace(';Z:0.4', ';Z:12.2')
                path.write_text(text)
                paths.append(path)
            result = compile_job(paths, [p.name for p in paths], self.config, True)
            self.assertEqual(result['report']['checkpoints'][1]['transition_travel_z'], 12.2)
            text = result['job'].decode()
            block = text[text.index('; OCP CHECKPOINT reposition_1'):text.index('; OCP SEGMENT 2')]
            self.assertIn('G1 Z12.2 F600', block)
            self.assertNotIn('G1 Z10 F600', block)

    def test_rejects_clearance_below_fixture_or_above_limit(self):
        for value in (4, 251):
            self.config['transition_clearance_z'] = value
            with self.subTest(value=value), self.assertRaises(ValidationError): self.compile()

    def test_standby_and_purge_drafts(self):
        config = dict(self.config, anti_oozing=True, standby_temperature=175)
        pause, resume = disabled_pause_scripts(config)
        self.assertIn('{% if false %}', pause)
        self.assertIn('M104 S175', pause)
        self.assertIn('pause_temperature.get(pause_position.t)', resume)
        self.assertLess(resume.index('M109 '), resume.index('G1 E0.8'))
        self.assertLess(resume.index('G1 X{{'), resume.index('G1 Z{{'))
        self.assertNotIn('reviewed purge', resume)
        config.update(purge_enabled=True, purge_length_mm=2)
        with self.assertRaises(ValidationError): disabled_pause_scripts(config)
        config['purge_zone_reviewed'] = True
        _, resume = disabled_pause_scripts(config)
        self.assertLess(resume.index('M109 '), resume.index('G1 E2'))
        self.assertLess(resume.index('G1 E2'), resume.index('G92 E{{'))
