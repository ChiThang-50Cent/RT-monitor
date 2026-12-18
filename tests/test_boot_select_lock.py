from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'appliance/overlay/usr/sbin/surface-boot-select'


class BootSelectLockTests(unittest.TestCase):
    def test_script_parses(self):
        subprocess.run(['sh', '-n', str(SCRIPT)], check=True)

    def test_write_is_serialized_with_reboot_admission(self):
        source = SCRIPT.read_text()
        code = '\n'.join(line for line in source.splitlines()
                         if not line.lstrip().startswith('#'))
        self.assertIn('/run/surface-reboot.lock', code)
        self.assertIn('exec 9<>"$lock"', code, 'must open read-write without truncating')
        self.assertIn('flock -n 9', code)
        self.assertNotIn('exec 9>"$lock"', code)
        self.assertNotIn('exec 9>>"$lock"', code)
        # Locking is for the write path: --list exits before it.
        self.assertLess(code.index('--list'), code.index('flock -n 9'))
        self.assertLess(code.index('flock -n 9'), code.index('sed "s/^DEFAULT'))
        # Re-checked under the lock.
        self.assertLess(code.index('flock -n 9'),
                        code.rindex('DEFAULT already $label'))

    def test_doas_still_allows_the_helper(self):
        conf = (ROOT / 'appliance/overlay/etc/doas.conf').read_text()
        self.assertIn('cmd /usr/sbin/surface-boot-select', conf)
        self.assertIn('cmd /usr/sbin/surface-reboot-rcm args', conf)


if __name__ == '__main__':
    unittest.main()
