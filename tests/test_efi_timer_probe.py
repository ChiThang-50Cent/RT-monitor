import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_record():
    loader = importlib.machinery.SourceFileLoader(
        'sf9_record', str(ROOT / 'lab/boot-diag/efi-timer-probe/record.py'))
    spec = importlib.util.spec_from_loader('sf9_record', loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules['sf9_record'] = module
    loader.exec_module(module)
    return module


record = load_record()


class RecordTests(unittest.TestCase):
    def test_round_trip(self):
        data = record.pack([100, 200, 300, 400])
        parsed = record.parse(data)
        self.assertEqual(parsed['stages'], [100, 200, 300, 400])

    def test_unset_stages(self):
        parsed = record.parse(record.pack([record.UNSET, 5, record.UNSET, 7]))
        self.assertEqual(parsed['stages'], [record.UNSET, 5, record.UNSET, 7])

    def test_rejects_bad_magic_and_crc(self):
        data = bytearray(record.pack([1, 2, 3, 4]))
        data[0] ^= 0xFF
        with self.assertRaises(ValueError):
            record.parse(bytes(data))
        data = bytearray(record.pack([1, 2, 3, 4]))
        data[16] ^= 0x01
        with self.assertRaises(ValueError):
            record.parse(bytes(data))

    def test_rejects_wrong_size_and_version(self):
        data = bytearray(record.pack([1, 2, 3, 4]))
        data[6:8] = (39).to_bytes(2, 'little')
        with self.assertRaises(ValueError):
            record.parse(bytes(data))
        data = bytearray(record.pack([1, 2, 3, 4]))
        data[4:6] = (1).to_bytes(2, 'little')
        with self.assertRaises(ValueError):
            record.parse(bytes(data))


class WrapTests(unittest.TestCase):
    def test_forward_wrap(self):
        self.assertEqual(record.signed_delta(0x100, 0xFFFFFF00), 0x200)

    def test_backward_wrap(self):
        self.assertEqual(record.signed_delta(0xFFFFFF00, 0x100), -0x200)

    def test_plain_and_kernel_mapping(self):
        self.assertEqual(record.signed_delta(500, 100), 400)
        start = record.tmr_at_start(1_000_000, 2.5)
        self.assertEqual(record.kernel_time(1_000_000, start), 2.5)
        self.assertEqual(record.kernel_time((start + 3_000_000) % (1 << 32), start), 3.0)

    def test_wrap_inside_boot_window(self):
        start = 0xFFFFF000
        after = (start + 2_000_000) % (1 << 32)
        self.assertAlmostEqual(record.kernel_time(after, start), 2.0)


if __name__ == '__main__':
    unittest.main()
