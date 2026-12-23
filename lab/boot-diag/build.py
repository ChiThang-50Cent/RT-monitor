#!/usr/bin/python3
"""SF-009 diagnostic boot-trace candidate, built strictly from 406ba.

Reads the verified installed production bundle (default
~/surface-releases/internal-efi/406ba1402f888dcd70fff83c), keeps its zImage,
device tree, EFI assets, base release and extension content, and adds only:

  - lab/boot-diag/init          instrumented initramfs /init (SF009 markers)
  - lab/boot-diag/surface-boot-trace   restricted root collector
  - one doas rule for that collector
  - startup.nsh cmdline: initcall_debug loglevel=4 log_buf_len=1M

No E2/extension-format change is imported: the source extension is unpacked
from the 406ba bundle, not from appliance/overlay. Nothing is written outside
--out; the device is untouched.
"""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BASE_ID = '6258b2a5368a'
BASE_SHA = '48e1fb2c68aade6b2ae28faa14482ed332f67bcd27a2a3dc27449d3eae13516f'
BASE_SIZE = 175341568
SOURCE_RID = '406ba1402f888dcd70fff83c'
DIAG_ARGS = ['initcall_debug', 'loglevel=4', 'log_buf_len=1M', 'boot_diag=sf009']


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def run(argv, **kwargs):
    subprocess.run(argv, check=True, **kwargs)


def load_installer():
    spec = importlib.util.spec_from_file_location(
        'internal_efi_pc_sf009', REPO / 'appliance/install/internal-efi-pc.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pseudo_file(root, path):
    lines = []
    for entry in sorted(root.rglob('*')):
        relative = entry.relative_to(root).as_posix()
        uid = 10000 if relative == 'home/user' or relative.startswith('home/user/') else 0
        mode = stat.S_IMODE(entry.lstat().st_mode)
        lines.append(f'/{relative} m {mode:o} {uid} {uid}\n')
    path.write_text(''.join(lines))


def apply_modes(root):
    modes = {
        'etc/doas.conf': 0o400, 'etc/shadow': 0o640, 'etc/ssh/sshd_config': 0o600,
        'usr/sbin/surface-boot-select': 0o755, 'usr/sbin/surface-boot-trace': 0o755,
        'etc/runlevels/sysinit/surface-boot-mark': 0o777,
        'home/user': 0o755, 'home/user/display_receiver.py': 0o755,
    }
    for name, mode in modes.items():
        path = root / name
        if path.exists():
            path.chmod(mode)
    for path in (root / 'etc/init.d').glob('surface-*'):
        path.chmod(0o755)
    for path in (root / 'home/user').glob('*.py'):
        if path.name != 'display_receiver.py':
            path.chmod(0o644)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path,
                        default=Path.home() / 'surface-releases/internal-efi' / SOURCE_RID)
    parser.add_argument('--out', type=Path,
                        default=Path.home() / 'surface-releases/boot-diag-sf009')
    parser.add_argument('--init', type=Path, default=HERE / 'init')
    parser.add_argument('--collector', type=Path, default=HERE / 'surface-boot-trace')
    parser.add_argument('--mark-service', type=Path,
                        default=HERE / 'init.d' / 'surface-boot-mark')
    parser.add_argument('--keep-work', action='store_true')
    args = parser.parse_args()

    source = args.source.expanduser().resolve()
    manifest = json.loads((source / 'manifest.json').read_text())
    if manifest['release_id'] != SOURCE_RID:
        raise SystemExit('source is not the installed 406ba release')
    base = Path.home() / f'surface-releases/{BASE_ID}/rootfs.squashfs'
    if sha256(base) != BASE_SHA or base.stat().st_size != BASE_SIZE:
        raise SystemExit('frozen base mismatch')
    for entry in manifest['files']:
        path = source / entry['source']
        if sha256(path) != entry['sha256'] or path.stat().st_size != entry['size']:
            raise SystemExit('source payload mismatch: ' + entry['source'])

    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='.sf009-', dir=out))
    try:
        ext = work / 'ext'
        init = work / 'init'
        ext.mkdir()
        init.mkdir()
        run(['unsquashfs', '-q', '-d', str(ext),
             str(source / 'payload/appliance' / SOURCE_RID / 'extension.squashfs')])
        with open(source / 'payload/appliance' / SOURCE_RID / 'initramfs', 'rb') as stream:
            gzip = subprocess.Popen(['gzip', '-dc'], stdin=stream, stdout=subprocess.PIPE)
        cpio = subprocess.Popen(['cpio', '-idm', '--quiet'], stdin=gzip.stdout, cwd=init)
        gzip.stdout.close()
        if cpio.wait() or gzip.wait():
            raise SystemExit('initramfs extraction failed')

        # --- diagnostic additions to the 406ba extension ---
        target = ext / 'usr/sbin/surface-boot-trace'
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.collector, target)
        service = ext / 'etc/init.d/surface-boot-mark'
        service.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.mark_service, service)
        runlevel = ext / 'etc/runlevels/sysinit/surface-boot-mark'
        runlevel.parent.mkdir(parents=True, exist_ok=True)
        if runlevel.is_symlink() or runlevel.exists():
            runlevel.unlink()
        runlevel.symlink_to('/etc/init.d/surface-boot-mark')
        doas = ext / 'etc/doas.conf'
        doas.chmod(0o600)
        text = doas.read_text()
        rule = 'permit nopass user as root cmd /usr/sbin/surface-boot-trace args\n'
        if rule not in text:
            doas.write_text(text + rule)
        apply_modes(ext)

        pseudo = work / 'ownership.pseudo'
        pseudo_file(ext, pseudo)
        extension = work / 'extension.squashfs'
        run(['mksquashfs', str(ext), str(extension), '-comp', 'gzip', '-root-uid', '0',
             '-root-gid', '0', '-root-mode', '755', '-pf', str(pseudo), '-noappend',
             '-no-progress', '-processors', '1', '-mkfs-time', '0', '-all-time', '0'])
        descriptor = work / 'release.conf'
        descriptor.write_text(
            f'format=surface-extension-v1\nbase_id={BASE_ID}\nbase_sha256={BASE_SHA}\n'
            f'extension_sha256={sha256(extension)}\n')

        # --- instrumented initramfs: 406ba tree + new /init + descriptor hash ---
        source_init_sha = sha256(init / 'init')
        instrumented = init / 'init'
        shutil.copyfile(args.init, instrumented)
        instrumented.chmod(0o755)
        (init / 'extension-descriptor.sha256').write_text(sha256(descriptor) + '\n')
        for path in init.rglob('*'):
            try:
                os.utime(path, (0, 0), follow_symlinks=False)
            except OSError:
                pass
        initramfs = work / 'initramfs'
        with open(initramfs, 'wb') as stream:
            listdir = subprocess.Popen(['find', '.', '-print0'], cwd=init, stdout=subprocess.PIPE)
            cpio = subprocess.Popen(['cpio', '--null', '-o', '-H', 'newc', '-R', '0:0'],
                                    stdin=listdir.stdout, cwd=init, stdout=subprocess.PIPE)
            listdir.stdout.close()
            gzip = subprocess.Popen(['gzip', '-9'], stdin=cpio.stdout, stdout=stream)
            cpio.stdout.close()
            if gzip.wait() or cpio.wait() or listdir.wait():
                raise SystemExit('initramfs pack failed')

        payloads = {
            'extension.squashfs': extension,
            'initramfs': initramfs,
            'release.conf': descriptor,
            'tegra30-microsoft-surface-rt-efi.dtb':
                source / 'payload/appliance' / SOURCE_RID / 'tegra30-microsoft-surface-rt-efi.dtb',
            'zImage': source / 'payload/appliance' / SOURCE_RID / 'zImage',
        }
        checksums = work / 'SHA256SUMS'
        checksums.write_text(''.join(
            f'{sha256(path)}  {name}\n' for name, path in sorted(payloads.items())))

        shared = {}
        for entry in manifest['files']:
            target_name = entry['target']
            if target_name.startswith('EFI/'):
                shared[target_name] = source / entry['source']

        identity = {
            'format': 'surface-internal-efi-v1',
            'base_id': BASE_ID,
            'base_sha256': BASE_SHA,
            'descriptor_sha256': sha256(descriptor),
            'payload_sha256': {name: sha256(path) for name, path in payloads.items()},
            'shared_sha256': {name: sha256(path) for name, path in shared.items()},
            'compression': 'gzip',
            'diagnostic': 'sf009-boot-trace',
            'source_release': SOURCE_RID,
            'source_manifest_sha256': sha256(source / 'manifest.json'),
            'source_init_sha256': source_init_sha,
            'init_source_sha256': sha256(args.init),
            'collector_sha256': sha256(args.collector),
            'mark_service_sha256': sha256(args.mark_service),
            'builder_sha256': sha256(Path(__file__).resolve()),
        }
        rid = hashlib.sha256(canonical(identity)).hexdigest()[:24]
        namespace = f'appliance/{rid}'

        old_cmdline = manifest['cmdline']
        cmdline = ' '.join([old_cmdline.replace(SOURCE_RID, rid), f"appliance.boot_uuid={manifest['boot_uuid']}", *DIAG_ARGS])
        startup = work / 'startup.nsh'
        template = (source / 'payload/startup.nsh').read_text().splitlines()
        lines = []
        for line in template:
            if line.startswith('\\') and 'zImage' in line:
                lines.append(cmdline)
            else:
                lines.append(line.replace(SOURCE_RID, rid))
        startup.write_text('\n'.join(lines) + '\n')
        marker = work / 'surface-appliance-internal.id'
        marker.write_text(f'surface-internal-efi-v1 {rid}\n')

        bundle = out / rid
        if bundle.exists():
            raise SystemExit('bundle already exists: ' + str(bundle))
        payload = bundle
        def place(source_path, target_name, order):
            dest = payload / 'payload' / target_name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_path, dest)
            dest.chmod(0o644)
            return {'source': 'payload/' + target_name, 'target': target_name,
                    'sha256': sha256(dest), 'size': dest.stat().st_size, 'order': order}

        files = []
        for name in sorted(payloads):
            files.append(place(payloads[name], namespace + '/' + name, 10))
        files.append(place(checksums, namespace + '/SHA256SUMS', 10))
        files.append(place(marker, 'surface-appliance-internal.id', 20))
        for name, path in sorted(shared.items()):
            order = 40 if name in ('EFI/BOOT/BOOTARM.EFI', 'EFI/Microsoft/Boot/bootmgfw.efi') else 20
            files.append(place(path, name, order))
        files.append(place(startup, 'startup.nsh', 30))

        manifest_out = {
            'schema': 1,
            'release_id': rid,
            'boot_uuid': manifest['boot_uuid'],
            'filesystem': manifest['filesystem'],
            'cmdline': cmdline,
            'files': files,
            'identity': identity,
            'source_manifest_sha256': sha256(source / 'manifest.json'),
            'required_base': {'id': BASE_ID, 'path': f'appliance/{BASE_ID}/rootfs.squashfs',
                              'sha256': BASE_SHA, 'size': BASE_SIZE},
        }
        (bundle / 'manifest.json').write_text(json.dumps(manifest_out, sort_keys=True) + '\n')

        # Validate with the real installer before declaring success.
        efi = load_installer()
        efi.load_bundle(bundle)
        for entry in files:
            path = bundle / entry['source']
            if sha256(path) != entry['sha256'] or path.stat().st_size != entry['size']:
                raise SystemExit('post-build mismatch: ' + entry['target'])

        info = {
            'release_id': rid,
            'namespace': namespace,
            'source_release': SOURCE_RID,
            'cmdline': cmdline,
            'changes': {
                'init': 'SF009 begin/end markers written to /dev/kmsg',
                'collector': 'usr/sbin/surface-boot-trace + doas rule',
                'mark': 'surface-boot-mark one-shot service (userspace_start; no polling)',
                'init_final': 'initramfs_final before /dev unmount; production mount moves preserved',
                'cmdline': ' '.join(DIAG_ARGS),
                'base_extension': '406ba extension content retained; only the collector and doas rule added',
            },
            'rollback': [
                f'restore startup.nsh/surface-appliance-internal.id from the 406ba bundle',
                f'remove {namespace} from p1',
                'or use internal-efi-pc.py restore --backup <dir> with the installer receipt',
            ],
            'payload_sha256': {name: sha256(path) for name, path in payloads.items()},
        }
        (bundle / 'BUILD-INFO.json').write_text(json.dumps(info, indent=2, sort_keys=True) + '\n')
        print(json.dumps(info, indent=2, sort_keys=True))
        print('bundle:', bundle)
    finally:
        if not args.keep_work:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
