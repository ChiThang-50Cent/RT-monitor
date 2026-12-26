#!/usr/bin/python3
"""Add a native Mutter virtual monitor while the Surface answers and stream accelerated H264 over SSH."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import sys
import threading
import time

# A stale per-user registry can hide the installed NVENC element. Process-local only.
os.environ["GST_REGISTRY"] = "/dev/null"
os.environ["GST_REGISTRY_UPDATE"] = "no"
# The color conversion needs a GPU context but no window.
os.environ["GST_GL_PLATFORM"] = "egl"
os.environ["GST_GL_WINDOW"] = "surfaceless"
import gi

gi.require_version("Gio", "2.0")
gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst
from surface_protocol import FRAME, MAX_AU, WIDTH, HEIGHT, FPS, encode_cursor
from surface_cursor_capture import CursorCapture

DEST = "org.gnome.Mutter.ScreenCast"
ROOT = "/org/gnome/Mutter/ScreenCast"
TIMEOUT = 10
# The receiver holds one decoded frame of slack before vblank-paced presentation.
CREDITS = 3
# Seconds between reachability probes while no receiver is connected.
PROBE_INTERVAL = 2
# A virtual monitor outlives a lost receiver this long, so cable glitches keep window layout.
GRACE = 15
# After this many repeats of an unchanged image (2 s, enough for its quality to settle) the
# sender drops to one frame per KEEPALIVE seconds until the next capture arrives. A lost TCP
# segment is noticed only through later ones, so at 1 s a loss stalled the stream for 0.7 s.
SETTLE_FRAMES = 2 * FPS
KEEPALIVE = 0.2
# Red, green and blue gain. The Surface panel shows a warmer white than the PC monitor;
# these values come from a photo of one white page across both screens.
WHITE = (0.922, 0.958, 1.0)
WHITE_SHADER = f"""#version 100
precision mediump float;
varying vec2 v_texcoord;
uniform sampler2D tex;
void main() {{ gl_FragColor = vec4(texture2D(tex, v_texcoord).rgb * vec3{WHITE}, 1.0); }}"""


def log(text):
    print(text, file=sys.stderr, flush=True)


def receiver_command(config):
    """The last two arguments are the host and the remote command; CursorSender relies on it."""
    return ["ssh", "-F", str(config), "-T", "-o", "ServerAliveInterval=5",
            "-o", "ServerAliveCountMax=2", "surface",
            "DISPLAY=:0 XDG_RUNTIME_DIR=/run/user/10000 "
            "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/10000/bus GST_REGISTRY_UPDATE=no "
            "exec /usr/bin/python3 /home/user/display_receiver.py"]


def surface_address(config):
    resolved = subprocess.run(["ssh", "-T", "-F", str(config), "-G", "surface"],
                              check=True, stdout=subprocess.PIPE, text=True).stdout
    return re.search(r"^hostname (\S+)$", resolved, re.MULTILINE)[1]


class CursorSender:
    def __init__(self, connection, capture, name):
        self.connection = connection
        self.capture = capture
        command = connection.command
        self.command = (command[:-2] +
                        ["-o", "ControlMaster=no", "-o", "ControlPath=none",
                         command[-2], command[-1] + " --cursor-channel " + name])
        self.process = None
        self.thread = None

    def start(self):
        self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, bufsize=0)
        os.set_blocking(self.process.stdin.fileno(), False)
        self.thread = threading.Thread(target=self.run, name="cursor-send")
        self.thread.start()

    def run(self):
        revision = -1
        previous_shape = None
        try:
            while not self.connection.done.is_set() and not self.connection.stopping.is_set():
                self.connection.check()
                if self.process.poll() is not None:
                    raise OSError("cursor SSH exited")
                current, state = self.capture.snapshot(revision)
                if current == revision:
                    continue
                header, pixels = encode_cursor(state, previous_shape)
                deadline = time.monotonic() + TIMEOUT
                for data in (header, pixels):
                    view = memoryview(data)
                    while view:
                        self.connection.check()
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError("cursor write timed out")
                        if not select.select([], [self.process.stdin], [], min(remaining, 0.2))[1]:
                            continue
                        try:
                            count = os.write(self.process.stdin.fileno(), view)
                        except BlockingIOError:
                            continue
                        if count <= 0:
                            raise OSError("cursor input closed")
                        view = view[count:]
                reply = bytearray()
                while len(reply) < 3:
                    self.connection.check()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("cursor ACK timed out")
                    if not select.select([self.process.stdout], [], [], min(remaining, 0.2))[0]:
                        continue
                    chunk = os.read(self.process.stdout.fileno(), 4 - len(reply))
                    if not chunk:
                        raise OSError("cursor output closed")
                    reply.extend(chunk)
                    if len(reply) > 3 or not b"ok\n".startswith(reply):
                        raise OSError("invalid cursor ACK")
                if state.shape is not None:
                    previous_shape = state.shape
                revision = current
        except Exception as error:
            self.connection.fail(error)

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            if self.thread is not None:
                self.thread.join()
            self.process.stdin.close()
            self.process.stdout.close()


class VirtualDisplay:
    """One Mutter virtual monitor with its PipeWire capture and cursor subscriber."""

    def __init__(self, bus, failed):
        self.bus = bus
        self.session = None
        self.subscriptions = []
        self.pipeline = None
        self.cursor = None
        self.health = None
        self.closing = False
        try:
            self._open(failed)
        except Exception:
            self.close()
            raise

    def call(self, path, interface, method, parameters=None, result=None):
        return self.bus.call_sync(DEST, path, interface, method, parameters,
                                  GLib.VariantType.new(result) if result else None,
                                  Gio.DBusCallFlags.NONE, 10000, None)

    def _open(self, failed):
        # Callbacks run on the main loop while close() may run on the relay thread.
        def report(error):
            if not self.closing:
                failed(error)

        def closed(*unused):
            report("Mutter closed the virtual display session")

        nodes = []
        added_event = threading.Event()

        def added(connection, sender, path, interface, name, parameters):
            nodes.append(parameters.unpack()[0])
            added_event.set()

        def message(gst_bus, msg):
            if msg.type == Gst.MessageType.ERROR:
                error, debug = msg.parse_error()
                report(f"capture error: {error}: {debug}")
            elif msg.type == Gst.MessageType.EOS:
                report("capture reached EOF")

        def cursor_health():
            try:
                cursor.check()
            except Exception as error:
                self.health = None
                report(f"cursor capture: {error}")
                return False
            return True

        self.session, = self.call(ROOT, DEST, "CreateSession",
                                  GLib.Variant("(a{sv})", ({},)), "(o)").unpack()
        self.subscriptions.append(self.bus.signal_subscribe(
            DEST, DEST + ".Session", "Closed", self.session, None,
            Gio.DBusSignalFlags.NONE, closed))
        properties = {"cursor-mode": GLib.Variant("u", 2), "is-platform": GLib.Variant("b", True)}
        stream, = self.call(self.session, DEST + ".Session", "RecordVirtual",
                            GLib.Variant("(a{sv})", (properties,)), "(o)").unpack()
        self.subscriptions.append(self.bus.signal_subscribe(
            DEST, DEST + ".Stream", "PipeWireStreamAdded", stream, None,
            Gio.DBusSignalFlags.NONE, added))
        self.call(self.session, DEST + ".Session", "Start")
        if not added_event.wait(TIMEOUT):
            raise RuntimeError("Mutter did not provide a PipeWire node")
        node = nodes[0]
        self.cursor = cursor = CursorCapture(node)
        self.health = GLib.timeout_add(200, cursor_health)
        self.pipeline = Gst.parse_launch(
            f"pipewiresrc path={node} use-bufferpool=false do-timestamp=true "
            f"! video/x-raw,width={WIDTH},height={HEIGHT} "
            "! glupload ! glcolorconvert ! glshader name=white ! glcolorconvert "
            # The Surface overlay always decodes BT.601, whatever the stream declares.
            "! video/x-raw(memory:GLMemory),format=NV12,colorimetry=bt601 "
            "! gldownload ! video/x-raw,format=NV12 "
            "! appsink name=latest max-buffers=1 drop=true enable-last-sample=true "
            "emit-signals=true sync=false wait-on-eos=false")
        self.pipeline.get_by_name("white").set_property("fragment", WHITE_SHADER)
        self.pipeline.use_clock(Gst.SystemClock.obtain())
        gst_bus = self.pipeline.get_bus()
        gst_bus.add_signal_watch()
        gst_bus.connect("message", message)
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError("capture failed to enter PLAYING")
        log(f"virtual display: node={node}, {WIDTH}x{HEIGHT}, {FPS} fps cap, H264 CAVLC, captured cursor")

    def close(self):
        self.closing = True
        if self.health is not None:
            GLib.source_remove(self.health)
            self.health = None
        if self.pipeline is not None:
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline = None
        if self.cursor is not None:
            self.cursor.close()
            self.cursor = None
        # Our own Stop also emits Closed; it is not a failure.
        for subscription in self.subscriptions:
            self.bus.signal_unsubscribe(subscription)
        self.subscriptions.clear()
        if self.session is not None:
            try:
                self.call(self.session, DEST + ".Session", "Stop")
            except GLib.Error as error:
                log(f"Mutter session stop: {error}")
            self.session = None


class Connection:
    """Three admission credits cover raw input, NVENC, transport and visible ACK."""

    def __init__(self, command, stopping, open_display):
        self.command = command
        self.stopping = stopping
        self.open_display = open_display
        self.capture = None
        self.cursor_capture = None
        self.cursor_sender = None
        self.cursor_socket = None
        self.cv = threading.Condition()
        self.done = threading.Event()
        self.error = None
        self.ready = False
        self.admitted = 0
        # When the newest capture that has not been sent yet arrived.
        self.arrival = None
        self.inputs = deque()
        self.pending = {}
        self.next_ack = 0
        self.first_ack_logged = False
        self.encoder = None
        self.process = None
        self.threads = []

    def fail(self, error):
        with self.cv:
            if self.error is None:
                self.error = str(error)
            self.done.set()
            self.cv.notify_all()

    def check(self):
        if self.cursor_capture is not None:
            self.cursor_capture.check()
        if self.error is not None:
            raise OSError(self.error)
        if self.stopping.is_set() or self.done.is_set():
            raise OSError("connection stopping")
        if self.process.poll() is not None:
            raise OSError("receiver exited")

    def acknowledgements(self):
        ages, wires = [], []
        payload_bytes = 0
        batch_started = time.monotonic()
        replies = bytearray()
        deadline = batch_started + TIMEOUT
        try:
            while not self.done.is_set() and not self.stopping.is_set():
                if not select.select([self.process.stdout], [], [], 0.2)[0]:
                    with self.cv:
                        oldest = next(iter(self.pending.values()), None)
                        limit = oldest[0] + TIMEOUT if oldest else deadline
                        if (not self.ready or oldest) and time.monotonic() > limit:
                            raise TimeoutError("receiver ready/visible ACK timed out")
                    continue
                chunk = os.read(self.process.stdout.fileno(), 4096)
                if not chunk:
                    raise OSError("receiver output closed")
                replies.extend(chunk)
                while b"\n" in replies:
                    line, _, rest = replies.partition(b"\n")
                    replies[:] = rest
                    if len(line) > 4096:
                        raise OSError("oversized receiver response")
                    message = json.loads(line)
                    if not isinstance(message, dict):
                        raise OSError("receiver response is not an object")
                    now = time.monotonic()
                    with self.cv:
                        if message.get("ready") is True:
                            if self.ready or any(message.get(k) != v for k, v in
                                    (("width", WIDTH), ("height", HEIGHT), ("fps", FPS),
                                     ("codec", "h264-cavlc"))):
                                raise OSError("invalid receiver readiness")
                            name = message.get("cursor_socket")
                            if (not isinstance(name, str) or len(name) > 128 or
                                    re.fullmatch(r"surface-cursor-[A-Za-z0-9_-]+", name) is None):
                                raise OSError("invalid receiver cursor socket")
                            self.cursor_socket = name
                            self.ready = True
                            batch_started = now
                        elif "ack" in message:
                            sequence = message["ack"]
                            if (not self.ready or type(sequence) is not int or
                                    sequence != self.next_ack or message.get("visible") is not True or
                                    sequence not in self.pending):
                                raise OSError("invalid or out-of-order visible ACK")
                            submitted, source_time, size = self.pending.pop(sequence)
                            self.next_ack += 1
                            self.admitted -= 1
                            if not self.first_ack_logged:
                                self.first_ack_logged = True
                                log(f"first validated ACK: seq={sequence}")
                            if source_time is not None:
                                ages.append((now - source_time) * 1000)
                            wires.append((now - submitted) * 1000)
                            payload_bytes += size
                            if self.next_ack % 100 == 0:
                                elapsed = now - batch_started
                                def stats(values):
                                    if not values:
                                        return "n=0"
                                    ordered = sorted(values)
                                    return (f"n={len(ordered)} p50={ordered[(len(ordered)-1)//2]:.1f} "
                                            f"p95={ordered[(len(ordered)*95-1)//100]:.1f} "
                                            f"max={ordered[-1]:.1f}")
                                log(f"visible ACK: frames={self.next_ack} fps={100/elapsed:.2f} "
                                    f"payload-mbps={payload_bytes*8/elapsed/1e6:.2f} "
                                    f"capture-ACK-ms {stats(ages)} wire-ACK-ms {stats(wires)}")
                                ages.clear()
                                wires.clear()
                                payload_bytes = 0
                                batch_started = now
                        else:
                            raise OSError("unexpected receiver response")
                        self.cv.notify_all()
                if len(replies) > 4096:
                    raise OSError("oversized receiver response")
        except Exception as error:
            self.fail(error)

    def captured(self, sink):
        with self.cv:
            self.arrival = time.monotonic()
            self.cv.notify_all()
        return Gst.FlowReturn.OK

    def feed(self):
        latest = self.capture.get_by_name("latest")
        source = self.encoder.get_by_name("raw")
        capture_caps = None
        period = 1 / FPS
        next_frame = time.monotonic()
        unchanged = 0
        handler = latest.connect("new-sample", self.captured)
        try:
            while not self.done.is_set() and not self.stopping.is_set():
                with self.cv:
                    while True:
                        self.check()
                        delay = next_frame - time.monotonic()
                        if unchanged >= SETTLE_FRAMES and self.arrival is None:
                            delay += KEEPALIVE - period
                        if self.admitted < CREDITS and delay <= 0:
                            break
                        self.cv.wait(min(0.2, delay) if delay > 0 else 0.2)
                    # Reserve BEFORE pulling/pushing, including all internal NVENC buffers.
                    self.admitted += 1
                    arrival, self.arrival = self.arrival, None
                sample = latest.emit("try-pull-sample", 0)
                fresh = sample is not None
                unchanged = 0 if fresh else unchanged + 1
                if sample is None:
                    sample = latest.get_property("last-sample")
                if sample is None:
                    with self.cv:
                        self.admitted -= 1
                        self.cv.wait(0.02)
                    continue
                original = sample.get_buffer()
                clock = self.capture.get_clock()
                if clock is None:
                    raise OSError("capture has no clock")
                host_now = time.monotonic()
                running_now = clock.get_time() - self.capture.get_base_time()
                # Mutter's buffer timestamps do not advance, so age counts from arrival here.
                source_time = arrival if fresh else None
                actual_caps = sample.get_caps()
                if capture_caps is None:
                    capture_caps = actual_caps.copy()
                    structure = capture_caps.get_structure(0).copy()
                    structure.remove_field("framerate")
                    encoder_caps = Gst.Caps.from_string(
                        structure.to_string().removesuffix(";") + f", framerate=(fraction){FPS}/1")
                    source.set_property("caps", encoder_caps)
                    log(f"raw encoder caps: {encoder_caps.to_string()}")
                elif not capture_caps.is_equal(actual_caps):
                    raise OSError("capture caps changed during connection")
                # Own timing metadata, but share pixel memory and VideoMeta.
                buffer = original.copy()
                buffer.pts = running_now
                buffer.dts = running_now
                buffer.duration = Gst.SECOND // FPS
                buffer.unset_flags(Gst.BufferFlags.DISCONT)
                with self.cv:
                    self.check()
                    self.inputs.append((source_time, host_now))
                result = source.emit("push-buffer", buffer)
                buffer = original = sample = None
                if result != Gst.FlowReturn.OK:
                    raise OSError(f"raw encoder push failed: {result}")
                # Never catch up with a burst after an ACK or capture delay.
                next_frame += period
                now = time.monotonic()
                if next_frame < now:
                    next_frame = now + period
        except Exception as error:
            self.fail(error)
        finally:
            latest.disconnect(handler)

    def send(self, data, deadline):
        view = memoryview(data)
        while view:
            self.check()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("SSH write timed out")
            if not select.select([], [self.process.stdin], [], min(remaining, 0.2))[1]:
                continue
            try:
                count = os.write(self.process.stdin.fileno(), view)
            except BlockingIOError:
                continue
            if count <= 0:
                raise OSError("receiver input closed")
            view = view[count:]

    def run(self):
        try:
            self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, bufsize=0)
            os.set_blocking(self.process.stdin.fileno(), False)
            reader = threading.Thread(target=self.acknowledgements, name="visible-ack")
            self.threads.append(reader)
            reader.start()
            with self.cv:
                while not self.ready:
                    self.check()
                    self.cv.wait(0.2)
            # The monitor appears only once a receiver is ready to show it.
            self.capture, self.cursor_capture = self.open_display()
            self.cursor_sender = CursorSender(self, self.cursor_capture, self.cursor_socket)
            self.cursor_sender.start()
            self.encoder = Gst.parse_launch(
                "appsrc name=raw format=time is-live=true block=true max-buffers=1 "
                "max-bytes=0 max-time=0 "
                "! nvh264enc cabac=false bframes=0 rc-lookahead=0 weighted-pred=false "
                "zerolatency=true tune=ultra-low-latency preset=p4 rc-mode=cbr bitrate=12000 "
                # Lossless transport and one encoder per connection need no periodic intra frame;
                # each one visibly blurs a still image until its quality recovers.
                "vbv-buffer-size=400 repeat-sequence-header=true gop-size=-1 "
                "! video/x-h264,profile=baseline,stream-format=byte-stream,alignment=au "
                "! appsink name=encoded max-buffers=1 drop=false sync=false wait-on-eos=false")
            self.encoder.use_clock(self.capture.get_clock())
            self.encoder.set_start_time(Gst.CLOCK_TIME_NONE)
            self.encoder.set_base_time(self.capture.get_base_time())
            if self.encoder.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
                raise OSError("encoder failed to enter PLAYING")
            feeder = threading.Thread(target=self.feed, name="raw-admission")
            self.threads.append(feeder)
            feeder.start()
            sink = self.encoder.get_by_name("encoded")
            gst_bus = self.encoder.get_bus()
            sequence = 0
            logged_caps = False
            while True:
                self.check()
                message = gst_bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
                if message:
                    if message.type == Gst.MessageType.ERROR:
                        error, debug = message.parse_error()
                        raise OSError(f"encoder: {error}: {debug}")
                    raise OSError("encoder reached EOF")
                sample = sink.emit("try-pull-sample", Gst.SECOND // 5)
                if sample is None:
                    with self.cv:
                        if self.inputs and time.monotonic() - self.inputs[0][1] > TIMEOUT:
                            raise TimeoutError("encoder output timed out")
                    continue
                buffer = sample.get_buffer()
                size = buffer.get_size()
                if not 1 <= size <= MAX_AU:
                    raise OSError(f"invalid encoded AU length: {size}")
                if not logged_caps:
                    log(f"encoded caps: {sample.get_caps().to_string()}")
                    logged_caps = True
                with self.cv:
                    if not self.inputs:
                        raise OSError("encoded AU without admitted raw frame")
                    source_time, _ = self.inputs.popleft()
                    submitted = time.monotonic()
                    self.pending[sequence] = (submitted, source_time, size)
                # Only compressed bytes cross Python; decoded/raw pixels are never mapped.
                payload = buffer.extract_dup(0, size)
                self.send(FRAME.pack(sequence, size), submitted + TIMEOUT)
                self.send(payload, submitted + TIMEOUT)
                sequence += 1
        finally:
            self.done.set()
            with self.cv:
                self.cv.notify_all()
            if self.cursor_sender is not None:
                self.cursor_sender.close()
            # Release a blocked push before joining its producer.
            if self.encoder is not None:
                self.encoder.set_state(Gst.State.NULL)
            if self.process is not None:
                if self.process.poll() is None:
                    self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
                for pipe in (self.process.stdin, self.process.stdout):
                    pipe.close()
            for thread in self.threads:
                thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh-config", type=Path,
                        default=Path(__file__).resolve().parent.parent / "device/ssh_config")
    args = parser.parse_args()
    if not args.ssh_config.is_file():
        parser.error(f"{args.ssh_config} missing; run ./surface setup")
    ssh = receiver_command(args.ssh_config)
    Gst.init(None)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    loop = GLib.MainLoop()
    stopping = threading.Event()
    status = 0

    def stop():
        stopping.set()
        loop.quit()
        return False

    def failed(error):
        nonlocal status
        log(f"display sender: {error}")
        if not stopping.is_set():
            status = 1
        stop()

    def locked():
        """GNOME refuses new virtual monitors exactly while its lock screen is active."""
        try:
            return bus.call_sync("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver",
                                 "org.gnome.ScreenSaver", "GetActive", None,
                                 GLib.VariantType.new("(b)"), Gio.DBusCallFlags.NONE,
                                 2000, None).unpack()[0]
        except GLib.Error as error:
            # Without GNOME Shell there is no virtual monitor either.
            log(f"lock state unavailable: {error}")
            return True

    def reachable():
        # The SSH config picks the cable or Wi-Fi, and the answer changes while the sender runs.
        host = surface_address(args.ssh_config)
        try:
            socket.create_connection((host, 22), timeout=1).close()
        except OSError:
            return False
        return True

    def relay():
        display = None
        # When the last receiver that showed the display went away.
        lost = None

        def open_display():
            nonlocal display, lost
            if display is None:
                display = VirtualDisplay(bus, failed)
            lost = None
            return display.pipeline, display.cursor

        try:
            while not stopping.is_set():
                if display is not None and lost is not None and time.monotonic() - lost > GRACE:
                    log(f"receiver absent for {GRACE} s; removing virtual display")
                    display.close()
                    display = lost = None
                # A receiver started while the PC is locked could only fail, and would keep
                # waking the Surface's screen.
                if (display is not None or not locked()) and reachable():
                    try:
                        Connection(ssh, stopping, open_display).run()
                    except Exception as error:
                        if not stopping.is_set():
                            log(f"receiver disconnected: {error}")
                    if display is not None and lost is None:
                        lost = time.monotonic()
                stopping.wait(PROBE_INTERVAL)
        except Exception as error:
            GLib.idle_add(failed, f"relay: {error}")
        finally:
            if display is not None:
                display.close()

    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, stop)
    worker = threading.Thread(target=relay, name="receiver-reconnect")
    worker.start()
    try:
        loop.run()
    finally:
        stopping.set()
        worker.join()
    return status


if __name__ == "__main__":
    sys.exit(main())
