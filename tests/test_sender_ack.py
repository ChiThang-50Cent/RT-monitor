import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

try:
    import gi  # noqa: F401
    HAVE_GI = True
except Exception:
    HAVE_GI = False


@unittest.skipUnless(HAVE_GI, 'PyGObject/GStreamer not available')
class SenderAckTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / 'surface-gud'))
        spec = importlib.util.spec_from_file_location(
            'display_sender', ROOT / 'surface-gud/display_sender.py')
        module = importlib.util.module_from_spec(spec)
        sys.modules['display_sender'] = module
        spec.loader.exec_module(module)
        self.sender = module

    def test_cursor_channel_reaches_the_same_host_as_the_video(self):
        command = self.sender.receiver_command('/checkout/device/ssh_config')
        connection = self.sender.Connection(command, threading.Event(), None)
        cursor = self.sender.CursorSender(connection, None, 'surface-cursor-1').command
        self.assertEqual(cursor[:3], ['ssh', '-F', '/checkout/device/ssh_config'])
        self.assertIn('ControlPath=none', cursor)
        self.assertEqual(cursor[-2], 'surface')
        self.assertEqual(cursor[-1], command[-1] + ' --cursor-channel surface-cursor-1')

    def test_address_to_probe_comes_from_the_ssh_config(self):
        with tempfile.TemporaryDirectory() as directory:
            stub = Path(directory) / 'ssh'
            stub.write_text('#!/bin/sh\n[ "$*" = "-T -F config -G surface" ] || exit 1\n'
                            'printf "user user\\nhostname 192.0.2.7\\nhostkeyalias surface\\n"\n')
            stub.chmod(0o755)
            with mock.patch.dict(os.environ, PATH=f'{directory}:{os.environ["PATH"]}'):
                self.assertEqual(self.sender.surface_address('config'), '192.0.2.7')

    def test_first_validated_ack_logged_once_per_connection(self):
        connection = self.sender.Connection([], threading.Event(), None)
        read_fd, write_fd = os.pipe()
        reader = os.fdopen(read_fd, 'rb', buffering=0)

        class FakeProcess:
            stdout = reader

            def poll(self):
                return None

        connection.process = FakeProcess()
        connection.ready = True
        connection.pending[0] = (time.monotonic(), None, 1000)
        lines = []
        with mock.patch.object(self.sender, 'log', lambda text: lines.append(text)):
            thread = threading.Thread(target=connection.acknowledgements)
            thread.start()
            os.write(write_fd, b'{"ack":0,"visible":true}\n')
            deadline = time.time() + 2
            while not lines and time.time() < deadline:
                time.sleep(0.01)
            connection.pending[1] = (time.monotonic(), None, 1000)
            os.write(write_fd, b'{"ack":1,"visible":true}\n')
            time.sleep(0.3)
            connection.done.set()
            thread.join(timeout=2)
        reader.close()
        os.close(write_fd)
        self.assertEqual(len(lines), 1)
        self.assertIn('first validated ACK: seq=0', lines[0])

    def test_still_image_settles_to_keepalive_and_a_new_capture_is_sent_at_once(self):
        Gst = self.sender.Gst
        Gst.init(None)
        caps = 'video/x-raw,format=NV12,width=64,height=64,framerate=30/1'
        capture = Gst.parse_launch(
            f'appsrc name=in is-live=true format=time caps="{caps}" ! appsink name=latest '
            'max-buffers=1 drop=true enable-last-sample=true emit-signals=true sync=false')
        capture.use_clock(Gst.SystemClock.obtain())
        encoder = Gst.parse_launch('appsrc name=raw format=time ! appsink name=out sync=false')
        for pipeline in (capture, encoder):
            pipeline.set_state(Gst.State.PLAYING)
            self.addCleanup(pipeline.set_state, Gst.State.NULL)

        def grab():
            capture.get_by_name('in').emit('push-buffer', Gst.Buffer.new_allocate(None, 64 * 64 * 3 // 2, None))

        connection = self.sender.Connection([], threading.Event(), None)
        connection.process = mock.Mock(poll=lambda: None)
        connection.capture, connection.encoder = capture, encoder
        sent = []

        class Inputs:
            def append(self, item):
                sent.append((time.monotonic(), item[0] is not None))
                connection.admitted = 0

        connection.inputs = Inputs()
        with mock.patch.multiple(self.sender, SETTLE_FRAMES=5, KEEPALIVE=1, log=mock.DEFAULT):
            grab()
            capture.get_state(Gst.SECOND)
            feeder = threading.Thread(target=connection.feed)
            feeder.start()
            time.sleep(0.8)
            settled = len(sent)
            grabbed = time.monotonic()
            grab()
            time.sleep(0.1)
            connection.done.set()
            feeder.join(timeout=2)
        self.assertEqual(connection.error, 'connection stopping')
        # One capture, its 5 repeats, then nothing until the keepalive.
        self.assertIn(settled, (5, 6))
        reaction = [at - grabbed for at, fresh in sent[settled:] if fresh]
        self.assertEqual(len(reaction), 1)
        self.assertLess(reaction[0], 0.02)


if __name__ == '__main__':
    unittest.main()
