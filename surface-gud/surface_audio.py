#!/usr/bin/python3
"""Offer the Surface speakers as a PC sound output while the Surface answers.

Sound played to the sink surface_rt_speakers goes over SSH to surface_audio_receiver.py.
"""
import argparse
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
SINK = "surface_rt_speakers"
CHUNK = 1920  # 10 ms of 48 kHz stereo s16le
# Chunks sent after the last sound. They push a short sound past the start level of the receiver.
TAIL = 50
RETRY = 5
UNIT = Path.home() / ".config/systemd/user/surface-audio-sender.service"
UNIT_TEXT = """[Unit]
Description=Surface RT speakers as a PC sound output
After=pipewire-pulse.service
Wants=pipewire-pulse.service

[Service]
ExecStart=/usr/bin/python3 {script} run
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def log(text):
    print(text, file=sys.stderr, flush=True)


def pactl(*command):
    return subprocess.run(["pactl", *command], check=True, stdout=subprocess.PIPE, text=True).stdout


def remove_sink():
    for line in pactl("list", "short", "modules").splitlines():
        if f"sink_name={SINK} " in line:
            pactl("unload-module", line.split()[0])


def stream(config):
    """Play the sink on the Surface until one end fails."""
    source = (HERE / "surface_audio_receiver.py").read_text()
    receiver = subprocess.Popen(
        ["ssh", "-q", "-F", str(config), "-T", "-o", "ServerAliveInterval=5",
         "-o", "ServerAliveCountMax=2", "surface", "exec /usr/bin/python3 -c " + shlex.quote(source)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    recorder = None
    try:
        if receiver.stdout.readline() != b"ready\n":
            raise OSError("the Surface speakers are not available")
        pactl("load-module", "module-null-sink", f"sink_name={SINK}", "rate=48000", "channels=2",
              'sink_properties=device.description="Surface RT Speakers"')
        recorder = subprocess.Popen(
            ["parec", f"--device={SINK}.monitor", "--raw", "--format=s16le", "--rate=48000",
             "--channels=2", "--latency-msec=10"], stdout=subprocess.PIPE)
        log("Surface speakers connected")
        quiet = TAIL
        while len(chunk := recorder.stdout.read(CHUNK)) == CHUNK:
            if receiver.poll() is not None:
                raise OSError("lost the Surface speakers")
            quiet = 0 if any(chunk) else quiet + 1
            if quiet <= TAIL:
                receiver.stdin.write(chunk)
                receiver.stdin.flush()
        raise OSError("the PC sound server stopped")
    finally:
        for process in (recorder, receiver):
            if process is not None:
                process.kill()
                process.wait()
        remove_sink()


def run(config):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    remove_sink()
    last = None
    while True:
        started = time.monotonic()
        try:
            stream(config)
        except (OSError, subprocess.CalledProcessError) as error:
            # An absent Surface fails the same way on every retry.
            if str(error) != last or time.monotonic() - started > 60:
                log(error)
            last = str(error)
        time.sleep(RETRY)


def install():
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    UNIT.write_text(UNIT_TEXT.format(script=Path(__file__).resolve()))
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", UNIT.name], check=True)
    subprocess.run(["systemctl", "--user", "restart", UNIT.name], check=True)


def uninstall():
    subprocess.run(["systemctl", "--user", "disable", "--now", UNIT.name], check=True)
    UNIT.unlink()
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh-config", type=Path, default=HERE.parent / "device/ssh_config")
    parser.add_argument("command", choices=("run", "install-host-service", "uninstall-host-service"))
    args = parser.parse_args()
    if args.command == "run":
        run(args.ssh_config)
    elif args.command == "install-host-service":
        install()
    else:
        uninstall()


if __name__ == "__main__":
    main()
