import json
from pathlib import Path
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'appliance/overlay/usr/libexec'))
import surface_setup_ui as ui  # noqa: E402

HOME = {'ssid': b'Home'.hex(), 'signal': -50, 'secure': True, 'supported': True, 'current': True}
CAFE = {'ssid': 'Caf\u00e9'.encode().hex(), 'signal': -70, 'secure': True, 'supported': True}
OPEN = {'ssid': b'Guest'.hex(), 'signal': -80, 'secure': False, 'supported': False}
WAITING = {'state': 'waiting', 'address': '192.168.1.165', 'code': 'ABCD-2345', 'seconds': 300}


def says(*messages, then=''):
    """A child program that prints JSON lines."""
    return 'import sys\n' + ''.join(f'print({json.dumps(message)!r}, flush=True)\n' for message in messages) + then


HOLD = 'sys.stdin.read()\n'


class Screens(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.closed = 0
        self.programs = {'scan': says([HOME, CAFE, OPEN])}
        self.processes = []
        self.setup = ui.SetupScreens(self.start, self.on_close)
        self.addCleanup(self.finish)

    def on_close(self):
        self.closed += 1

    def finish(self):
        self.setup.close()
        self.until(lambda: not self.setup.retired)

    def start(self, verb):
        process = subprocess.Popen([sys.executable, '-c', self.programs[verb]], bufsize=0,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.processes.append(process)
        return process

    def until(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, self.texts() if self.setup.state else 'closed')
            self.setup.poll(self.now)
            time.sleep(.002)

    def view(self):
        return self.setup.view(self.now)

    def texts(self):
        return [item.text for item in self.view() if isinstance(item, ui.Text)]

    def shows(self, part):
        return self.setup.state is not None and any(part in text for text in self.texts())

    def wait_for(self, part):
        self.until(lambda: self.shows(part))

    def button(self, label):
        return next(item for item in self.view() if isinstance(item, ui.Button) and item.label == label)

    def tap_rect(self, rect):
        x, y, w, h = rect
        self.setup.tap((x + w / 2) / ui.WIDTH, (y + h / 2) / ui.HEIGHT, self.now)

    def tap(self, *labels):
        for label in labels:
            self.tap_rect(self.button(label).rect)

    def tap_text(self, text):
        self.tap_rect(next(item for item in self.view() if isinstance(item, ui.Text) and item.text == text).rect)

    def open_keyboard(self, name='Caf\u00e9'):
        self.setup.open(ui.Networks(), self.now)
        self.wait_for(name)
        self.tap_text(name)


class NetworkListBehavior(Screens):
    def test_list_marks_the_current_network_and_ignores_unsupported_ones(self):
        self.setup.open(ui.Networks(), self.now)
        self.assertTrue(self.shows('Looking for'))
        self.wait_for('Home')
        self.assertEqual(self.texts().count('Connected'), 1)
        self.assertEqual(self.texts().count('Not supported'), 1)
        self.tap_text('Guest')
        self.assertTrue(self.shows('Guest'))
        self.tap_text('Home')
        self.assertTrue(self.shows('Password for Home'))

    def test_every_network_is_reachable_by_pages(self):
        names = [f'net-{index}' for index in range(14)]
        self.programs['scan'] = says([dict(HOME, ssid=name.encode().hex()) for name in names])
        self.setup.open(ui.Networks(), self.now)
        self.wait_for('Page 1 of 3')
        self.tap('Previous')
        seen = [text for text in self.texts() if text in names]
        for _ in range(2):
            self.tap('Next')
            seen += [text for text in self.texts() if text in names]
        self.assertEqual(seen, names)
        self.tap('Next')
        self.assertTrue(self.shows('Page 3 of 3'))

    def test_refresh_scans_again(self):
        self.setup.open(ui.Networks(), self.now)
        self.wait_for('Home')
        self.programs['scan'] = says([CAFE])
        self.tap('Refresh')
        self.wait_for('Caf\u00e9')
        self.assertFalse(self.shows('Home'))

    def test_bad_children_become_a_message_and_refresh_recovers(self):
        for program in ('print("hello")', 'print("[" * 100000)', 'print("[{}]")', 'print("[7]")', 'print(7)',
                        'raise SystemExit(1)', says([dict(HOME, ssid='zz')]), 'print("x" * 300000, end="")'):
            with self.subTest(program=program[:40]):
                self.programs['scan'] = program + '\n'
                self.setup.open(ui.Networks(), self.now)
                self.wait_for('setup program')
                self.programs['scan'] = says([HOME])
                self.tap('Refresh')
                self.wait_for('Home')

    def test_program_that_cannot_start_becomes_a_message(self):
        def fail(verb):
            raise FileNotFoundError('doas')
        self.setup = ui.SetupScreens(fail, self.on_close)
        self.setup.open(ui.Networks(), self.now)
        self.wait_for('could not start')

    def test_any_ssid_bytes_have_a_name_the_font_can_draw(self):
        for ssid, name in ((b'plain', 'plain'), ('Caf\u00e9'.encode(), 'Caf\u00e9'), ('Ann\u2019s'.encode(), "Ann's"),
                           ('Ho\u0161ek'.encode(), 'Hosek'), ('\u5bb6'.encode(), '?'), (b'a\xffb', 'a?b'),
                           (b'a\x00\nb', 'a??b')):
            self.assertEqual(ui.display_name(ssid), name)
        for byte in range(256):
            ui.display_name(bytes([byte])).encode('latin-1')


class KeyboardBehavior(Screens):
    def typed(self):
        if any(item.label == 'Show' for item in self.view() if isinstance(item, ui.Button)):
            self.tap('Show')
        return next(item.text for item in self.view() if isinstance(item, ui.Text) and item.tail)

    def test_every_printable_ascii_character_can_be_typed(self):
        self.open_keyboard()
        typed = set()
        for layer in ((), ('Shift',), ('#+=',)):
            self.tap(*layer)
            for item in self.view():
                if isinstance(item, ui.Button) and (len(item.label) == 1 or item.label == 'Space'):
                    self.tap_rect(item.rect)
                    typed.add(self.typed()[-1])
                    self.tap('Delete')
        self.assertEqual(typed, {chr(code) for code in range(32, 127)})

    def test_password_is_hidden_until_asked_and_delete_removes_one(self):
        self.open_keyboard()
        self.tap('a', 'Shift', 'B', '1')
        self.assertTrue(self.shows('***'))
        self.assertFalse(self.shows('aB1'))
        self.tap('Show')
        self.assertTrue(self.shows('aB1'))
        self.tap('Delete', 'Hide')
        self.assertTrue(self.shows('**'))
        self.assertFalse(self.shows('aB'))

    def test_join_needs_8_to_63_characters(self):
        self.open_keyboard()
        self.tap(*'1234567')
        self.assertFalse(self.button('Join').enabled)
        self.tap('Join')
        self.assertTrue(self.shows('Password for'))
        self.tap('8')
        self.assertTrue(self.button('Join').enabled)
        self.tap(*'9' * 60)
        self.assertEqual(self.typed(), '12345678' + '9' * 55)
        self.assertTrue(self.button('Join').enabled)

    def test_password_never_appears_in_a_state_repr(self):
        self.open_keyboard()
        self.tap(*'12345678')
        self.assertNotIn('12345678', repr(self.setup.state))
        self.assertNotIn('12345678', repr(ui.JoinFailed(self.setup.state, 'x')))


class JoinBehavior(Screens):
    def join(self, *messages, then=HOLD):
        self.programs['join'] = says({'state': 'joining'}, then='request = sys.stdin.readline()\n'
                                     + says(*messages, then=then))
        self.open_keyboard()
        self.tap(*'pass', 'Space', *'1234', 'Join')

    def test_join_sends_the_exact_network_and_password(self):
        reply = "import json; print(json.dumps({'state': 'done', 'address': request.strip()}), flush=True)\n"
        self.join(then=reply + HOLD)
        self.assertTrue(self.shows('Joining Caf\u00e9'))
        self.wait_for('Connected to Caf\u00e9')
        request = next(text for text in self.texts() if 'address' in text)
        request = json.loads(request[request.index('{'):request.rindex('}') + 1])
        self.assertEqual(request, {'ssid': CAFE['ssid'], 'passphrase': 'pass 1234'})

    def test_each_failure_is_explained_and_retry_keeps_the_password(self):
        for reason, text in (('password', 'password was not accepted'), ('not-found', 'not found'),
                             ('address', 'did not give'), ('save', 'could not save'), ('busy', 'busy')):
            with self.subTest(reason=reason):
                self.join({'state': 'failed', 'reason': reason})
                self.wait_for(text)
                self.assertEqual(self.shows('earlier Wi-Fi settings did not change'), reason != 'save')
                self.tap('Try again', 'Show')
                self.assertTrue(self.shows('pass 1234'))

    def test_child_that_dies_while_joining_makes_no_claim_about_the_saved_network(self):
        self.join(then='')
        self.wait_for('stopped too early')
        self.assertFalse(self.shows('did not change'))

    def test_double_tap_on_join_does_not_cancel_it(self):
        self.programs['join'] = says({'state': 'joining'}, then=HOLD)
        self.open_keyboard()
        self.tap(*'12345678')
        rect = self.button('Join').rect
        self.tap_rect(rect)
        self.tap_rect(rect)
        self.assertTrue(self.shows('Joining'))

    def test_next_child_waits_until_the_cancelled_one_has_exited(self):
        self.programs['join'] = says({'state': 'joining'}, then=HOLD + 'import time; time.sleep(.2)\n')
        self.open_keyboard()
        self.tap(*'12345678', 'Join')
        self.until(lambda: len(self.processes) == 2)
        self.tap('Cancel', 'Cancel', 'Refresh')
        self.until(lambda: len(self.processes) == 3)
        self.assertEqual(self.processes[1].returncode, 0)
        self.wait_for('Home')


class AbandonedScanBehavior(Screens):
    def test_abandoned_scan_delays_only_another_scan(self):
        self.programs['scan'] = 'import time; time.sleep(1)\n'
        self.programs['pair'] = says(WAITING, then=HOLD)
        self.setup.open(ui.Networks(), self.now)
        self.until(lambda: len(self.processes) == 1)
        self.tap('Back')
        self.setup.open(ui.StartPairing(), self.now)
        self.wait_for('ABCD-2345')
        self.assertIsNone(self.processes[0].poll())
        self.tap('Cancel')
        self.setup.open(ui.Networks(), self.now)
        self.until(lambda: len(self.processes) == 3)
        self.assertIsNotNone(self.processes[0].returncode)


class PairBehavior(Screens):
    def pair(self, *messages, then=HOLD):
        self.programs['pair'] = says(*messages, then=then)
        self.setup.open(ui.StartPairing(), self.now)

    def test_waiting_shows_what_the_owner_types_on_the_pc(self):
        self.pair(WAITING, {'state': 'wrong', 'left': 4})
        self.wait_for('Tries left: 4')
        for text in ('./surface setup', '192.168.1.165', 'ABCD-2345', 'Time left: 5:00'):
            self.assertTrue(self.shows(text), text)
        self.now += 61
        self.assertTrue(self.shows('Time left: 3:59'))

    def test_success_and_failures(self):
        for message, text in (({'state': 'done'}, 'is paired'),
                              ({'state': 'failed', 'reason': 'attempts'}, 'Too many wrong codes'),
                              ({'state': 'failed', 'reason': 'no-wifi'}, 'no Wi-Fi address'),
                              ({'state': 'failed', 'reason': 'save'}, 'could not save')):
            with self.subTest(text=text):
                self.pair(WAITING, message)
                self.wait_for(text)

    def test_expired_window_returns_to_idle_with_a_notice(self):
        self.pair(WAITING, {'state': 'failed', 'reason': 'expired'})
        self.until(lambda: self.closed == 1)
        self.assertIsNone(self.setup.state)
        self.assertIn('time ran out', self.setup.notice)

    def test_pairing_outlasts_the_idle_limit_but_not_its_window(self):
        self.pair(WAITING)
        self.wait_for('ABCD-2345')
        self.now += 299
        self.setup.poll(self.now)
        self.assertEqual(self.closed, 0)
        self.now += 12
        self.setup.poll(self.now)
        self.assertEqual(self.closed, 1)

    def test_cancel_closes_stdin_and_reaps_the_child(self):
        self.pair(WAITING)
        self.wait_for('ABCD-2345')
        self.tap('Cancel')
        self.assertEqual(self.closed, 1)
        self.until(lambda: self.processes[0].returncode is not None)
        self.assertEqual(self.processes[0].returncode, 0)

    def test_silent_child_does_not_block_polling(self):
        self.pair(then='import time; print(\'{"state":\', end="", flush=True); sys.stdin.read()\n')
        started = time.monotonic()
        for _ in range(20):
            self.setup.poll(self.now)
        self.assertLess(time.monotonic() - started, 1)
        self.assertTrue(self.shows('Preparing'))


class ScreenBehavior(Screens):
    def test_three_minutes_without_a_tap_close_the_screen_once(self):
        self.open_keyboard()
        self.now += 179
        self.tap_rect((0, 0, 2, 2))
        self.now += 179
        self.setup.poll(self.now)
        self.assertEqual(self.closed, 0)
        self.now += 1
        self.setup.poll(self.now)
        self.setup.close()
        self.assertEqual(self.closed, 1)

    def test_view_is_rebuilt_only_after_a_change(self):
        self.open_keyboard()
        view = self.view()
        self.now += 5
        self.assertIs(self.view(), view)
        self.tap('a')
        self.assertIsNot(self.view(), view)

    def test_buttons_are_large_apart_and_inside_the_panel(self):
        networks = ui.Networks(tuple(ui.Network(b'n%d' % index, -60, True, True) for index in range(13)))
        entry = ui.Password(networks, networks.found[0], 'x' * 20)
        states = (ui.Networks(), networks, entry, ui.replace(entry, layer='upper'), ui.replace(entry, layer='symbols'),
                  ui.Joining(entry), ui.JoinFailed(entry, 'x'), ui.Joined(networks.found[0], 'x'),
                  ui.StartPairing(), ui.Pairing('x', 'x', 0), ui.Paired(), ui.PairFailed('x'))
        for state in states:
            rects = [item.rect for item in ui.VIEWS[type(state)](state, 0) if isinstance(item, ui.Button)]
            for index, (x, y, w, h) in enumerate(rects):
                self.assertGreaterEqual(min(w, h), 80)
                self.assertTrue(x >= 0 and y >= 0 and x + w <= 1366 and y + h <= 768)
                for x2, y2, w2, h2 in rects[index + 1:]:
                    self.assertTrue(x + w <= x2 or x2 + w2 <= x or y + h <= y2 or y2 + h2 <= y)


if __name__ == '__main__':
    unittest.main()
