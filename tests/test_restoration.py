"""Command plans are verified against the existing modal interpreter."""
import unittest
from dataclasses import replace
from test_core import PROFILE
from octoprint_continuous_printing.core.modal_state import State, apply
from octoprint_continuous_printing.core.parser import parse
from octoprint_continuous_printing.runtime.restoration import plan_restoration


class RestorationTests(unittest.TestCase):
    def setUp(self):
        self.current = State(xyz=(10, 10, 1), homed=True, xyz_absolute=True, relative_e=False,
                             e_position=5, feed=1200, hotend=150, bed=60, fan=20,
                             acceleration=(1000, 1000, 1000), speed_percent=100, flow_percent=100)
        self.required = replace(self.current, xyz_absolute=False, relative_e=False, e_position=8,
                                feed=900, hotend=200, bed=65, fan=100,
                                acceleration=(2000, 1000, 1000), speed_percent=90)
        self.constraints = dict(checkpoint_confirmed=True, prior_barrier_completed=True,
                                position_confident=True, thermal_fault_absent=True)

    def plan(self, current=None, required=None, mode='SIMULATION', constraints=None):
        return plan_restoration(current or self.current, required or self.required, PROFILE,
                                'insert_1', mode, constraints or self.constraints)

    def test_command_order_and_state_equivalence(self):
        plan = self.plan()
        self.assertTrue(plan.ready, plan.blockers)
        self.assertEqual(plan.commands, ('G91', 'M82', 'G92 E8', 'G1 F900', 'M104 S200',
                                          'M140 S65', 'M106 S100', 'M204 P2000', 'M220 S90'))
        state = self.current.copy()
        for command in plan.commands:
            apply(state, parse(command)[0], PROFILE, 'body')
        self.assertEqual(state, self.required)
        self.assertEqual(state.e_delta, self.current.e_delta)
        self.assertEqual(state.retract, self.current.retract)
        self.assertTrue(all(not c.startswith(('G28', 'G1 X', 'G1 Y', 'G1 Z', 'G1 E')) for c in plan.commands))
        self.assertEqual(plan.barriers, ('prior_motion_drain', 'restoration_completion'))

    def test_unknown_and_physical_changes_block_without_partial_commands(self):
        cases = [replace(self.required, xyz=(11, 10, 1)), replace(self.required, retract=2),
                 replace(self.required, e_position=None), replace(self.required, fan=None),
                 replace(self.required, xyz_absolute=None), replace(self.required, hotend=999)]
        for required in cases:
            with self.subTest(required=required):
                plan = self.plan(required=required)
                self.assertFalse(plan.ready)
                self.assertEqual(plan.commands, ())
        self.assertFalse(self.plan(mode='LIVE').ready)
        self.assertFalse(self.plan(constraints={'position_confident': False}).ready)

    def test_motion_settings_and_g90_e_interaction(self):
        current = replace(self.current, xyz_absolute=False, relative_e=True,
                          motion_limits=(('M201X', 500), ('M205Y', 5)))
        required = replace(current, xyz_absolute=True, relative_e=True,
                           motion_limits=(('M201X', 700), ('M205Y', 8)))
        plan = self.plan(current, required)
        self.assertTrue(plan.ready, plan.blockers)
        self.assertEqual(plan.commands, ('G90', 'M83', 'M201 X700', 'M205 Y8'))


if __name__ == '__main__':
    unittest.main()
