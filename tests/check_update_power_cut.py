#!/usr/bin/python3
"""Cut the power after every single disk write of a network update, on a small FAT image.

For each cut: the selected release must be complete, and after the repair that the initramfs does,
the same update must succeed without losing space. The same goes for the saved files of surface-setup,
which must have the old or the new content. Needs Docker and the kernel module dm-log-writes.
Usage: check_update_power_cut.py
"""
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
IMAGE = 'ubuntu:26.04'
SETUP = 'apt-get update -qq && apt-get install -y -qq --no-install-recommends python3 dosfstools dmsetup kmod >/dev/null && modprobe dm-log-writes'
MNT = Path('/mnt')
RAM = Path('/ram')
UUID = '17C0-8631'
RUNNING, OLD, NEW = 'a' * 24, 'b' * 12, 'c' * 12
# The options of the initramfs that matter for the order of writes.
OPTIONS = 'dirsync'
LOG_MAGIC = 0x6a736677736872
LOG_DISCARD = 4


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace('-', '_'), str(ROOT / 'appliance/overlay/usr/sbin' / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


update = load('surface-update')
setup = load('surface-setup')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(*command):
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def mount(device, *options):
    run('mount', '-o', ','.join((OPTIONS, *options)), str(device), str(MNT))


def umount():
    run('umount', str(MNT))


class Update:
    repair_can_undo = False

    def __init__(self, repeated):
        sizes = dict(zip(update.PAYLOAD, (300_000, 6_000_000, 40_000, 1_500_000)))
        self.data = {release: {name: random.randbytes(size) for name, size in sizes.items()} for release in (RUNNING, OLD, NEW)}
        self.start = RAM / 'start.img'
        self.start.unlink(missing_ok=True)
        run('truncate', '-s', '40M', str(self.start))
        run('mkfs.vfat', '-F', '32', '-s', '1', '-i', UUID.replace('-', ''), str(self.start))
        mount(self.start, 'loop')
        running = MNT / 'appliance' / RUNNING
        for directory in (running, MNT / 'appliance/identity', MNT / 'extlinux'):
            directory.mkdir(parents=True)
        (MNT / 'extlinux/extlinux.conf').write_text('DEFAULT surface-rt\n')
        (MNT / 'appliance/identity/key').write_bytes(b'k' * 400)
        (MNT / 'vmlinuz').write_bytes(random.randbytes(700_000))
        for name, data in self.data[RUNNING].items():
            (running / name).write_bytes(data)
        line = update.kernel_line(RUNNING, 'quiet appliance.release=' + RUNNING, UUID)
        (running / 'command').write_text(line)
        (running / 'SHA256SUMS').write_text(''.join(f'{sha(data)}  {name}\n' for name, data in self.data[RUNNING].items()))
        (MNT / 'startup.nsh').write_text(f'echo -off\n{line}\n:end\n'.ljust(1024, '\n'))
        if repeated:
            self.install(OLD)
        self.others = self.other_files()
        umount()

    def install(self, release):
        files = self.data[release]
        header = {'id': release, 'cmdline': 'quiet appliance.release=' + release,
                  'files': [{'name': name, 'size': len(data), 'sha256': sha(data)} for name, data in files.items()]}
        stream = io.BufferedReader(io.BytesIO(json.dumps(header).encode() + b'\n' + b''.join(files.values())))
        return update.install(MNT, stream, RUNNING, UUID, lock='/tmp/lock',
                              remount=lambda mode: run('mount', '-o', 'remount,' + mode, str(MNT)))

    def other_files(self):
        return {str(path): sha(path.read_bytes()) for path in MNT.rglob('*')
                if path.is_file() and not {RUNNING, OLD, NEW} & set(path.parts) and path.name != 'startup.nsh'}

    def selected(self):
        """Return the selected release after checking that it can start."""
        release = update.selected(MNT)
        for name, data in self.data[release].items():
            assert (MNT / 'appliance' / release / name).read_bytes() == data, f'{release}/{name} is damaged'
        return release

    def record(self):
        """Run the update once and return its disk writes in order."""
        work, log = RAM / 'work.img', RAM / 'log.img'
        shutil.copy(self.start, work)
        log.unlink(missing_ok=True)
        run('truncate', '-s', '200M', str(log))
        loops = [run('losetup', '-f', '--show', str(path)) for path in (work, log)]
        run('dmsetup', 'create', 'surface-cut', '--table', f'0 {work.stat().st_size // 512} log-writes {" ".join(loops)}')
        try:
            mount('/dev/mapper/surface-cut')
            self.free = self.install(NEW)['free']
            umount()
        finally:
            run('dmsetup', 'remove', '--retry', 'surface-cut')
            run('losetup', '-d', *loops)
        raw = log.read_bytes()
        magic, _, entries, sector_size = struct.unpack_from('<QQQI', raw)
        assert magic == LOG_MAGIC, 'unknown log format'
        position, writes = sector_size, []
        for _ in range(entries):
            sector, count, flags, _ = struct.unpack_from('<QQQQ', raw, position)
            position += sector_size
            if count and not flags & LOG_DISCARD:
                writes.append((sector * 512, raw[position:position + count * 512]))
                position += count * 512
        return writes

    def recover(self, disk):
        """Start from the disk after a power cut; return the release that starts."""
        case = RAM / 'case.img'
        case.unlink(missing_ok=True)
        case.write_bytes(disk)
        # Repair through the same device as on the Surface: a loop device can cache what the file no longer has.
        device = run('losetup', '-f', '--show', str(case))
        try:
            mount(device)
            try:
                release = self.selected()
            finally:
                umount()
            subprocess.run(['fsck.fat', '-a', device], stdout=subprocess.DEVNULL)
            mount(device)
            try:
                repaired = self.selected()
                assert repaired == release or self.repair_can_undo, 'the repair damaged the selected release'
                free = self.install(NEW)['free']
                assert self.selected() == NEW
                assert self.other_files() == self.others, 'other files changed'
                assert free >= self.free - 4096, f'{self.free - free} bytes lost'
            finally:
                umount()
        finally:
            run('losetup', '-d', device)
        return repaired


class Save(Update):
    """surface-setup replaces a saved file, with a longer or a shorter one."""

    # NAME.new can be readable before its cluster chain is on the disk. The repair then empties it, and the old
    # content counts again. That is a complete answer, and nothing on the Surface reads the file before the repair.
    repair_can_undo = True

    def __init__(self, sizes):
        self.path = MNT / 'appliance/identity/authorized_keys'
        self.content = {release: random.randbytes(size // 2).hex().encode() + b'\n'
                        for release, size in zip((RUNNING, NEW), sizes)}
        super().__init__(False)
        mount(self.start, 'loop')
        self.path.write_bytes(self.content[RUNNING])
        umount()

    def install(self, release):
        for salvaged in MNT.glob('FSCK*.REC'):
            salvaged.unlink()  # The next update does this on the Surface.
        setup.save(self.path, self.content[release])
        return {'free': update.space(MNT)[0]}

    def other_files(self):
        return {path: value for path, value in super().other_files().items() if not path.startswith(str(self.path))}

    def selected(self):
        assert super().selected() == RUNNING
        found = setup.wifi.read_saved(self.path)
        return next(release for release, content in self.content.items() if content == found)


def main():
    random.seed(1)
    failures = 0
    for name, kind, argument in (('first update', Update, False), ('repeated update', Update, True),
                                 ('longer file', Save, (100, 3000)), ('shorter file', Save, (3000, 100))):
        case = kind(argument)
        writes = case.record()
        disk = bytearray(case.start.read_bytes())
        started = []
        for number, (offset, data) in enumerate(writes):
            disk[offset:offset + len(data)] = data
            try:
                started.append(case.recover(disk))
            except (AssertionError, OSError, ValueError, StopIteration) as error:
                failures += 1
                print(f'FAIL cut after write {number}: {error!r}')
        assert started and started[-1] == NEW
        print(f'{name}: {len(writes)} cuts, the new content was in use after {started.count(NEW)}')
    print('result:', 'FAIL' if failures else 'PASS')
    return bool(failures)


if __name__ == '__main__':
    if sys.argv[1:] == ['--in-container']:
        sys.exit(main())
    sys.exit(subprocess.run(['docker', 'run', '--rm', '--privileged', '--tmpfs', '/ram:size=600m', '-e', 'DM_DISABLE_UDEV=1',
                             '-v', '/dev:/dev', '-v', '/lib/modules:/lib/modules:ro', '-v', f'{ROOT}:/repo:ro', IMAGE,
                             'sh', '-c', SETUP + ' && exec python3 /repo/tests/check_update_power_cut.py --in-container']).returncode)
