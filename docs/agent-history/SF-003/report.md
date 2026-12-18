> **Archived 2026-11-30.** SF-003 handoff as reviewed; SF-004 is active in `/AI-HANDOFF.md`.

# AI-HANDOFF

**Task:** SF-003 — Offline Release Preparation (SF-002 review accepted)
**Status:** `OWNER_ACTION_REQUIRED`
**Next actor:** OWNER (approve E2 + one consolidated session) → LOCAL_AGENT
**Date:** 2026-11-30T08:43–09:05, Asia/Saigon · **Author:** LOCAL_AGENT
**Hardware state:** unchanged — A-A cable connected, Surface panel black/off (owner), no USB device,
not on Wi-Fi. The session below starts by unplugging the cable.
**Device mutations in SF-003:** none. No power-on, reboot, install, flash, or host security change.
**Repository state:** HEAD `e9a4847b917d…` unchanged; tracked edits: `.gitignore`,
`appliance/overlay/etc/doas.conf`, both `display_receiver.py` copies (admission guard, +6 lines each).
New untracked: helper, both `surface_admission.py` copies, two test files, `docs/agent-history/`,
`docs/lab-decisions.tsv`, `lab/host/99-surfacectl.rules`. Nothing committed.
**Archives:** SF-001 report `docs/agent-history/SF-001/report.md`; SF-002 report
`docs/agent-history/SF-002/report.md`.

---

## 1. What SF-003 produced

| Artifact | State | Location |
| --- | --- | --- |
| Hardened `surface-reboot-rcm` | source, tested · not deployed | `appliance/overlay/usr/sbin/surface-reboot-rcm` |
| Maintenance lock + receiver guard | source, tested · not deployed | `surface-gud/surface_admission.py`, both `display_receiver.py` copies |
| Zero-argument doas rule | source · in the E2 bundle | `appliance/overlay/etc/doas.conf` |
| E2 internal-EFI release | **built and validated offline · not installed** | `~/surface-releases/internal-efi-sf003/3ebafb05ec29945c1ca55b23` |
| Consolidated hardware runbook | written | `docs/agent-history/SF-003/hardware-session.md` |
| Broker trust boundary (corrected) | design | `docs/agent-history/SF-003/broker-trust-boundary.md` |
| USB1-disabled lab DTB | candidate · not built | `docs/agent-history/SF-003/lab-dtb-candidate.md` |
| Durable decisions | 19-tracked rows | `docs/lab-decisions.tsv` |

---

## 2. E2 release (built offline)

- **Release:** `3ebafb05ec29945c1ca55b23`, extension over frozen base `6258b2a5368a`
  (base sha256 `48e1fb2c…`, unchanged).
- **Manifest sha256:** `81a8385bbd56fd0b9e9d30f592845f007de37719247fa0aa7ede8002a9562ca8`;
  all 15 payload entries re-hashed from disk: no mismatch.
- **Contents that matter:** helper 0755 root:root (12 821 B), `doas.conf` 0400 with the new rule,
  `surface_admission.py` 0644, patched receiver, and the existing appliance overlay. No `lib/modules`,
  no whiteouts, no special files.
- **Change set vs the installed `406ba…`:** a new `appliance/3ebafb…/` namespace (6 files),
  `startup.nsh`, and `surface-appliance-internal.id`. `EFI/**`, the frozen base, Nura files, extlinux
  and p2 are untouched.
- **Space:** installer demand ≈ **35.25 MiB** at 4 KiB clusters (35.39 MiB at 8 KiB), including its
  15 MiB reserve; last recorded p1 free space 110 144 KiB. The installer re-preflights on the device.
- **Rollback:** `internal-efi-pc.py restore --backup <dir>` from the host-side receipt; the previous
  bundle and base remain on disk and are verified unchanged.
- **Limits:** the builder's own `load_bundle()` and the offline re-hash passed; `inspect` needs the
  target over USB UMS and was **not** run. Nothing has booted this release.

Details, hashes and the exact install/rollback commands: `docs/agent-history/SF-003/e2-release.md`.

---

## 3. Hardened helper and admission

1. **Fail closed on `/proc`.** A failure to list `/proc`, or any per-process read error that is not
   `ENOENT`/`ESRCH`, refuses the reboot. A vanished process is counted (`vanished` in the event), not
   treated as a failure.
2. **Mount safety from `/proc/self/mountinfo` + `/sys/dev/block`.** A writable mount backed by a block
   device is persistent; an unknown backing is refused; tmpfs/ramfs/overlay/devtmpfs/proc/sysfs are
   the allowed volatile set; an overlay whose `upperdir` sits on a block-backed mount is refused.
   Unreadable, undecodable, empty or unparsable mountinfo refuses.
3. **Maintenance lock.** The helper takes an exclusive advisory `flock` on `/run/surface-reboot.lock`
   **before** inspecting mounts and processes, and never unlinks the file. The receiver and cursor
   channel take a shared non-blocking `flock` at import time and refuse when the exclusive lock is held
   (`sys.exit(75)` with a JSON reason), closing the scan→reset race. A crashed helper's lock is released
   by the kernel, so a leftover file admits; the guard opens with `O_NONBLOCK|O_NOFOLLOW` and requires a
   regular file.
4. **Zero-argument doas.** `permit nopass user as root cmd /usr/sbin/surface-reboot-rcm args`. In
   opendoas, the bare `args` keyword means the command must run without arguments; the helper rejects
   any argv as a second, independent check.
5. **Sync before restart.** `sync()` runs after every check, immediately before the syscall.

Tests: `tests/test_reboot_rcm.py` and `tests/test_admission.py`; the full suite is **103 tests OK**
(was 73). The independent verifier reviewed the first build and found five defects — a stale-lock
TOCTOU race, a lock leak on write failure, an import-time guard bypass (`python3 -c 'import
display_receiver'`), an uncaught mountinfo decode error, and acceptance of an empty mount table. A
second pass then found that releasing the lock by unlinking the path could let two helpers lock
different inodes, and that a FIFO or dangling symlink at the lock path could block or slip past the
admission guard. All are fixed: the lock is an advisory `flock` that is **never unlinked** on release
(kernel-released on death, no stale-lock takeover), the guard opens with `O_NONBLOCK|O_NOFOLLOW` and
requires a regular file, the guard runs at import time, mountinfo decoding raises a refusal, and an
empty table is rejected. Regression tests cover each.

---

## 4. Broker trust boundary (corrected)

The SF-002 design would have executed repository scripts from a service outside the sandbox — a
sandbox escape, because the repo is agent-writable. Corrected rules:

- nothing is executed from the repository at runtime; the broker and loader artifacts are installed
  root-owned under `/usr/local/lib/surfacectl`, mode 0444/0755;
- `artifacts.sha256` pins every installed file; the broker re-hashes at start and before use;
- fixed argv, absolute paths, scrubbed environment, no `PATH` lookup, no `oem run`;
- closed verb set with two-phase destructive commits and the states `PREPARED`, `COMMIT_SENT`,
  `UNKNOWN_OUTCOME`, `VERIFIED_TRANSITION`; an ambiguous commit is never retried;
- the current `danger-full-access` session is **temporary**; production is `workspace-write` + broker.

Not implemented or installed. Full design: `docs/agent-history/SF-003/broker-trust-boundary.md`.

---

## 5. Lab DTB candidate (not built, not bundled)

A USB1-disabled DTB keeps the PHY uninitialised so `usb1_vbus` is never enabled and Wi-Fi becomes the
only plane — the prerequisite for leaving the A-A cable attached during Linux. The kernel builds one
DTB per `.dts`, and the base is a complete `.dts`, so the candidate needs a mechanical split: body →
`.dtsi`, the proven `.dts` becomes a two-line wrapper, and a `-usb1off.dts` defines `SURFACE_USB1_OFF`
around the two USB1 overrides. The base DTB must rebuild byte-identically
(`8ec8d60a…`) before the variant is trusted.

**Disabling a controller is not electrical proof.** The PMIC/EC and boot firmware act before Linux,
and only a VBUS measurement at the port establishes safety. The operating rule is unchanged: the
cable is attached only when the Surface is off, in APX, or in a Linux that does not bind USB1.

Not built; the plan, exact diffs and test checklist are in
`docs/agent-history/SF-003/lab-dtb-candidate.md`.

---

## 6. Verification performed

| Check | Result |
| --- | --- |
| Host test suite | `103 tests OK` (helper hardening, mountinfo, flock lock, admission, receiver guard placement) |
| E2 payload hashes | 15/15 match the manifest after the build |
| Frozen base | sha256 `48e1fb2c…` unchanged |
| Previously built bundle `406ba…` | 15/15 manifest hashes unchanged |
| Builder internal validation | `load_bundle()` passed; extension refuses `lib/modules`/whiteouts/special files |
| `inspect`/install preflight | **NOT RUN** — needs the UMS target; runs in the session |
| Hardware | **NOT RUN** — Surface off |

Two independent read-only passes were completed (`docs/agent-history/SF-003/verification.md`). The
first found five defects — stale-lock TOCTOU, lock leak, import-time guard bypass, mountinfo decode,
empty mount table — all fixed. The second confirmed those fixes and found two residual issues —
unlink-before-unlock and FIFO/dangling-symlink admission — also fixed, after which the bundle was
rebuilt. The final source/bundle hash match was checked by LOCAL_AGENT; the verifier did not re-run on
the final rebuild, and all hardware items remain `UNCERTAIN`.

---

## 7. Remaining blockers and risks

1. **No root console** as built; E2 is the fix, and the first APX entry stays physical.
2. **VBUS is unmeasured**; the cable rule is procedural until a meter is used.
3. **The lab DTB is not built**, so Linux must still run with the cable unplugged.
4. **The broker is not implemented**, so the full-access session remains the only USB path.
5. **E2 is uninstalled and unbooted**; the installer preflight (Nura layout, base hash, free space)
   only runs on the device.
6. **Cold power-on and early-boot-hang recovery remain unresolved** (no software path).
7. A failed `nvflash` upload is never retried while APX remains (boot-ROM wedge).

---

## 8. Next hardware session — minimum owner actions

Full runbook with commands, expected outputs and stop points:
`docs/agent-history/SF-003/hardware-session.md`. The owner performs only these physical moments:

1. **Unplug the A-A cable** (it is attached now), then press and release **Power** once.
2. After the host verifies baseline + Wi-Fi and shuts Linux down cleanly: hold **Power + Volume Up**
   for APX, then plug the A-A cable in.
3. At the U-Boot menu: select **mount internal storage** (Power), later leave USB disk mode, then
   **unplug the cable**.
4. At the U-Boot menu: select **reboot** (five Volume Down presses, then Power) to boot E2.
5. Near the end: plug the A-A cable in again only **after** the software reboot, when the host says
   APX should appear.

Everything else is host-side and prepared. Approvals needed first: install E2 (persistent change) and
the six physical actions above.

---

## 9. Review questions

1. Is the `.dtsi` split the right way to build the lab DTB, or do you prefer a kernel command-line
   switch with its silent-failure risk?
2. Is the E2 bundle (helper + doas + admission guard, no lab DTB) approved for installation once the
   owner agrees to the session?
3. Is the session order right — install E2 before the software-APX test — given that the first APX
   entry must be physical?
4. Do you want the broker implemented before the session, or after the first hardware acceptance?
5. Any objection to the mount policy treating an unknown writable fstype as a refusal (fail closed)?

---

## 10. Evidence index

| Artifact | Path |
| --- | --- |
| E2 release record (hashes, space, install, rollback) | `docs/agent-history/SF-003/e2-release.md` |
| Consolidated hardware session | `docs/agent-history/SF-003/hardware-session.md` |
| Broker trust boundary | `docs/agent-history/SF-003/broker-trust-boundary.md` |
| Lab DTB candidate | `docs/agent-history/SF-003/lab-dtb-candidate.md` |
| Durable decisions (19 rows) | `docs/lab-decisions.tsv` |
| Independent verification (two passes, defects and fixes) | `docs/agent-history/SF-003/verification.md` |
| SF-001 / SF-002 reports | `docs/agent-history/SF-001/report.md`, `docs/agent-history/SF-002/report.md` |
| Helper and admission sources | `appliance/overlay/usr/sbin/surface-reboot-rcm`, `surface-gud/surface_admission.py` |
| Tests | `tests/test_reboot_rcm.py`, `tests/test_admission.py` (full suite 103 OK) |
| E2 bundle | `~/surface-releases/internal-efi-sf003/3ebafb05ec29945c1ca55b23` |

## 11. Change log

- 2026-11-30T08:43–09:05 · LOCAL_AGENT · SF-003: hardened the reboot helper (fail-closed `/proc`,
  mountinfo + sysfs backing, maintenance lock, swapless-race admission guard), added the zero-argument
  doas rule, corrected the broker trust boundary, built and validated E2 `3ebafb…` offline, wrote the
  consolidated session runbook, analysed the USB1-off DTB candidate, and moved durable decisions to
  `docs/lab-decisions.tsv`. No device mutation, no host security change.
