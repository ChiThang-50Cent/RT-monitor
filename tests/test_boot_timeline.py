import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RID = 'aabbccddeeff001122334455'
HOST_BOOT = 'host-boot-1'


def load_timeline():
    loader = importlib.machinery.SourceFileLoader('boot_timeline', str(ROOT / 'lab/boot-timeline.py'))
    spec = importlib.util.spec_from_loader('boot_timeline', loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules['boot_timeline'] = module
    loader.exec_module(module)
    return module


timeline = load_timeline()

DMESG = """\
[    0.000000] Booting Linux
[    1.000000] SF009 op=initramfs phase=point
[    1.010000] SF009 op=modules phase=begin
[    1.250000] SF009 op=modules phase=end count=3
[    1.260000] SF009 op=uuid phase=begin
[    1.300000] SF009 op=uuid phase=end attempts=0
[    1.310000] SF009 op=boot_mount phase=begin
[    1.320000] SF009 op=boot_mount phase=end
[    1.330000] SF009 op=release_parse phase=begin
[    1.340000] SF009 op=release_parse phase=end
[    1.350000] SF009 op=descriptor phase=begin
[    1.360000] SF009 op=descriptor phase=end
[    1.370000] SF009 op=base_sha phase=begin
[    6.000000] SF009 op=base_sha phase=end
[    6.010000] SF009 op=extension_sha phase=begin
[    6.020000] SF009 op=extension_sha phase=end
[    6.030000] SF009 op=base_mount phase=begin
[    6.040000] SF009 op=base_mount phase=end
[    6.050000] SF009 op=extension_mount phase=begin
[    6.060000] SF009 op=extension_mount phase=end
[    6.070000] SF009 op=tmpfs phase=begin
[    6.080000] SF009 op=tmpfs phase=end
[    6.090000] SF009 op=overlay phase=begin
[    6.100000] SF009 op=overlay phase=end
[    6.110000] SF009 op=media_move phase=begin
[    6.120000] SF009 op=media_move phase=end
[    6.130000] SF009 op=mount_moves phase=begin
[    6.140000] SF009 op=mount_moves phase=end
[    6.150000] SF009 op=initramfs_final phase=point
[    6.400000] SF009 op=userspace_start phase=point
[    6.500000] initcall tegra_usb_probe+0x0/0x1 returned 0 after 4200 usecs
"""

HARNESS = {
    'press_mono': 95.0, 'press_wall': 1_796_044_900.0, 'kernel_entry_mono': 100.0,
    'auth_uptime': 15.5, 'boot_id': 'boot-1', 'previous_boot_id': 'boot-0',
    'valid': True, 'anchor_uncertainty_ms': 5,
    'release': 'appliance.release=' + RID, 'expected_release': RID,
    'host_boot_id': HOST_BOOT, 'hz': 100,
    'kernel_to_ssh_auth_s': 15.5, 'kernel_to_xorg_ready_s': 16.63,
    'kernel_to_receiver_s': 18.42, 'kernel_to_visible_ack_s': 18.8,
    'processes': [{'comm': 'sshd', 'pid': 934, 'starttime': 1090},
                  {'comm': 'Xorg', 'pid': 955, 'starttime': 1557},
                  {'comm': 'python3', 'pid': 1000, 'starttime': 1842}],
}

COLLECTOR = """\
# SF009 boot trace
# section meta
42.5 99.0
boot-1
\\appliance\\{rid}\\zImage initrd=\\appliance\\{rid}\\initramfs dtb=x appliance.release={rid} efi=noruntime
# section printk
15 4 1 7
# section dmesg
[    1.000000] SF009 op=initramfs phase=point
[    1.000000] SF009 op=modules phase=begin
[    1.250000] SF009 op=modules phase=end count=3
""".format(rid=RID)


def journal_line(mono, message, boot_id=HOST_BOOT):
    record = {'__MONOTONIC_TIMESTAMP': str(int(mono * 1e6)),
              '__REALTIME_TIMESTAMP': str(int((mono + 1_796_044_805.0) * 1e6)),
              'MESSAGE': message}
    if boot_id is not None:
        record['_BOOT_ID'] = boot_id
    return json.dumps(record)


class TimelineTests(unittest.TestCase):
    def build(self, dmesg=DMESG, journal='', video=None, collector=None, expected=None,
              harness=None):
        return timeline.build(dmesg, harness if harness is not None else HARNESS,
                              journal, video, collector, expected)

    def stages(self, result):
        return {stage['name']: stage for stage in result['stages']}

    def test_markers_pair_and_nest(self):
        stages = self.stages(self.build())
        self.assertAlmostEqual(stages['modules']['duration_s'], 0.24)
        self.assertAlmostEqual(stages['mount_moves']['duration_s'], 0.01)
        self.assertAlmostEqual(stages['base_sha']['duration_s'], 4.63)

    def test_initcall_duration_gives_start(self):
        stages = self.stages(self.build())
        call = stages['initcall:tegra_usb_probe']
        self.assertAlmostEqual(call['start_kernel'], 6.4958, places=6)
        self.assertAlmostEqual(call['duration_s'], 0.0042, places=6)

    def test_host_and_wall_mapping(self):
        stages = self.stages(self.build())
        self.assertAlmostEqual(stages['base_sha']['start_host_mono'], 101.37)
        self.assertAlmostEqual(stages['base_sha']['start_wall'], 1_796_044_906.37)
        self.assertEqual(stages['base_sha']['uncertainty_ms'], 6)

    def test_service_timing_from_processes(self):
        result = self.build()
        timing = {item['service']: item for item in result['service_timing']}
        self.assertAlmostEqual(timing['sshd']['start_kernel'], 10.9)
        self.assertAlmostEqual(timing['sshd']['dependency_wait_s'], 4.5)
        self.assertAlmostEqual(timing['sshd']['execution_to_ready_s'], 4.6)
        self.assertAlmostEqual(timing['Xorg']['execution_to_ready_s'], 1.06)
        self.assertAlmostEqual(timing['python3']['execution_to_ready_s'], 0.38)

    def test_initramfs_to_userspace_gap(self):
        result = self.build()
        gap = [m for m in result['missing'] if 'initramfs_final' in m['what']]
        self.assertTrue(gap)
        self.assertAlmostEqual(gap[0]['duration_s'], 0.25)

    def test_missing_pre_kernel_is_explicit(self):
        result = self.build()
        pre = [m for m in result['missing'] if 'pre-kernel' in m['what']]
        self.assertAlmostEqual(pre[0]['duration_s'], 5.0)
        self.assertEqual(pre[0]['uncertainty_ms'], 505)

    def test_journal_maps_native_monotonic(self):
        result = self.build(journal=journal_line(125.0, 'first validated ACK: seq=0') + '\n')
        event = result['journal_events'][0]
        self.assertAlmostEqual(event['mono'], 125.0)
        self.assertAlmostEqual(event['kernel'], 25.0)

    def test_journal_drops_other_boot_and_out_of_window(self):
        text = '\n'.join([
            journal_line(125.0, 'kept'),
            journal_line(126.0, 'other boot', boot_id='other-host-boot'),
            journal_line(126.0, 'no boot id', boot_id=None),
            journal_line(10.0, 'before the run'),
        ]) + '\n'
        result = self.build(journal=text)
        self.assertEqual([e['line'] for e in result['journal_events']], ['kept'])

    def test_video_labels_map_to_kernel(self):
        result = self.build(video=[{'label': 'first_light', 'wall': 1_796_044_908.0},
                                   {'label': 'desktop', 'wall': 1_796_044_923.0}])
        labels = {v['label']: v for v in result['video_events']}
        self.assertAlmostEqual(labels['first_light']['kernel'], 3.0)
        self.assertAlmostEqual(labels['desktop']['kernel'], 18.0)

    def test_collector_validation_matches(self):
        collector = timeline.parse_collector(COLLECTOR)
        result = self.build(dmesg=DMESG, collector=collector)
        validation = result['validation']
        self.assertTrue(validation['run_valid'])
        self.assertEqual(validation['reasons'], [])
        self.assertEqual(result['meta']['source_release'], RID)

    def test_missing_collector_boot_id_fails_closed(self):
        collector = timeline.parse_collector(COLLECTOR.replace('boot-1\n', '\n'))
        result = self.build(dmesg=DMESG, collector=collector)
        self.assertFalse(result['validation']['run_valid'])
        self.assertIn('missing boot identity', result['validation']['reasons'])

    def test_boot_id_mismatch_fails_closed(self):
        collector = timeline.parse_collector(COLLECTOR.replace('boot-1', 'boot-9'))
        result = self.build(dmesg=DMESG, collector=collector)
        self.assertIn('boot id mismatch', result['validation']['reasons'])
        self.assertFalse(result['validation']['run_valid'])

    def test_missing_expected_release_fails_closed(self):
        collector = timeline.parse_collector(COLLECTOR)
        harness = dict(HARNESS)
        harness.pop('expected_release')
        result = self.build(dmesg=DMESG, collector=collector,
                            expected=None, harness=harness)
        self.assertIn('missing expected release', result['validation']['reasons'])

    def test_release_mismatch_fails_closed(self):
        collector = timeline.parse_collector(COLLECTOR)
        result = self.build(dmesg=DMESG, collector=collector,
                            expected='ffffffffffffffffffffffff')
        self.assertIn('release mismatch', result['validation']['reasons'])

    def test_missing_markers_fail_closed(self):
        dmesg = DMESG.replace('[    6.130000] SF009 op=mount_moves phase=begin\n', '')
        dmesg = dmesg.replace('[    6.140000] SF009 op=mount_moves phase=end\n', '')
        collector = timeline.parse_collector(COLLECTOR)
        result = self.build(dmesg=dmesg, collector=collector)
        self.assertTrue(any(r.startswith('missing markers:') for r in result['validation']['reasons']))
        self.assertFalse(result['validation']['run_valid'])

    def test_missing_display_evidence_fails_closed(self):
        harness = dict(HARNESS)
        harness.pop('kernel_to_visible_ack_s')
        harness.pop('kernel_to_xorg_ready_s')
        result = self.build(harness=harness)
        self.assertIn('missing first validated ACK', result['validation']['reasons'])
        self.assertIn('missing Xorg readiness', result['validation']['reasons'])

    def test_harness_invalid_fails_closed(self):
        harness = dict(HARNESS, valid=False)
        result = self.build(harness=harness)
        self.assertIn('harness invalid', result['validation']['reasons'])

    def test_end_without_begin_is_reported(self):
        result = self.build(dmesg='[    1.0] SF009 op=orphan phase=end\n')
        self.assertTrue(any(m['reason'] == 'end without begin' for m in result['missing']))

    def test_cli_collector_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            collector_path = Path(directory) / 'trace'
            harness_path = Path(directory) / 'harness.json'
            out = Path(directory) / 'timeline.json'
            full_collector = COLLECTOR.split('# section dmesg\n')[0] + '# section dmesg\n' + DMESG
            collector_path.write_text(full_collector)
            harness_path.write_text(json.dumps(HARNESS))
            subprocess.run([sys.executable, str(ROOT / 'lab/boot-timeline.py'),
                            '--collector', str(collector_path), '--harness', str(harness_path),
                            '--expected-release', RID, '--out', str(out)],
                           check=True, capture_output=True)
            data = json.loads(out.read_text())
            self.assertEqual(data['meta']['source_release'], RID)
            self.assertTrue(data['validation']['run_valid'])


if __name__ == '__main__':
    unittest.main()
