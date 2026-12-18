> **Archived 2026-12-01.** SF-009 profiler development is SUSPENDED (work preserved).
> Active investigation: `/AI-HANDOFF.md` (SF-010).

# AI-HANDOFF

**Task:** SF-009 — Implement Boot Profiling (bounded correctness pass; deployment HOLD)
**Status:** `REVIEW_REQUIRED`
**Next actor:** CHATGPT (re-review) → OWNER (deploy approval) → LOCAL_AGENT
**Date:** 2026-11-30T23:32–23:46, Asia/Saigon · **Author:** LOCAL_AGENT
**Git HEAD:** `e9a4847b917d677f7583e0e567a7092f9c61773d`; tree dirty, files below untracked.
**Host:** `vmn-ubuntu`; display service running (owner's display), sender code edited but **not restarted**.
**Device:** Surface on and displaying at 23:45 (uptime 11,272 s); USB host mode; no mutation this pass.
**Frozen:** APX/E2/USB/EFI; no deploy, reboot or display interruption. Deployment remains on HOLD.

---

## 1. Review response (each item ACCEPT with evidence)

| # | Item | Result |
| --- | --- | --- |
| 1 | Restore production mount moves | **ACCEPT.** `/init` rebuilt from `appliance/initramfs/init`: **0 removed/changed lines, 48 added marker lines**; lower squashfs and `/overlay_tmpfs` `mount --move` block restored. `diff` + `tests/test_boot_diag_init.py` (ordered-subsequence test) guard it. |
| 2 | Remove `/dev/mem` TMR read | **ACCEPT.** No `/dev/mem`, `tmr_hex` or `0x60005010` in the candidate init (regression test). The earlier endian/delay issue is gone with the code. |
| 3 | Fail-closed trace validation | **ACCEPT.** `run_valid` requires harness+collector boot id (equal), expected release (present+equal), all required markers, first validated ACK + Xorg readiness, harness valid; journal filtered by `_BOOT_ID` and run bounds. Tests cover each missing-item case. |
| 4 | Actual first valid ACK log | **ACCEPT.** `surface-gud/display_sender.py` logs `first validated ACK: seq=<n>` once per `Connection`; the harness consumes that line; the 100-frame aggregate is not relabelled. Behavioral test with a pipe-backed fake process. |
| 5 | Replace/minimize sampler; distinguish duration/wait/readiness | **ACCEPT.** Polling sampler deleted; one-shot `surface-boot-mark` service writes `userspace_start`. Service timing = `/proc/<pid>/stat` starttime/HZ (kernel clock) vs protocol readiness (pinned auth, `xset q`, first ACK); dependency wait vs start→ready. No socket/TCP-port claims. |
| 6 | Deployment-plan corrections | **ACCEPT.** Host-side trace redirect (`ssh ... 'trace' > file`), exact `RUN`/`SUMMARY` paths (no globs), receipt restore without `inspect`, and cable rule: unplug A-A only after UMS exits and the whole-disk unmount check. Sender restart added to preflight. |

## 2. Final Linux diagnostic candidate

| Field | Value |
| --- | --- |
| Release | `15ee7e9b9f2cec2f5e5e0a58` |
| Bundle | `~/surface-releases/boot-diag-sf009/15ee7e9b9f2cec2f5e5e0a58` |
| Built from | `406ba…`; base `6258b2a5368a`; zImage/DTB/EFI unchanged |
| extension / initramfs / descriptor | `95634434…` / `a7dbfc0f…` / `9c78ee6f…` |
| Additions | `surface-boot-trace` (collector), `surface-boot-mark` (service + sysinit symlink), one doas rule; markers + `initramfs_final`; cmdline `initcall_debug loglevel=4 log_buf_len=1M boot_diag=sf009` |
| Validation | `load_bundle` OK, `sha256sum -c` 5/5, init diff additive-only, no E2 files |
| Tests | **168 host tests OK** |

## 3. EFI research (separate; not in the candidate)

- BootShim is PE32 **ARMNT (0x1c4)**. LLVM 22.1.8 clang compiles `--target=armv7-windows-msvc` to ARMv7
  COFF (matching machine); `lld` exists but fails on missing `libxml2.so.2` (system has only .so.16), and
  `gnu-efi` is absent → **compile proven, PE link blocked**.
- Probe design is real `LoadImage`/`StartImage` hooks (not three reads), record with signed 32-bit wrap,
  magic-last commit, CRC, and an `AllocatePages`-claimed page reserved by the diagnostic DTB (no
  unallocated hardcoded RAM). Continuity is to be proven in the separate experiment, not inferred.
- No EFI build/execution occurred. Record/wrap/CRC tests pass.

## 4. Commands and tests actually run

- `python3 -m unittest discover -s tests` → **168 OK**.
- Candidate: `load_bundle`, `sha256sum -c`, `unsquashfs -lln`, `cpio` extraction + `diff` (0 removals).
- Toolchain: `clang --version`, `--target=armv7-windows-msvc -c`, `ld.lld --version` (libxml2 error),
  BootShim PE machine read.
- Not run: boot, deploy, TMR/probe execution, sender restart, journal capture, harness run.

## 5. Open questions / next gate

- Owner must approve: sender restart, one APX/UMS install with receipt backup, one cold boot, rollback if
  needed. Deployment remains HOLD until re-review and approval.
- `libxml2.so.2` (or another PE linker) is needed before the EFI probe can be built; that is a separate
  tooling decision, not part of this deploy.

## 6. Evidence index

| Artifact | Path |
| --- | --- |
| Release record | `docs/agent-history/SF-009/diagnostic-release.md` |
| Deployment plan | `docs/agent-history/SF-009/deployment-plan.md` |
| EFI research | `docs/agent-history/SF-009/efi-observability.md` |
| Init preservation test | `tests/test_boot_diag_init.py` |
| Parser/validation tests | `tests/test_boot_timeline.py` |
| Harness/sender tests | `tests/test_boot_timing.py`, `tests/test_sender_ack.py` |
| EFI record | `lab/boot-diag/efi-timer-probe/{sf9_record.c,sf9_record.h,record.py,README.md}` |
| Example timeline | `docs/agent-history/SF-009/example-timeline.json` |
| Candidate | `~/surface-releases/boot-diag-sf009/15ee7e9b9f2cec2f5e5e0a58` |

## 7. Change log

- 2026-11-30T23:32–23:46 · LOCAL_AGENT · Bounded correctness pass: production-preserving init (mount
  moves restored), TMR read and polling sampler removed, fail-closed validation with journal boot
  filtering, sender first-validated-ACK log, deployment-plan corrections, separate EFI record research.
  No hardware mutation; deployment HOLD honored.
