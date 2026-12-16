import unittest

from sppro import live

CONV = 'fnConvertSignedACPowerValueToStringAndRemoveSign'


class AcSolarSign(unittest.TestCase):
    """AC solar power words are signed: a momentary -1 (0xFFFF) must read ~0 kW, not ~30 kW."""

    def fields(self):
        fs = [f for f in live.FIELDS if f.get('converter') == CONV]
        self.assertEqual(len(fs), 15)
        return fs

    def evaluate(self, f, raw):
        word = int(f['words'][0], 16)
        M = {word: raw}
        S = {'AcVolts': 32768.0, 'AcCurrent': 30.0}
        return eval(live._code(f['formula']), dict(live._ENV), {'M': M, 'S': S})

    def test_formulas_take_the_magnitude_of_a_signed_word(self):
        for f in self.fields():
            self.assertIn('abs(s16(', f['formula'], f['key'])

    def test_minus_one_is_tiny_not_huge(self):
        for f in self.fields():
            pos = self.evaluate(f, 1)
            self.assertAlmostEqual(self.evaluate(f, 0xFFFF), pos, msg=f['key'])   # |-1| == 1
            self.assertLess(self.evaluate(f, 0x8000), self.evaluate(f, 0x7FFF) * 1.001, f['key'])
            self.assertAlmostEqual(self.evaluate(f, 10000), 10000 * pos, msg=f['key'])


if __name__ == '__main__':
    unittest.main()
