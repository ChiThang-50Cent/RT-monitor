import base64
import contextlib
import hashlib
import hmac
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
OLD, NEW = 'aaaaaaaaaaaa', 'bbbbbbbbbbbb'
UUID = '1234-ABCD'
SHIFT = {'zImage': 'zImage-efi'}
DTB = 'tegra30-microsoft-surface-rt-efi.dtb'
CABLE, WIFI, LINK_LOCAL = '10.42.0.2', '192.168.1.165', 'fe80::ff:fe00:5%wlan0'
MLAN0 = (r'''2: mlan0    inet 192.168.1.165/24 brd 192.168.1.255 scope global mlan0\       valid_lft forever preferred_lft forever
2: mlan0    inet6 2405:4802::ff:fe00:5/64 scope global dynamic flags 100 \       valid_lft 86sec preferred_lft 86sec
2: mlan0    inet6 fe80::ff:fe00:5/64 scope link \       valid_lft forever preferred_lft forever
''')
CODE = 'ABCD-2345'
HOST, OTHER_HOST, PC_KEY = ('ssh-ed25519 ' + base64.b64encode(
    b'\0\0\0\x0bssh-ed25519\0\0\0\x20' + bytes([fill]) * 32).decode() for fill in (1, 2, 0))
ROUTE = f'{WIFI} dev wlan0 src 192.168.1.157 uid 1000 \n    cache \n'
# What setup wrote before it knew Wi-Fi.
OLD_CONFIG = '''Host surface
	HostName 10.42.0.2
	User user
	IdentityFile "{device}/id_ed25519"
	IdentitiesOnly yes
	UserKnownHostsFile "{device}/known_hosts"
	HostKeyAlias surface
	StrictHostKeyChecking yes
	BatchMode yes
	ConnectTimeout 5
'''

# Plays every external program that ./surface starts. Its state is $FAKE/state.json.
STUB = r'''#!{python}
import json, os, pathlib, re, sys
fake = pathlib.Path(os.environ['FAKE'])
state = json.loads((fake / 'state.json').read_text())
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
with (fake / 'calls').open('a') as calls:
    calls.write(json.dumps([name, *args]) + '\n')


def finish(out='', err='', code=0):
    (fake / 'state.json').write_text(json.dumps(state))
    print(out, end='')
    print(err, end='', file=sys.stderr)
    sys.exit(code)


if name == 'ip' and 'get' in args:
    assert args == ['-4', 'route', 'get', '192.168.1.165'], args
    finish(state['route'], code=0 if state['route'] else 2)
if name == 'ip':
    finish('2: lan0 inet 10.42.0.1/24 scope global lan0\n' if 'address' in args and state['network']
           else 'default via 192.168.1.1 dev %s\n' % state['internet'] if 'route' in args else '')
if name == 'nmcli':
    if 'device' in args:
        finish(''.join(port + ':ethernet\n' for port in state['ports']) + 'wlan0:wifi\n')
    if 'show' in args:
        finish(code=10)
    if 'up' in args:
        state['network'] = True
    finish()
if name == 'ssh-keyscan':
    finish('' if '10.42.0.2' not in state['answers'] else '10.42.0.2 ssh-ed25519 %s\n' % state['host_key'])
if name == 'ssh-keygen':
    if '-lf' in args:
        finish('256 SHA256:fingerprint surface (ED25519)\n')
    key = pathlib.Path(args[args.index('-f') + 1])
    key.write_text('private')
    key.with_suffix('.pub').write_text('{pc_key} rt-monitor\n')
    finish()
if name == 'ssh-copy-id':
    state['login'] = True
    finish()
if name == 'journalctl':
    finish('2026-12-24T20:48:11+07:00 pc python3[1]: visible ACK: frames=100 fps=30.02 payload-mbps=1.02\n')

assert name == 'ssh' and args[0] == '-F' and args[-2] == 'surface', args
command = args[-1]
# Like the real config: -o wins, then the cable when it answers, then the last HostName.
chosen = [arg.removeprefix('HostName=') for arg in args if arg.startswith('HostName=')]
stored = re.findall(r'HostName (\S+)', pathlib.Path(args[1]).read_text())
target = (chosen or (['10.42.0.2'] if '10.42.0.2' in state['answers'] else stored[-1:]) or ['surface'])[0]
if '%' in target.replace('%%', ''):
    finish(err='vdollar_percent_expand: unknown key\n', code=255)
target = target.replace('%%', '%')
if target not in state['answers']:
    finish(err='connect to host %s port 22: No route to host\n' % target, code=255)
if state['host_keys'].get(target, state['host_key']) not in (pathlib.Path(args[1]).parent / 'known_hosts').read_text():
    finish(err='Host key verification failed.\n', code=255)
if not state['login']:
    finish(err='user@10.42.0.2: Permission denied (publickey,password).\n', code=255)
if state['down']:
    finish(err='connect to host 10.42.0.2 port 22: Connection timed out\n', code=255)
verb = re.search(r'exec doas -n /usr/sbin/surface-update (\w+)$', command)
if verb:
    if not state['updater']:
        finish(code=69)
    if verb[1] == 'install':
        data = sys.stdin.buffer.read()
        (fake / 'stream').write_bytes(data)
        state['selected'] = json.loads(data.partition(b'\n')[0])['id']
        state['releases'].append(state['selected'])
    if verb[1] == 'select' and state['corrupt']:
        finish(err='surface-update: bbbbbbbbbbbb/zImage is corrupt on disk\n', code=1)
    if verb[1] == 'select':
        state['selected'] = json.loads(sys.stdin.read())['id']
    finish(json.dumps({key: state[key] for key in ('running', 'selected', 'releases', 'free')}) + '\n')
if command == 'doas -n /usr/sbin/surface-update restart || doas -n /sbin/poweroff':
    state['running'] = state['boots'] or state['selected']
    state['boot_id'] += '+'
    state['down'] = state['dies']
    finish(err='Connection closed\n', code=255)
if command.startswith('ip -o addr show dev mlan0'):
    if state['wifi'] is None:
        finish(err="ip: can't find device 'mlan0'\n", code=0 if command.endswith('|| true') else 1)
    finish(state['wifi'])
if '/random/boot_id' in command:
    finish('%s\nquiet appliance.release=%s\n' % (state['boot_id'], state['running']))
if 'appliance.boot_uuid' in command:
    finish(state['uuid'] + '\n')
finish()
'''


def load_cli():
    loader = importlib.machinery.SourceFileLoader('surface_cli', str(ROOT / 'surface'))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('surface_cli', loader))
    loader.exec_module(module)
    return module


class CliTestCase(unittest.TestCase):
    paired = True

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        self.device, self.releases = self.dir / 'device', self.dir / 'releases'
        self.releases.mkdir()
        binaries = self.dir / 'bin'
        binaries.mkdir()
        for name in ('ssh', 'ssh-keygen', 'ssh-keyscan', 'ssh-copy-id', 'nmcli', 'ip', 'journalctl'):
            (binaries / name).write_text(STUB.replace('{python}', sys.executable, 1).replace('{pc_key}', PC_KEY))
            (binaries / name).chmod(0o755)
        self.set(running=OLD, selected=OLD, releases=[OLD], free=10**8, boot_id='boot', updater=True, uuid=UUID,
                 login=True, down=False, dies=False, corrupt=False, boots=None, host_key='HOSTKEY',
                 network=True, ports=['lan0'], internet='wlan0',
                 answers=[CABLE, WIFI, LINK_LOCAL], host_keys={}, wifi=MLAN0, route=ROUTE)
        self.cli = load_cli()
        connect = socket.create_connection

        def create_connection(address, timeout):
            if address != (CABLE, 22):
                return connect(address, timeout)
            if CABLE not in self.state()['answers']:
                raise TimeoutError('timed out')
            return socket.socket()

        for patch in (mock.patch.dict(os.environ, FAKE=str(self.dir), HOME=str(self.dir),
                                      PATH=f'{binaries}:{os.environ["PATH"]}'),
                      mock.patch.multiple(self.cli, DEVICE=self.device, RELEASES=self.releases,
                                          RELEASE_LIST='file:///nonexistent', BOOT_LIMIT=0.2, BOOT_POLL=0.01),
                      mock.patch.object(socket, 'create_connection', create_connection)):
            patch.start()
            self.addCleanup(patch.stop)
        if self.paired:
            self.device.mkdir()
            (self.device / 'ssh_config').write_text('')
            (self.device / 'known_hosts').write_text('surface ssh-ed25519 HOSTKEY\n')

    def state(self):
        return json.loads((self.dir / 'state.json').read_text())

    def set(self, **changes):
        path = self.dir / 'state.json'
        path.write_text(json.dumps((self.state() if path.exists() else {}) | changes))

    def calls(self, name):
        path = self.dir / 'calls'
        lines = path.read_text().splitlines() if path.exists() else []
        return [call for call in map(json.loads, lines) if call[0] == name]

    def run_cli(self, *arguments, answers=()):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch('builtins.input', side_effect=[*answers, AssertionError('asked a question')]):
            code = self.cli.main(arguments)
        return code, out.getvalue(), err.getvalue()

    def make_release(self, release, parent=None, **changes):
        path = (parent or self.releases) / release
        path.mkdir(parents=True)
        files = {'zImage': b'raw kernel', 'zImage-efi': b'signed kernel' * 100000, 'initramfs': b'initramfs\n\0',
                 'tegra30-microsoft-surface-rt.dtb': b'dtb', DTB: b'efi dtb', 'rootfs.squashfs': b'root' * 500000,
                 'manifest.json': json.dumps({'id': release, 'cmdline': f'quiet appliance.release={release}'}).encode()}
        for name in changes.get('without', ()):
            del files[name]
        for name, data in files.items():
            (path / name).write_bytes(data)
        (path / 'SHA256SUMS').write_text(''.join(
            f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name, data in files.items()))
        return path

    def assert_untouched(self):
        self.assertEqual(self.state()['selected'], OLD)
        self.assertEqual(self.state()['boot_id'], 'boot')
        self.assertFalse((self.dir / 'stream').exists())


class UpdateTests(CliTestCase):
    def test_streams_the_release_and_restarts_into_it(self):
        path = self.make_release(NEW, parent=self.dir / 'elsewhere')
        code, out, err = self.run_cli('update', str(path))
        self.assertEqual((code, err), (0, ''))
        header, _, body = (self.dir / 'stream').read_bytes().partition(b'\n')
        header = json.loads(header)
        self.assertEqual(set(header), {'id', 'cmdline', 'files'})
        self.assertEqual(header['id'], NEW)
        self.assertEqual(header['cmdline'], f'quiet appliance.release={NEW}')
        self.assertEqual(sorted(entry['name'] for entry in header['files']),
                         sorted(['zImage', 'initramfs', DTB, 'rootfs.squashfs']))
        for entry in header['files']:
            data, body = body[:entry['size']], body[entry['size']:]
            self.assertEqual(data, (path / SHIFT.get(entry['name'], entry['name'])).read_bytes())
            self.assertEqual(entry['sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(body, b'')
        self.assertEqual(self.state()['running'], NEW)
        self.assertIn('hold Power for 15 seconds', out)
        self.assertIn(f'The Surface runs {NEW}.', out)

    def test_the_updater_on_the_surface_accepts_what_the_pc_sends(self):
        path = self.make_release(NEW)
        self.assertEqual(self.run_cli('update', NEW)[0], 0)
        updater = self.cli.load(ROOT / 'appliance/overlay/usr/sbin/surface-update')
        boot = self.dir / 'boot'
        for directory in (f'appliance/{OLD}', 'extlinux'):
            (boot / directory).mkdir(parents=True)
        (boot / 'extlinux/extlinux.conf').write_text('')
        (boot / 'startup.nsh').write_text(updater.kernel_line(OLD, f'appliance.release={OLD}', UUID) + '\n')
        with open(self.dir / 'stream', 'rb') as stream:
            state = updater.install(boot, stream, OLD, UUID, lock=self.dir / 'lock', remount=lambda mode: None,
                                    space=lambda root: (10**9, 4096))
        self.assertEqual(state['selected'], NEW)
        self.assertEqual((boot / f'appliance/{NEW}/zImage').read_bytes(), (path / 'zImage-efi').read_bytes())

    def test_running_release_is_left_alone(self):
        self.make_release(OLD)
        code, out, _ = self.run_cli('update', OLD)
        self.assertEqual(code, 0)
        self.assertIn('already runs', out)
        self.assert_untouched()

    def test_stored_release_is_selected_without_sending_it_again(self):
        self.make_release(NEW)
        self.set(releases=[OLD, NEW])
        self.assertEqual(self.run_cli('update', NEW)[0], 0)
        self.assertFalse((self.dir / 'stream').exists())
        self.assertEqual(self.state()['running'], NEW)

    def test_damaged_stored_release_is_sent_again(self):
        self.make_release(NEW)
        self.set(releases=[OLD, NEW], corrupt=True)
        code, _, err = self.run_cli('update', NEW)
        self.assertEqual((code, err), (0, ''))
        self.assertTrue((self.dir / 'stream').exists())
        self.assertEqual(self.state()['running'], NEW)

    def test_release_without_a_signed_kernel_is_refused(self):
        self.make_release(NEW, without=['zImage-efi'])
        code, _, err = self.run_cli('update', NEW)
        self.assertEqual(code, 1)
        self.assertIn('zImage-efi', err)
        self.assert_untouched()

    def test_damaged_or_incomplete_release_is_refused(self):
        path = self.make_release(NEW)
        sums = (path / 'SHA256SUMS').read_text()
        for text in (sums.replace(sums[:64], '0' * 64), sums + 'garbage\n', sums + f'{"0" * 64}  ../../etc/passwd\n',
                     ''.join(line for line in sums.splitlines(True) if 'rootfs' not in line)):
            with self.subTest(text=text[-80:]):
                (path / 'SHA256SUMS').write_text(text)
                code, _, err = self.run_cli('update', NEW)
                self.assertEqual(code, 1)
                self.assertIn('surface: ', err)
                self.assert_untouched()

    def test_surface_that_does_not_come_back_points_to_rescue(self):
        self.make_release(NEW)
        self.set(dies=True)
        code, _, err = self.run_cli('update', NEW)
        self.assertEqual(code, 1)
        self.assertIn('did not come back', err)
        self.assertIn('./surface rescue', err)

    def test_wrong_release_after_the_restart_is_a_failure(self):
        self.make_release(NEW)
        self.set(boots=OLD)
        code, _, err = self.run_cli('update', NEW)
        self.assertEqual(code, 1)
        self.assertIn(f'started {OLD} instead of {NEW}', err)

    def test_refusal_from_the_surface_is_shown_and_nothing_restarts(self):
        path = self.make_release(NEW)
        # The stub stops reading before the payload is through, as the real tool does when it refuses a header.
        stub = self.dir / 'bin/ssh'
        stub.write_text(stub.read_text().replace(
            "data = sys.stdin.buffer.read()", "finish(err='surface-update: not enough space\\n', code=1)"))
        code, _, err = self.run_cli('update', str(path))
        self.assertEqual((code, err), (1, 'surface: surface-update: not enough space\n'))
        self.assert_untouched()


class DownloadTests(CliTestCase):
    def publish(self, release=NEW, entries=(), sha=None):
        site = self.dir / 'site'
        source = self.make_release(release, parent=site)
        name = f'rt-monitor-{release}.tar'
        with tarfile.open(site / name, 'w') as tar:
            tar.add(source, arcname=release)
            for entry in entries:
                tar.addfile(entry, io.BytesIO(b'x' * entry.size))
        sha = sha or hashlib.sha256((site / name).read_bytes()).hexdigest()
        (site / 'SHA256SUMS').write_text(f'{sha}  {name}\n')

        def published(tag, date, *names, **extra):
            return {'tag_name': tag, 'draft': False, 'prerelease': True, 'published_at': date, **extra,
                    'assets': [{'name': n, 'browser_download_url': (site / n).as_uri()} for n in names]}
        (site / 'list.json').write_text(json.dumps([
            published('v1', '2026-01-01T00:00:00Z', f'rt-monitor-{OLD}.tar', 'SHA256SUMS'),
            published('v2', '2026-02-01T00:00:00Z', name, 'SHA256SUMS'),
            published('v3', '2026-03-01T00:00:00Z', 'u-boot-dtb-tegra.bin')]))
        self.cli.RELEASE_LIST = (site / 'list.json').as_uri()

    def test_newest_release_is_downloaded_once_and_installed(self):
        self.publish()
        code, _, err = self.run_cli('update')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.state()['running'], NEW)
        self.assertEqual([path.name for path in self.releases.iterdir()], [NEW])
        (self.dir / f'site/rt-monitor-{NEW}.tar').unlink()
        code, out, _ = self.run_cli('update')
        self.assertEqual(code, 0)
        self.assertIn('already runs', out)

    def test_wrong_checksum_is_refused(self):
        self.publish(sha='0' * 64)
        code, _, err = self.run_cli('update')
        self.assertEqual(code, 1)
        self.assertIn('damaged', err)
        self.assertEqual(list(self.releases.iterdir()), [])
        self.assert_untouched()

    def test_archive_with_anything_but_its_own_files_is_refused(self):
        def entry(name, **fields):
            info = tarfile.TarInfo(name)
            info.size = 0 if fields else 1
            for key, value in fields.items():
                setattr(info, key, value)
            return info
        for index, bad in enumerate((entry('../escaped'), entry(f'{NEW}/../../escaped'), entry(f'{self.dir}/escaped'),
                                     entry('other/file'), entry(f'{NEW}/..'),
                                     entry(f'{NEW}/link', type=tarfile.SYMTYPE, linkname='/etc/passwd'))):
            with self.subTest(name=bad.name):
                release = f'{index:012x}'
                bad.name = bad.name.replace(NEW, release)
                self.publish(release, [bad])
                code, _, err = self.run_cli('update')
                self.assertEqual(code, 1)
                self.assertIn('unexpected entry', err)
                self.assertEqual(list(self.releases.iterdir()), [])
                self.assertFalse(list(self.dir.rglob('escaped')))
                self.assert_untouched()


class OtherCommandTests(CliTestCase):
    def test_rollback_starts_the_other_release(self):
        self.set(releases=[OLD, NEW])
        self.assertEqual(self.run_cli('rollback')[0], 0)
        self.assertEqual(self.state()['running'], NEW)

    def test_rollback_without_another_release_changes_nothing(self):
        code, _, err = self.run_cli('rollback')
        self.assertEqual(code, 1)
        self.assertIn('no other release', err)
        self.assert_untouched()

    def test_status_works_on_an_os_without_network_updates(self):
        self.set(updater=False)
        code, out, _ = self.run_cli('status')
        self.assertEqual(code, 0)
        self.assertIn(OLD, out)
        self.assertIn('after the next install', out)

    def test_rescue_selects_a_stored_release_on_the_boot_partition(self):
        boot = self.dir / 'boot'
        updater = self.cli.load(ROOT / 'appliance/overlay/usr/sbin/surface-update')
        for release in (OLD, NEW):
            path = self.make_release(release, parent=boot / 'appliance')
            sums = []
            for name in ('zImage', 'initramfs', DTB, 'rootfs.squashfs'):
                sums.append(f'{hashlib.sha256((path / name).read_bytes()).hexdigest()}  {name}\n')
            (path / 'SHA256SUMS').write_text(''.join(sums))
            (path / 'command').write_text(updater.kernel_line(release, f'appliance.release={release}', UUID))
        (boot / 'startup.nsh').write_text((boot / f'appliance/{OLD}/command').read_text() + '\n')
        modes = []

        @contextlib.contextmanager
        def mounted_target(writable):
            modes.append(writable)
            yield boot, {}

        load = self.cli.load

        def load_with_fake_disk(path):
            module = load(path)
            if path.name == 'internal-efi-pc.py':
                module.mounted_target = mounted_target
            return module
        with mock.patch.object(self.cli, 'load', load_with_fake_disk):
            code, out, _ = self.run_cli('rescue')
            self.assertEqual(code, 0)
            self.assertIn(f'Selected: {OLD}', out)
            self.assertIn(NEW, out)
            self.assertEqual(self.run_cli('rescue', NEW)[0], 0)
            self.assertEqual(self.run_cli('rescue', 'cccccccccccc')[0], 1)
        self.assertEqual(modes, [False, True, True])
        self.assertEqual(updater.selected(boot), NEW)


class SetupTests(CliTestCase):
    paired = False

    def settings(self):
        return {path.name: path.read_bytes() for path in self.device.iterdir()}

    def test_first_setup_then_repeat(self):
        self.set(network=False, login=False)
        code, _, err = self.run_cli('setup', answers=['', 'y'])
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.device.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.device / 'known_hosts').read_text(), 'surface ssh-ed25519 HOSTKEY\n')
        self.assertEqual((self.device / 'device.conf').read_text(), f'BOOT_UUID={UUID}\n')
        self.assertIn(f'IdentityFile "{self.device}/id_ed25519"', (self.device / 'ssh_config').read_text())
        self.assertTrue(any('lan0' in call and 'shared' in call for call in self.calls('nmcli')))
        before = self.settings()
        (self.dir / 'calls').unlink()
        code, out, _ = self.run_cli('setup')
        self.assertEqual(code, 0)
        self.assertEqual(out.count('already in place'), 5)
        self.assertEqual(self.settings(), before)
        for program in ('nmcli', 'ssh-keyscan', 'ssh-keygen', 'ssh-copy-id'):
            self.assertEqual(self.calls(program), [])

    def test_unconfirmed_host_key_is_not_stored(self):
        self.assertEqual(self.run_cli('setup', answers=['n'])[0], 1)
        self.assertFalse((self.device / 'known_hosts').exists())

    def test_changed_host_key_is_never_replaced(self):
        self.assertEqual(self.run_cli('setup', answers=['y'])[0], 0)
        before = self.settings()
        self.set(host_key='OTHER')
        code, _, err = self.run_cli('setup')
        self.assertEqual(code, 1)
        self.assertIn('host key is different', err)
        self.assertEqual(self.settings(), before)

    def test_another_boot_partition_is_refused(self):
        self.assertEqual(self.run_cli('setup', answers=['y'])[0], 0)
        self.set(uuid='FFFF-0000')
        code, _, err = self.run_cli('setup')
        self.assertEqual(code, 1)
        self.assertIn('FFFF-0000', err)
        self.assertEqual((self.device / 'device.conf').read_text(), f'BOOT_UUID={UUID}\n')

    def test_ambiguous_ethernet_port_needs_a_choice(self):
        for ports, internet in ((['lan0', 'lan1'], 'wlan0'), (['lan0'], 'lan0')):
            with self.subTest(ports=ports):
                self.set(network=False, ports=ports, internet=internet)
                code, _, err = self.run_cli('setup', answers=[''])
                self.assertEqual(code, 1)
                self.assertIn('--interface', err)
                self.assertFalse(self.state()['network'])
        # Naming the port chooses the cable, so only the fingerprint is asked.
        self.set(ports=['lan0', 'lan1'])
        self.assertEqual(self.run_cli('setup', '--interface', 'lan1', answers=['y'])[0], 0)
        self.assertTrue(any('lan1' in call for call in self.calls('nmcli')))


class FakeSurface:
    """Shows CODE and serves the pairing protocol on a local port until the window closes."""

    def __init__(self, test, code=CODE, hello=None, answer=None, attempts=5):
        self.test, self.code, self.hello, self.answer, self.attempts = test, code, hello, answer, attempts
        self.keys, self.wrong = [], 0
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()
        patch = mock.patch.object(test.cli, 'PAIR_PORT', self.listener.getsockname()[1])
        patch.start()
        test.addCleanup(patch.stop)
        test.addCleanup(self.close)

    def close(self):
        self.done.set()
        with contextlib.suppress(OSError):
            self.listener.shutdown(socket.SHUT_RDWR)
        self.thread.join(5)
        self.listener.close()

    def serve(self):
        while not self.done.is_set():
            try:
                connection, _ = self.listener.accept()
            except OSError:
                return
            with connection, contextlib.suppress(ConnectionError):
                connection.settimeout(5)
                self.talk(connection)

    def talk(self, connection):
        salt = os.urandom(16).hex()
        hello = self.hello
        if hello is None:
            hello = json.dumps({'v': 1, 'salt': salt, 'host': HOST}).encode() + b'\n'
        connection.sendall(hello)
        if not hello:
            return
        line = connection.makefile('rb').readline()
        if not line:
            return
        request = json.loads(line)
        secret = hashlib.scrypt(self.code.replace('-', '').encode(), salt=bytes.fromhex(salt + request['nonce']),
                                n=2**14, r=8, p=1, dklen=32)

        def tag(role):
            fields = [role, salt, HOST, request['nonce'], request['key']]
            return hmac.digest(secret, json.dumps(fields, separators=(',', ':')).encode(), 'sha256').hex()

        if self.answer is not None:
            answer = self.answer(request, tag)
            connection.sendall(answer if isinstance(answer, bytes) else json.dumps(answer).encode() + b'\n')
            if answer:
                connection.recv(1)  # Leave the end of the conversation to the PC.
            return
        if request['tag'] == tag('pc'):
            self.keys.append(request['key'])
            self.test.set(login=True)
            answer = {'ok': True, 'tag': tag('surface')}
        else:
            self.wrong += 1
            answer = {'ok': False, 'error': 'code'}
        if self.keys or self.wrong == self.attempts:
            self.done.set()
            self.listener.close()
        connection.sendall(json.dumps(answer).encode() + b'\n')


class WifiPairingTests(CliTestCase):
    paired = False
    ADDRESS = '127.0.0.1'

    def setUp(self):
        super().setUp()
        self.set(network=False, login=False, host_key=HOST.split()[1], answers=[self.ADDRESS, LINK_LOCAL])

    def settings(self):
        return {path.name: path.read_bytes() for path in self.device.iterdir()}

    def pair(self, *codes):
        return self.run_cli('setup', answers=[self.ADDRESS, *codes])

    def assert_not_paired(self):
        self.assertEqual(set(self.settings()), {'ssh_config', 'id_ed25519', 'id_ed25519.pub'})
        self.assertIn(f'HostName {CABLE}\n\tUser', (self.device / 'ssh_config').read_text())

    def assert_pairs(self):
        surface = FakeSurface(self)
        code, _, err = self.pair(CODE)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(surface.keys, [PC_KEY])

    def test_a_new_pc_pairs_without_the_cable(self):
        surface = FakeSurface(self)
        code, out, err = self.pair(' abcd 2345 ')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('Pair a PC', out)
        self.assertEqual(surface.keys, [PC_KEY])
        self.assertEqual((self.device / 'known_hosts').read_text(), f'surface {HOST}\n')
        self.assertEqual((self.device / 'device.conf').read_text(), f'BOOT_UUID={UUID}\n')
        self.assertEqual(self.device.stat().st_mode & 0o777, 0o700)
        self.set(answers=[LINK_LOCAL])  # A new DHCP address does not matter.
        code, out, err = self.run_cli('status')
        self.assertEqual((code, err), (0, ''))
        self.assertIn(OLD, out)
        before = self.settings()
        code, out, err = self.run_cli('setup')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(out.count('already in place'), 5)
        self.assertEqual(self.settings(), before)
        for program in ('nmcli', 'ssh-keyscan', 'ssh-copy-id'):
            self.assertEqual(self.calls(program), [])

    def test_a_silent_cable_does_not_prevent_pairing(self):
        self.set(network=True)
        self.assert_pairs()

    def test_a_working_cable_is_used_without_asking_for_an_address(self):
        self.set(network=True, answers=[CABLE])
        code, out, err = self.run_cli('setup', answers=['y'])
        self.assertEqual((code, err), (0, ''))
        self.assertNotIn('Pair a PC', out)

    def test_an_address_or_code_with_a_typing_error_is_asked_again(self):
        surface = FakeSurface(self)
        code, _, err = self.run_cli('setup', answers=['surface', '-oProxyCommand=x', self.ADDRESS, '', 'ABCD-234O', CODE])
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(surface.wrong, 0)

    def test_wrong_code_then_right_code(self):
        surface = FakeSurface(self)
        code, out, err = self.pair('ABCD-2346', CODE)
        self.assertEqual((code, err), (0, ''))
        self.assertIn('code is wrong', out)
        self.assertEqual((surface.wrong, surface.keys), (1, [PC_KEY]))

    def test_the_surface_closes_the_window_after_wrong_codes(self):
        FakeSurface(self, attempts=2)
        code, _, err = self.pair('ABCD-2346', 'ABCD-2347', CODE)
        self.assertEqual(code, 1)
        self.assertIn('not waiting for a PC', err)
        self.assert_not_paired()
        self.assert_pairs()

    def test_closed_window_or_unreachable_address(self):
        FakeSurface(self).close()
        code, _, err = self.pair(CODE)
        self.assertEqual(code, 1)
        self.assertIn('not waiting for a PC', err)
        self.assert_not_paired()
        with mock.patch.object(socket, 'create_connection', side_effect=OSError(113, 'No route to host')):
            code, _, err = self.pair(CODE)
        self.assertEqual(code, 1)
        self.assertIn('Cannot connect to 127.0.0.1: No route to host', err)
        self.assert_not_paired()

    def test_a_device_that_does_not_know_the_code_is_refused(self):
        for name, answer in (('own code', lambda request, tag: {'ok': True, 'tag': tag('surface')}),
                             ('reflection', lambda request, tag: {'ok': True, 'tag': request['tag']})):
            with self.subTest(name):
                FakeSurface(self, code='ZZZZ-ZZZZ', answer=answer)
                code, _, err = self.pair(CODE)
                self.assertEqual(code, 1)
                self.assertIn('not your Surface', err)
                self.assert_not_paired()
        self.assertEqual(self.calls('ssh'), [])
        self.assert_pairs()

    def test_the_surface_could_not_save(self):
        FakeSurface(self, answer=lambda request, tag: {'ok': False, 'error': 'save'})
        code, _, err = self.pair(CODE)
        self.assertEqual(code, 1)
        self.assertIn('could not save', err)
        self.assert_not_paired()

    def test_bad_first_line_is_refused(self):
        def hello(**changes):
            return json.dumps({'v': 1, 'salt': '0' * 32, 'host': HOST} | changes).encode() + b'\n'
        for line in (b'\n', b'\xff\n', b'[]\n', b'{}\n', b'[' * 4000 + b'\n', b'x' * 5000, hello() + hello(),
                     hello(pad='x' * 5000), hello(v=2), hello(salt=5), hello(salt='0' * 31), hello(salt='0' * 32 + '\n'),
                     hello(host=None), hello(host=HOST + ' comment'), hello(host=HOST + f'\nsurface {OTHER_HOST}'),
                     hello(host=HOST[:-4]), hello(host=HOST.replace('ssh-ed25519', 'ssh-rsa')),
                     hello(host=HOST.replace('AAAAC3', 'AAAAB3')), hello(host='@cert-authority * ' + HOST)):
            with self.subTest(line=line[:120]):
                FakeSurface(self, hello=line)
                code, _, err = self.pair(CODE)
                self.assertEqual(code, 1)
                self.assertIn('not valid', err)
                self.assert_not_paired()

    def test_bad_answer_is_refused(self):
        for answer in (b'garbage\n', b'x' * 5000, {}, {'ok': 1}, {'ok': True}, {'ok': True, 'tag': None},
                       {'ok': True, 'tag': '\u00e9' * 64}, {'ok': False}, {'ok': False, 'error': ['code']}):
            with self.subTest(answer=answer):
                FakeSurface(self, answer=lambda request, tag: answer)
                code, _, err = self.pair(CODE)
                self.assertEqual(code, 1)
                self.assertIn('not valid', err)
                self.assert_not_paired()

    def test_missing_answers_end_the_setup(self):
        for changes, reason in (({'hello': b''}, 'not waiting for a PC'),
                                ({'answer': lambda request, tag: b''}, 'not waiting for a PC'),
                                ({'hello': b'{"v":1'}, 'timed out'),
                                ({'answer': lambda request, tag: b'{"ok"'}, 'timed out')):
            with self.subTest(changes=changes), mock.patch.object(self.cli, 'PAIR_LIMIT', 0.5):
                FakeSurface(self, **changes)
                code, _, err = self.pair(CODE)
                self.assertEqual(code, 1)
                self.assertIn(reason, err)
                self.assert_not_paired()

    def test_a_slow_drip_does_not_extend_the_wait(self):
        surface = FakeSurface(self)

        def drip(connection):
            while not surface.done.wait(0.05):
                connection.sendall(b' ')
        surface.talk = drip
        with mock.patch.object(self.cli, 'PAIR_LIMIT', 0.3):
            code, _, err = self.pair(CODE)
        self.assertEqual(code, 1)
        self.assertIn('timed out', err)

    def test_a_failure_after_the_exchange_does_not_leave_half_a_pairing(self):
        good = {'answers': [self.ADDRESS, LINK_LOCAL], 'host_keys': {}, 'uuid': UUID}
        for changes, reason in (({'answers': [self.ADDRESS]}, 'isolation'),
                                ({'host_keys': {self.ADDRESS: 'OTHER'}}, 'host key is different'),
                                ({'uuid': ''}, 'boot partition')):
            with self.subTest(changes=changes):
                self.set(**good | changes)
                FakeSurface(self)
                code, _, err = self.pair(CODE)
                self.assertEqual(code, 1)
                self.assertIn(reason, err)
                self.assert_not_paired()
        self.set(**good)
        self.assert_pairs()
        self.assertEqual(self.calls('nmcli'), [])

    def test_a_stored_host_key_is_never_replaced(self):
        self.assert_pairs()
        before = self.settings()
        self.set(host_key=OTHER_HOST.split()[1])
        code, _, err = self.run_cli('setup')
        self.assertEqual(code, 1)
        self.assertIn('host key is different', err)
        self.assertEqual(self.settings(), before)

    def test_a_host_key_stored_by_another_setup_meanwhile_is_kept(self):
        other = f'surface {OTHER_HOST}\n'

        def answer(request, tag):
            (self.device / 'known_hosts').write_text(other)
            return {'ok': True, 'tag': tag('surface')}
        FakeSurface(self, answer=answer)
        self.assertEqual(self.pair(CODE)[0], 1)
        self.assertEqual((self.device / 'known_hosts').read_text(), other)


class WifiTests(CliTestCase):
    def setUp(self):
        super().setUp()
        self.config = self.device / 'ssh_config'
        self.config.write_text(OLD_CONFIG.format(device=self.device))
        (self.device / 'id_ed25519').write_text('private')

    def unplug(self):
        self.set(network=False, answers=[WIFI, LINK_LOCAL])

    def test_after_setup_the_surface_answers_without_the_cable(self):
        code, out, err = self.run_cli('setup')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('Wi-Fi: done', out)
        # A new DHCP address does not matter.
        self.set(network=False, answers=[LINK_LOCAL])
        self.assertEqual(self.run_cli('status')[0], 0)

    def test_wifi_can_be_added_without_the_cable(self):
        self.unplug()
        self.assertEqual(self.run_cli('status')[0], 1)
        code, out, err = self.run_cli('setup', '--wifi', WIFI)
        self.assertEqual((code, err), (0, ''))
        self.assertIn('Wi-Fi: done', out)
        self.assertEqual(self.run_cli('status')[0], 0)
        self.assertEqual(self.calls('nmcli') + self.calls('ssh-keyscan'), [])
        before = self.config.read_bytes()
        code, out, _ = self.run_cli('setup', '--wifi', WIFI)
        self.assertEqual((code, out), (0, 'Wi-Fi: already in place\n'))
        self.assertEqual(self.config.read_bytes(), before)

    def test_wifi_that_does_not_work_is_an_error_and_is_not_stored(self):
        before = self.config.read_bytes()
        for changes, reason in (
                ({'answers': [LINK_LOCAL]}, 'Cannot reach the Surface'),
                ({'wifi': None}, 'no Wi-Fi connection'),
                ({'wifi': MLAN0.replace('fe80::', 'fe80::$(reboot)')}, 'no Wi-Fi connection'),
                ({'route': f'{WIFI} via 10.0.0.1 dev wlan0 src 10.0.0.7 uid 1000 \n'}, 'not in the same network'),
                ({'route': ''}, 'not in the same network'),
                ({'answers': [WIFI]}, 'isolation'),
                ({'host_keys': {WIFI: 'OTHER'}}, 'host key is different'),
                ({'host_keys': {LINK_LOCAL: 'OTHER'}}, 'host key is different')):
            with self.subTest(changes=changes):
                self.unplug()
                self.set(**{'wifi': MLAN0, 'route': ROUTE, 'host_keys': {}} | changes)
                code, _, err = self.run_cli('setup', '--wifi', WIFI)
                self.assertEqual(code, 1)
                self.assertIn(reason, err)
                self.assertEqual(self.config.read_bytes(), before)

    def test_wifi_needs_a_paired_pc(self):
        (self.device / 'known_hosts').unlink()
        self.unplug()
        code, _, err = self.run_cli('setup', '--wifi', WIFI)
        self.assertEqual(code, 1)
        self.assertIn('does not know your Surface yet', err)
        self.assertEqual(self.calls('ssh') + self.calls('ssh-keyscan'), [])

    def test_setup_over_the_cable_works_without_wifi_and_keeps_an_earlier_one(self):
        self.set(wifi=None)
        code, out, err = self.run_cli('setup')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('Wi-Fi: not set up. The Surface has no Wi-Fi connection.', out)
        self.set(wifi=MLAN0)
        self.assertEqual(self.run_cli('setup')[0], 0)
        before = self.config.read_bytes()
        self.set(wifi=None)
        self.assertEqual(self.run_cli('setup')[0], 0)
        self.assertEqual(self.config.read_bytes(), before)
        self.unplug()
        self.assertEqual(self.run_cli('status')[0], 0)

    def test_repeat_without_the_cable_leaves_the_network_settings_alone(self):
        self.assertEqual(self.run_cli('setup')[0], 0)
        before = self.config.read_bytes()
        self.unplug()
        code, out, err = self.run_cli('setup')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(out.count('already in place'), 5)
        self.assertEqual(self.calls('nmcli'), [])
        self.assertEqual(self.config.read_bytes(), before)


SSH, IP = shutil.which('ssh'), shutil.which('ip')
ON_CABLE = IP and re.search(r' 10\.42\.0\.', subprocess.run([IP, '-4', '-o', 'address'],
                                                         capture_output=True, text=True).stdout)


@unittest.skipUnless(SSH and IP, 'ssh or ip not available')
@unittest.skipIf(ON_CABLE, 'this machine is connected to 10.42.0.0/24')
class RealSshTests(CliTestCase):
    def test_a_pc_without_the_cable_gets_the_fallback(self):
        for wifi, expected in ((None, CABLE), (MLAN0, LINK_LOCAL)):
            with self.subTest(expected=expected):
                self.set(wifi=wifi)
                self.assertEqual(self.run_cli('setup')[0], 0)
                result = subprocess.run([SSH, '-T', '-F', str(self.device / 'ssh_config'), '-G', 'surface'],
                                        capture_output=True, text=True)
                self.assertEqual((result.returncode, result.stderr), (0, ''))
                options = result.stdout.splitlines()
                self.assertIn(f'hostname {expected}', options)
                self.assertIn('hostkeyalias surface', options)
                self.assertIn('stricthostkeychecking true', options)


if __name__ == '__main__':
    unittest.main()
