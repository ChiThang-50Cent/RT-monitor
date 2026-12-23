from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'appliance/overlay/etc/init.d/sysfs'


class ApplianceSysfsTests(unittest.TestCase):
    def test_override_exists_and_parses(self):
        self.assertTrue(SCRIPT.is_file())
        self.assertEqual(SCRIPT.stat().st_mode & 0o111, 0o111)
        self.assertTrue(shutil.which('sh'))
        subprocess.run(['sh', '-n', str(SCRIPT)], check=True)

    def test_pstore_is_not_mounted(self):
        code = '\n'.join(line for line in SCRIPT.read_text().splitlines()
                         if not line.lstrip().startswith('#'))
        self.assertNotIn('pstore', code)
        self.assertNotIn('mount -t pstore', code)

    def test_other_misc_filesystems_are_preserved(self):
        text = SCRIPT.read_text()
        for marker in ('mount_sys', 'securityfs', 'debugfs', 'tracefs', 'configfs',
                       'efivarfs', 'bpf', 'fusectl'):
            self.assertIn(marker, text, marker)


if __name__ == '__main__':
    unittest.main()
