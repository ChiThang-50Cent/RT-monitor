import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'appliance/overlay/usr/sbin/surface-boot-select'
RELEASE = 'b' * 12
CONF = f'DEFAULT surface-rt\n\nLABEL surface-rt\nLABEL appliance-{RELEASE}\n'


class BootSelectLockTests(unittest.TestCase):
    """Run the script on a temporary partition, with id and mount replaced by stubs."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.lock = self.home / 'run/surface-update.lock'
        self.conf = self.home / 'boot/extlinux/extlinux.conf'
        for path in (self.lock.parent, self.conf.parent, self.home / 'bin'):
            path.mkdir(parents=True)
        self.conf.write_text(CONF)
        (self.home / 'mounts').write_text(f'/dev/fake {self.home}/boot vfat ro,noatime 0 0\n')
        for name, body in (('id', 'echo 0'), ('mount', f'echo "$2" >> {self.home}/remounts')):
            stub = self.home / 'bin' / name
            stub.write_text('#!/bin/sh\n' + body + '\n')
            stub.chmod(0o755)
        script = SCRIPT.read_text()
        for real, fake in (('/media/boot', 'boot'), ('/run/', 'run/'), ('/proc/mounts', 'mounts')):
            script = script.replace(real, f'{self.home}/{fake}')
        self.script = self.home / 'surface-boot-select'
        self.script.write_text(script)

    def run_script(self, *arguments):
        environment = os.environ | {'PATH': f"{self.home}/bin:{os.environ['PATH']}"}
        return subprocess.run(['sh', str(self.script), *arguments], env=environment, capture_output=True, text=True)

    def test_selects_without_an_existing_lock_file_and_remounts_read_only(self):
        result = self.run_script(RELEASE)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.conf.read_text(), CONF.replace('DEFAULT surface-rt', f'DEFAULT appliance-{RELEASE}'))
        self.assertEqual((self.home / 'remounts').read_text(), 'remount,rw\nremount,ro\n')
        self.assertTrue(self.lock.exists())

    def test_refuses_while_an_update_runs_but_still_lists(self):
        with open(self.lock, 'w') as update:
            fcntl.flock(update, fcntl.LOCK_EX)
            self.assertNotEqual(self.run_script(RELEASE).returncode, 0)
            self.assertEqual(self.run_script('--list').returncode, 0)
        self.assertEqual(self.conf.read_text(), CONF)
        self.assertFalse((self.home / 'remounts').exists())

    def test_refuses_invalid_and_unknown_releases(self):
        for arguments in ((), (RELEASE, 'nura'), ('../nura',), ('',), ('c' * 12,)):
            with self.subTest(arguments=arguments):
                self.assertNotEqual(self.run_script(*arguments).returncode, 0)
        self.assertEqual(self.conf.read_text(), CONF)


if __name__ == '__main__':
    unittest.main()
