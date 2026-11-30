"""sppro.service: service-tab commands (resets, Kaco link reset, shunt zero) against the simulator."""
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

import sim_sppro                       # noqa: E402
from sppro import service             # noqa: E402
from sppro.reader import Reader        # noqa: E402


def word(s, addr):
    return struct.unpack('<H', s.mem.get(addr, b'\0\0'))[0]


class TestService(unittest.TestCase):
    def setUp(self):
        self._prev = os.environ.get('SELPI_ALLOW_SERVICE_COMMANDS')
        os.environ['SELPI_ALLOW_SERVICE_COMMANDS'] = 'true'

    def tearDown(self):
        if self._prev is None:
            os.environ.pop('SELPI_ALLOW_SERVICE_COMMANDS', None)
        else:
            os.environ['SELPI_ALLOW_SERVICE_COMMANDS'] = self._prev

    def sim(self, mem=None):
        s = sim_sppro.SimProtocol(mem or {})
        return s, Reader(lambda: s)

    def test_default_on_but_disablable(self):
        os.environ.pop('SELPI_ALLOW_SERVICE_COMMANDS', None)      # default is now ON
        self.assertTrue(service.commands_available())
        os.environ['SELPI_ALLOW_SERVICE_COMMANDS'] = 'false'      # explicit opt-out
        s, r = self.sim()
        with self.assertRaises(service.ServiceError):
            service.reset(r, 'ac_input_energy', log=lambda *_: None)
        with self.assertRaises(service.ServiceError):
            service.zero_shunt(r, 1, log=lambda *_: None)
        self.assertEqual(s.writes, [])                       # nothing sent while disabled

    def test_reset_writes_one_to_trigger(self):
        s, r = self.sim()
        out = service.reset(r, 'ac_input_energy', log=lambda *_: None)
        self.assertEqual(word(s, 0xa1f2), 1)
        self.assertEqual(out['registers'], ['0xa1f2'])

    def test_kaco_link_reset_writes_both(self):
        s, r = self.sim()
        service.reset(r, 'kaco_link_errors', log=lambda *_: None)
        self.assertEqual(word(s, 0xa407), 1)
        self.assertEqual(word(s, 0xa0a3), 1)

    def test_unknown_reset(self):
        s, r = self.sim()
        with self.assertRaises(service.ServiceError):
            service.reset(r, 'nope', log=lambda *_: None)

    def test_zero_shunt_ok_when_no_current(self):
        s, r = self.sim({0xa012: struct.pack('<h', 5)})      # tiny reading, below limit
        service.zero_shunt(r, 1, log=lambda *_: None)
        self.assertEqual(word(s, 0xa23b), 1)                 # trigger written

    def test_zero_shunt_aborts_with_current(self):
        s, r = self.sim({0xa012: struct.pack('<h', 5000)})   # current flowing, > 0x666
        with self.assertRaises(service.ServiceError):
            service.zero_shunt(r, 1, log=lambda *_: None)
        self.assertNotIn(0xa23b, [a for a, _ in s.writes])   # trigger NOT written

    def _bt_addr_and_raws(self):
        import json
        from sppro import config_write
        A = {s['name']: s for s in json.load(open('sppro/settings_meta.json')).get('settings') if isinstance(s, dict)}
        v = A['BatteryType'].get('values') or {}
        bms = next(int(k) for k, lab in v.items() if str(lab).startswith('BMS'))
        non = next(int(k) for k, lab in v.items() if not str(lab).startswith('BMS'))
        return config_write.find_setting('BatteryType')['address'], bms, non

    def test_set_soc_refused_on_bms(self):
        addr, bms, _ = self._bt_addr_and_raws()
        s, r = self.sim({addr: struct.pack('<H', bms)})
        with self.assertRaises(service.ServiceError) as e:
            service.set_soc(r, 50, log=lambda *_: None)
        self.assertIn('BMS', str(e.exception))
        self.assertNotIn(service.SET_SOC_REGISTER, [a for a, _ in s.writes])

    def test_set_soc_ok_on_non_bms(self):
        addr, _, non = self._bt_addr_and_raws()
        s, r = self.sim({addr: struct.pack('<H', non)})
        service.set_soc(r, 50, log=lambda *_: None)
        self.assertIn(service.SET_SOC_REGISTER, [a for a, _ in s.writes])

    def test_set_soc_range(self):
        s, r = self.sim()
        with self.assertRaises(service.ServiceError):
            service.set_soc(r, 150, log=lambda *_: None)

    def test_more_commands(self):
        s, r = self.sim()
        service.set_equalise_state(r, True, log=lambda *_: None)
        self.assertEqual(word(s, service.EQUALISE_STATE_REG), 1)
        service.fan_test_rpm(r, 1200, log=lambda *_: None)
        self.assertEqual(word(s, service.FAN_TEST_REG), 1200)
        service.reset_schedule(r, log=lambda *_: None)
        self.assertEqual(word(s, service.RESET_SCHEDULE_REG), 1)

    def test_set_passcode_own_gate(self):
        s, r = self.sim()                                    # service-commands gate IS on (setUp), but passcode isn't
        with self.assertRaises(service.ServiceError):
            service.set_passcode(r, 1234, log=lambda *_: None)
        self.assertNotIn(service.SET_PASSCODE_REG, [a for a, _ in s.writes])
        os.environ['SELPI_ALLOW_SET_PASSCODE'] = 'true'
        try:
            service.set_passcode(r, 1234, log=lambda *_: None)
            sent = [struct.unpack('<H', v)[0] for a, v in s.writes if a == service.SET_PASSCODE_REG]
            self.assertEqual(sent, [1234])                   # the write was issued to the passcode register
        finally:
            os.environ.pop('SELPI_ALLOW_SET_PASSCODE', None)

    def test_commissioning_behind_own_gate(self):
        s = sim_sppro.SimProtocol({}, multiphase=3)
        r = __import__('sppro.reader', fromlist=['Reader']).Reader(lambda: s)
        with self.assertRaises(service.ServiceError):                 # off by default even with service-cmds on
            service.commission_topology(r, {'index': 1, 'serial': 10000002}, 3, log=lambda *_: None)
        os.environ['SELPI_ALLOW_COMMISSIONING'] = 'true'
        try:
            service.commission_topology(r, {'index': 1, 'serial': 10000002}, 3, log=lambda *_: None)
            self.assertIn(service.PHASEROLE_REG, [a for a, _ in s.writes])
        finally:
            os.environ.pop('SELPI_ALLOW_COMMISSIONING', None)

    def test_set_soc_scales_to_256(self):
        addr, _, non = self._bt_addr_and_raws()
        s, r = self.sim({addr: struct.pack('<H', non)})
        out = service.set_soc(r, 50, log=lambda *_: None)
        self.assertEqual(out['raw'], 128)                             # 50% * 256/100 = 128
        self.assertEqual(word(s, service.SET_SOC_REGISTER), 128)

    def test_set_time_uses_clock(self):
        import datetime
        s, r = self.sim()
        service.set_time(r, datetime.datetime(2026, 12, 25, 13, 37, 0), log=lambda *_: None)
        self.assertTrue(any(a == 0x1d0011 for a, _ in s.writes))       # clock.CLOCK_SET register written

    def test_per_unit_re_addresses_and_restores(self):
        s = sim_sppro.SimProtocol({}, multiphase=3)
        r = Reader(lambda: s)
        service.reset(r, 'ac_input_energy', unit={'index': 2, 'serial': 10000003}, log=lambda *_: None)
        gw = [struct.unpack('<H', v)[0] for a, v in s.writes if a == 0xdfde]
        self.assertEqual(gw[0], 2)                           # re-addressed to unit 2
        self.assertEqual(gw[-1], 0)                          # restored to primary
        self.assertEqual(s.target, 0)


if __name__ == '__main__':
    unittest.main()
