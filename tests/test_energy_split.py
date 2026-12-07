"""The grid/generator energy split (grid_energy_in / generator_energy_in).

The split has no formula: it integrates the increase of the lifetime AC-input counter
(ac_input_kwh_total_acc) into a grid or a generator total, by the SAME gate the power split uses
(ac_input_from_generator: Generator Status 1/6/8 AND Output Mode 3 Sync). It is computed statefully
by the ESP firmware (sppro.cpp energy_publish_, flash-persisted) and the HA integration
(SelpiEnergyAccumulatorSensor, RestoreSensor) -- NOT by the stateless app engine. This test pins the
gate (which the app does evaluate) and the accumulation rule both implementations must follow, by
stepping the counter the way the ESP simulator does. See selpi-field-pipeline.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.path.insert(0, ROOT)

from sppro import live  # noqa: E402

BY_KEY = {f['key']: f for f in live.FIELDS}


def accumulate(steps, prev=None):
    """Reference for sppro.cpp energy_publish_ / the integration's _handle_coordinator_update.
    steps: [(counter, gate_is_generator), ...]. Returns (grid_total, gen_total, prev)."""
    totals = {'grid': 0.0, 'gen': 0.0}
    for raw, gen_gate in steps:
        if prev is None:
            prev = raw                      # first reading: seed, don't accumulate
            continue
        delta = raw - prev
        prev = raw
        if 0 < delta < 1000.0:              # ignore a reset (<0) or an implausible jump
            totals['gen' if gen_gate else 'grid'] += delta
    return totals['grid'], totals['gen'], prev


class EnergySplitFields(unittest.TestCase):
    def test_fields_exist_and_are_total_increasing_energy(self):
        from sppro import field_meta
        for k in ('grid_energy_in', 'generator_energy_in'):
            f = BY_KEY[k]
            self.assertEqual(f['unit'], 'kWh')
            self.assertIsNone(f['formula'])                 # accumulated, not evaluated
            self.assertEqual(f['accumulate']['of'], 'ac_input_kwh_total_acc')
            self.assertEqual(f['accumulate']['gate'], 'ac_input_from_generator')
            h = field_meta.hints(f)
            self.assertEqual(h['device_class'], 'energy')
            self.assertEqual(h['state_class'], 'total_increasing')
            self.assertTrue(h['icon'])                      # distinct explicit icon (grid vs generator)
        self.assertEqual(BY_KEY['grid_energy_in']['accumulate']['sense'], 'grid')
        self.assertEqual(BY_KEY['generator_energy_in']['accumulate']['sense'], 'generator')
        self.assertNotEqual(field_meta.hints(BY_KEY['grid_energy_in'])['icon'],
                            field_meta.hints(BY_KEY['generator_energy_in'])['icon'])

    def test_app_does_not_serve_a_value(self):
        mem = {0xa36e: 5, 0xa36f: 0, 0xa096: 1, 0xa07d: 3}
        self.assertIsNone(live.evaluate(BY_KEY['grid_energy_in'], mem)[0])
        self.assertIsNone(live.evaluate(BY_KEY['generator_energy_in'], mem)[0])

    def test_gate_matches_the_power_split_rule(self):
        # (Generator Status 0xa096, Output Mode 0xa07d) -> is the AC input from the generator?
        cases = {(10, 3): 0, (0, 3): 0, (5, 3): 0, (9, 3): 0,      # synced, no generator -> grid
                 (1, 3): 1, (6, 3): 1, (8, 3): 1,                  # synced, generator running/starting/stopping
                 (10, 2): 0, (1, 2): 0, (9, 0): 0}                 # not synchronised -> 0 (grid bucket; input ~0)
        for (status, mode), want in cases.items():
            v = live.evaluate(BY_KEY['ac_input_from_generator'], {0xa096: status, 0xa07d: mode})[0]
            self.assertEqual(int(v), want, f"gate({status},{mode})={v} != {want}")


class EnergySplitAccumulation(unittest.TestCase):
    def test_delta_goes_to_the_gated_share_and_sums_to_the_counter(self):
        # counter climbs 100->110 on grid, 110->115 on generator, 115->120 on grid
        steps = [(100.0, False), (110.0, False), (115.0, True), (120.0, False)]
        grid, gen, _ = accumulate(steps)
        self.assertAlmostEqual(grid, 15.0)       # 10 + 5
        self.assertAlmostEqual(gen, 5.0)
        self.assertAlmostEqual(grid + gen, steps[-1][0] - steps[0][0])   # == total increase

    def test_first_reading_seeds_without_accumulating(self):
        grid, gen, prev = accumulate([(500.0, False)])
        self.assertEqual((grid, gen), (0.0, 0.0))
        self.assertEqual(prev, 500.0)

    def test_counter_reset_resyncs_without_a_spurious_lump(self):
        # a reset (device reboot / counter wrap): raw drops -> no negative, no giant add
        grid, gen, _ = accumulate([(900.0, False), (905.0, False), (3.0, False), (8.0, False)])
        self.assertAlmostEqual(grid, 10.0)       # 5 before the reset + 5 after; the 905->3 drop is ignored
        self.assertAlmostEqual(gen, 0.0)

    def test_restored_total_continues(self):
        # the ESP/integration restore `total` and re-seed prev on the first post-restart poll
        grid, gen, prev = accumulate([(200.0, True), (210.0, True)])   # pre-restart: +10 generator
        # restart: total kept, prev=None; counter now 250 (40 kWh imported while down -> not split)
        grid2, gen2, _ = accumulate([(250.0, True), (255.0, True)], prev=None)
        self.assertAlmostEqual(gen + gen2, 10.0 + 5.0)                 # downtime 40 is NOT added to the split


if __name__ == '__main__':
    unittest.main()
