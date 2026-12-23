import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


rcm = load_module('tested_surface_reboot_rcm',
                  ROOT / 'appliance/overlay/usr/sbin/surface-reboot-rcm')
admission = load_module('tested_surface_admission_for_rcm',
                        ROOT / 'surface-gud/surface_admission.py')

APPLIANCE_MOUNTINFO = """\
21 1 0:20 / / rw,relatime - overlay overlay rw,lowerdir=/ro_base:/ro_extension,upperdir=/overlay_tmpfs/upper,workdir=/overlay_tmpfs/work
22 21 0:21 / /overlay_tmpfs rw,nosuid,nodev - tmpfs tmpfs rw,size=102400k
23 21 0:5 / /proc rw,nosuid,nodev,noexec - proc proc rw
24 21 0:6 / /sys rw,nosuid,nodev,noexec - sysfs sysfs rw
25 21 0:7 / /dev rw,nosuid - devtmpfs devtmpfs rw,size=1024k
26 21 179:1 / /media/boot ro,relatime - vfat /dev/mmcblk0p1 ro,fmask=0177,dmask=0077
"""

BLOCK_DEVICES = {'179:1', '179:2', '8:1'}


def block_exists(device):
    return device in BLOCK_DEVICES


class FakeLibc:
    class _Syscall:
        restype = None

        def __init__(self):
            self.calls = []

        def __call__(self, *args):
            self.calls.append(args)
            return -1

    def __init__(self):
        self.syscall = self._Syscall()


class RebootRcmTests(unittest.TestCase):
    def setUp(self):
        self.synced = []
        self.calls = []
        self.stream = io.StringIO()
        self.proc = tempfile.TemporaryDirectory()
        self.lockdir = tempfile.TemporaryDirectory()
        self.lock_path = str(Path(self.lockdir.name) / 'surface-reboot.lock')
        Path(self.lock_path).write_text('')
        self.addCleanup(self.proc.cleanup)
        self.addCleanup(self.lockdir.cleanup)

    def command(self, pid, cmdline):
        path = Path(self.proc.name) / str(pid)
        path.mkdir()
        (path / 'cmdline').write_bytes(cmdline.encode() + b'\0')

    def base_command(self):
        self.command(1, '/sbin/init')

    def hold_lock(self):
        fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(lambda: (fcntl.flock(fd, fcntl.LOCK_UN), os.close(fd)))
        return fd

    def run_main(self, argv=('surface-reboot-rcm',), euid=0, mountinfo=APPLIANCE_MOUNTINFO,
                 result=(0, 0), syscall_error=None, proc_root=None, reader=None):
        def syscall(command):
            self.calls.append(command)
            if syscall_error is not None:
                raise syscall_error
            return result

        return rcm.main(list(argv), geteuid=lambda: euid,
                        mountinfo_reader=reader if reader is not None else (lambda: mountinfo),
                        sys_block_exists=block_exists,
                        proc_root=proc_root or self.proc.name,
                        sync=lambda: self.synced.append(True), syscall=syscall,
                        stream=self.stream, lock_path=self.lock_path,
                        lock_owner_uid=os.getuid())

    def parsed_events(self):
        return [json.loads(line) for line in self.stream.getvalue().splitlines()]

    def lock_is_free(self):
        """Prove the helper released the lock: an exclusive probe succeeds."""
        return admission.probe(self.lock_path)

    # -- clean path ---------------------------------------------------------
    def test_lock_file_persists_unlocked_after_a_run(self):
        self.base_command()
        self.assertEqual(self.run_main(), 2)
        self.assertTrue(Path(self.lock_path).exists(), 'the lock file is diagnostic only')
        self.assertTrue(self.lock_is_free())

    def test_clean_state_issues_restart2_and_releases_lock(self):
        self.base_command()
        self.assertEqual(self.run_main(), 2)
        self.assertEqual(self.calls, ['forced-recovery'])
        self.assertEqual(self.synced, [True])
        self.assertTrue(self.lock_is_free(), 'lock must be released when the syscall returns')
        self.assertEqual([e['event'] for e in self.parsed_events()], ['rebooting', 'syscall-returned'])

    def test_lock_is_held_before_the_mount_check(self):
        self.base_command()
        seen = {}

        def reader():
            seen['held'] = admission.probe(self.lock_path) is False
            return APPLIANCE_MOUNTINFO

        self.assertEqual(self.run_main(reader=reader), 2)
        self.assertTrue(seen['held'], 'mounts must be inspected while the lock is held')

    def test_lock_is_held_before_the_process_scan(self):
        self.base_command()
        seen = {}

        def scan(proc_root):
            seen['held'] = admission.probe(self.lock_path) is False
            return {}, 0

        with mock.patch.object(rcm, 'active_workloads', side_effect=scan):
            self.assertEqual(self.run_main(), 2)
        self.assertTrue(seen['held'], 'processes must be inspected while the lock is held')

    def test_vanished_process_is_not_a_failure(self):
        self.base_command()
        (Path(self.proc.name) / '77').mkdir()
        self.assertEqual(self.run_main(), 2)
        self.assertEqual(self.parsed_events()[0]['vanished'], 1)

    @unittest.skipIf(os.geteuid() == 0, 'root owns every file it creates')
    def test_refuses_a_lock_not_owned_by_root(self):
        self.base_command()
        # The fixture file is owned by the test user; the production helper
        # requires root ownership and must refuse it.
        fd, reason = rcm.acquire_lock(self.lock_path, owner_uid=0)
        self.assertIsNone(fd)
        self.assertIn('root-owned', reason)

    def test_refuses_when_lock_file_is_missing(self):
        self.base_command()
        if os.path.exists(self.lock_path):
            os.unlink(self.lock_path)
        self.assertEqual(self.run_main(), 1)
        self.assertIn('missing', self.parsed_events()[0]['reason'])
        self.assertFalse(Path(self.lock_path).exists(), 'the helper must never create the lock')

    def test_leftover_unlocked_lock_file_admits(self):
        self.base_command()
        Path(self.lock_path).write_text('{"helper": "surface-reboot-rcm", "pid": 1}')
        self.assertEqual(self.run_main(), 2)
        self.assertEqual(self.calls, ['forced-recovery'])

    # -- refusals -----------------------------------------------------------
    def test_refuses_arguments(self):
        self.assertEqual(self.run_main(('surface-reboot-rcm', '--now')), 1)
        self.assertEqual(self.calls, [])
        self.assertTrue(self.lock_is_free())
        self.assertEqual(self.parsed_events()[0]['reason'], 'arguments are not accepted')

    def test_refuses_non_root(self):
        self.assertEqual(self.run_main(euid=1000), 1)
        self.assertEqual(self.parsed_events()[0]['reason'], 'must run as root')

    def test_refuses_writable_block_mount_and_releases_lock(self):
        self.base_command()
        mountinfo = APPLIANCE_MOUNTINFO + \
            '27 21 179:2 / /mnt/data rw,relatime - ext4 /dev/mmcblk0p2 rw\n'
        self.assertEqual(self.run_main(mountinfo=mountinfo), 1)
        event = self.parsed_events()[0]
        self.assertEqual(event['reason'], 'persistent or unknown writable mount')
        self.assertEqual(event['mounts'][0]['reason'], 'block-device backing')
        self.assertTrue(self.lock_is_free())

    def test_refuses_efivarfs_and_pstore(self):
        self.base_command()
        for fstype, source in (('efivarfs', 'efivarfs'), ('pstore', 'pstore')):
            mountinfo = APPLIANCE_MOUNTINFO +                 '29 21 0:41 / /sys/firmware/efi/efivars rw - ' + fstype + ' ' + source + ' rw\n'
            self.stream = io.StringIO()
            self.assertEqual(self.run_main(mountinfo=mountinfo), 1,
                             fstype + ' must not be treated as volatile')
            self.assertEqual(self.parsed_events()[0]['reason'],
                             'persistent or unknown writable mount')

    def test_refuses_unknown_writable_backing(self):
        self.base_command()
        mountinfo = APPLIANCE_MOUNTINFO + '28 21 0:40 / /mnt/net rw - fuse sshfs rw\n'
        self.assertEqual(self.run_main(mountinfo=mountinfo), 1)
        self.assertEqual(self.parsed_events()[0]['mounts'][0]['reason'], 'unknown backing')
        self.assertTrue(self.lock_is_free())

    def test_refuses_overlay_upperdir_on_block_device(self):
        self.base_command()
        mountinfo = (
            '31 21 179:2 / /persist rw - ext4 /dev/mmcblk0p2 rw\n'
            '32 21 0:31 / / rw - overlay overlay rw,upperdir=/persist/upper,workdir=/persist/work\n'
        )
        self.assertEqual(self.run_main(mountinfo=mountinfo), 1)
        reasons = [m['reason'] for m in self.parsed_events()[0]['mounts']]
        self.assertIn('overlay upperdir on block device', reasons)
        self.assertTrue(self.lock_is_free())

    def test_read_only_block_mount_is_allowed(self):
        self.base_command()
        self.assertEqual(self.run_main(), 2)

    def test_refuses_empty_mount_table(self):
        self.base_command()
        self.assertEqual(self.run_main(mountinfo=''), 1)
        self.assertEqual(self.parsed_events()[0]['reason'], 'unparsable mount table')
        self.assertTrue(self.lock_is_free())

    def test_refuses_unparsable_mountinfo(self):
        self.base_command()
        self.assertEqual(self.run_main(mountinfo='this is not mountinfo\n'), 1)
        self.assertEqual(self.parsed_events()[0]['reason'], 'unparsable mount table')

    def test_refuses_when_mountinfo_cannot_be_read(self):
        self.base_command()

        def broken():
            raise rcm.InspectionError('cannot read /proc/self/mountinfo: EACCES')

        self.assertEqual(self.run_main(reader=broken), 1)
        self.assertEqual(self.parsed_events()[0]['reason'], 'cannot read the mount table')
        self.assertTrue(self.lock_is_free())

    def test_refuses_when_proc_inspection_fails(self):
        self.base_command()
        (Path(self.proc.name) / '88').mkdir()
        (Path(self.proc.name) / '88' / 'cmdline').mkdir()  # EISDIR
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.parsed_events()[0]['reason'],
                         'cannot verify that no workload is running')
        self.assertEqual(self.calls, [])
        self.assertTrue(self.lock_is_free())

    def test_refuses_when_proc_missing(self):
        self.assertEqual(self.run_main(proc_root=str(Path(self.proc.name) / 'missing')), 1)
        self.assertEqual(self.parsed_events()[0]['reason'],
                         'cannot verify that no workload is running')
        self.assertTrue(self.lock_is_free())

    def test_refuses_active_receiver(self):
        self.base_command()
        self.command(4321, '/usr/bin/python3 /home/user/display_receiver.py')
        self.assertEqual(self.run_main(), 1)
        event = self.parsed_events()[0]
        self.assertEqual(event['reason'], 'active display or lab workload')
        self.assertEqual(event['processes'], ['/usr/bin/python3 /home/user/display_receiver.py'])
        self.assertTrue(self.lock_is_free())

    def test_catches_import_style_receiver_invocation(self):
        self.base_command()
        self.command(4322, "python3 -c 'import display_receiver; display_receiver.main()'")
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.parsed_events()[0]['reason'], 'active display or lab workload')

    def test_refuses_active_lab_probe(self):
        self.base_command()
        self.command(99, '/usr/bin/python3 /home/user/surface-latency-lab/replay_probe.py')
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.parsed_events()[0]['reason'], 'active display or lab workload')
        self.assertTrue(self.lock_is_free())

    def test_ignores_unrelated_processes(self):
        self.base_command()
        self.command(50, '/usr/bin/python3 /usr/libexec/surface-idle')
        self.command(51, '/usr/sbin/sshd -D')
        self.assertEqual(self.run_main(), 2)

    # -- lock contention ----------------------------------------------------
    def test_refuses_while_another_helper_holds_the_lock(self):
        self.base_command()
        self.hold_lock()
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.parsed_events()[0]['reason'],
                         'a presentation session or reboot transition is active')
        self.assertEqual(self.calls, [])

    def test_unwritable_lock_directory_refuses(self):
        self.base_command()
        missing = str(Path(self.lockdir.name) / 'no-such-dir' / 'lock')
        code = rcm.main(['surface-reboot-rcm'], geteuid=lambda: 0,
                        mountinfo_reader=lambda: APPLIANCE_MOUNTINFO,
                        sys_block_exists=block_exists, proc_root=self.proc.name,
                        sync=lambda: None, syscall=lambda cmd: self.calls.append(cmd),
                        stream=self.stream, lock_path=missing,
                        lock_owner_uid=os.getuid())
        self.assertEqual(code, 1)
        self.assertIn('missing', self.parsed_events()[0]['reason'])

    # -- syscall failure ----------------------------------------------------
    def test_syscall_error_releases_lock_and_reports(self):
        self.base_command()
        self.assertEqual(self.run_main(syscall_error=OSError(38, 'Function not implemented')), 1)
        self.assertEqual(self.parsed_events()[-1]['reason'], 'reboot syscall failed')
        self.assertTrue(self.lock_is_free())


class SyscallMarshallingTests(unittest.TestCase):
    def test_restart2_arguments(self):
        libc = FakeLibc()
        with mock.patch('ctypes.get_errno', return_value=22):
            result, err = rcm.restart2_syscall('forced-recovery', libc=libc, machine='armv7l')
        self.assertEqual(result, -1)
        self.assertEqual(err, 22)
        (number, magic1, magic2, command, argument), = libc.syscall.calls
        self.assertEqual(number.value, 88)
        self.assertEqual(magic1.value, 0xFEE1DEAD)
        self.assertEqual(magic2.value, 672274793)
        self.assertEqual(command.value, 0xA1B2C3D4)
        self.assertEqual(argument.value, b'forced-recovery')

    def test_rejects_unknown_machine(self):
        with self.assertRaises(OSError):
            rcm.restart2_syscall('forced-recovery', libc=FakeLibc(), machine='x86_64')


class MountParsingTests(unittest.TestCase):
    def test_parses_optional_fields(self):
        text = ('36 35 98:0 /mnt1 /mnt2 rw,noatime master:1 - ext3 /dev/root rw,errors=continue\n')
        mounts = rcm.parse_mountinfo(text)
        self.assertEqual(len(mounts), 1)
        self.assertEqual(mounts[0]['fstype'], 'ext3')
        self.assertEqual(mounts[0]['source'], '/dev/root')
        self.assertEqual(mounts[0]['super_options'], 'rw,errors=continue')

    def test_rejects_malformed(self):
        with self.assertRaises(ValueError):
            rcm.parse_mountinfo('/dev/sda1 / ext4 rw 0 0\n')

    def test_empty_table_is_rejected(self):
        with self.assertRaises(ValueError):
            rcm.persistent_writable_mounts('', sys_block_exists=block_exists)

    def test_read_mountinfo_failures(self):
        with self.assertRaises(rcm.InspectionError):
            rcm.read_mountinfo('/nonexistent/surface-mountinfo')
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(b'\xff\xfe\x00not utf-8')
        self.addCleanup(os.unlink, handle.name)
        with self.assertRaises(rcm.InspectionError):
            rcm.read_mountinfo(handle.name)

    def test_lock_path_matches_admission_module(self):
        self.assertEqual(rcm.LOCK_PATH, admission.LOCK_PATH)


if __name__ == '__main__':
    unittest.main()
