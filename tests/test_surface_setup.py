import base64
import contextlib
import fcntl
import hashlib
import hmac
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
SBIN = REPO / 'appliance/overlay/usr/sbin'
IDENTITY = REPO / 'appliance/overlay/etc/init.d/surface-identity'


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


setup = load('tested_surface_setup', SBIN / 'surface-setup')
provision = load('tested_provision_wifi', REPO / 'appliance/provision-wifi.py')

PREFIX = b'\0\0\0\x0bssh-ed25519\0\0\0\x20'


def ssh_key(fill):
    return 'ssh-ed25519 ' + base64.b64encode(PREFIX + fill * 32).decode()


HOST = ssh_key(b'h')
OLD_KEY = ssh_key(b'o') + ' owner@pc\n'
PC_KEY = ssh_key(b'p')

# Runs surface-setup with the paths of a temporary directory. A test can change more values.
DRIVER = '''
import functools, importlib.machinery, importlib.util, json, os, sys
from pathlib import Path
script, home, verb, changes = sys.argv[1:]
home = Path(home)
loader = importlib.machinery.SourceFileLoader('surface_setup', script)
setup = importlib.util.module_from_spec(importlib.util.spec_from_loader('surface_setup', loader))
loader.exec_module(setup)
setup.KEYS = home / 'identity/authorized_keys'
setup.HOST_KEY = home / 'host.pub'
setup.SSH_DIR = home / 'ssh'
setup.USER = os.getuid()
setup.wifi.RUNTIME = home / 'run'
setup.wifi.SOURCE = home / 'identity/wpa_supplicant.conf'
setup.wifi.SETUP_LOCK = home / 'setup.lock'
setup.wifi.DEVICE = Path('/sys/class/net/lo')
setup.update.writable = functools.partial(setup.update.writable, home / 'update.lock', lambda mode: None)
changes = json.loads(changes)
if changes.pop('fake_address', False):
    lease = home / 'address'
    setup.address = lambda: lease.read_text() if lease.exists() else None
if 'device' in changes:
    setup.wifi.DEVICE = Path(changes.pop('device'))
for name, value in changes.items():
    setattr(setup, name, value)
try:
    setup.main([verb])
except setup.Gone:
    pass
'''


class Screen:
    """surface-setup as a child process, with the pipes that surface-idle gives it."""

    def __init__(self, test, home, verb, **changes):
        self.process = subprocess.Popen([sys.executable, '-c', DRIVER, str(SBIN / 'surface-setup'), str(home), verb,
                                         json.dumps(changes)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        test.addCleanup(self.close)

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()

    def ask(self, request):
        self.process.stdin.write(json.dumps(request).encode() + b'\n')

    def next(self, timeout=20):
        """Return the next message, or None at the end of the output."""
        line = b''
        while not line.endswith(b'\n'):
            if not select.select([self.process.stdout], [], [], timeout)[0]:
                raise AssertionError('surface-setup is silent')
            byte = self.process.stdout.read(1)
            if not byte:
                return None
            line += byte
        return json.loads(line)


def free_port():
    with socket.create_server(('127.0.0.1', 0)) as server:
        return server.getsockname()[1]


def tag(code, role, salt, host, nonce, key):
    secret = hashlib.scrypt(code.replace('-', '').encode(), salt=bytes.fromhex(salt + nonce), n=2**14, r=8, p=1, dklen=32)
    message = json.dumps([role, salt, host, nonce, key], separators=(',', ':'))
    return hmac.new(secret, message.encode(), hashlib.sha256).hexdigest()


class Temporary(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        (self.home / 'identity').mkdir()


class PairTests(Temporary):
    def setUp(self):
        super().setUp()
        self.port = free_port()
        self.keys = self.home / 'identity/authorized_keys'
        self.keys.write_text(OLD_KEY)
        (self.home / 'host.pub').write_text(HOST + ' root@surface\n')

    def start(self, **changes):
        screen = Screen(self, self.home, 'pair', PORT=self.port, **changes)
        waiting = screen.next()
        self.assertEqual((waiting['state'], waiting['address']), ('waiting', '127.0.0.1'))
        self.assertRegex(waiting['code'], '^[2-9A-HJ-NP-Z]{4}-[2-9A-HJ-NP-Z]{4}$')
        return screen, waiting['code']

    def connect(self):
        connection = socket.create_connection(('127.0.0.1', self.port), timeout=10)
        self.addCleanup(connection.close)
        lines = connection.makefile('rb')
        self.addCleanup(lines.close)
        return connection, lines

    def attempt(self, code, key=PC_KEY, **replaced):
        """Pair like a PC and return its answer, or None if the connection ends without one."""
        connection, lines = self.connect()
        hello = json.loads(lines.readline())
        self.assertEqual((hello['v'], hello['host']), (1, HOST))
        reply = {'nonce': 'ab' * 16, 'key': key}
        reply['tag'] = tag(code, 'pc', hello['salt'], replaced.pop('host', HOST), reply['nonce'], key)
        reply |= replaced
        connection.sendall(json.dumps(reply).encode() + b'\n')
        with contextlib.suppress(ConnectionResetError):
            if line := lines.readline():
                answer = json.loads(line)
                if answer['ok']:
                    self.assertEqual(answer['tag'], tag(code, 'surface', hello['salt'], HOST, reply['nonce'], key))
                return answer
        return None

    def assert_closed(self):
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(('127.0.0.1', self.port), timeout=5)

    def assert_only_the_old_key(self):
        self.assertEqual(self.keys.read_text(), OLD_KEY)
        self.assertFalse((self.home / 'ssh/authorized_keys').exists())

    def test_the_right_code_adds_the_key_once_and_makes_it_work_at_once(self):
        for _ in range(2):
            screen, code = self.start()
            self.assertTrue(self.attempt(code)['ok'])
            self.assertEqual(screen.next(), {'state': 'done'})
            self.assertIsNone(screen.next())
            self.assert_closed()
            live = self.home / 'ssh/authorized_keys'
            self.assertEqual(live.read_text(), OLD_KEY + PC_KEY + ' rt-monitor\n')
            self.assertEqual(stat.S_IMODE(live.stat().st_mode), 0o600)
            self.assertEqual(setup.wifi.read_saved(self.keys), live.read_bytes())

    def test_a_key_that_the_owner_saved_without_a_final_newline_stays_usable(self):
        self.keys.write_text(OLD_KEY.rstrip('\n'))
        _, code = self.start()
        self.assertTrue(self.attempt(code)['ok'])
        self.assertEqual((self.home / 'ssh/authorized_keys').read_text(), OLD_KEY + PC_KEY + ' rt-monitor\n')

    def test_the_live_file_does_not_follow_a_link_of_the_user(self):
        victim = self.home / 'victim'
        victim.write_text('unchanged')
        (self.home / 'ssh').mkdir()
        (self.home / 'ssh/authorized_keys').symlink_to(victim)
        (self.home / 'ssh/authorized_keys.new').symlink_to(victim)
        _, code = self.start()
        self.assertTrue(self.attempt(code)['ok'])
        self.assertEqual(victim.read_text(), 'unchanged')

    def test_five_wrong_codes_close_the_window(self):
        screen, code = self.start()
        wrong = ('3' if code[0] == '2' else '2') + code[1:]
        for left in (4, 3, 2, 1):
            self.assertEqual(self.attempt(wrong), {'ok': False, 'error': 'code'})
            self.assertEqual(screen.next(), {'state': 'wrong', 'left': left})
        self.assertEqual(self.attempt(wrong), {'ok': False, 'error': 'code'})
        self.assertEqual(screen.next(), {'state': 'failed', 'reason': 'attempts'})
        self.assertIsNone(screen.next())
        self.assert_closed()
        self.assert_only_the_old_key()

    def test_replaced_keys_and_a_replayed_exchange_are_refused(self):
        screen, code = self.start()
        refused = {'ok': False, 'error': 'code'}
        self.assertEqual(self.attempt(code, host=ssh_key(b'm')), refused)  # The PC saw another host key.
        self.assertIsNone(self.attempt(code, tag=None))
        salt, nonce = '00' * 16, 'cd' * 16
        self.assertEqual(self.attempt(code, tag=tag(code, 'pc', salt, HOST, nonce, PC_KEY), nonce=nonce), refused)
        connection, lines = self.connect()
        salt = json.loads(lines.readline())['salt']
        valid = {'nonce': nonce, 'key': PC_KEY, 'tag': tag(code, 'pc', salt, HOST, nonce, PC_KEY)}
        connection.sendall(json.dumps(valid | {'key': ssh_key(b'm')}).encode() + b'\n')
        self.assertEqual(json.loads(lines.readline()), refused)
        connection, lines = self.connect()
        lines.readline()
        connection.sendall(json.dumps(valid).encode() + b'\n')  # The same reply, on a new connection.
        self.assertEqual(json.loads(lines.readline()), refused)
        self.assertEqual([screen.next()['left'] for _ in range(4)], [4, 3, 2, 1])
        self.assert_only_the_old_key()
        self.assertTrue(self.attempt(code)['ok'])

    def test_malformed_keys_are_dropped_and_are_not_attempts(self):
        screen, code = self.start()
        body = PC_KEY.split()[1]
        for key in ('command="sh" ' + PC_KEY, PC_KEY + ' comment', PC_KEY + '\n' + PC_KEY, PC_KEY + '\n', '\n' + PC_KEY,
                    PC_KEY[:-4], PC_KEY + 'AAAA', PC_KEY.replace(' ', '  '), 'ssh-rsa ' + body,
                    'ssh-ed25519 ' + base64.b64encode(b'x' * 51).decode(), ''):
            with self.subTest(key=key):
                self.assertIsNone(self.attempt(code, key))
        self.assert_only_the_old_key()
        self.assertTrue(self.attempt(code)['ok'])
        self.assertEqual(screen.next(), {'state': 'done'})

    def test_malformed_lines_are_dropped_and_are_not_attempts(self):
        screen, code = self.start()
        for line in (b'x' * 5000 + b'\n', b'x' * 5000, b'[' * 4000 + b'\n', b'\n', b'null\n', b'{}\n', b'\xff\n'):
            with self.subTest(line=line[:10]):
                connection, lines = self.connect()
                lines.readline()
                with contextlib.suppress(ConnectionError):
                    connection.sendall(line)
                with contextlib.suppress(ConnectionResetError):
                    self.assertEqual(lines.read(), b'')
        self.assertTrue(self.attempt(code)['ok'])
        self.assertEqual(screen.next(), {'state': 'done'})

    def test_silent_and_slow_clients_do_not_block_the_window(self):
        _, code = self.start(CLIENT_S=1)
        silent, lines = self.connect()
        slow, slow_lines = self.connect()
        self.assertTrue(lines.readline())
        self.assertEqual(lines.read(), b'')
        slow_lines.readline()
        started = time.monotonic()
        with contextlib.suppress(ConnectionError):
            while time.monotonic() - started < 5:
                slow.sendall(b' ')
                time.sleep(0.1)
        self.assertLess(time.monotonic() - started, 4)
        self.assertTrue(self.attempt(code)['ok'])

    def test_the_window_expires_during_a_silent_connection(self):
        screen, _ = self.start(WINDOW_S=1)
        _, lines = self.connect()
        self.assertEqual(screen.next(), {'state': 'failed', 'reason': 'expired'})
        self.assertIsNone(screen.next())
        self.assert_closed()
        self.assert_only_the_old_key()

    def test_closing_the_screen_closes_the_port_also_during_a_connection(self):
        for connected in (False, True):
            for close in ('stdin', 'stdout'):
                with self.subTest(connected=connected, close=close):
                    screen, _ = self.start()
                    if connected:
                        _, lines = self.connect()
                        self.assertTrue(lines.readline())
                    getattr(screen.process, close).close()
                    self.assertEqual(screen.process.wait(timeout=5), 0)
                    if connected:
                        self.assertEqual(lines.read(), b'')
                    self.assert_closed()
        self.assert_only_the_old_key()

    def test_only_one_window_is_open(self):
        self.start()
        self.assertEqual(Screen(self, self.home, 'pair', PORT=free_port()).next(), {'state': 'failed', 'reason': 'busy'})

    def test_without_wifi_nothing_listens(self):
        screen = Screen(self, self.home, 'pair', PORT=self.port, device='/sys/class/net/absent0')
        self.assertEqual(screen.next(), {'state': 'failed', 'reason': 'no-wifi'})
        self.assert_closed()

    def test_a_failed_save_reaches_the_pc_and_changes_nothing(self):
        screen, code = self.start()
        with open(self.home / 'update.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.attempt(code), {'ok': False, 'error': 'save'})
        self.assertEqual(screen.next(), {'state': 'failed', 'reason': 'save'})
        self.assert_only_the_old_key()


def sealed(content):
    return content + b'# sha256 ' + hashlib.sha256(content).hexdigest().encode() + b'\n'


class SaveTests(Temporary):
    OLD = OLD_KEY.encode()
    NEW = (OLD_KEY + PC_KEY + ' rt-monitor\n').encode()
    LAST = b'# short\n'

    def write(self, files):
        directory = Path(tempfile.mkdtemp(dir=self.home))
        for name, data in files.items():
            (directory / name).write_bytes(data)
        return directory / 'keys'

    def states_after_a_cut(self, files, content):
        """Save the content and return each state that a power cut can leave on the disk.

        Between two syncs, a file can hold any part of the new bytes, then zeros or its old bytes.
        """
        path = self.write(files)
        states = [dict(files)]
        fsync = os.fsync

        def record(fd):
            synced = Path(os.readlink(f'/proc/self/fd/{fd}'))
            if synced.is_file():
                new, old = synced.read_bytes(), states[-1].get(synced.name, b'')
                before = states[-1]
                for cut in {*range(0, len(new), 29), 1, len(new) - 1}:
                    for torn in (new[:cut], new[:cut] + old[cut:], new[:cut] + bytes(len(new) - cut)):
                        states.append(before | {synced.name: torn})
            states.append({entry.name: entry.read_bytes() for entry in path.parent.iterdir()})
            fsync(fd)

        with patch('os.fsync', record):
            setup.save(path, content)
        return states

    def test_a_reader_finds_the_old_or_the_new_content_after_every_cut(self):
        starts = {
            'legacy file': ({'keys': self.OLD}, self.OLD),
            'saved file': ({'keys': sealed(self.OLD)}, self.OLD),
            'no file': ({}, None),
            'cut while NAME was written': ({'keys': self.OLD[:20], 'keys.new': sealed(self.OLD)}, self.OLD),
            'cut while NAME.new was written': ({'keys': self.OLD, 'keys.new': sealed(self.NEW)[:-9]}, self.OLD),
        }
        directories, expected = [], []
        for name, (files, old) in starts.items():
            with self.subTest(start=name):
                states = self.states_after_a_cut(files, self.NEW)
                self.assertEqual(states[-1], {'keys': sealed(self.NEW)})
                for state in states:
                    path = self.write(state)
                    try:
                        found = setup.wifi.read_saved(path)
                    except FileNotFoundError:
                        found = None
                    self.assertIn(found, (old, self.NEW), state)
                    directories.append(path.parent)
                    expected.append(found)
                    setup.save(path, self.LAST)
                    self.assertEqual(path.read_bytes(), sealed(self.LAST))
                    self.assertEqual([entry.name for entry in path.parent.iterdir()], ['keys'])
                    path.unlink()
                    self.write_into(path.parent, state)
        self.assertGreater(len(directories), 100)
        self.compare_with_the_shell_reader(directories, expected)

    @staticmethod
    def write_into(directory, files):
        for name, data in files.items():
            (directory / name).write_bytes(data)

    def compare_with_the_shell_reader(self, directories, expected):
        shells = {'sh': (['sh'], os.environ['PATH'])}
        if busybox := shutil.which('busybox'):
            applets = self.home / 'applets'
            applets.mkdir()
            for name in ('sed', 'cmp', 'sha256sum'):
                (applets / name).symlink_to(busybox)
            shells['busybox'] = ([busybox, 'sh'], str(applets))
        code = f'. {IDENTITY}; for directory; do saved "$directory/keys"; done'
        for name, (shell, path) in shells.items():
            with self.subTest(shell=name):
                result = subprocess.run([*shell, '-c', code, 'sh', *map(str, directories)], env={'PATH': path},
                                        capture_output=True, text=True, check=True)
                self.assertEqual(result.stderr, '')
                files = [Path(line) for line in result.stdout.splitlines()]
                self.assertEqual(len(files), len(expected))
                for file, content in zip(files, expected):
                    found = setup.wifi.unseal(file.read_bytes())[0] if file.exists() else None
                    self.assertEqual(found, content, file)

    def test_a_full_disk_keeps_the_old_content(self):
        path = self.write({'keys': self.OLD})
        with patch.object(setup.update, 'store', side_effect=OSError('no space')), self.assertRaises(OSError):
            setup.save(path, self.NEW)
        self.assertEqual(setup.wifi.read_saved(path), self.OLD)

    def test_a_changed_line_or_a_link_is_not_a_complete_file(self):
        path = self.write({'keys': self.OLD, 'keys.new': sealed(self.NEW).replace(b'rt-monitor', b'rt-monitoR')})
        self.assertEqual(setup.wifi.read_saved(path), self.OLD)
        path.with_name('keys.new').unlink()
        path.with_name('other').write_bytes(sealed(self.NEW))
        path.with_name('keys.new').symlink_to('other')
        self.assertEqual(setup.wifi.read_saved(path), self.OLD)


# These stand in for wpa_supplicant and udhcpc under the real surface-wifi. air.json lists the access points,
# and "associated" and "address" are what the kernel would know.
SUPPLICANT = '''#!{python}
import json, re, signal, socket, sys
from pathlib import Path
home = Path({home!r})
option = dict(zip(sys.argv[1::2], sys.argv[2::2]))
air = json.loads((home / 'air.json').read_text())
link = home / 'associated'
config = Path(option['-c']).read_text()
networks = [dict(re.findall(r'^ +(\\w+)=(.*)$', block, re.M)) for block in config.split('network=')[1:]]
state = {{'id': None}}
def stop(*_):
    link.unlink(missing_ok=True); Path(option['-g']).unlink(); sys.exit()
signal.signal(signal.SIGTERM, stop)
server = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
Path(option['-g']).unlink(missing_ok=True)
server.bind(option['-g'])
monitors = []
def event(text):
    for monitor in monitors:
        try: server.sendto(b'IFNAME=lo <3>' + text.encode(), monitor)
        except OSError: pass
def select(index):
    network = networks[index]
    ap = air.get(network.get('ssid'))
    state['id'] = None
    link.unlink(missing_ok=True)
    if ap is None:
        event('CTRL-EVENT-NETWORK-NOT-FOUND ')
    elif ap['psk'] != network.get('psk') or network.get('key_mgmt') != 'WPA-PSK':
        if ap.get('handshake'):
            event('WPA: 4-Way Handshake failed - pre-shared key may be incorrect')
        event(f'CTRL-EVENT-SSID-TEMP-DISABLED id={{index}} ssid="x" auth_failures=1 duration=10 reason=WRONG_KEY')
    else:
        state['id'] = index
        link.write_text(network['ssid'])
        event(f'CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:00:00 completed [id={{index}} id_str=]')
if networks:
    select(0)
while True:
    text, client = server.recvfrom(4096)
    text = text.decode()
    if text == 'ATTACH':
        monitors.append(client); server.sendto(b'OK\\n', client); continue
    prefix, _, text = text.partition(' ')
    word, *rest = text.split(' ', 3)
    reply, then = 'OK\\n', None
    if prefix != 'IFNAME=lo': reply = 'FAIL-NO-IFNAME-MATCH\\n'
    elif word == 'PING': reply = 'PONG\\n'
    elif word == 'DISCONNECT': link.unlink(missing_ok=True); state['id'] = None
    elif word == 'ADD_NETWORK': networks.append({{}}); reply = f'{{len(networks) - 1}}\\n'
    elif word == 'SET_NETWORK': networks[int(rest[0])][rest[1]] = rest[2]
    elif word == 'SELECT_NETWORK': then = lambda: select(int(rest[0]))
    elif word == 'SCAN': then = lambda: event('CTRL-EVENT-SCAN-RESULTS ')
    elif word == 'STATUS':
        reply = 'wpa_state=INACTIVE\\n' if state['id'] is None else (
            f"ssid={{bytes.fromhex(networks[state['id']]['ssid']).decode()}}\\nid={{state['id']}}\\nwpa_state=COMPLETED\\n")
    elif word == 'BSS':
        index = 0 if rest[0] == 'FIRST' else int(rest[0].removeprefix('NEXT-')) + 1
        found = json.loads((home / 'bss.json').read_text())[index:][:1]
        reply = ''.join(f'id={{index}}\\nlevel={{l}}\\nflags={{f}}\\nssid={{s}}\\n' for l, f, s in found)
    else: reply = 'UNKNOWN COMMAND\\n'
    server.sendto(reply.encode(), client)
    if then: then()
'''
DHCP = '''#!{python}
import json, os, signal, sys, time
from pathlib import Path
home = Path({home!r})
lease = home / 'address'
air = json.loads((home / 'air.json').read_text())
searching = True
def renew(*_):
    global searching; searching = True
def release(*_):
    global searching; searching = False; lease.unlink(missing_ok=True)
def stop(*_):
    release(); sys.exit()
signal.signal(signal.SIGUSR1, renew); signal.signal(signal.SIGUSR2, release); signal.signal(signal.SIGTERM, stop)
Path(sys.argv[sys.argv.index('-p') + 1]).write_text(f'{{os.getpid()}}\\n')
while True:
    if searching:
        try: address = air[(home / 'associated').read_text()].get('address')
        except OSError: address = None
        if address:
            searching = False
            (home / 'address.tmp').write_text(address); (home / 'address.tmp').rename(lease)
    time.sleep(0.02)
'''
WORKER = '''
import runpy, sys, threading
from pathlib import Path
script, home = sys.argv[1:]
home = Path(home)
class Fast(threading.Event):
    def wait(self, timeout=None):
        return super().wait(timeout and timeout / 10)
threading.Event = Fast
run = runpy.run_path(script)['run']
run.__globals__.update(RUNTIME=home / 'run', SOURCE=home / 'identity/wpa_supplicant.conf', DEVICE=home / 'device',
                       SETUP_LOCK=home / 'setup.lock', SUPPLICANT=str(home / 'bin/wpa_supplicant'),
                       DHCP=str(home / 'bin/udhcpc'))
run()
'''


def psk(ssid, passphrase):
    return hashlib.pbkdf2_hmac('sha1', passphrase.encode(), ssid.encode(), 4096, 32).hex()


class WifiTests(Temporary):
    def setUp(self):
        super().setUp()
        self.source = self.home / 'identity/wpa_supplicant.conf'
        (self.home / 'device').touch()
        (self.home / 'bin').mkdir()
        for name, text in (('wpa_supplicant', SUPPLICANT), ('udhcpc', DHCP), ('ip', '#!/bin/sh\n')):
            path = self.home / 'bin' / name
            path.write_text(text.format(python=sys.executable, home=str(self.home)))
            path.chmod(0o755)
        self.air = {'old': {'psk': psk('old', 'old password'), 'address': '192.168.1.5'},
                    'new': {'psk': psk('new', 'new password'), 'address': '10.0.0.7'},
                    'handshake': {'psk': psk('handshake', 'new password'), 'handshake': True},
                    'mute': {'psk': psk('mute', 'new password')}}
        (self.home / 'air.json').write_text(json.dumps({name.encode().hex(): ap for name, ap in self.air.items()}))

    def worker(self, configuration):
        if configuration is not None:
            self.source.write_text(configuration)
        process = subprocess.Popen([sys.executable, '-c', WORKER, str(SBIN / 'surface-wifi'), str(self.home)],
                                   env=os.environ | {'PATH': f"{self.home}/bin:{os.environ['PATH']}"},
                                   stdout=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.terminate)
        self.until(lambda: self.address() == '192.168.1.5' if configuration else (self.home / 'run/global').exists())

    def address(self):
        with contextlib.suppress(FileNotFoundError):
            return (self.home / 'address').read_text()

    def until(self, condition, timeout=10):
        deadline = time.monotonic() + timeout
        while not condition():
            self.assertLess(time.monotonic(), deadline, 'the expected state did not come')
            time.sleep(0.02)

    def join(self, ssid, passphrase='new password'):
        screen = Screen(self, self.home, 'join', fake_address=True, ASSOCIATE_S=2, ADDRESS_S=2)
        screen.ask({'ssid': ssid.encode().hex(), 'passphrase': passphrase})
        return screen

    def assert_old_network_returns(self):
        self.until(lambda: self.address() == '192.168.1.5')
        self.assertEqual((self.home / 'associated').read_text(), b'old'.hex())
        self.assertEqual(self.source.read_text(), provision.configuration('old', 'old password'))
        self.assertEqual([path.name for path in self.source.parent.iterdir()], ['wpa_supplicant.conf'])

    def test_a_join_saves_the_new_network_and_it_survives_a_restart(self):
        for before in (None, provision.configuration('old', 'old password')):
            with self.subTest(configured=before is not None):
                self.worker(before)
                screen = self.join('new')
                self.assertEqual(screen.next(), {'state': 'joining'})
                self.assertEqual(screen.next(), {'state': 'done', 'address': '10.0.0.7'})
                self.assertIsNone(screen.next())
                self.assertEqual(setup.wifi.read_saved(self.source).decode(),
                                 provision.configuration('new', 'new password'))
                time.sleep(0.5)  # Two rounds of the worker: it must keep the session.
                self.assertEqual(self.address(), '10.0.0.7')
                os.kill(int((self.home / 'run/udhcpc.pid').read_text()), signal.SIGTERM)
                self.until(lambda: self.address() is None)
                self.until(lambda: self.address() == '10.0.0.7')
                self.doCleanups()
                self.setUp()

    def test_each_failure_has_its_reason_and_brings_the_earlier_network_back(self):
        self.worker(provision.configuration('old', 'old password'))
        for ssid, passphrase, reason in (('new', 'wrong password', 'password'), ('handshake', 'wrong password', 'password'),
                                         ('old', 'wrong password', 'password'), ('absent', 'new password', 'not-found'),
                                         ('mute', 'new password', 'address')):
            with self.subTest(ssid=ssid):
                screen = self.join(ssid, passphrase)
                self.assertEqual(screen.next(), {'state': 'joining'})
                self.assertEqual(screen.next(), {'state': 'failed', 'reason': reason})
                self.assert_old_network_returns()

    def test_an_impossible_password_does_not_disturb_the_network(self):
        self.worker(provision.configuration('old', 'old password'))
        self.assertEqual(self.join('new', 'short').next(), {'state': 'failed', 'reason': 'password'})
        self.assertEqual(self.address(), '192.168.1.5')

    def test_a_failed_save_brings_the_earlier_network_back(self):
        self.worker(provision.configuration('old', 'old password'))
        with open(self.home / 'update.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            screen = self.join('new')
            self.assertEqual([screen.next(), screen.next()], [{'state': 'joining'}, {'state': 'failed', 'reason': 'save'}])
        self.assert_old_network_returns()

    def test_a_closed_screen_or_a_killed_join_brings_the_earlier_network_back(self):
        self.worker(provision.configuration('old', 'old password'))
        for end in (lambda process: process.stdin.close(), lambda process: process.stdout.close(),
                    lambda process: process.kill()):
            screen = self.join('mute')  # It never gets an address, so the join is still running.
            self.assertEqual(screen.next(), {'state': 'joining'})
            self.until(lambda: (self.home / 'associated').exists()
                       and (self.home / 'associated').read_text() == b'mute'.hex())
            self.assertEqual(self.join('new').next(), {'state': 'failed', 'reason': 'busy'})
            end(screen.process)
            screen.process.wait(timeout=5)
            self.assert_old_network_returns()

    def test_scan_works_without_a_saved_network(self):
        (self.home / 'bss.json').write_text(json.dumps([
            (-70, '[WPA2-PSK-CCMP][ESS]', 'home'), (-50, '[WPA2-PSK+SAE-CCMP][ESS]', 'home'), (-10, '[ESS]', 'home'),
            (-40, '[ESS]', 'cafe'), (-30, '[WPA2-SAE-CCMP][ESS]', 'wpa3'), (-60, '[WPA2-EAP-CCMP][ESS]', 'work'),
            (-65, '[WPA-PSK-TKIP][WPA2-PSK-CCMP+TKIP][ESS]', r'caf\xc3\xa9 \"\\x41 '), (-20, '[WPA2-PSK-CCMP][ESS]', ''),
            (-20, '[WPA2-PSK-CCMP][ESS]', r'\x00\x00')]))
        self.worker(None)
        found = Screen(self, self.home, 'scan').next()
        self.assertEqual([(bytes.fromhex(entry['ssid']).decode(), entry['signal'], entry['secure'], entry['supported'])
                          for entry in found],
                         [('wpa3', -30, True, False), ('cafe', -40, False, False), ('home', -50, True, True),
                          ('work', -60, True, False), ('café "\\x41 ', -65, True, True)])
        self.assertFalse(any(entry['current'] for entry in found))

    def test_scan_marks_the_current_network_also_with_a_configuration_without_a_control_socket(self):
        (self.home / 'bss.json').write_text(json.dumps([(-70, '[WPA2-PSK-CCMP][ESS]', 'old'),
                                                        (-50, '[WPA2-PSK-CCMP][ESS]', 'new')]))
        self.worker(provision.configuration('old', 'old password').partition('\n')[2])
        self.assertEqual([entry['current'] for entry in Screen(self, self.home, 'scan').next()], [False, True])


if __name__ == '__main__':
    unittest.main()
