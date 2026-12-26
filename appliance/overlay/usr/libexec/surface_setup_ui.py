"""Wi-Fi and pairing screens for surface-idle, without X calls.

A screen is a frozen state. Its view is a tuple of Text, Box and Button items, and each Button
carries the state it leads to (None leaves setup). SetupScreens runs the surface-setup child that
the current state needs.
"""
from dataclasses import dataclass, field, replace
import json
import math
import os
import string
import subprocess
import unicodedata

SETUP = '/usr/sbin/surface-setup'
WIDTH, HEIGHT = 1366, 768
GAP, BUTTON_H = 24, 80
UNTOUCHED_S = 180
PAIR_GRACE_S = 10  # surface-setup ends the window; this only covers its silence.
PAIR_TRIES = 5
MAX_LINE = 262144
PER_PAGE = 6
PASSWORD_MIN, PASSWORD_MAX = 8, 63
QUOTES = str.maketrans('\u2018\u2019\u201c\u201d\u2013\u2014', '\'\'""--')
BUSY = 'The Surface is busy. Wait a moment, then try again.'
JOIN_REASONS = {
    'password': 'The password was not accepted.',
    'not-found': 'The network was not found. Move closer to the router.',
    'address': 'The network did not give the Surface an address.',
    'save': 'The Surface could not save the network.',
    'busy': BUSY}
PAIR_REASONS = {
    'attempts': 'Too many wrong codes. Start again for a new code.',
    'no-wifi': 'The Surface has no Wi-Fi address. Set up Wi-Fi first.',
    'save': 'The Surface could not save the PC.',
    'busy': BUSY}


@dataclass(frozen=True)
class Text:
    text: str = field(repr=False)
    size: int
    rect: tuple
    align: str = 'center'
    dim: bool = False
    tail: bool = False  # Keep the end instead of the start when the text is too long.


@dataclass(frozen=True)
class Box:
    rect: tuple
    filled: bool = False
    dim: bool = False


@dataclass(frozen=True)
class Button:
    label: str
    action: object
    rect: tuple
    size: int = 40
    enabled: bool = True
    primary: bool = False


@dataclass(frozen=True)
class Network:
    ssid: bytes
    signal: int
    secure: bool
    supported: bool
    current: bool = False


@dataclass(frozen=True)
class Networks:
    found: tuple = None  # None while the scan runs.
    page: int = 0
    message: str = None


@dataclass(frozen=True)
class Password:
    networks: Networks
    network: Network
    text: str = field(default='', repr=False)
    layer: str = 'lower'
    shown: bool = False


@dataclass(frozen=True)
class Joining:
    entry: Password


@dataclass(frozen=True)
class Joined:
    network: Network
    address: str


@dataclass(frozen=True)
class JoinFailed:
    entry: Password
    message: str
    kept: bool = False  # The earlier network is known to be unchanged.


@dataclass(frozen=True)
class StartPairing:
    pass


@dataclass(frozen=True)
class Pairing:
    address: str
    code: str
    ends_at: float
    left: int = PAIR_TRIES


@dataclass(frozen=True)
class Paired:
    pass


@dataclass(frozen=True)
class PairFailed:
    message: str


@dataclass(frozen=True)
class Expired:
    """The pairing window ended; the idle screen returns at once."""


def child_verb(state):
    if isinstance(state, Networks):
        return 'scan' if state.found is None else None
    return {Joining: 'join', StartPairing: 'pair', Pairing: 'pair'}.get(type(state))


def text_of(value):
    if not isinstance(value, str):
        raise TypeError('expected text')
    return value


def receive(state, message, now):
    """Return the state after one decoded surface-setup line; raise if it does not fit."""
    if isinstance(state, Networks):
        return Networks(tuple(Network(bytes.fromhex(entry['ssid']), int(entry['signal']), entry['secure'] is True,
                                      entry['supported'] is True, entry.get('current') is True)
                              for entry in message))
    kind = message['state']
    if isinstance(state, Joining):
        if kind == 'joining':
            return state
        if kind == 'done':
            return Joined(state.entry.network, text_of(message['address']))
        if kind == 'failed':
            return JoinFailed(state.entry, JOIN_REASONS[message['reason']], kept=message['reason'] != 'save')
    elif kind == 'failed':
        return Expired() if message['reason'] == 'expired' else PairFailed(PAIR_REASONS[message['reason']])
    elif isinstance(state, StartPairing) and kind == 'waiting':
        return Pairing(text_of(message['address']), text_of(message['code']), now + int(message['seconds']))
    elif isinstance(state, Pairing) and kind == 'wrong':
        return replace(state, left=int(message['left']))
    elif isinstance(state, Pairing) and kind == 'done':
        return Paired()
    raise ValueError('unexpected surface-setup message')


def child_failed(state, message):
    if isinstance(state, Networks):
        return Networks((), message=message)
    if isinstance(state, Joining):
        return JoinFailed(state.entry, message)
    return PairFailed(message)


def display_name(ssid):
    """Show an SSID (any bytes) with the Latin-1 characters that the X fonts have."""
    shown = []
    for char in ssid.decode('utf-8', 'replace').translate(QUOTES):
        if ord(char) > 255:
            char = unicodedata.normalize('NFKD', char)[0]
        shown.append(char if ord(char) < 256 and char.isprintable() else '?')
    return ''.join(shown)


def button_rects(width, height, count):
    """Return (x, y, w, h) for count equal buttons along the bottom of the panel."""
    button_w = (width - GAP * (count + 1)) // count
    y = height - GAP - BUTTON_H
    return [(GAP + index * (button_w + GAP), y, button_w, BUTTON_H) for index in range(count)]


def button_at(rects, x, y):
    for index, (left, top, w, h) in enumerate(rects):
        if left <= x < left + w and top <= y < top + h:
            return index
    return None


def bottom_row(*buttons):
    """Place (label, action[, options]) along the bottom, from the left.

    With at least three places, Cancel is not under the Join key, so a double tap cannot reach it.
    """
    return [Button(label, action, rect, **(options[0] if options else {}))
            for (label, action, *options), rect in zip(buttons, button_rects(WIDTH, HEIGHT, max(3, len(buttons))))]


def line(text, y, size=40):
    return Text(text, size, (GAP, y, WIDTH - 2 * GAP, 48))


def message_view(lines, *buttons):
    return (*(line(text, 200 + 72 * index) for index, text in enumerate(lines)), *bottom_row(*buttons))


def networks_view(state, _):
    if state.found is None:
        return message_view(['Looking for Wi-Fi networks...'], ('Back', None))
    if not state.found:
        lines = [state.message] if state.message else ['No Wi-Fi network found.', 'Move closer to the router.']
        return message_view(lines, ('Back', None), ('Refresh', Networks()))
    pages = math.ceil(len(state.found) / PER_PAGE)
    items = [line('Choose a Wi-Fi network', 14),
             line(f'Page {state.page + 1} of {pages}', 58, 20)]
    first = state.page * PER_PAGE
    for index, network in enumerate(state.found[first:first + PER_PAGE]):
        y, dim = 108 + 90 * index, not network.supported
        items += [Button('', Password(state, network), (GAP, y, WIDTH - 2 * GAP, BUTTON_H), enabled=not dim),
                  Text(display_name(network.ssid), 40, (48, y, 820, BUTTON_H), 'left', dim)]
        note = 'Not supported' if dim else 'Connected' if network.current else ''
        if note:
            items.append(Text(note, 40, (880, y, 260, BUTTON_H), dim=dim))
        if network.secure:
            items += [Box((1174, y + 38, 28, 22), True, dim), Box((1180, y + 20, 15, 20), dim=dim)]
        bars = 1 + sum(network.signal >= level for level in (-78, -67, -55))
        items += [Box((1236 + 22 * bar, y + 50 - 10 * bar, 14, 12 + 10 * bar), bar < bars, dim) for bar in range(4)]
    return (*items, *bottom_row(
        ('Back', None), ('Refresh', Networks()),
        ('Previous', replace(state, page=state.page - 1), {'enabled': state.page > 0}),
        ('Next', replace(state, page=state.page + 1), {'enabled': state.page + 1 < pages})))


# (first column, keys) for each row, in twelfths of the panel width.
KEYS = {
    'lower': ((0, '1234567890'), (0.5, 'qwertyuiop'), (1, 'asdfghjkl'), (2, 'zxcvbnm')),
    'upper': ((0, '1234567890'), (0.5, 'QWERTYUIOP'), (1, 'ASDFGHJKL'), (2, 'ZXCVBNM')),
    'symbols': ((0, '1234567890'), (0, string.punctuation[:12]), (0, string.punctuation[12:24]),
                (2, string.punctuation[24:]))}


def key_rect(column, span, y, h=106):
    return (17 + int(111 * column), y, 111 * span - 8, h)


def password_view(state, _):
    count = len(state.text)
    room = count < PASSWORD_MAX
    items = [line(f'Password for {display_name(state.network.ssid)}', 10),
             Box(key_rect(0, 10, 64, BUTTON_H)),
             Text(state.text if state.shown else '*' * count, 40, (33, 64, 1070, BUTTON_H), 'left', tail=True),
             Button('Hide' if state.shown else 'Show', replace(state, shown=not state.shown),
                    key_rect(10, 2, 64, BUTTON_H)),
             Text(f'{count} characters. A Wi-Fi password has {PASSWORD_MIN} to {PASSWORD_MAX}.', 20,
                  (GAP, 150, WIDTH - 2 * GAP, 30))]
    rows = [186 + 116 * row for row in range(5)]
    for (first, keys), y in zip(KEYS[state.layer], rows):
        items += [Button(key, replace(state, text=state.text + key), key_rect(first + index, 1, y), enabled=room)
                  for index, key in enumerate(keys)]
    items.append(Button('Delete', replace(state, text=state.text[:-1]), key_rect(10, 2, rows[0]),
                        enabled=count > 0))
    if state.layer != 'symbols':
        upper = state.layer == 'upper'
        items.append(Button('Shift', replace(state, layer='lower' if upper else 'upper'), key_rect(0, 2, rows[3]),
                            primary=upper))
    items += [Button('abc' if state.layer == 'symbols' else '#+=',
                     replace(state, layer='lower' if state.layer == 'symbols' else 'symbols'),
                     key_rect(0, 2, rows[4])),
              Button('Space', replace(state, text=state.text + ' '), key_rect(2, 6, rows[4]), enabled=room),
              Button('Cancel', state.networks, key_rect(8, 2, rows[4])),
              Button('Join', Joining(state), key_rect(10, 2, rows[4]), enabled=count >= PASSWORD_MIN,
                     primary=count >= PASSWORD_MIN)]
    return tuple(items)


def joining_view(state, _):
    return message_view([f'Joining {display_name(state.entry.network.ssid)}...', 'This can take up to two minutes.'],
                        ('Cancel', state.entry))


def joined_view(state, _):
    return message_view([f'Connected to {display_name(state.network.ssid)}.',
                         f'The Surface has the address {state.address}.',
                         'To use the Surface from a new PC, tap Pair a PC.'],
                        ('Done', None), ('Pair a PC', StartPairing(), {'primary': True}))


def join_failed_view(state, _):
    return message_view([f'Could not join {display_name(state.entry.network.ssid)}.', state.message,
                         *(['The earlier Wi-Fi settings did not change.'] if state.kept else [])],
                        ('Close', None), ('Other networks', Networks()),
                        ('Try again', state.entry, {'primary': True}))


def start_pairing_view(state, _):
    return message_view(['Preparing a code...'], ('Cancel', None))


def pairing_view(state, seconds):
    return (line('On the PC, run', 14), line('./surface setup', 72, 60), line('and type this address and code:', 134),
            line('Address', 200, 20), Text(state.address, 60, (GAP, 236, WIDTH - 2 * GAP, 72)),
            line('Code', 330, 20), Text(state.code, 120, (GAP, 370, WIDTH - 2 * GAP, 130)),
            Text(f'Time left: {seconds // 60}:{seconds % 60:02}', 40, (GAP, 556, 647, 60)),
            Text(f'Tries left: {state.left}', 40, (695, 556, 647, 60)),
            *bottom_row(('Cancel', None)))


def paired_view(state, _):
    return message_view(['The PC is paired.', 'Continue on the PC.'], ('Done', None))


def pair_failed_view(state, _):
    return message_view(['The PC was not paired.', state.message],
                        ('Close', None), ('Wi-Fi', Networks()), ('Try again', StartPairing(), {'primary': True}))


VIEWS = {Networks: networks_view, Password: password_view, Joining: joining_view, Joined: joined_view,
         JoinFailed: join_failed_view, StartPairing: start_pairing_view, Pairing: pairing_view,
         Paired: paired_view, PairFailed: pair_failed_view}


class Child:
    """One surface-setup process; it ends itself when its stdin closes."""

    def __init__(self, verb, start):
        self.verb = verb
        self.process = start(verb)
        self.buffer = b''
        os.set_blocking(self.process.stdout.fileno(), False)

    def send(self, request):
        try:
            self.process.stdin.write(json.dumps(request).encode() + b'\n')
        except BrokenPipeError:
            pass  # It has already exited; the next read reports that.

    def read(self):
        """Return (complete lines, whether the output ended) without blocking."""
        try:
            chunk = os.read(self.process.stdout.fileno(), 65536)
        except BlockingIOError:
            return [], False
        *lines, self.buffer = (self.buffer + chunk).split(b'\n')
        if len(self.buffer) > MAX_LINE:
            raise ValueError('surface-setup line is too long')
        return lines, not chunk

    def reaped(self):
        """Discard late output, so that the child can finish; return True once it is gone."""
        try:
            os.read(self.process.stdout.fileno(), 65536)
        except BlockingIOError:
            pass
        if self.process.poll() is None:
            return False
        self.process.stdout.close()
        return True


def start_child(verb):
    return subprocess.Popen(['doas', '-n', SETUP, verb], bufsize=0, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


class SetupScreens:
    def __init__(self, start=start_child, on_close=lambda: None):
        self.start = start
        self.on_close = on_close
        self.state = None
        self.notice = None  # Shown on the idle screen after setup closed by itself.
        self.child = None
        self.retired = []
        self.touched = 0
        self.drawn = (None, None, None)  # state, seconds, view

    def open(self, state, now):
        self.notice = None
        self.enter(state, now)

    def enter(self, state, now):
        if state is None or isinstance(state, Expired):
            self.close('Pairing ended because the time ran out.' if state else None)
            return
        if self.child is not None and self.child.verb != child_verb(state):
            self.retire()
        self.state, self.touched = state, now

    def close(self, notice=None):
        """Leave setup; every way out comes through here and runs on_close once."""
        if self.state is None:
            return
        self.state, self.drawn, self.notice = None, (None, None, None), notice
        try:
            self.retire()
        finally:
            self.on_close()

    def retire(self):
        if self.child is not None:
            child, self.child = self.child, None
            self.retired.append(child)
            child.process.stdin.close()

    def view(self, now):
        """Return the current items; the same object as long as nothing changed."""
        state, seconds = self.state, None
        if isinstance(state, Pairing):
            seconds = max(0, math.ceil(state.ends_at - now))
        if self.drawn[0] is not state or self.drawn[1] != seconds:
            self.drawn = (state, seconds, VIEWS[type(state)](state, seconds))
        return self.drawn[2]

    def tap(self, x, y, now):
        """Act on a tap given as fractions of the panel size."""
        self.touched = now
        buttons = [item for item in self.view(now) if isinstance(item, Button)]
        index = button_at([button.rect for button in buttons], x * WIDTH, y * HEIGHT)
        if index is not None and buttons[index].enabled:
            self.enter(buttons[index].action, now)

    def poll(self, now):
        self.retired = [child for child in self.retired if not child.reaped()]
        if self.state is None:
            return
        self.poll_child(now)
        if isinstance(self.state, Pairing):
            if now >= self.state.ends_at + PAIR_GRACE_S:
                self.enter(Expired(), now)
        elif now >= self.touched + UNTOUCHED_S:
            self.close()

    def poll_child(self, now):
        verb = child_verb(self.state)
        if verb is None:
            return
        if self.child is None:
            # A retired child may still hold the port or restore the network. A scan holds nothing, but it
            # ignores stdin and can take 30 seconds, so only another scan waits for it.
            if any(child.verb != 'scan' or verb == 'scan' for child in self.retired):
                return
            try:
                self.child = Child(verb, self.start)
            except OSError:
                self.enter(child_failed(self.state, 'The Surface could not start its setup program.'), now)
                return
            if verb == 'join':
                entry = self.state.entry
                self.child.send({'ssid': entry.network.ssid.hex(), 'passphrase': entry.text})
        try:
            lines, ended = self.child.read()
            for text in lines:
                state = receive(self.state, json.loads(text), now)
                if state is not self.state:
                    self.enter(state, now)
                if self.child is None:
                    return
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            self.enter(child_failed(self.state, 'The setup program gave an unreadable answer.'), now)
            return
        if ended:
            self.enter(child_failed(self.state, 'The setup program stopped too early.'), now)
