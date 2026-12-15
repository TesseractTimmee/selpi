"""The web Configuration page's server side (web/settings_ui.py) against the simulator."""
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

import sim_sppro  # noqa: E402
os.environ.setdefault('SELPI_ALLOW_UNVALIDATED_WRITES', 'true')  # these exercise the write engine
from sppro import live, settings  # noqa: E402
from sppro.reader import Reader  # noqa: E402
from web import settings_ui  # noqa: E402

GRS = settings.address('GeneratorRemoteStart')
EQV = settings.address('EqualiseV')


def sim():
    mem = {}
    for k, i in live.VERSIONS.items():
        mem[live.VERSION_BASE + i] = struct.pack('<H', live.VERIFIED.get(k, 0))
    mem[GRS] = struct.pack('<H', 2)                  # Digital Control Input 2
    mem[EQV] = struct.pack('<H', 2346)               # 56.3 V on 24 cells
    mem[0xa07d] = struct.pack('<H', 3)               # output mode Sync
    s = sim_sppro.SimProtocol(mem)
    return s, Reader(lambda: s)


def word(s, a):
    return struct.unpack('<H', s.mem.get(a, b'\0\0'))[0]


class TestConfigurationPage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ['SELPI_ALLOW_CONFIG_WRITES'] = 'true'
        settings_ui.READS.clear()

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop('SELPI_ALLOW_CONFIG_WRITES', None)

    def test_hidden_group_categories(self):
        lay = settings_ui.layout()
        self.assertIn('hidden_group_categories', lay)
        vis = {}
        for t in lay['tabs']:
            for st in t['subtabs']:
                for g in st['groups']:
                    if g.get('visibility'):
                        vis.setdefault(g['visibility'], []).append(g['title'])
        self.assertIn('Managed DC Coupled Solar', vis.get('unreleased', []))   # SP LINK hides as unreleased
        self.assertIn('Inverter Lockout', vis.get('legacy', []))               # SP LINK's Show Legacy Settings
        self.assertGreaterEqual(len(vis.get('legacy', [])), 6)

    def test_layout(self):
        lay = settings_ui.layout()
        titles = [t['title'] for t in lay['tabs']]
        self.assertIn('Charger', titles)
        self.assertEqual(lay['settings']['GeneratorRemoteStart']['kind'], 'enum')
        self.assertTrue(lay['writes_allowed'])

    def test_help(self):
        """settings_help.json: every key names a real group / setting, every non-factory group gets help, and the
        Solar Hybrid priorities share their numbered groups' text."""
        import re
        help_ = settings._load('settings_help.json')
        groups = {g['id']: g for t in settings_ui.layout()['tabs'] for st in t['subtabs'] for g in st['groups'] if g['id']}
        bases = set(groups) | {re.sub(r'\d+$', '', i) for i in groups}
        self.assertEqual([k for k in help_['groups'] if k not in bases], [])
        self.assertEqual([k for k in help_['settings'] if k not in settings.META], [])
        lay = settings_ui.layout()
        missing = [g['title'] for t in lay['tabs'] if t['title'] != 'Factory Mode Settings'
                   for st in t['subtabs'] for g in st['groups'] if not g.get('help')]
        self.assertEqual(missing, [])
        self.assertEqual(groups['gbACSourcePowerControlSysSched3']['help'], groups['gbACSourcePowerControlSysSched8']['help'])
        self.assertEqual(groups['gbFloatStage']['help_page'], 40)
        unhelped = [r['setting'] for t in lay['tabs'] if t['title'] != 'Factory Mode Settings' for st in t['subtabs']
                    for g in st['groups'] for r in g['rows'] if not r.get('hidden') and not r.get('help')]
        self.assertEqual(unhelped, [])     # every visible field has its own help
        self.assertEqual(groups['gbACSourcePowerControlSysSched2']['rows'][0]['help'],
                         groups['gbACSourcePowerControlSysSched7']['rows'][0]['help'])
        self.assertEqual([k for k in help_.get('patterns', {}) if not any(re.sub(r'\d+', '#', n) == k for n in settings.META)], [])
        svc = {r['setting']: r for r in groups['gbServiceSettings']['rows']}
        self.assertIn('AS/NZS 4777.2:2020', svc['ActiveAntiIslandingSensitivityPercent']['help'])

    def test_date_is_one_row(self):
        rows = [r for t in settings_ui.layout()['tabs'] for st in t['subtabs'] for g in st['groups'] for r in g['rows']]
        ytd = [r for r in rows if r['setting'].startswith('YearToDate')]
        self.assertEqual([(r['setting'], r.get('month')) for r in ytd], [('YearToDateRollOverDay', 'YearToDateRollOverMonth')])

    def test_limits_come_with_the_read_and_checks(self):
        s, r = sim()
        d = settings_ui.read(r)
        self.assertEqual(d['limits']['EqualiseV'][:2], [48.0, 64.8])        # battery type 0 here: Lead Acid Sealed
        c = settings_ui.check(r, d['read_id'], {'BatteryType': 'Custom'})
        self.assertEqual(c['limits']['FloatV'][:2], [48.0, 68.4])

    def test_ranges_are_dynamic_for_dc_voltages(self):
        # The displayed range for per-cell DC voltages must reflect the unit's cell count + Battery Type, not the
        # fixed 48 V / Lead-Acid reference string in settings_layout.json. Sim = 24 cells, Battery Type Lead Acid.
        s, r = sim()
        d = settings_ui.read(r)
        self.assertEqual(d['ranges']['LowDcShutDown0PercentLoad'], '[39.6 - 48.0 V]')   # 1.65-2.0 V/cell x 24
        self.assertEqual(d['ranges']['EqualiseV'], '[48.0 - 64.8 V]')
        # switch to a lithium-ish type (Custom: up to 2.2 V/cell) and the top of the range must move to 52.8 V
        c = settings_ui.check(r, d['read_id'], {'BatteryType': 'Custom'})
        self.assertEqual(c['ranges']['LowDcShutDown0PercentLoad'], '[39.6 - 52.8 V]')
        # only the unit-dependent fields get a dynamic string; a fixed-range setting is not in the map
        self.assertNotIn('ShutdownSoC', d['ranges'])
        self.assertNotIn('StatOfChargeShutdownSoC', d['ranges'])

    def test_firmware_gated_setting_not_writable(self):
        # a setting needing a higher config version than the unit has is refused
        s, r = sim()
        # our sim reports the verified version (48); temporarily pretend a setting needs 99 via META
        from sppro import settings
        settings.META['AdvancedMultiPhaseStructure']['min_version'] = 99
        try:
            rid = settings_ui.read(r)['read_id']
            with self.assertRaises(ValueError) as e:
                settings_ui.write(r, rid, {'AdvancedMultiPhaseStructure': 'Three Phase'}, '1234', out_dir=self.tmp.name)
            self.assertIn('config version', str(e.exception))
        finally:
            settings.META['AdvancedMultiPhaseStructure']['min_version'] = 38

    def test_read_shows_splink_values(self):
        s, r = sim()
        d = settings_ui.read(r)
        self.assertEqual((d['model'], d['cells']), ('SPMC482', 24))
        self.assertEqual(d['values']['GeneratorRemoteStart']['text'], 'Digital Control Input 2')
        self.assertEqual(d['values']['EqualiseV']['text'], '56.3 V')

    def test_check_then_write_two_settings(self):
        s, r = sim()
        rid = settings_ui.read(r)['read_id']
        c = settings_ui.check(r, rid, {'GeneratorRemoteStart': 'None', 'EqualiseV': '56.4'})
        self.assertEqual(c['changes']['GeneratorRemoteStart']['raw'], 0)
        self.assertEqual(c['changes']['EqualiseV']['raw'], 2350)
        self.assertTrue(c['writable'])
        out = settings_ui.write(r, rid, {'GeneratorRemoteStart': 'None', 'EqualiseV': '56.4'}, '1234',
                                out_dir=self.tmp.name, ignore_rules=[p['id'] for p in c['problems']])
        self.assertTrue(out['written'])
        self.assertEqual((word(s, GRS), word(s, EQV)), (0, 2350))
        self.assertTrue(all(ch['confirmed'] for ch in out['changes']))
        self.assertEqual((word(s, 0xa002), word(s, 0xca14), word(s, 0xa251)), (0, 0xffff, 0))   # relocked
        with self.assertRaises(ValueError):      # the read is used up: the page must read again
            settings_ui.check(r, rid, {})

    def test_write_hands_before_and_after_to_the_backup_sink(self):
        # regression: a config write must hand its before + after snapshots to the backup sink so they show up in
        # the Backups list. They used to be written to a separate dir the list never scanned, so never appeared.
        s, r = sim()
        rid = settings_ui.read(r)['read_id']
        c = settings_ui.check(r, rid, {'GeneratorRemoteStart': 'None'})
        saved = []
        out = settings_ui.write(r, rid, {'GeneratorRemoteStart': 'None'}, '1234', out_dir=self.tmp.name,
                                ignore_rules=[p['id'] for p in c['problems']],
                                backup_sink=lambda mem, reason: saved.append((reason, mem)))
        self.assertTrue(out['written'])
        self.assertEqual(len(saved), 2)
        self.assertTrue(saved[0][0].startswith('before config write'))
        self.assertTrue(saved[1][0].startswith('after config write'))
        self.assertIn('GeneratorRemoteStart', saved[0][0])
        self.assertEqual(saved[0][1][GRS], 2)      # before snapshot = the old raw value (Digital Control Input 2)
        self.assertEqual(saved[1][1][GRS], 0)      # after snapshot  = the new raw value (None)

    def _backup_of(self, s):
        # what web/server.py save_backup stores: memory as {'%x' % address: word}
        return {'created': 'test', 'reason': 'manual',
                'memory': {'%x' % a: word(s, a) for a in list(s.mem) if a >= 0xa000}}

    def test_revert_plan_lists_changed_settings_and_writes_them_back(self):
        s, r = sim()
        backup = self._backup_of(s)                       # GeneratorRemoteStart = DCI 2, EqualiseV = 56.3 V
        s.mem[GRS] = struct.pack('<H', 0)                 # since then: None
        s.mem[EQV] = struct.pack('<H', 2400)              # since then: 57.6 V
        plan = settings_ui.revert_plan(r, backup)
        ch = plan['revert']['changes']
        self.assertEqual(set(ch), {'GeneratorRemoteStart', 'EqualiseV'})
        self.assertEqual(plan['revert']['skipped'], [])
        c = settings_ui.check(r, plan['read_id'], ch)
        out = settings_ui.write(r, plan['read_id'], ch, '1234', out_dir=self.tmp.name,
                                ignore_rules=[p['id'] for p in c['problems'] + c['send_problems']])
        self.assertTrue(out['written'])
        self.assertEqual(word(s, GRS), 2)
        self.assertEqual(word(s, EQV), 2346)

    def test_revert_plan_nothing_to_do(self):
        s, r = sim()
        plan = settings_ui.revert_plan(r, self._backup_of(s))
        self.assertEqual(plan['revert']['changes'], {})

    def test_revert_plan_skips_read_only_settings(self):
        s, r = sim()
        name = next(n for n in settings.META if settings.installer_only(n) and settings.address(n)
                    and settings.META[n].get('words') != 2)
        a = settings.address(name)
        backup = self._backup_of(s)
        backup['memory']['%x' % a] = (word(s, a) + 1) & 0xffff     # backup holds a different installer value
        plan = settings_ui.revert_plan(r, backup)
        self.assertNotIn(name, plan['revert']['changes'])
        self.assertIn(name, [x['name'] for x in plan['revert']['skipped']])

    def test_revert_plan_refuses_an_empty_backup(self):
        s, r = sim()
        with self.assertRaises(ValueError):
            settings_ui.revert_plan(r, {'created': 'x', 'memory': {}})

    def test_installer_only_is_read_only(self):
        s, r = sim()
        rid = settings_ui.read(r)['read_id']
        # the page should refuse to write it even with writes allowed and a correct passcode
        with self.assertRaises(ValueError) as e:
            settings_ui.write(r, rid, {'ACVMin': '200'}, '1234', out_dir=self.tmp.name)
        self.assertIn('installer-only', str(e.exception))
        self.assertEqual(word(s, settings.address('ACVMin')), struct.unpack('<H', s.mem.get(settings.address('ACVMin'), b'\0\0'))[0])
        # and the check call reports it as an error, not a writable change
        c = settings_ui.check(r, rid, {'ACVMin': '200'})
        self.assertIn('error', c['changes']['ACVMin'])
        self.assertFalse(c['writable'])

    def test_refuses_without_the_option(self):
        s, r = sim()
        rid = settings_ui.read(r)['read_id']
        os.environ['SELPI_ALLOW_CONFIG_WRITES'] = 'false'
        with self.assertRaises(PermissionError):
            settings_ui.write(r, rid, {'GeneratorRemoteStart': 'None'}, '1234', out_dir=self.tmp.name)
        self.assertEqual(word(s, GRS), 2)

    def test_refuses_if_the_unit_changed_since_the_read(self):
        from sppro import config_write
        s, r = sim()
        rid = settings_ui.read(r)['read_id']
        s.mem[EQV] = struct.pack('<H', 2340)       # someone changed it (SP LINK, the front panel)
        with self.assertRaises(config_write.WriteError) as e:
            settings_ui.write(r, rid, {'GeneratorRemoteStart': 'None'}, '1234', out_dir=self.tmp.name,
                              ignore_rules=['soc_normal_stop_above_start'])
        self.assertIn('changed on the unit', str(e.exception))
        self.assertEqual(word(s, GRS), 2)

    def test_wrong_passcode_and_out_of_range(self):
        from sppro import config_write
        s, r = sim()
        rid = settings_ui.read(r)['read_id']
        with self.assertRaises(ValueError):
            settings_ui.write(r, rid, {'EqualiseTime': '0.5'}, '1234', out_dir=self.tmp.name)   # 1 - 10 h
        with self.assertRaises(config_write.WriteError):
            settings_ui.write(r, rid, {'GeneratorRemoteStart': 'None'}, '1111', out_dir=self.tmp.name)
        self.assertEqual(word(s, GRS), 2)


if __name__ == '__main__':
    unittest.main()
