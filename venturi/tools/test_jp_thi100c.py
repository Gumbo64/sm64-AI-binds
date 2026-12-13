import struct
import tempfile
import unittest
from pathlib import Path

from jp_thi100c import JP_START, US_START, archived, cuts, sl_trials
from jp_thi_prefix import PICKUP, rebase


class ThiTests(unittest.TestCase):
    def test_donor_alignment(self):
        jp = list(range(105408))
        us = [-n for n in jp]
        parts = dict(cuts(jp, us))
        self.assertEqual(parts['direct'], us[94673:96895])
        for name, a, b in [('dialog', 1208, 1203), ('stomp', 1259, 1253)]:
            self.assertEqual(parts[name][a-1:a+1], [JP_START+a-1, -US_START-b])
            self.assertEqual(len(parts[name]), 2222+a-b)

    def test_archive_rejects_ambiguous_and_wrong_country(self):
        source = bytes(800) + bytes(range(256)) + bytes(2343*4-1056)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, country, body in [('ok', 74, source), ('dup', 74, source*2),
                                        ('us', 69, source), ('short', 74, source[:-4])]:
                data = bytearray(380000) + body
                data[232] = country
                (root / (name+'.m64')).write_bytes(data)
            self.assertEqual(list(archived(root, source)), [(root/'ok.m64', source)])

    def test_prefix_length_and_boundary(self):
        base = bytes(1024) + b'base' * (JP_START+1)
        donor = bytes(1024+4*95799) + b'part'*2006
        result = rebase(base, donor, PICKUP)
        self.assertEqual(result[1024:], b'base'*JP_START + b'part'*2006)
        self.assertEqual(struct.unpack_from('<I', result, 24)[0], PICKUP)
        self.assertEqual(struct.unpack_from('<I', result, 12)[0], 2*PICKUP)
        with self.assertRaises(ValueError):
            rebase(base, donor, PICKUP+1)

    def test_sl_split_and_camera(self):
        from sm64_binds import GamePad
        jp = [GamePad(16, 0, 0)] * 104020
        us = [GamePad(0, 1, 0)] * 104020
        donor = [GamePad(0x8001, 20, 12)] * 103852
        parts = dict(sl_trials(jp, us, donor))
        self.assertEqual({k: 3128-len(v) for k, v in parts.items()},
                         dict(hub=9, selector=3, play=1, combined=13,
                              **{'hub-selector': 12, 'jp-play': 13}))
        cut = parts['jp-play']
        self.assertEqual(cut[386].button, 0x8010)
        self.assertEqual(cut[613].stick_x, 20)
        self.assertIs(cut[614], jp[101519])
        self.assertEqual((100892+len(cut)+1-51) % 64, 21)


if __name__ == '__main__':
    unittest.main()
