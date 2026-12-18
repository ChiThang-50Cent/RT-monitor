# SF-008 — full boot profiling: instrumentation design (no deployment)

Read-only audit and design. The display stayed up; no reboot, no release, no EFI change, no persistent
write. The goal is a root-cause timeline with nested stages, not external milestone timing.

## 1. Observability audit (what exists, what is reachable now)

| Layer | Existing facility | Reachable now | Verdict |
| --- | --- | --- | --- |
| Firmware (UEFI) | Surface UEFI has no exposed performance log, timer interface or debug port; `efi=noruntime` and no efivarfs; the firmware is a closed black box | no | **video only**; no firmware-internal attribution possible |
| EFI chain | BootShim prints `[Load]`/`[Hook]` lines to the UEFI console (panel); bootmgfw/BCD/shell/startup.nsh print or wait | panel/video | **video + console only**; BootShim has no timestamps |
| Retained EFI research | `nura/coldboot/efi-load-request-probe/` = byte-patched BootShim (allowlist) with synthetic native smoke traces of LoadImage/StartImage; `nv-efi-kernel-probe` manifest; no source | repository | usable as a *load-request* probe, **not** a timer; deploying it needs a signed/approved experiment |
| Kernel | `CONFIG_BOOTTIME_TRACING=y`, `FTRACE=y`, `FUNCTION_TRACER=y`, `FUNCTION_GRAPH_TRACER=y`, `DYNAMIC_FTRACE=y`, `BOOT_CONFIG=y`, `PRINTK_TIME=y`, `EARLY_PRINTK=y`, `SERIAL_EARLYCON=y`; `PSTORE_RAM`/`PSTORE_CONSOLE` **not set** | no: `dmesg_restrict=1`, tracefs 0700 root | **needs a diagnostic cmdline + read access**; no kernel rebuild |
| Initramfs | `appliance/initramfs/init` is plain shell with explicit operations | source | **needs initramfs markers** (new bundle) |
| Userspace | per-process start times in `/proc/<pid>/stat`; OpenRC service order; no rc_logger | yes (start times) | usable now; OpenRC logger optional |
| Display/first frame | sender journal `encoded caps` / 100-frame batches; no per-frame timestamp | yes (aggregate) | **video primary**, journal estimate only |

## 2. Earliest observable boundary and clock correlation

- **Earliest device boundary**: the first panel pixel after the Power press. Before it, the UEFI firmware
  initialises with no observable output; that interval (press → first light) is firmware time
  (`UNOBSERVABLE` internally).
- **Earliest EFI-chain boundary**: the first BootShim console line (after bootmgfw/BCD).
- **Earliest kernel boundary**: the first kernel console line (printk), or `start_kernel` via the
  authenticated anchor (`auth − /proc/uptime`). The EFI stub and XZ decompression happen before
  `start_kernel` and stay unobservable unless the stub prints on the panel.
- **Correlation**:
  1. Host monotonic `T0` at the press (harness) and the PC monitor showing a live clock/countdown in the
     video frame → every video frame maps to host time (± one frame).
  2. Panel events (first light, BootShim lines, shell text, kernel lines, desktop) get host-correlated
     video timestamps.
  3. Kernel `printk` timestamps (`[ 12.345678]`) and initramfs markers carrying `/proc/uptime` map the
     kernel clock; the first kernel line's video time gives the kernel↔host offset, confirmed by the
     auth anchor.
  4. Userspace `/proc/<pid>/stat` start times are in kernel ticks; the same offset maps them to host.
  5. The 100-frame batch is **not** used as a first-frame timestamp; the video is.

## 3. Instrumentation design

### D1 — minimal diagnostic release (no kernel rebuild, no disk writes)

Changes, all in a throwaway extension bundle over the frozen base:

1. **Initramfs markers** in `appliance/initramfs/init`:
   ```
   mark() { printf '<6>SF008 %s %s\n' "$(cut -d' ' -f1 /proc/uptime)" "$*" > /dev/kmsg; }
   ```
   Wrapped around each operation: init start, proc/sys/dev mounted, module load (count/time), boot-device
   wait (start, each attempt count, found), boot mount, release-id parse, descriptor read, descriptor
   verify, base SHA-256 (start/end), extension SHA-256 (start/end), base mount, extension mount, tmpfs,
   overlay, media/boot move, switch_root. `verify_hash` gets start/end marks per file so the 167 MiB
   hash is separable from the extension.
2. **Cmdline** (startup.nsh): `initcall_debug loglevel=4 log_buf_len=1M` added.
   `initcall_debug` prints each initcall's duration to the ring buffer; `loglevel=4` keeps debug lines
   off the 115200 console (avoids seconds of serial output that would distort the measurement);
   `log_buf_len=1M` prevents the 128 KiB ring from wrapping away early lines.
3. **dmesg access**: `echo 0 > /proc/sys/kernel/dmesg_restrict` in the initramfs (RAM-only, diagnostic
   bundle only) so the authenticated `user` can read the ring buffer after SSH.
4. Optional userspace marker: `rc_logger=yes`/`rc_verbose=yes` in the diagnostic `/etc/rc.conf` (log on
   the RAM overlay) and a receiver `{"event":"first-frame"}` stderr line.

Overhead: markers are ring-buffer writes (µs); initcall_debug adds a line per initcall but no console
output at loglevel 4; no disk writes, no pstore, no ftrace overhead in D1.

### D2 — optional deeper kernel tracing (only if D1 leaves gaps)

- `trace_event=block:block_rq_issue,block:block_rq_complete` for eMMC I/O around the hash and mounts
  (boot-time tracing, `CONFIG_BOOTTIME_TRACING` already enabled; no rebuild).
- Read via a bounded root helper (`surface-boot-trace`) with a doas rule that only dumps
  `/sys/kernel/tracing/trace`; or a bootconfig (`CONFIG_BOOT_CONFIG=y`) appended to the initrd.
- Avoid `ftrace=function_graph` globally: on this SoC it multiplies boot time and would invalidate the
  measurement.

### EFI layer

No diagnostic release can instrument the stock firmware. Options, in order:
1. **Video + console** (no change): first light, BootShim lines, shell text, kernel lines — gives the
   EFI-chain envelope and the firmware black-box interval.
2. **Retained patched BootShim** (`efi-load-request-probe`, byte allowlist, unsigned): would add
   load-request traces to the console, still without timestamps; deploying it needs signing/approval and
   a recovery plan — **not part of D1/D2**.
3. A custom signed BootShim with a timer would require source, signing keys and a new boot experiment;
   out of scope.

## 4. Unified timeline schema

NDJSON events, then a nested summary:

```json
{"stage":"firmware","start":"T0","end":"first-light","source":"video","uncertainty_ms":33}
{"stage":"efi.bootmgr","start":"...","end":"...","source":"video","uncertainty_ms":33}
{"stage":"kernel.init","start":"start_kernel","end":"init.enter","source":"auth-anchor|printk","uncertainty_ms":5}
{"stage":"initramfs.modules","start":1.23,"end":1.29,"source":"SF008 marker","uncertainty_ms":1}
{"stage":"initramfs.base_sha256","start":2.10,"end":8.40,"source":"SF008 marker","uncertainty_ms":1}
{"stage":"userspace.udev","start":11.07,"end":11.4,"source":"/proc starttime","uncertainty_ms":10}
{"stage":"display.first_frame","start":"...","end":"...","source":"video","uncertainty_ms":17}
{"stage":"unobservable","what":"press→first-light firmware","reason":"no firmware log/timer"}
```

Every interval carries `source` and `uncertainty`; intervals with no source are listed as
`unobservable`, never estimated as measured.

## 5. What needs a diagnostic release

| Change | Needs release? | Kernel rebuild? | Persistent write? |
| --- | --- | --- | --- |
| initramfs stage markers | yes (new initramfs in the extension) | no | no (ring buffer) |
| `initcall_debug loglevel=4 log_buf_len=1M` | yes (cmdline in startup.nsh) | no | no |
| `dmesg_restrict=0` | yes (initramfs line) | no | no |
| D2 block trace events | yes (cmdline) + optional helper | no | no |
| rc_logger / receiver marker | yes (overlay) | no | RAM overlay only |
| EFI timing | no release (video); patched BootShim is a separate experiment | n/a | no |

Preservation: the diagnostic bundle is additive (`appliance/<id>/` + startup.nsh) over the frozen base;
the E2 installer's backup/receipt/restore path applies; the current `406ba…` release, EFI assets, Nura
and extlinux remain untouched. Rollback restores the previous startup.nsh and removes the new namespace.

## 6. Measurement plan after approval

1. Build D1 offline (extension bundle), validate hashes, do **not** deploy.
2. Owner-approved install + one cold boot with the video and the SF-008 harness.
3. After SSH: `dmesg` (markers + initcall lines + printk) + `/proc` start times + journal + video.
4. Assemble the timeline; compare with the SF-008 external milestones; if a stage is still ambiguous,
   decide whether D2 or the BootShim experiment is justified.
5. Roll back to `406ba…` (or keep the diagnostic bundle only as long as needed).

## 7. Open questions

1. Does the Surface UEFI expose any boot log at all (none found; no runtime, no variables)?
2. Does the EFI stub print to the panel on this firmware (would split stub/decompress from firmware)?
3. Is `log_buf_len=1M` accepted by this kernel (verify at boot; fallback 512K)?
4. Do the initramfs `/dev/kmsg` markers reach the ring buffer before `dmesg_restrict=0` applies (yes:
   the sysctl only affects reads).
5. Is the video frame rate enough to split the EFI stages (BootShim lines are seconds apart)?
