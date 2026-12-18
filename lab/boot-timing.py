#!/usr/bin/python3
"""SF-008 cold-boot timing harness (host side).

Measures one controlled Power-on of the installed appliance over the existing
USB-Ethernet link, read-only except for the owner-approved shutdown.

Events are written as NDJSON with a monotonic host timestamp and a wall-clock
timestamp. The kernel anchor is `auth_time - /proc/uptime` (start_kernel), so
the pre-kernel number includes UEFI, the EFI chain, the EFI stub and
decompression; it is deliberately not called "exact EFI duration".

The first visible frame is NOT derived from the 100-frame aggregate: the
journal estimate is labelled approximate and the panel video is the primary
source.
"""

import argparse
import datetime
import json
import math
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

SSH_BASE = [
    'ssh', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=2',
    '-o', 'StrictHostKeyChecking=yes',
]


def now():
    return time.monotonic(), time.time()


class Recorder:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.events = []
        self.press_mono = None
        self.press_wall = None

    def add(self, name, mono=None, wall=None, **detail):
        if mono is None or wall is None:
            mono_now, wall_now = now()
            mono = mono_now if mono is None else mono
            wall = wall_now if wall is None else wall
        event = {'mono': round(mono, 6), 'wall': round(wall, 6), 'event': name}
        event.update(detail)
        self.events.append(event)
        with self.path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(event, sort_keys=True) + '\n')
        return event

    def add_journal(self, name, wall, **detail):
        """Map a journal wall timestamp onto the host monotonic clock."""
        if self.press_mono is None or self.press_wall is None:
            return self.add(name, wall=wall, **detail)
        mono = self.press_mono + (wall - self.press_wall)
        return self.add(name, mono=mono, wall=wall, journal_wall=wall, **detail)


def carrier(interface):
    try:
        return Path('/sys/class/net/%s/carrier' % interface).read_text().strip()
    except OSError:
        return 'unknown'


def tcp_probe(host, port, timeout=0.25):
    try:
        with socket.create_connection((host, port), timeout):
            return 'open'
    except ConnectionRefusedError:
        return 'refused'
    except OSError as exc:
        if getattr(exc, 'errno', None) == 111:
            return 'refused'
        return 'unreachable'


def ssh(host, user, key, known_hosts, host_key_alias, command, timeout=6):
    argv = list(SSH_BASE) + [
        '-i', str(key), '-o', 'UserKnownHostsFile=%s' % known_hosts,
        '-o', 'HostKeyAlias=%s' % host_key_alias, '%s@%s' % (user, host), command,
    ]
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, '', 'ssh timeout')


def anchor_probe(host, user, key, known_hosts, host_key_alias):
    """Minimal auth+uptime probe: the anchor must not include later work."""
    command = 'cat /proc/uptime; echo ---; cat /proc/sys/kernel/random/boot_id'
    return ssh(host, user, key, known_hosts, host_key_alias, command, timeout=6)


def sample_probe(host, user, key, known_hosts, host_key_alias):
    command = (
        'grep -o "appliance.release=[0-9a-f]*" /proc/cmdline; echo ---; '
        'for p in /proc/[0-9]*; do comm=$(cat "$p/comm" 2>/dev/null) || continue; '
        'case "$comm" in sshd|Xorg|udevd|python3|supervise-daemo) '
        'printf "%s %s %s %s\\n" "${p#/proc/}" "$comm" '
        '"$(awk \'{print $22}\' "$p/stat" 2>/dev/null)" '
        '"$(tr \'\\0\' \' \' < "$p/cmdline" 2>/dev/null)";; esac; done; echo ---; '
        'DISPLAY=:0 XAUTHORITY=/home/user/.Xauthority xset q >/dev/null 2>&1 '
        '&& echo X-OK || echo X-NO'
    )
    return ssh(host, user, key, known_hosts, host_key_alias, command, timeout=8)


def parse_anchor(text):
    parts = text.split('---')
    if len(parts) < 2 or not parts[0].strip():
        return {'uptime': None, 'boot_id': ''}
    try:
        uptime = float(parts[0].split()[0])
    except (ValueError, IndexError):
        uptime = None
    return {'uptime': uptime, 'boot_id': parts[1].strip()}


def parse_sample(text):
    parts = text.split('---')
    release = parts[0].strip() if parts else ''
    processes = []
    for line in (parts[1] if len(parts) > 1 else '').splitlines():
        fields = line.split(None, 3)
        if len(fields) >= 3 and fields[2].isdigit():
            processes.append({'pid': int(fields[0]), 'comm': fields[1],
                              'starttime': int(fields[2]),
                              'cmdline': fields[3] if len(fields) > 3 else ''})
    x_ok = len(parts) > 2 and 'X-OK' in parts[2]
    return {'processes': processes, 'x_ok': x_ok, 'release': release}


def _microseconds(value):
    try:
        return int(value) / 1e6
    except (TypeError, ValueError):
        return None


def journal_events(since_epoch, unit='surface-display.service', boot_id=None,
                   press_mono=None):
    """Journal entries with native CLOCK_MONOTONIC timestamps (same clock as
    Python time.monotonic on Linux) plus the wall/real-time field."""
    try:
        out = subprocess.run(
            ['journalctl', '--user', '-u', unit, '--since', '@%d' % int(since_epoch),
             '--no-pager', '-o', 'json'],
            capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return []
    events = []
    for line in out.stdout.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        message = record.get('MESSAGE', '')
        if isinstance(message, list):
            message = ''.join(chr(value) for value in message)
        event_boot = record.get('_BOOT_ID')
        if boot_id is not None and event_boot != boot_id:
            continue
        mono = _microseconds(record.get('__MONOTONIC_TIMESTAMP'))
        if press_mono is not None and mono is not None and mono < press_mono - 1:
            continue
        events.append({
            'mono': mono,
            'wall': _microseconds(record.get('__REALTIME_TIMESTAMP')),
            'message': str(message),
            'boot_id': event_boot,
        })
    return events


def first_message(events, needle):
    for event in events:
        if needle in event['message']:
            return event
    return None


def summarize(events, meta):
    by_name = {}
    for event in events:
        by_name.setdefault(event['event'], event)

    def t(name):
        entry = by_name.get(name, {})
        return entry.get('midpoint', entry.get('mono'))

    press = meta.get('press_mono')
    auth_event = by_name.get('ssh-auth', {})
    auth = auth_event.get('midpoint', auth_event.get('mono'))
    rtt = auth_event.get('rtt', 0.0)
    uptime = auth_event.get('uptime', meta.get('auth_uptime'))
    boot_id = meta.get('boot_id')
    expected = meta.get('expected_release')
    release = meta.get('release') or ''
    release_id = release.split('appliance.release=')[-1].strip() if 'appliance.release=' in release else release
    summary = {
        'press_mono': press,
        'press_wall': meta.get('press_wall'),
        'press_uncertainty_ms': 500,
        'boot_id': boot_id,
        'previous_boot_id': meta.get('previous_boot_id'),
        'boot_id_changed': (boot_id != meta.get('previous_boot_id')
                            if boot_id and meta.get('previous_boot_id') else None),
        'release': release,
        'host_boot_id': meta.get('host_boot_id'),
        'hz': meta.get('hz'),
        'processes': meta.get('processes') or by_name.get('processes', {}).get('processes') or [],
        'expected_release': expected,
        'release_matches': (release_id == expected if expected and release_id else None),
        'press_note': 'press time is the harness NOW; the owner delay is bounded by the video',
        'kernel_entry_mono': None,
        'anchor_uncertainty_ms': round(rtt / 2 * 1000) if rtt else None,
        'pre_kernel_s': None,
        'pre_kernel_uncertainty_ms': None,
        'kernel_to_ssh_auth_s': uptime,
        'kernel_to_carrier_s': None,
        'kernel_to_tcp_refused_s': None,
        'kernel_to_tcp_open_s': None,
        'kernel_to_xorg_ready_s': None,
        'kernel_to_receiver_s': None,
        'kernel_to_first_batch_s': None,
        'kernel_to_visible_ack_s': None,
        'first_frame_estimate_s': None,
        'first_frame_note': 'first-validated-ack is a 100-frame aggregate; the panel video gives the frame',
        'valid': False,
        'invalid_reasons': [],
        'notes': [],
    }
    reasons = summary['invalid_reasons']
    if boot_id and meta.get('previous_boot_id') and boot_id == meta['previous_boot_id']:
        reasons.append('boot id unchanged')
    if expected and release_id and release_id != expected:
        reasons.append('release mismatch')
    if meta.get('host_boot_id_after') and meta['host_boot_id_after'] != meta.get('host_boot_id'):
        reasons.append('host boot id changed')
    if press is None or auth is None or uptime is None:
        summary['notes'].append('incomplete: press or authenticated anchor missing')
        reasons.append('incomplete anchor')
        summary['valid'] = False
        return summary
    kernel_entry = auth - uptime
    summary['kernel_entry_mono'] = round(kernel_entry, 3)
    summary['pre_kernel_s'] = round(kernel_entry - press, 3)
    summary['pre_kernel_uncertainty_ms'] = (summary['anchor_uncertainty_ms'] or 0) + 500
    if kernel_entry - press < 0:
        summary['notes'].append('inconsistent: kernel anchor precedes the press')
        reasons.append('anchor precedes press')
    for name, key in (('carrier-up', 'kernel_to_carrier_s'),
                      ('tcp-refused', 'kernel_to_tcp_refused_s'),
                      ('tcp-open', 'kernel_to_tcp_open_s'),
                      ('xorg-ready', 'kernel_to_xorg_ready_s'),
                      ('receiver-seen', 'kernel_to_receiver_s')):
        value = t(name)
        if value is not None:
            summary[key] = round(value - kernel_entry, 3)
    batch = by_name.get('first-batch')
    if batch is not None:
        summary['kernel_to_first_batch_s'] = round(batch['mono'] - kernel_entry, 3)
        summary['first_frame_estimate_s'] = round(batch['mono'] - kernel_entry - 100 / 30.0, 3)
    ack = by_name.get('first-validated-ack')
    if ack is not None:
        summary['kernel_to_visible_ack_s'] = round(ack['mono'] - kernel_entry, 3)
    sequence = [('press', press), ('carrier-up', t('carrier-up')),
                ('tcp-open', t('tcp-open')), ('ssh-auth', auth)]
    present = [(name, value) for name, value in sequence if value is not None]
    if any(present[i][1] > present[i + 1][1] for i in range(len(present) - 1)):
        reasons.append('boundary order')
    if ack is not None and auth is not None and ack['mono'] < auth:
        reasons.append('ack before auth')
    summary['valid'] = not reasons
    return summary


def resolve_out(path, force):
    """Unique run output: never overwrite a previous measurement silently."""
    if path is None:
        path = Path('/tmp/sf009-boot-%s-%d-%d.ndjson' % (time.strftime('%Y%m%d-%H%M%S'), os.getpid(), time.time_ns()))
    path = Path(path)
    if path.exists() and not force:
        raise ValueError('refusing to overwrite %s' % path)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='10.42.0.2')
    parser.add_argument('--user', default='user')
    parser.add_argument('--key', default=str(Path.home() / '.ssh/surface_omp'))
    parser.add_argument('--known-hosts', default='surface-known-hosts')
    parser.add_argument('--host-key-alias', default='10.42.0.2')
    parser.add_argument('--carrier', default='enp5s0')
    parser.add_argument('--out', default=None)
    parser.add_argument('--countdown', type=int, default=10)
    parser.add_argument('--timeout', type=int, default=600,
                        help='seconds to wait for the first frame after Power')
    parser.add_argument('--shutdown', action='store_true',
                        help='issue the approved clean poweroff before the countdown')
    parser.add_argument('--no-wait-off', action='store_true',
                        help='skip waiting for carrier-down before the countdown')
    parser.add_argument('--expected-release', default=None,
                        help='release id the device must report (else the run is invalid)')
    parser.add_argument('--force', action='store_true',
                        help='overwrite an existing event file')
    args = parser.parse_args()

    try:
        out = resolve_out(args.out, args.force)
    except ValueError as exc:
        parser.error(str(exc))
    recorder = Recorder(out)
    meta = {'host': args.host, 'interface': args.carrier, 'harness': 'sf009',
            'expected_release': args.expected_release, 'hz': 100,
            'host_boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip()}
    recorder.add('host-boot-id', boot_id=meta['host_boot_id'])
    print('SF-009 boot timing — events: %s' % out)

    # Baseline boot id (previous session) while the device is still up.
    if args.shutdown:
        result = ssh(args.host, args.user, args.key, args.known_hosts,
                     args.host_key_alias, 'cat /proc/sys/kernel/random/boot_id',
                     timeout=8)
        if result.returncode == 0:
            meta['previous_boot_id'] = result.stdout.strip()
            recorder.add('previous-boot-id', boot_id=meta['previous_boot_id'])
        recorder.add('shutdown-requested')
        poweroff = ssh(args.host, args.user, args.key, args.known_hosts,
                       args.host_key_alias, 'doas -n /sbin/poweroff', timeout=8)
        if poweroff.returncode != 0:
            print('poweroff failed: %s %s' % (poweroff.stdout, poweroff.stderr))
            return 2
        recorder.add('shutdown-accepted')

    if not args.no_wait_off:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            state = carrier(args.carrier)
            if state == '0':
                recorder.add('carrier-down', carrier=state)
                break
            time.sleep(0.2)
        else:
            print('carrier did not go down; is the device off?')
            return 2

    print('Countdown: press Power when the harness prints NOW.')
    for remaining in range(args.countdown, 0, -1):
        print('  %2d' % remaining, end='\r', flush=True)
        time.sleep(1)
    print('NOW — press Power now.                    ')
    press_mono, press_wall = now()
    meta['press_mono'] = press_mono
    meta['press_wall'] = press_wall
    recorder.press_mono = press_mono
    recorder.press_wall = press_wall
    recorder.add('press', wall=press_wall,
                 note='recorded at the harness NOW; the owner press delay is bounded by the video')

    seen = {'carrier': carrier(args.carrier), 'tcp': None, 'auth': False,
            'xorg': False, 'receiver': False}
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        state = carrier(args.carrier)
        if state != seen['carrier']:
            seen['carrier'] = state
            recorder.add('carrier-up' if state == '1' else 'carrier-state', carrier=state)
        tcp = tcp_probe(args.host, 22)
        if tcp != seen['tcp']:
            seen['tcp'] = tcp
            if tcp in ('refused', 'open'):
                recorder.add('tcp-' + tcp)
        if tcp in ('refused', 'open') and not seen['auth']:
            start = time.monotonic()
            result = anchor_probe(args.host, args.user, args.key, args.known_hosts,
                                  args.host_key_alias)
            if result.returncode == 0:
                end = time.monotonic()
                parsed = parse_anchor(result.stdout)
                if parsed['uptime'] is not None:
                    seen['auth'] = True
                    meta['auth_uptime'] = parsed['uptime']
                    meta['boot_id'] = parsed['boot_id']
                    recorder.add('ssh-auth', uptime=parsed['uptime'],
                                 boot_id=parsed['boot_id'],
                                 midpoint=round((start + end) / 2, 6),
                                 rtt=round(end - start, 6))
        if seen['auth'] and not (seen['xorg'] and seen['receiver']):
            result = sample_probe(args.host, args.user, args.key, args.known_hosts,
                                  args.host_key_alias)
            if result.returncode == 0:
                parsed = parse_sample(result.stdout)
                if parsed.get('release'):
                    meta['release'] = parsed['release']
                if not meta.get('processes'):
                    meta['processes'] = [
                        {'comm': proc['comm'], 'pid': proc['pid'],
                         'starttime': proc['starttime']}
                        for proc in parsed['processes']
                        if proc['comm'] in ('sshd', 'Xorg', 'python3')]
                    recorder.add('processes', processes=meta['processes'], hz=meta['hz'])
                if parsed['x_ok'] and not seen['xorg']:
                    seen['xorg'] = True
                    recorder.add('xorg-ready', source='xset-q')
                for process in parsed['processes']:
                    if 'display_receiver.py' in process['cmdline'] and not seen['receiver']:
                        seen['receiver'] = True
                        recorder.add('receiver-seen', pid=process['pid'],
                                     starttime=process['starttime'])
        if seen['xorg'] and seen['receiver']:
            break
        time.sleep(0.2)

    # Journal events after the press, using the journal's native monotonic clock.
    events = []
    first_batch = first_ack = None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        events = journal_events(meta['press_wall'] - 1, boot_id=meta['host_boot_id'],
                                press_mono=meta['press_mono'])
        first_batch = first_message(events, 'receiver batch')
        first_ack = first_message(events, 'first validated ACK')
        if first_batch or first_ack:
            break
        time.sleep(0.5)
    for name, found in (('pipeline-ready', first_message(events, 'encoded caps')),
                        ('first-batch', first_batch)):
        if found and found['mono'] is not None:
            recorder.add(name, mono=found['mono'], wall=found['wall'],
                         line=found['message'][:200])
    if first_ack is not None and first_ack['mono'] is not None:
        match = re.search(r'seq=(\d+)', first_ack['message'])
        recorder.add('first-validated-ack', mono=first_ack['mono'], wall=first_ack['wall'],
                     seq=int(match.group(1)) if match else None, aggregate=False,
                     note='sender log, first visible ACK of this connection',
                     line=first_ack['message'][:200])
    host_boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    meta['host_boot_id_after'] = host_boot_id
    recorder.add('host-boot-id-after', boot_id=host_boot_id,
                 changed=host_boot_id != meta['host_boot_id'])

    summary = summarize(recorder.events, meta)
    summary_path = out.with_suffix('.summary.json')
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n')
    print(json.dumps(summary, indent=2, sort_keys=True))
    print('events: %s' % out)
    print('summary: %s' % summary_path)
    if summary['notes']:
        print('notes: %s' % '; '.join(summary['notes']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
