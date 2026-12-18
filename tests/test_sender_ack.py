import importlib.util
import os
from pathlib import Path
import sys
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

    def test_first_validated_ack_logged_once_per_connection(self):
        connection = self.sender.Connection(None, [], threading.Event(), None)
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


if __name__ == '__main__':
    unittest.main()
