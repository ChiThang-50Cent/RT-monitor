> **Archived 2026-11-30.** SF-008 design handoff (external measurement + profiling design).
> SF-009 implementation is active in `/AI-HANDOFF.md`.

# AI-HANDOFF

**Task:** SF-008 (revised) — full boot profiling: instrumentation design
**Status:** `REVIEW_REQUIRED`
**Next actor:** CHATGPT (design review) → OWNER (approve building/deploying the diagnostic bundle) → LOCAL_AGENT
**Date:** 2026-11-30T22:28–22:45, Asia/Saigon · **Author:** LOCAL_AGENT
**Hardware state:** powered on and displaying; USB host mode via `eth0 10.42.0.2/24`; normal sender.
**Device mutations in SF-008:** none. Design and read-only audit only. No reboot, release, EFI change,
or persistent diagnostic write. The external measurement harness remains prepared, not run.
**Frozen:** APX, E2, USB and infrastructure work.

---

## 1. Audit result (what can be observed today)

| Layer | Accessible now | Why |
| --- | --- | --- |
| UEFI firmware | **no** | no performance log/timer/debug port; `efi=noruntime`, no efivarfs; closed firmware |
| EFI chain | panel only | BootShim prints `[Load]`/`[Hook]` lines without timestamps; bootmgfw/BCD/shell/startup.nsh |
| Retained EFI research | repo only | `efi-load-request-probe` = byte-patched BootShim + synthetic smoke traces (load requests, not timing); no source |
| Kernel | **no** | `dmesg_restrict=1`, tracefs 0700 root; `PSTORE_RAM`/`PSTORE_CONSOLE` not set so pstore is empty |
| Initramfs | source only | shell script, fixed in the installed release |
| Userspace | start times only | `/proc/<pid>/stat`; no rc_logger, no per-frame receiver timestamps |
| First frame | journal aggregate | 100-frame batches; video is the only precise source |

Kernel config already has everything needed: `BOOTTIME_TRACING`, `FTRACE`, `FUNCTION_TRACER`,
`FUNCTION_GRAPH_TRACER`, `DYNAMIC_FTRACE`, `BOOT_CONFIG`, `PRINTK_TIME`, `EARLY_PRINTK`,
`SERIAL_EARLYCON`, `CONFIG_CONSOLE_LOGLEVEL_DEFAULT=7`, `LOG_BUF_SHIFT=17`. No kernel rebuild is needed
for D1/D2.

## 2. Instrumentation design (details: `docs/agent-history/SF-008/full-boot-profiling.md`)

**D1 — minimal diagnostic extension bundle (no kernel rebuild, no disk writes):**
1. Initramfs markers `mark() { printf '<6>SF008 %s %s\n' "$(cut -d' ' -f1 /proc/uptime)" "$*" > /dev/kmsg; }`
   around: init, proc/sys/dev, module load, UUID wait (attempts/found), boot mount, release parse,
   descriptor read/verify, base SHA-256 start/end, extension SHA-256 start/end, base/extension squashfs
   mounts, tmpfs, overlay, media move, switch_root.
2. Cmdline adds `initcall_debug loglevel=4 log_buf_len=1M` (initcall durations in the ring buffer;
   debug lines kept off the 115200 console so the measurement is not distorted; 1 MiB buffer prevents
   wrap).
3. `echo 0 > /proc/sys/kernel/dmesg_restrict` in the initramfs so the authenticated `user` can read
   dmesg after SSH (diagnostic bundle only).
4. Optional: `rc_logger=yes`/`rc_verbose=yes` on the RAM overlay and a receiver first-frame stderr line.

**D2 — only if gaps remain:** boot-time `trace_event=block:block_rq_issue,block:block_rq_complete`
(no rebuild) read through a bounded `surface-boot-trace` root helper; no global function_graph (it would
multiply boot time).

**EFI layer:** firmware internal time is **unobservable**; EFI stages are anchored only by the first
panel pixel, BootShim console lines and the first kernel printk, correlated through a video frame that
includes a host clock. The retained patched BootShim is a load-request probe, not a timer; deploying it
is a separate signed/recovery-gated experiment.

## 3. Clock correlation and timeline

- Host monotonic `T0` at the press + PC monitor clock visible in the video → video↔host.
- First kernel printk's video time ↔ its `[s]` timestamp → kernel↔host; confirmed by the authenticated
  anchor (`auth − /proc/uptime`).
- `/proc/<pid>/stat` start times (kernel ticks) for userspace; journal for the receiver; video for the
  first frame.
- Every interval carries `source` and `uncertainty`; unobservable intervals (press→first light,
  firmware internals, EFI stub/decompress unless printed) are listed as `unobservable`, never estimated
  as measured.

## 4. What needs a diagnostic release

| Change | Release? | Kernel rebuild? | Persistent write? |
| --- | --- | --- | --- |
| initramfs markers | yes (new initramfs in an extension) | no | no (ring buffer) |
| `initcall_debug loglevel=4 log_buf_len=1M` | yes (startup.nsh) | no | no |
| `dmesg_restrict=0` | yes (initramfs line) | no | no |
| D2 block trace | yes (cmdline) + optional helper | no | no |
| EFI timing | no release; video only | n/a | no |

The bundle is additive over the frozen base and uses the existing E2 installer backup/receipt/restore
path; the current `406ba…` release, EFI assets, Nura and extlinux stay untouched. Rollback restores the
previous startup.nsh and removes the new namespace.

## 5. Request

1. **Review the design** (D1 scope, cmdline options, marker set, correlation math, unobservable list).
2. If accepted, **approve building D1 offline** (no deploy): one extension bundle over `6258b2a5368a`
   with the instrumented initramfs and cmdline. Building changes no device state.
3. Deployment and the single cold boot remain a separate owner approval after the bundle is reviewed.

Open questions: does the UEFI expose any boot log (none found); does the EFI stub print on this panel
(would split stub/decompress); is `log_buf_len=1M` accepted; are the `/dev/kmsg` markers early enough.

## 6. Evidence index

| Artifact | Path |
| --- | --- |
| Full profiling design | `docs/agent-history/SF-008/full-boot-profiling.md` |
| External measurement procedure (prepared) | `docs/agent-history/SF-008/measurement-procedure.md` |
| Harness / tests | `lab/boot-timing.py`, `tests/test_boot_timing.py` |
| Retained EFI research | `nura/coldboot/efi-load-request-probe/` |
| Kernel config | `surface-kernel.config` |

## 7. Change log

- 2026-11-30T22:28–22:45 · LOCAL_AGENT · SF-008 revised: audited firmware/EFI observability, kernel
  tracing config and live access, initramfs operations and userspace timing; designed D1/D2, clock
  correlation and the unified timeline schema; identified exactly what needs a diagnostic release and
  what remains unobservable. Read-only; nothing deployed.
