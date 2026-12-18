import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'appliance/verify-boot.sh'


class VerifyBootTargetTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.bin = Path(self.directory.name) / 'bin'
        self.bin.mkdir()
        self.record = Path(self.directory.name) / 'ssh-args'
        fake = self.bin / 'ssh'
        fake.write_text(
            '#!/bin/sh\n'
            ': > "$SSH_RECORD"\n'
            'for arg in "$@"; do printf "%s\\n" "$arg" >> "$SSH_RECORD"; done\n'
            'exit 1\n')
        fake.chmod(0o755)
        self.env = dict(os.environ)
        self.env['PATH'] = str(self.bin) + os.pathsep + self.env['PATH']
        self.env['SSH_RECORD'] = str(self.record)

    def run_script(self, *arguments):
        return subprocess.run(['bash', str(SCRIPT), *arguments], env=self.env,
                              capture_output=True, text=True, timeout=30)

    def recorded(self):
        return self.record.read_text().splitlines()

    def test_wifi_target_is_used_with_the_pinned_alias(self):
        result = self.run_script('abc123', 'user@192.168.1.50')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        arguments = self.recorded()
        self.assertIn('user@192.168.1.50', arguments)
        self.assertIn('HostKeyAlias=10.42.0.2', arguments)
        self.assertIn('StrictHostKeyChecking=yes', arguments)
        self.assertIn('BatchMode=yes', arguments)
        self.assertTrue(any(argument.endswith('surface-known-hosts') for argument in arguments))

    def test_default_target_is_the_ethernet_address(self):
        result = self.run_script('abc123')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('user@10.42.0.2', self.recorded())

    def test_requires_a_release_id(self):
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('usage', (result.stdout + result.stderr).lower())

    def test_never_scans_or_disables_host_checking(self):
        source = '\n'.join(line for line in SCRIPT.read_text().splitlines()
                            if not line.lstrip().startswith('#'))
        self.assertNotIn('ssh-keyscan', source)
        self.assertNotIn('StrictHostKeyChecking=no', source)
        self.assertNotIn('StrictHostKeyChecking no', source)
        self.assertNotIn('UserKnownHostsFile=/dev/null', source)


if __name__ == '__main__':
    unittest.main()
