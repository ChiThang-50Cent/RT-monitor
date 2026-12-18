import importlib.machinery
import importlib.util
from pathlib import Path
import subprocess
import sys
import json
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_harness():
    loader = importlib.machinery.SourceFileLoader('boot_timing', str(ROOT / 'lab/boot-timing.py'))
    spec = importlib.util.spec_from_loader('boot_timing', loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules['boot_timing'] = module
    loader.exec_module(module)
    return module


timing = load_harness()


class AnchorAndSampleTests(unittest.TestCase):
    def test_anchor_parses_uptime_and_boot_id(self):
        parsed = timing.parse_anchor('42.50 99.00\n---\n8f9e-boot-id\n')
        self.assertEqual(parsed['uptime'], 42.5)
        self.assertEqual(parsed['boot_id'], '8f9e-boot-id')

    def test_anchor_rejects_missing_uptime(self):
        self.assertIsNone(timing.parse_anchor('not-a-number\n---\nid\n')['uptime'])

    def test_sample_parses_release_processes_and_xorg(self):
        text = (
            'appliance.release=406ba1402f888dcd70fff83c\n---\n'
            '934 sshd 1547 sshd: /usr/sbin/sshd\n'
            '955 Xorg 1557 /usr/libexec/Xorg :0 -seat seat0\n'
            '1000 python3 1842 /usr/bin/python3 /home/user/display_receiver.py\n'
            '---\nX-OK\n')
        parsed = timing.parse_sample(text)
        self.assertEqual(parsed['release'], 'appliance.release=406ba1402f888dcd70fff83c')
        self.assertTrue(parsed['x_ok'])
        self.assertEqual([p['comm'] for p in parsed['processes']], ['sshd', 'Xorg', 'python3'])
        self.assertEqual(parsed['processes'][2]['starttime'], 1842)


class SummarizeTests(unittest.TestCase):
    def event(self, name, mono, **detail):
        return {'event': name, 'mono': mono, 'wall': mono + 1_700_000_000, **detail}

    def meta(self, **extra):
        base = {'press_mono': 100.0, 'press_wall': 1_700_000_000.0,
                'auth_uptime': 40.0, 'boot_id': 'new', 'previous_boot_id': 'old',
                'release': 'appliance.release=abc', 'expected_release': 'abc',
                'host_boot_id': 'host-a', 'host_boot_id_after': 'host-a'}
        base.update(extra)
        return base

    def test_consistent_timeline(self):
        events = [
            self.event('press', 100.0),
            self.event('carrier-up', 106.0),
            self.event('tcp-refused', 117.0),
            self.event('tcp-open', 120.5),
            self.event('ssh-auth', 121.0, midpoint=120.5, rtt=0.2, uptime=15.5),
            self.event('xorg-ready', 122.0),
            self.event('receiver-seen', 123.0),
            self.event('first-batch', 128.4),
            self.event('first-validated-ack', 128.1),
        ]
        summary = timing.summarize(events, self.meta())
        self.assertAlmostEqual(summary['kernel_entry_mono'], 105.0)
        self.assertAlmostEqual(summary['pre_kernel_s'], 5.0)
        self.assertEqual(summary['anchor_uncertainty_ms'], 100)
        self.assertEqual(summary['pre_kernel_uncertainty_ms'], 600)
        self.assertAlmostEqual(summary['kernel_to_tcp_open_s'], 15.5)
        self.assertAlmostEqual(summary['kernel_to_first_batch_s'], 23.4)
        self.assertAlmostEqual(summary['kernel_to_visible_ack_s'], 23.1)
        self.assertTrue(summary['valid'])
        self.assertEqual(summary['invalid_reasons'], [])
        self.assertIsNone(summary['notes'] or None)

    def test_anchor_uses_midpoint_not_event_time(self):
        events = [self.event('press', 100.0),
                  self.event('ssh-auth', 145.4, midpoint=145.0, rtt=0.2, uptime=40.0)]
        summary = timing.summarize(events, self.meta())
        self.assertAlmostEqual(summary['kernel_entry_mono'], 105.0)
        self.assertAlmostEqual(summary['pre_kernel_s'], 5.0)

    def test_journal_event_uses_its_own_time(self):
        events = [self.event('press', 100.0),
                  self.event('ssh-auth', 145.0, midpoint=145.0, rtt=0.1, uptime=40.0),
                  self.event('first-batch', 131.3)]
        summary = timing.summarize(events, self.meta())
        self.assertAlmostEqual(summary['kernel_to_first_batch_s'], 26.3)
        self.assertAlmostEqual(summary['first_frame_estimate_s'], 22.967, delta=0.001)

    def test_same_boot_id_is_invalid(self):
        summary = timing.summarize([self.event('press', 100.0)],
                                   self.meta(previous_boot_id='new'))
        self.assertFalse(summary['valid'])
        self.assertIn('boot id unchanged', summary['invalid_reasons'])

    def test_release_mismatch_is_invalid(self):
        events = [self.event('press', 100.0),
                  self.event('ssh-auth', 145.0, midpoint=145.0, rtt=0.1, uptime=40.0)]
        summary = timing.summarize(events, self.meta(release='appliance.release=other'))
        self.assertFalse(summary['valid'])
        self.assertIn('release mismatch', summary['invalid_reasons'])

    def test_host_boot_id_change_is_invalid(self):
        summary = timing.summarize([self.event('press', 100.0)],
                                   self.meta(host_boot_id_after='host-b'))
        self.assertFalse(summary['valid'])
        self.assertIn('host boot id changed', summary['invalid_reasons'])

    def test_boundary_order_violation_is_invalid(self):
        events = [self.event('press', 100.0),
                  self.event('carrier-up', 106.0),
                  self.event('ssh-auth', 145.0, midpoint=105.0, rtt=0.1, uptime=40.0)]
        summary = timing.summarize(events, self.meta())
        self.assertFalse(summary['valid'])
        self.assertIn('boundary order', summary['invalid_reasons'])

    def test_incomplete_timeline_is_reported(self):
        summary = timing.summarize([self.event('press', 100.0)], {'press_mono': 100.0})
        self.assertIsNone(summary['kernel_entry_mono'])
        self.assertFalse(summary['valid'])
        self.assertTrue(any('incomplete' in note for note in summary['notes']))

    def test_anchor_before_press_is_flagged(self):
        events = [self.event('press', 200.0),
                  self.event('ssh-auth', 230.0, midpoint=230.0, rtt=0.1, uptime=40.0)]
        summary = timing.summarize(events, self.meta(press_mono=200.0, press_wall=200.0))
        self.assertAlmostEqual(summary['pre_kernel_s'], -10.0)
        self.assertFalse(summary['valid'])
        self.assertIn('anchor precedes press', summary['invalid_reasons'])


class OutputTests(unittest.TestCase):
    def test_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'run.ndjson'
            path.write_text('x')
            with self.assertRaises(ValueError):
                timing.resolve_out(path, force=False)
            self.assertEqual(timing.resolve_out(path, force=True), path)

    def test_default_name_is_unique(self):
        first = timing.resolve_out(None, force=False)
        second = timing.resolve_out(None, force=False)
        self.assertNotEqual(first, second)


class RecorderJournalTests(unittest.TestCase):
    def test_add_journal_maps_wall_to_monotonic(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = timing.Recorder(Path(directory) / 'events.ndjson')
            recorder.press_mono = 50.0
            recorder.press_wall = 1_700_000_000.0
            event = recorder.add_journal('first-batch', 1_700_000_005.0, line='x')
            self.assertAlmostEqual(event['mono'], 55.0)
            self.assertAlmostEqual(event['journal_wall'], 1_700_000_005.0)


class JournalFilterTests(unittest.TestCase):
    def test_filters_foreign_boot_missing_boot_and_out_of_window(self):
        records = [
            {'__MONOTONIC_TIMESTAMP': '150000000', '__REALTIME_TIMESTAMP': '1700000150000000',
             '_BOOT_ID': 'boot-a', 'MESSAGE': 'kept'},
            {'__MONOTONIC_TIMESTAMP': '151000000', '__REALTIME_TIMESTAMP': '1700000151000000',
             '_BOOT_ID': 'boot-b', 'MESSAGE': 'foreign boot'},
            {'__MONOTONIC_TIMESTAMP': '152000000', '__REALTIME_TIMESTAMP': '1700000152000000',
             'MESSAGE': 'no boot id'},
            {'__MONOTONIC_TIMESTAMP': '50000000', '__REALTIME_TIMESTAMP': '1700000050000000',
             '_BOOT_ID': 'boot-a', 'MESSAGE': 'before press'},
        ]
        output = '\n'.join(json.dumps(record) for record in records)
        fake = subprocess.CompletedProcess([], 0, stdout=output, stderr='')
        with mock.patch.object(timing.subprocess, 'run', return_value=fake):
            events = timing.journal_events(1000, boot_id='boot-a', press_mono=100.0)
        self.assertEqual([event['message'] for event in events], ['kept'])


class HarnessCliTests(unittest.TestCase):
    def test_help_exits_zero(self):
        result = subprocess.run([sys.executable, str(ROOT / 'lab/boot-timing.py'), '--help'],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0)
        self.assertIn('cold-boot timing', result.stdout)


if __name__ == '__main__':
    unittest.main()
