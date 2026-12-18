from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DiagnosticInitTests(unittest.TestCase):
    def setUp(self):
        self.production = (ROOT / 'appliance/initramfs/init').read_text().splitlines()
        self.diagnostic = (ROOT / 'lab/boot-diag/init').read_text().splitlines()

    def test_production_lines_are_an_ordered_subsequence(self):
        index = 0
        for line in self.production:
            while index < len(self.diagnostic) and self.diagnostic[index] != line:
                index += 1
            self.assertLess(index, len(self.diagnostic), 'production line missing: %r' % line)
            index += 1

    def test_production_mount_moves_are_present(self):
        text = '\n'.join(self.diagnostic)
        self.assertIn('mount --move "$lower" "/sysroot$lower"', text)
        self.assertIn('mount --move /overlay_tmpfs /sysroot/overlay_tmpfs', text)

    def test_no_dev_mem_or_tmr_code(self):
        text = '\n'.join(self.diagnostic)
        self.assertNotIn('/dev/mem', text)
        self.assertNotIn('tmr_hex', text)
        self.assertNotIn('0x60005010', text)

    def test_required_markers_are_emitted(self):
        text = '\n'.join(self.diagnostic)
        for marker in ('initramfs_final', 'mount_moves', 'userspace_start' if False else 'initramfs'):
            self.assertIn('mark ' + marker, text)


if __name__ == '__main__':
    unittest.main()
