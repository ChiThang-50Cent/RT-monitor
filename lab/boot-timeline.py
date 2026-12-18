#!/usr/bin/python3
"""SF-009 unified boot timeline builder.

Reads the diagnostic collector output (kernel `[s]` markers, OpenRC service
events and initcall durations), the host harness summary and optional
journal/video labels, and emits one machine-readable timeline with clock
domains, uncertainty, nested operations and explicitly missing intervals.

Collector validation: the trace's boot id and release are checked against the
harness; the expected release is never hardcoded here.
"""

import argparse
import json
import re
from pathlib import Path

LINE = re.compile(r'^\[\s*(\d+\.\d+)\]\s?(.*)$')
MARK = re.compile(r'SF009 op=(\S+) phase=(begin|end|point)(?:\s+(.*))?$')
INITCALL = re.compile(r'initcall (\S+) returned .*? after (\d+) usecs')
RELEASE = re.compile(r'appliance\.release=([0-9a-f]{24})')


def parse_sections(text):
    """Split the collector output into its `# section` blocks."""
    sections = {}
    current = None
    for line in text.splitlines():
        if line.startswith('# section '):
            current = line[len('# section '):].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
        elif line.startswith('# SF009'):
            continue
    return {name: '\n'.join(lines) for name, lines in sections.items()}


def parse_collector(text):
    sections = parse_sections(text)
    meta_lines = sections.get('meta', '').splitlines()
    collector = {'uptime': None, 'boot_id': '', 'cmdline': '', 'release': None}
    if meta_lines:
        try:
            collector['uptime'] = float(meta_lines[0].split()[0])
        except (ValueError, IndexError):
            pass
    if len(meta_lines) > 1:
        collector['boot_id'] = meta_lines[1].strip()
    if len(meta_lines) > 2:
        collector['cmdline'] = ' '.join(meta_lines[2:]).strip()
        match = RELEASE.search(collector['cmdline'])
        collector['release'] = match.group(1) if match else None
    collector['dmesg'] = sections.get('dmesg', text)
    return collector


def parse_dmesg(text):
    markers = []
    initcalls = []
    for line in text.splitlines():
        match = LINE.match(line)
        if not match:
            continue
        kernel = float(match.group(1))
        message = match.group(2).rstrip()
        mark = MARK.search(message)
        if mark:
            markers.append({'op': mark.group(1), 'phase': mark.group(2),
                            'detail': (mark.group(3) or '').strip(), 'kernel': kernel})
            continue
        call = INITCALL.search(message)
        if call:
            initcalls.append({'name': call.group(1).split('+', 1)[0], 'kernel': kernel,
                              'duration_us': int(call.group(2))})
    return markers, initcalls


def pair_markers(markers):
    stages = []
    open_ops = {}
    missing = []
    for marker in markers:
        op = marker['op']
        if marker['phase'] == 'point':
            stages.append({'name': op, 'kind': 'point',
                           'start_kernel': marker['kernel'], 'end_kernel': marker['kernel'],
                           'duration_s': 0.0, 'detail': marker['detail'],
                           'source': 'SF009 point marker / printk'})
            continue
        if marker['phase'] == 'begin':
            if op in open_ops:
                missing.append({'what': op, 'reason': 'duplicate begin'})
            open_ops[op] = marker
        else:
            begin = open_ops.pop(op, None)
            if begin is None:
                missing.append({'what': op, 'reason': 'end without begin'})
                continue
            stages.append({'name': op, 'kind': 'marker',
                           'start_kernel': begin['kernel'], 'end_kernel': marker['kernel'],
                           'detail': marker['detail'] or begin['detail'],
                           'source': 'SF009 marker / printk'})
    for op, begin in open_ops.items():
        missing.append({'what': op, 'reason': 'begin without end',
                        'start_kernel': begin['kernel']})
        stages.append({'name': op, 'kind': 'marker', 'start_kernel': begin['kernel'],
                       'end_kernel': None, 'detail': begin['detail'],
                       'source': 'SF009 marker / printk'})
    return stages, missing


def parse_journal(text):
    events = []
    for line in text.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        message = record.get('MESSAGE', '')
        if isinstance(message, list):
            message = ''.join(chr(value) for value in message)
        try:
            mono = int(record.get('__MONOTONIC_TIMESTAMP')) / 1e6
        except (TypeError, ValueError):
            mono = None
        try:
            wall = int(record.get('__REALTIME_TIMESTAMP')) / 1e6
        except (TypeError, ValueError):
            wall = None
        events.append({'mono': mono, 'wall': wall, 'message': str(message),
                       'boot_id': record.get('_BOOT_ID')})
    return events


REQUIRED_MARKERS = ('initramfs', 'initramfs_final', 'userspace_start')


def build(dmesg_text, harness=None, journal_text='', video=None, collector=None,
          expected_release=None):
    """Build the timeline and fail closed on missing identity, release or evidence."""
    harness = harness or {}
    collector = collector or {}
    markers, initcalls = parse_dmesg(dmesg_text)
    stages, missing = pair_markers(markers)

    kernel_entry = harness.get('kernel_entry_mono')
    press_mono = harness.get('press_mono')
    press_wall = harness.get('press_wall')
    anchor_uncertainty = harness.get('anchor_uncertainty_ms')
    expected = expected_release or harness.get('expected_release')

    def host_from_kernel(kernel):
        if kernel_entry is None or kernel is None:
            return None
        return round(kernel_entry + kernel, 3)

    def wall_from_mono(mono):
        if mono is None or press_mono is None or press_wall is None:
            return None
        return round(press_wall + (mono - press_mono), 3)

    for stage in stages:
        stage['duration_s'] = (round(stage['end_kernel'] - stage['start_kernel'], 6)
                               if stage['end_kernel'] is not None else None)
        stage['start_host_mono'] = host_from_kernel(stage['start_kernel'])
        stage['end_host_mono'] = host_from_kernel(stage['end_kernel'])
        stage['start_wall'] = wall_from_mono(stage['start_host_mono'])
        stage['end_wall'] = wall_from_mono(stage['end_host_mono'])
        stage['uncertainty_ms'] = 1 + (anchor_uncertainty or 0)
    for call in initcalls:
        start = round(call['kernel'] - call['duration_us'] / 1e6, 6)
        stages.append({'name': 'initcall:' + call['name'], 'kind': 'initcall',
                       'start_kernel': start, 'end_kernel': call['kernel'],
                       'duration_s': round(call['duration_us'] / 1e6, 6),
                       'source': 'initcall_debug',
                       'start_host_mono': host_from_kernel(start),
                       'end_host_mono': host_from_kernel(call['kernel']),
                       'uncertainty_ms': 1})

    names = {stage['name'] for stage in stages}
    userspace = next((s for s in stages if s['name'] == 'userspace_start'), None)
    userspace_kernel = userspace['start_kernel'] if userspace else None
    hz = harness.get('hz') or 100
    ready_by_service = {
        'sshd': harness.get('kernel_to_ssh_auth_s'),
        'Xorg': harness.get('kernel_to_xorg_ready_s'),
        'python3': harness.get('kernel_to_visible_ack_s'),
    }
    service_timing = []
    for process in harness.get('processes') or []:
        comm = process.get('comm')
        start_kernel = round((process.get('starttime') or 0) / hz, 3)
        ready_kernel = ready_by_service.get(comm)
        if ready_kernel is not None:
            ready_kernel = round(ready_kernel, 3)
        service_timing.append({
            'service': comm,
            'start_kernel': start_kernel,
            'ready_kernel': ready_kernel,
            'dependency_wait_s': (round(start_kernel - userspace_kernel, 3)
                                  if userspace_kernel is not None else None),
            'execution_to_ready_s': (round(ready_kernel - start_kernel, 3)
                                     if ready_kernel is not None else None),
            'note': 'start = /proc/<pid>/stat starttime/HZ (kernel clock); ready = protocol evidence',
        })

    if press_mono is not None and kernel_entry is not None:
        missing.append({
            'what': 'pre-kernel (firmware + EFI chain + stub + decompression)',
            'reason': 'no firmware/EFI timer reaches Linux; video or EFI instrumentation only',
            'start_host_mono': press_mono, 'end_host_mono': kernel_entry,
            'duration_s': round(kernel_entry - press_mono, 3),
            'uncertainty_ms': (anchor_uncertainty or 0) + 500})
    marker_stages = [s for s in stages if s['kind'] in ('point', 'marker')
                     and s['start_kernel'] is not None]
    if kernel_entry is not None and marker_stages:
        first = min(s['start_kernel'] for s in marker_stages)
        missing.append({
            'what': 'kernel start_kernel to first initramfs marker',
            'reason': 'initramfs /dev/kmsg unavailable before devtmpfs',
            'start_host_mono': kernel_entry, 'end_host_mono': host_from_kernel(first),
            'duration_s': round(first, 3)})
    final = next((s for s in stages if s['name'] == 'initramfs_final'), None)
    if final and userspace:
        missing.append({
            'what': 'initramfs_final to userspace_start (umounts, switch_root, OpenRC to devfs)',
            'reason': 'no /dev/kmsg between the two markers',
            'start_host_mono': final['start_host_mono'],
            'end_host_mono': userspace['start_host_mono'],
            'duration_s': round(userspace['start_kernel'] - final['start_kernel'], 3)})

    host_boot_id = harness.get('host_boot_id')
    run_start = press_mono
    run_end = press_mono + 7200 if press_mono is not None else None
    events = []
    for entry in parse_journal(journal_text):
        if entry['mono'] is None:
            continue
        if host_boot_id is not None and entry.get('boot_id') != host_boot_id:
            continue
        if run_start is not None and entry['mono'] < run_start - 1:
            continue
        if run_end is not None and entry['mono'] > run_end:
            continue
        events.append({'mono': entry['mono'], 'wall': entry['wall'],
                       'kernel': (round(entry['mono'] - kernel_entry, 3)
                                  if kernel_entry is not None else None),
                       'line': entry['message'][:200]})
    video_events = []
    for item in video or []:
        wall = item.get('wall')
        kernel = None
        if wall is not None and press_wall is not None and kernel_entry is not None:
            kernel = round(wall - press_wall + press_mono - kernel_entry, 3)
        video_events.append({'label': item.get('label'), 'wall': wall, 'kernel': kernel,
                             'source': 'video review'})

    reasons = []
    if not harness:
        reasons.append('missing harness')
    elif harness.get('valid') is not True:
        reasons.append('harness invalid')
    required = REQUIRED_MARKERS
    if 'base_sha' in names:
        required += ('modules', 'uuid', 'boot_mount', 'release_parse', 'descriptor',
                     'base_sha', 'extension_sha', 'base_mount', 'extension_mount',
                     'tmpfs', 'overlay', 'media_move', 'mount_moves')
    elif 'rootfs_sha' in names:
        required += ('modules', 'uuid', 'boot_mount', 'release_parse', 'rootfs_sha',
                     'rootfs_mount', 'tmpfs', 'overlay', 'media_move', 'mount_moves')
    missing_markers = sorted(name for name in required if name not in names)
    if missing_markers:
        reasons.append('missing markers: ' + ','.join(missing_markers))
    if not harness.get('boot_id') or not collector.get('boot_id'):
        reasons.append('missing boot identity')
    elif harness['boot_id'] != collector['boot_id']:
        reasons.append('boot id mismatch')
    if not expected:
        reasons.append('missing expected release')
    if not collector.get('release'):
        reasons.append('missing collector release')
    elif expected and collector['release'] != expected:
        reasons.append('release mismatch')
    if harness.get('kernel_to_visible_ack_s') is None:
        reasons.append('missing first validated ACK')
    if harness.get('kernel_to_xorg_ready_s') is None:
        reasons.append('missing Xorg readiness')
    validation = {
        'expected_release': expected,
        'collector_boot_id': collector.get('boot_id'),
        'collector_release': collector.get('release'),
        'harness_boot_id': harness.get('boot_id'),
        'harness_release': harness.get('release'),
        'host_boot_id': host_boot_id,
        'required_markers': list(required),
        'missing_markers': missing_markers,
        'journal_events_kept': len(events),
        'journal_filter': 'boot id + run bounds',
        'reasons': reasons,
        'run_valid': not reasons,
    }

    stages.sort(key=lambda s: (s['start_kernel'] if s['start_kernel'] is not None else 1e9))
    return {
        'meta': {
            'source_release': collector.get('release') or harness.get('release'),
            'expected_release': expected,
            'kernel_clock': 'printk seconds since start_kernel',
            'host_clock': 'monotonic', 'wall_clock': 'host NTP',
            'anchor': 'kernel_entry_mono = ssh midpoint - /proc/uptime',
            'anchor_uncertainty_ms': anchor_uncertainty,
            'hz': hz,
        },
        'validation': validation,
        'kernel_entry_mono': kernel_entry,
        'press_mono': press_mono,
        'press_wall': press_wall,
        'stages': stages,
        'service_timing': service_timing,
        'missing': missing,
        'journal_events': events,
        'video_events': video_events,
        'counts': {'markers': len(markers), 'initcalls': len(initcalls),
                   'stages': len(stages), 'missing': len(missing)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collector', type=Path, default=None,
                        help='surface-boot-trace output (meta + dmesg sections)')
    parser.add_argument('--dmesg', type=Path, default=None)
    parser.add_argument('--harness', type=Path, default=None)
    parser.add_argument('--journal', type=Path, default=None,
                        help='journalctl -o json lines')
    parser.add_argument('--video', type=Path, default=None,
                        help='JSON list of {"label":..., "wall":...} from video review')
    parser.add_argument('--expected-release', default=None)
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()
    if args.collector is None and args.dmesg is None:
        parser.error('one of --collector or --dmesg is required')
    collector = parse_collector(args.collector.read_text()) if args.collector else None
    dmesg = collector['dmesg'] if collector else args.dmesg.read_text()
    harness = json.loads(args.harness.read_text()) if args.harness else None
    journal = args.journal.read_text() if args.journal else ''
    video = json.loads(args.video.read_text()) if args.video else None
    timeline = build(dmesg, harness, journal, video, collector, args.expected_release)
    text = json.dumps(timeline, indent=2, sort_keys=True)
    if args.out:
        args.out.write_text(text + '\n')
        print('timeline:', args.out)
    else:
        print(text)


if __name__ == '__main__':
    main()
