> **Archived 2026-11-30.** SF-004 handoff as reviewed. **Correction:** its option D (lab DTB makes
> cable insertion safe) is withdrawn; see `docs/agent-history/SF-005/electrical-protection.md`.

# AI-HANDOFF

**Task:** SF-004 — Final Preflight and Hardware Acceptance (fixes complete, one approval outstanding)
**Status:** `OWNER_ACTION_REQUIRED`
**Next actor:** OWNER (choose the electrical option + approve E2/session) → LOCAL_AGENT (execute with evidence)
**Date:** 2026-11-30T13:53–14:35, Asia/Saigon · **Author:** LOCAL_AGENT
**Hardware state:** unchanged — A-A cable connected, Surface panel black/off (owner), no USB device,
not on Wi-Fi.
**Device mutations in SF-004:** none. No power-on, reboot, install or flash. No host security change.
**Repository state:** HEAD `e9a4847b917d…`; tracked edits: `.gitignore`, `doas.conf`, `verify-boot.sh`,
both `display_receiver.py` copies, `tests/test_power_control.py`. New: admission modules, helper,
`surface-lock` service + runlevel symlink, tests, SF-004 docs. Nothing committed.
**Archives:** SF-001–SF-003 handoffs under `docs/agent-history/*/report.md`.

---

## 1. SF-003 review fixes

| # | Required fix | What changed |
| --- | --- | --- |
| 1 | Admission lock was a check, not a lifetime lease | `surface_admission.acquire_lease()` takes `LOCK_SH` and **holds the fd for the process lifetime**; both receiver copies acquire at import time; the cursor channel shares the process. `/etc/init.d/surface-lock` creates `/run/surface-reboot.lock` root:root 0644 at boot (runlevel `boot`, before sshd), **truncating in place, never unlinking**, so a restart cannot orphan a live lease. The helper takes `LOCK_EX` on the same inode and **refuses a missing lock file** instead of creating it. Both acquisition orders, missing files and non-regular paths are tested with a child process holding the lease. |
| 2 | `verify-boot.sh` hardcoded `user@10.42.0.2` | `verify-boot.sh RELEASE_ID [TARGET]`, default `user@10.42.0.2`; always `-o HostKeyAlias=10.42.0.2` with `StrictHostKeyChecking=yes` and the pinned known-hosts file. Tests assert the argv for Wi-Fi and default targets and reject `ssh-keyscan`/disabled checking. |
| 3 | Electrical safety: SSH loss/black panel prove nothing | `electrical-safety.md` rewritten. The 10 s window is **rejected**: U-Boot's `usb start` binds USB1 as host, the UEFI firmware is unaudited, and a returned syscall prints `{"event":"syscall-returned",…}` (not "reboot syscall failed"), so neither SSH loss nor timing proves device mode. Safe options: **C. defer** software APX, **D. install the lab DTB first**, or **B. continuous VBUS observation**. The U-Boot UMS audit confirmed the OTG/VBUS interlock (`ehci-tegra.c:282-307`) and its unverified sensor dependency. |
| 4 | `efivarfs` allowlisted | `efivarfs` and `pstore` removed; both writable now refuse as unknown backing. Remaining entries are RAM-only kernel/filesystem interfaces; `sysfs`/`debugfs` can mutate kernel state but carry no NVRAM persistence, recorded as residual. |
| 5 | UMS unmount checked by UUID grep | Step 5 resolves `/dev/disk/by-uuid/17C0-8631`, then checks `findmnt --source`, `lsblk MOUNTPOINTS`, and every `/proc/mounts` source resolved with `readlink -f`; no `*.surface-txn` may remain. |
| 6 | Rebuild and independently review the exact final source + bundle | Rebuilt as `e2344598…`; host suite **110 tests OK**; 15/15 payload hashes; every embedded file matches the repo. The independent pass reviewed the pre-fix build and its findings (surface-lock inode replacement, UMS check, electrical draft) are fixed in this build; a final re-check of the deltas was performed and confirmed. See §3. |

---

## 2. Final E2 release (built offline, not installed)

- **Release:** `e234459872e96dca6880050a`, extension over frozen base `6258b2a5368a`
  (base sha256 `48e1fb2c…`, unchanged).
- **Manifest sha256:** `e295fafed29abbceca5d635a7006472b02d8d23690c74bc227179362c2b8822e`;
  all 15 entries re-hashed: no mismatch.
- **Contents:** helper 0755 (13 178 B, refuses a missing lock), `doas.conf` 0400 with the zero-argument
  rule, `surface-lock` init 0755 (600 B) + boot runlevel symlink, admission 0644 (3 916 B), receiver
  0755 (14 614 B) with the import-time lease. No `lib/modules`, no whiteouts, no special files.
- **Change set vs the installed `406ba…`:** new `appliance/e23445…/` namespace, `startup.nsh`,
  `surface-appliance-internal.id`, new extension. `EFI/**`, base, Nura, extlinux, p2 untouched; the
  earlier bundles still verify.
- **Space:** ≈ **35.25 MiB** (4 KiB) / **35.40 MiB** (8 KiB) including the 15 MiB reserve; p1 free
  space last recorded 110 144 KiB.
- **Rollback:** `internal-efi-pc.py restore --backup <dir>`.

Record: `docs/agent-history/SF-004/e2-release.md`.

---

## 3. Verification

| Check | Result |
| --- | --- |
| Host suite | **110 tests OK** |
| Bundle | 15/15 hashes; embedded helper/admission/receiver/doas/surface-lock byte-identical to the repo; modes/owners confirmed |
| Preserved assets | frozen base `48e1fb2c…`; `406ba…` bundle 15/15 unchanged |
| Independent pass | CONFIRMED the final `e2344598…` build: service inode fix, missing-lock refusal, corrected electrical text, 15/15 hashes, embedded files byte-identical, modes/owners, no `lib/modules`. Its earlier findings (inode replacement, helper creation, UMS check, electrical draft) are all closed; only three stale doc references were found, and fixed |
| Not run | installer preflight/install, any boot, any hardware check, any VBUS measurement |

---

## 4. The single approval request

1. **Approve installing E2 `e2344598…`** (persistent p1 change, host-side backup + restore path).
2. **Approve the physical session** in `docs/agent-history/SF-004/hardware-session.md`: one Power
   press; one Power+Volume Up APX entry + cable insertion; one UMS menu selection; one U-Boot *reboot*
   selection; cable removal.
3. **Choose the electrical option for the software-APX step:**
   - **C. Defer** (recommended now): run steps 1–7 (baseline, APX, U-Boot, install E2, boot/verify E2),
     then stop before step 8. Software APX is finished after a lab-DTB release.
   - **D. Lab DTB first**: build and install the separate USB1-off release first, then run step 8 with
     no insertion risk.
   - **B. Continuous measurement**: you provide a meter and watch the Surface port through insertion;
     a one-shot reading is not accepted.
   The timed-window option is **rejected**; step 8 must not run on it.
4. **Acknowledge** that a failed trigger is indistinguishable from success without a meter or the lab
   DTB, and that the runbook then stops and reports rather than retrying.

Then perform when ready: **unplug the A-A cable and press Power once** (step 1). I take the host side
and update this file after every transition.

---

## 5. Session outline

Full commands and stop points: `docs/agent-history/SF-004/hardware-session.md`.

1. Baseline boot, Wi-Fi discovery, `verify-boot.sh` with the Wi-Fi target.
2. Wi-Fi verification and state capture.
3. Clean `poweroff`, **Power+Volume Up** APX, cable insertion.
4. `load-uboot.sh` once.
5. **Mount internal storage**; inspect, install, unmount-by-association; **unplug**.
6. **Reboot** from the menu; E2 boots.
7. Verify E2 over Wi-Fi, helper present, lock file root:root 0644, no receiver.
8. Software APX only under option B/D; otherwise stop and record the deferral.
9. Return to a known-good Linux state.

---

## 6. What is explicitly not claimed

- No VBUS measurement; the timed insertion is rejected, not merely unproven.
- The ROM's `PMC_SCRATCH0` bit-1 behaviour is source-proven, not hardware-proven.
- U-Boot's VBUS interlock depends on the PHY sensor and does not clear a stale-high switch; unaudited
  UEFI may bind USB1.
- Cold power-on and early-boot-hang recovery remain unresolved.
- The lab DTB is designed, not built or bundled; the broker is designed, not implemented.
- E2 has never been installed or booted.

---

## 7. Blockers and risks

1. The approval/choice above.
2. Software APX is blocked until option B/D is satisfied; this is the concrete electrical blocker.
3. First APX entry is physical (no root console until E2).
4. Installer preflight/install untested until UMS.
5. A failed `nvflash` upload is never retried while APX remains.
6. If `surface-lock` fails, receivers refuse by design; step 7 checks the file before trusting admission.

---

## 8. Evidence index

| Artifact | Path |
| --- | --- |
| Final session runbook | `docs/agent-history/SF-004/hardware-session.md` |
| Electrical analysis + U-Boot UMS audit | `docs/agent-history/SF-004/electrical-safety.md` |
| Final E2 release record | `docs/agent-history/SF-004/e2-release.md` |
| Durable decisions (27 rows) | `docs/lab-decisions.tsv` |
| SF-001–SF-003 handoffs | `docs/agent-history/{SF-001,SF-002,SF-003}/report.md` |
| Helper / admission / tests | `appliance/overlay/usr/sbin/surface-reboot-rcm`, `surface-gud/surface_admission.py`, `tests/test_reboot_rcm.py`, `tests/test_admission.py`, `tests/test_verify_boot_target.py` |
| Bundle | `~/surface-releases/internal-efi-sf004/e234459872e96dca6880050a` |

## 9. Change log

- 2026-11-30T13:53–14:35 · LOCAL_AGENT · SF-004: lifetime shared lease + boot-created lock
  (truncate-in-place), helper refuses a missing lock, both-order concurrency tests, configurable
  `verify-boot.sh` target with pinned alias, efivarfs/pstore removed, U-Boot UMS/VBUS audit, corrected
  electrical analysis (timed window rejected), unmount-by-association check, final E2 `e2344598…`
  rebuilt and hashed. No device mutation.
