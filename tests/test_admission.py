import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


admission = load_module('tested_surface_admission', ROOT / 'surface-gud/surface_admission.py')

CHILD = """
import sys
sys.path.insert(0, {path!r})
import surface_admission
ok, why = surface_admission.acquire_lease({lock!r}, cmdline={cmdline!r})
print("ready" if ok else "refused:" + str(why), flush=True)
sys.stdin.readline()
"""


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = str(Path(self.directory.name) / 'surface-reboot.lock')
        Path(self.path).write_text('')
        self.cmdline = b'appliance.release=abc123 root=/dev/mmcblk0p1'

    def start_lease_holder(self):
        code = CHILD.format(path=str(ROOT / 'surface-gud'), lock=self.path,
                            cmdline=self.cmdline)
        process = subprocess.Popen([sys.executable, '-c', code], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: process.poll() is None and (process.kill(), process.wait()))
        line = process.stdout.readline().strip()
        self.assertTrue(line.startswith('ready'), line)
        return process

    def hold_exclusive(self):
        import fcntl
        fd = os.open(self.path, os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(lambda: (fcntl.flock(fd, fcntl.LOCK_UN), os.close(fd)))

    # -- basic acquisition --------------------------------------------------
    def test_non_appliance_system_needs_no_lease(self):
        ok, reason = admission.acquire_lease(self.path, cmdline=b'no marker here')
        self.assertTrue(ok, reason)
        self.assertFalse(admission.appliance_mode(b'no marker here'))
        self.assertTrue(admission.appliance_mode(self.cmdline))

    def test_nura_with_a_missing_lock_still_starts(self):
        os.unlink(self.path)
        ok, reason = admission.acquire_lease(self.path, cmdline=b'root=/dev/sda2')
        self.assertTrue(ok, reason)

    def test_unlocked_file_acquires_and_releases(self):
        self.assertTrue(admission.probe(self.path))
        ok, reason = admission.acquire_lease(self.path, cmdline=self.cmdline)
        self.assertTrue(ok, reason)
        self.assertFalse(admission.probe(self.path), 'a held shared lease blocks an exclusive probe')
        admission.release_lease()
        self.assertTrue(admission.probe(self.path))

    def test_missing_file_refuses(self):
        os.unlink(self.path)
        ok, reason = admission.acquire_lease(self.path, cmdline=self.cmdline)
        self.assertFalse(ok)
        self.assertIn('missing', reason)
        self.assertTrue(admission.probe(self.path), 'missing is free for the helper to create')

    def test_exclusive_holder_refuses(self):
        self.hold_exclusive()
        ok, reason = admission.acquire_lease(self.path, cmdline=self.cmdline)
        self.assertFalse(ok)
        self.assertIn('transition', reason)

    def test_non_regular_paths_refuse(self):
        os.unlink(self.path)
        os.mkdir(self.path)
        self.assertFalse(admission.acquire_lease(self.path, cmdline=self.cmdline)[0])
        os.rmdir(self.path)
        os.mkfifo(self.path)
        self.assertFalse(admission.acquire_lease(self.path, cmdline=self.cmdline)[0])
        os.unlink(self.path)
        os.symlink('/nonexistent-lock-target', self.path)
        self.assertFalse(admission.acquire_lease(self.path, cmdline=self.cmdline)[0])

    def test_probe_is_fail_closed_for_bad_paths(self):
        os.unlink(self.path)
        os.mkdir(self.path)
        self.assertFalse(admission.probe(self.path))
        os.rmdir(self.path)
        os.symlink('/nonexistent-lock-target', self.path)
        self.assertFalse(admission.probe(self.path))

    # -- lifetime and concurrency ------------------------------------------
    def test_lease_is_held_for_the_child_lifetime(self):
        process = self.start_lease_holder()
        self.assertFalse(admission.probe(self.path), 'the child still holds the shared lease')
        process.stdin.close()
        process.wait(timeout=5)
        self.assertTrue(admission.probe(self.path), 'the kernel releases the lease on exit')

    def test_helper_first_then_receiver_is_refused(self):
        self.hold_exclusive()
        code = CHILD.format(path=str(ROOT / 'surface-gud'), lock=self.path,
                            cmdline=self.cmdline)
        child = subprocess.run([sys.executable, '-c', code], input='', capture_output=True,
                               text=True, timeout=10)
        self.assertTrue(child.stdout.startswith('refused:'), child.stdout + child.stderr)

    def test_receiver_first_then_helper_is_refused_and_resumes(self):
        process = self.start_lease_holder()
        rcm = load_module('tested_surface_reboot_rcm_for_order',
                          ROOT / 'appliance/overlay/usr/sbin/surface-reboot-rcm')
        fd, reason = rcm.acquire_lock(self.path, owner_uid=os.getuid())
        self.assertIsNone(fd)
        self.assertIn('presentation session', reason)
        process.stdin.close()
        process.wait(timeout=5)
        fd, reason = rcm.acquire_lock(self.path, owner_uid=os.getuid())
        self.assertIsNotNone(fd, reason)
        rcm.release_lock(fd, self.path)

    # -- receiver integration ----------------------------------------------
    def test_receiver_acquires_a_lifetime_lease_at_import_time(self):
        for name in ('surface-gud/display_receiver.py',
                     'appliance/overlay/home/user/display_receiver.py'):
            source = (ROOT / name).read_text()
            guard = source.index('surface_admission.acquire_lease()')
            self.assertLess(guard, source.index('import gi'), name)
            self.assertLess(guard, source.index('--cursor-channel'), name)
            self.assertIn('sys.exit(75)', source, name)
            self.assertNotIn("if __name__ == '__main__':\n    import surface_admission", source, name)

    def test_guard_is_installed_in_the_appliance_copy(self):
        appliance = ROOT / 'appliance/overlay/home/user/surface_admission.py'
        self.assertEqual(appliance.read_text(), (ROOT / 'surface-gud/surface_admission.py').read_text())

    def test_guard_is_stdlib_only(self):
        source = (ROOT / 'surface-gud/surface_admission.py').read_text()
        self.assertNotIn('gi', source)
        self.assertNotIn('Gst', source)
        self.assertIn('import fcntl', source)

    def test_boot_service_creates_the_lock(self):
        service = ROOT / 'appliance/overlay/etc/init.d/surface-lock'
        text = service.read_text()
        self.assertIn('/run/surface-reboot.lock', text)
        self.assertIn('0644', text)
        self.assertNotIn('rm -f', text)
        self.assertNotIn('install ', text)
        self.assertTrue((ROOT / 'appliance/overlay/etc/runlevels/boot/surface-lock').is_symlink())


if __name__ == '__main__':
    unittest.main()
