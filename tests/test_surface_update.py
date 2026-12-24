import builtins
import fcntl
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'appliance/overlay/usr/sbin/surface-update'
LOADER = importlib.machinery.SourceFileLoader('tested_surface_update', str(SCRIPT))
update = importlib.util.module_from_spec(importlib.util.spec_from_loader(LOADER.name, LOADER))
LOADER.exec_module(update)

UUID = '1234-ABCD'
RUNNING = 'a' * 24
CABLE = 'b' * 12
OLD = 'c' * 12
NEW = 'd' * 12
NEXT = 'e' * 12
DTB = 'tegra30-microsoft-surface-rt-efi.dtb'
MIB = 1024 * 1024


def sha(data):
    return hashlib.sha256(data).hexdigest()


def cmdline(release):
    return f'console=tty0 cpuidle.off=1 appliance.release={release}'


def line(release):
    directory = f'\\appliance\\{release}\\'
    return (f'{directory}zImage initrd={directory}initramfs dtb={directory}{DTB} '
            f'{cmdline(release)} efi=noruntime appliance.boot_uuid={UUID}')


def payload(release):
    return {'zImage': b'kernel ' + release.encode() * 900, 'initramfs': b'initramfs ' + release.encode(),
            DTB: b'dtb ' + release.encode(), 'rootfs.squashfs': b'rootfs ' + release.encode() * 2000}


def header(release):
    return {'id': release, 'cmdline': cmdline(release),
            'files': [{'name': name, 'size': len(data), 'sha256': sha(data)} for name, data in payload(release).items()]}


def stream(release, head=None, data=None):
    body = b''.join(payload(release).values()) if data is None else data
    return io.BytesIO(json.dumps(head or header(release)).encode() + b'\n' + body)


def snapshot(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob('*') if path.is_file()}


def startup_release(root):
    """Return the only release that startup.nsh names, read without the tested code."""
    lines = [text for text in (root / 'startup.nsh').read_text().split('\n') if text.startswith('\\appliance\\')]
    assert len(lines) == 1, lines
    release = lines[0].split('\\')[2]
    assert lines[0] == line(release), lines[0]
    return release


def is_complete(root, release):
    directory = root / 'appliance' / release
    if not (directory / 'SHA256SUMS').exists():
        return False
    sums = dict(reversed(entry.split('  ')) for entry in (directory / 'SHA256SUMS').read_text().splitlines())
    return set(sums) == set(payload(release)) and all(sha((directory / name).read_bytes()) == value for name, value in sums.items())


class PowerCut(BaseException):
    pass


class Disk:
    """Cut the power before the given write operation; a file that was not synced is empty afterwards."""

    def __init__(self, cut=None):
        self.cut = cut
        self.steps = 0
        self.unsynced = set()

    def step(self):
        self.steps += 1
        if self.steps - 1 == self.cut:
            raise PowerCut

    def __enter__(self):
        disk, real_open, real_fsync, real_pwrite = self, open, os.fsync, os.pwrite

        class File:
            def __init__(self, path):
                self.path = Path(path)
                self.real = real_open(path, 'wb')

            def __enter__(self):
                return self

            def __exit__(self, *error):
                self.real.close()

            def write(self, data):
                self.real.write(data[:len(data) // 2])
                disk.step()
                self.real.write(data[len(data) // 2:])

            def flush(self):
                self.real.flush()

            def fileno(self):
                return self.real.fileno()

        def open_file(path, mode='r', *args, **kwargs):
            if mode != 'wb':
                return real_open(path, mode, *args, **kwargs)
            disk.step()
            disk.unsynced.add(Path(path))
            return File(path)

        def fsync(fd):
            disk.step()
            real_fsync(fd)
            disk.unsynced.discard(Path(os.readlink(f'/proc/self/fd/{fd}')))

        def pwrite(fd, data, offset):
            disk.step()
            return real_pwrite(fd, data, offset)

        def counted(function):
            def call(*args, **kwargs):
                disk.step()
                return function(*args, **kwargs)
            return call

        self.patches = [patch.object(builtins, 'open', open_file), patch.object(os, 'fsync', fsync), patch.object(os, 'pwrite', pwrite)]
        self.patches += [patch.object(os, name, counted(getattr(os, name))) for name in ('unlink', 'rmdir', 'mkdir', 'rename', 'replace')]
        for item in self.patches:
            item.start()
        return self

    def __exit__(self, *error):
        for item in self.patches:
            item.stop()
        for path in self.unsynced:
            if path.exists():
                path.write_bytes(b'')


class SurfaceUpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.root = self.home / 'boot'
        self.lock = self.home / 'lock'
        self.mounts = []
        self.free = 100 * MIB
        self.put(RUNNING)
        self.put(OLD)
        self.put(CABLE)
        for name in ('identity/ssh_host_ed25519_key', 'recovery/extlinux.conf.orig', '6258b2a5368a.tmp/rootfs.squashfs'):
            self.write('appliance/' + name, b'keep ' + name.encode())
        self.write('vmlinuz', b'Nura')
        self.write('extlinux/extlinux.conf', f'DEFAULT surface-rt\nLABEL appliance-{CABLE}\n    LINUX /appliance/{CABLE}/zImage\n'.encode())
        self.write('startup.nsh', ('echo -off\n' + line(RUNNING) + '\n:end\n').ljust(1024, '\n').encode())
        self.original = snapshot(self.root)

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def put(self, release):
        for name, data in payload(release).items():
            self.write(f'appliance/{release}/{name}', data)
        self.write(f'appliance/{release}/command', line(release).encode())
        self.write(f'appliance/{release}/SHA256SUMS', ''.join(f'{sha(data)}  {name}\n' for name, data in payload(release).items()).encode())

    def install(self, release=NEW, source=None, running=RUNNING, root=None, **options):
        return update.install(root or self.root, source or stream(release), running, UUID,
                              lock=self.lock, remount=self.mounts.append, space=lambda root: (self.free, 4096), **options)

    def refused(self, reason, source=None, **options):
        """The request fails without changing the partition or leaving it writable."""
        before = snapshot(self.root)
        with self.assertRaisesRegex(ValueError, reason):
            self.install(source=source, **options)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.mounts.count('rw'), self.mounts.count('ro'))

    def assert_untouched_files(self):
        now = snapshot(self.root)
        for name, data in self.original.items():
            if name != 'startup.nsh' and not name.startswith(f'appliance/{OLD}/'):
                self.assertEqual(now.get(name), data, name)

    def test_install_stores_selects_and_prunes(self):
        inode = (self.root / 'startup.nsh').stat().st_ino
        result = self.install()
        self.assertEqual(result, {'running': RUNNING, 'selected': NEW, 'releases': [RUNNING, CABLE, NEW], 'free': self.free})
        self.assertEqual(startup_release(self.root), NEW)
        self.assertTrue(is_complete(self.root, NEW))
        self.assertFalse((self.root / 'appliance' / OLD).exists())
        self.assert_untouched_files()
        self.assertEqual(self.mounts, ['rw', 'ro'])
        startup = self.root / 'startup.nsh'
        self.assertEqual((startup.stat().st_ino, startup.stat().st_size), (inode, 1024))
        self.assertEqual(startup.read_bytes().rstrip(b'\n'), self.original['startup.nsh'].rstrip(b'\n').replace(line(RUNNING).encode(), line(NEW).encode()))

    def test_repeated_install_ends_in_the_same_state(self):
        self.install()
        before = snapshot(self.root)
        self.install()
        self.assertEqual(snapshot(self.root), before)

    def test_second_update_without_a_reboot_replaces_the_first(self):
        self.install()
        self.assertEqual(self.install(NEXT)['releases'], [RUNNING, CABLE, NEXT])
        self.assertEqual(startup_release(self.root), NEXT)
        self.assertFalse((self.root / 'appliance' / NEW).exists())

    def test_update_from_an_updated_system_keeps_it_for_rollback(self):
        self.install()
        result = self.install(NEXT, running=NEW)
        self.assertEqual((result['selected'], result['releases']), (NEXT, [CABLE, NEW, NEXT]))

    def test_rollback_and_forward_again(self):
        self.install()
        for release in (RUNNING, NEW):
            update.select(self.root, release)
            self.assertEqual(update.selected(self.root), release)
            self.assertEqual(startup_release(self.root), release)

    def test_corrupt_unfinished_or_invalid_release_cannot_be_selected(self):
        self.install()
        update.select(self.root, RUNNING)
        with open(self.root / f'appliance/{NEW}/rootfs.squashfs', 'r+b') as rootfs:
            rootfs.write(b'X')
        (self.root / f'appliance/{CABLE}/SHA256SUMS').unlink()
        before = snapshot(self.root)
        for release in (NEW, CABLE, NEXT, '../' + NEW, 7, None):
            with self.subTest(release=release), self.assertRaises(ValueError):
                update.select(self.root, release)
        self.assertEqual(snapshot(self.root), before)
        self.assertNotIn(CABLE, update.releases(self.root))

    def test_corrupt_running_release_is_not_selected_again_before_an_update(self):
        self.install()
        (self.root / f'appliance/{RUNNING}/zImage').write_bytes(b'corrupt')
        self.refused('corrupt', stream(NEXT))

    def test_surface_that_starts_through_uboot_is_refused(self):
        (self.root / 'startup.nsh').unlink()
        self.refused('starts through U-Boot')

    def test_damaged_transfer_keeps_the_running_release_selected(self):
        body = b''.join(payload(NEW).values())
        for reason, data in (('ended inside', body[:-1]), ('ended inside', b''), ('does not match', b'X' + body[1:]), ('unexpected bytes', body + b'X')):
            with self.subTest(reason=reason, size=len(data)):
                with self.assertRaisesRegex(ValueError, reason):
                    self.install(source=stream(NEW, data=data))
                self.assertEqual(startup_release(self.root), RUNNING)
                self.assertNotIn(NEW, update.releases(self.root))
                self.assertEqual(self.mounts[-1], 'ro')
        self.assertEqual(self.install()['selected'], NEW)

    def test_invalid_headers_are_refused_before_any_write(self):
        def changed(**fields):
            return stream(NEW, header(NEW) | fields)

        def file_changed(**fields):
            files = header(NEW)['files']
            files[0] |= fields
            return changed(files=files)

        files = header(NEW)['files']
        cases = {
            'not json': io.BytesIO(b'zImage\n'), 'empty': io.BytesIO(b''), 'list': io.BytesIO(b'[]\n'),
            'extra field': changed(extra=1), 'no id': io.BytesIO(b'{"cmdline": "", "files": []}\n'),
            'short id': changed(id='d' * 11), 'path id': changed(id='../' + 'd' * 9), 'uppercase id': changed(id='D' * 12),
            'newline id': changed(id=NEW + '\n'), 'number id': changed(id=1),
            'missing file': changed(files=files[:3]), 'extra file': changed(files=files + [files[0]]), 'no files': changed(files=None),
            'duplicate file': changed(files=files[:3] + [files[0]]), 'file is text': changed(files=['zImage'] * 4),
            'other name': file_changed(name='command'), 'path name': file_changed(name='../zImage'), 'name is a list': file_changed(name=[]),
            'zero size': file_changed(size=0), 'negative size': file_changed(size=-1), 'text size': file_changed(size='1'),
            'boolean size': file_changed(size=True), 'fractional size': file_changed(size=1.5),
            'short hash': file_changed(sha256='0' * 63), 'uppercase hash': file_changed(sha256='A' * 64), 'no hash': file_changed(sha256=None),
            'cmdline missing': changed(cmdline=None), 'cmdline without release': changed(cmdline='console=tty0'),
            'cmdline with another release': changed(cmdline=cmdline(NEXT)), 'release twice': changed(cmdline=cmdline(NEW) + ' ' + cmdline(NEW)),
            'two releases': changed(cmdline=cmdline(NEW) + ' appliance.release=' + NEXT),
            'release inside a word': changed(cmdline='x' + cmdline(NEW).split()[-1]),
            'boot uuid': changed(cmdline=cmdline(NEW) + ' appliance.boot_uuid=' + UUID),
            'line break': changed(cmdline=cmdline(NEW) + '\nreboot'), 'non-ascii': changed(cmdline=cmdline(NEW) + ' \xe9'),
        }
        for name, source in cases.items():
            with self.subTest(name):
                self.refused('', source)
        self.assertEqual(self.mounts, [])

    def test_kernel_line_must_fit_the_loader(self):
        room = 1023 - len(line(NEW))
        self.refused('too long', stream(NEW, header(NEW) | {'cmdline': cmdline(NEW) + ' ' + 'x' * room}))
        self.install(source=stream(NEW, header(NEW) | {'cmdline': cmdline(NEW) + ' ' + 'x' * (room - 1)}))
        self.assertEqual(update.selected(self.root), NEW)

    def test_unsupported_systems_are_refused(self):
        self.refused('is running', stream(RUNNING))
        self.write('extlinux/extlinux.conf', f'LINUX /appliance/{NEW}/zImage\n'.encode())
        self.refused('extlinux.conf uses')
        self.write('startup.nsh', b'echo -off\n')
        self.refused('no .appliance. line')
        self.write(f'appliance/{RUNNING}/release.conf', b'format=surface-extension-v1\n')
        self.refused('extension')

    def test_missing_extlinux_conf_deletes_nothing(self):
        (self.root / 'extlinux/extlinux.conf').unlink()
        before = snapshot(self.root)
        with self.assertRaises(OSError):
            self.install()
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.mounts, ['rw', 'ro'])

    def test_too_little_space_deletes_nothing(self):
        clusters = sum(-(-len(data) // 4096) * 4096 for data in payload(NEW).values())
        reclaimed = sum(-(-path.stat().st_size // 4096) * 4096 for path in (self.root / 'appliance' / OLD).iterdir())
        self.free = 4 * MIB + clusters - reclaimed - 1
        with self.assertRaisesRegex(ValueError, 'not enough space'):
            self.install()
        now = snapshot(self.root)
        self.assertEqual({name: now[name] for name in self.original}, self.original)
        self.assertIn(OLD, update.releases(self.root))
        self.free += 1
        self.assertEqual(self.install()['selected'], NEW)

    def test_only_one_writer_at_a_time(self):
        with open(self.lock, 'w') as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            self.refused('in progress')
        self.assertEqual(self.mounts, [])
        self.install()

    def test_windows_line_endings_survive(self):
        self.write('startup.nsh', ('echo -off\r\n' + line(RUNNING) + '\r\n:end\r\n').encode())
        self.install()
        self.assertEqual((self.root / 'startup.nsh').read_bytes().rstrip(b'\n'), ('echo -off\r\n' + line(NEW) + '\r\n:end\r').encode())

    def test_power_cut_at_every_write_leaves_a_bootable_system(self):
        updated = self.home / 'updated'
        shutil.copytree(self.root, updated)
        self.install(root=updated)
        for start, release in ((self.root, NEW), (updated, NEXT), (updated, NEW)):
            finished = self.home / 'finished'
            shutil.copytree(start, finished)
            with Disk() as disk:
                self.install(release, root=finished)
            self.assertGreater(disk.steps, 30)
            for cut in range(disk.steps):
                with self.subTest(start=start.name, release=release, cut=cut):
                    root = self.home / 'cut'
                    shutil.copytree(start, root)
                    with self.assertRaises(PowerCut), Disk(cut):
                        self.install(release, root=root)
                    self.assertTrue(is_complete(root, startup_release(root)))
                    for name in update.releases(root):
                        self.assertTrue(is_complete(root, name))
                    self.install(release, root=root)
                    self.assertEqual(snapshot(root), snapshot(finished))
                shutil.rmtree(root)
            shutil.rmtree(finished)

    def test_notice_is_readable_only_while_the_updater_runs(self):
        loader = importlib.machinery.SourceFileLoader('tested_idle_notice', str(SCRIPT.parents[1] / 'libexec/surface-idle'))
        idle = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        with patch.object(sys, 'dont_write_bytecode', True), patch.dict(sys.modules, {loader.name: idle}):
            loader.exec_module(idle)
        path, seen = self.home / 'notice', []
        self.assertIsNone(idle.update_notice(path))
        with update.notice(path) as show:
            self.assertIsNone(idle.update_notice(path))

            def record(text):
                show(text)
                self.assertEqual(idle.update_notice(path), text)
                seen.append(text)
            self.install(show=record)
        self.assertIsNone(idle.update_notice(path))
        self.assertIn('100%', seen[-3])
        self.assertEqual(seen[-2:], ['Checking the update.', 'The update is installed.'])

    def restart(self, poweroff='/bin/true', alarm=None):
        journal = []
        alarm = alarm or self.home / 'wakealarm'
        with self.assertRaises((ValueError, OSError, subprocess.SubprocessError)) as raised:
            update.restart(journal.append, lock=self.home / 'restart.lock', alarm=alarm, poweroff=poweroff,
                           sleep=journal.append)
        return journal, raised.exception

    def test_restart_sets_the_alarm_after_the_shutdown_can_finish(self):
        journal, error = self.restart()
        self.assertEqual((self.home / 'wakealarm').read_text(), f'+{update.WAKE_S}')
        self.assertEqual(journal[1:], [update.NOTICE_S, 60])
        self.assertIn('did not shut down', str(error))

    def test_restart_without_an_alarm_or_during_an_update_does_not_shut_down(self):
        journal, _ = self.restart(alarm=self.home / 'missing/wakealarm')
        self.assertEqual(journal, [])
        with update.exclusive(self.home / 'restart.lock'):
            journal, error = self.restart()
        self.assertEqual(journal, [])
        self.assertIn('in progress', str(error))

    def test_command_failure_reports_one_line_and_exit_status(self):
        for arguments in ([], ['status', 'extra'], ['status']):
            result = subprocess.run([sys.executable, str(SCRIPT), *arguments], stdin=subprocess.DEVNULL, capture_output=True, text=True)
            with self.subTest(arguments=arguments):
                self.assertEqual((result.returncode, result.stdout), (1, ''))
                self.assertRegex(result.stderr, r'\Asurface-update: .+\n\Z')


if __name__ == '__main__':
    unittest.main()
