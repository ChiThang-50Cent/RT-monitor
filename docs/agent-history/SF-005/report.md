> **Archived 2026-11-30.** SF-005 handoff. Its E2 `916aa30c…` was superseded by SF-006
> `018f3ed9…` after the live baseline found the pstore mount conflict.

# AI-HANDOFF

**Task:** SF-005 — Parallel Hardware Readiness (Track A fixes done; Tracks B/C offline)
**Status:** `OWNER_ACTION_REQUIRED`
**Next actor:** OWNER (baseline power-on, cable disconnected) → LOCAL_AGENT (verify) → OWNER (E2/session decision)
**Date:** 2026-11-30T20:39–21:05, Asia/Saigon · **Author:** LOCAL_AGENT
**Hardware state:** Surface panel black/off (owner); A-A cable attached (must be disconnected for the
baseline step); no USB device; not on Wi-Fi. **No baseline observation has been made in SF-005.**
**Device mutations in SF-005:** none. No power-on, reboot, install, flash, or host security change.
**Repository state:** HEAD `e9a4847b917d…`; tracked edits: `.gitignore`, `doas.conf`, `verify-boot.sh`,
`surface-boot-select`, `lab/run_cursor.py`, `docs/install.md`, both `display_receiver.py` copies,
`tests/test_power_control.py`. New: helper, admission modules, `surface-lock`, tests. Nothing committed.
**Archives:** SF-001–SF-004 handoffs under `docs/agent-history/*/report.md`.

---

## 1. Track A — bounded regression fixes (done, tested, in E2)

| # | Fix | Evidence |
| --- | --- | --- |
| 1 | UMS exit gate: never leave UMS/unplug while any associated filesystem is mounted; on an interrupted install keep UMS, inspect, check the receipt phase (`<backup>/receipt.json`), and `restore --backup` unless it is `installed` | `docs/agent-history/SF-004/hardware-session.md` step 5; installer `read_receipt`/`reconcile` (`internal-efi-pc.py:238-276,373-396`) |
| 2 | Nura compatibility: the lease is mandatory only when `/proc/cmdline` carries `appliance.release=`; on Nura `acquire_lease()` no-ops, inside the appliance it still fails closed (missing/held/non-regular) | `surface_admission.appliance_mode`; tests `test_non_appliance_system_needs_no_lease`, `test_nura_with_a_missing_lock_still_starts`, `test_missing_file_refuses` |
| 3 | `surface_admission` added to `lab/run_cursor.py`'s in-memory bundle; the Nura copy list in `docs/install.md` includes it | `lab/run_cursor.py:58-59`; `docs/install.md` scp line; verifier check |
| 4 | `surface-boot-select` takes an exclusive `flock` on `/run/surface-reboot.lock` before the persistent write, opens without truncating (`exec 9<>`), re-checks DEFAULT under the lock, `--list` stays lock-free | `surface-boot-select` write path; `tests/test_boot_select_lock.py` |
| 5 | Refusal diagnostics never block on a FIFO or follow a symlink; the helper validates the lock descriptor as a root-owned regular file | `surface_admission.describe` (`O_NONBLOCK|O_NOFOLLOW`, fstat); helper `acquire_lock(owner_uid=0)`; tests |
| 6 | Behavioral tests added; final E2 rebuilt | **116 tests OK**; bundle below |

---

## 2. Track B — RAM U-Boot candidate (offline, not deployed)

`~/surface-uboot-candidates/sf005-no-host-usb/`:

- **sha256** `5fb10f1efe1c8f159565dfe5cfeee2507e8d070d90904b519b6dd2538c765cca`, 769 007 B.
- Only `bootmenu_0/1` changed: `usb start && ums 0 mmc 0|1` → `ums 0 mmc 0|1` (no host-mode init before
  the gadget switch). `.config` and version banner identical to the original.
- Source audit (hardware-unverified): `ums` does not need `usb start`; the device-mode path is
  `g_dnl_register` → `usb_composite_register` → `ci_udc usb_gadget_register_driver` →
  `usb_setup_ehci_gadget` → `ehci_usb_probe` → `set_up_vbus(DEVICE)` (`ehci-tegra.c:897`), which drives
  VBUS low. The cable-detect hook is weak (`-EOPNOTSUPP`), so UMS does not wait for VBUS.
- **Original preserved**: `u-boot/u-boot-dtb-tegra.bin` still `269262c1…`, and `load-uboot.sh` still pins
  that hash, so the candidate cannot be loaded accidentally.
- Not loaded, not booted, not emulated; UEFI/ROM behaviour outside its scope.

---

## 3. Track C — electrical protection (corrected; SF-004 option D withdrawn)

`docs/agent-history/SF-005/electrical-protection.md`:

- A USB1-off **Linux** DTB is **not** sufficient: it cannot constrain the boot ROM, UEFI, or U-Boot.
  SF-004 option D ("lab DTB makes insertion safe") is withdrawn; so is the timed window, and a
  voltmeter alone is not an interlock.
- Requirement: no reverse current into the PC in any Surface state; VBUS available to the Surface in
  device mode; never two sources on the same node; data lines untouched.
- A single series diode is **not** sufficient: it blocks Surface→PC only, and if the PC's VBUS is
  higher it conducts into the Surface's switch output (two sources on the node). USB 2.0 also requires
  4.40 V at the device, which a plain Schottky may miss.
- Smallest topology that avoids shared VBUS: a **data-only A-A cable** plus a separate, current-limited
  5 V source feeding the Surface's VBUS through a reverse-blocking Schottky (PC VBUS not connected).
  Open assumptions for the bench: the ROM attaches APX with external VBUS; the switch tolerates the
  injector's voltage while off; UMS enumerates.
- Whether APX **requires VBUS sensing** is `UNVERIFIED` (closed ROM). U-Boot's UMS does not require it;
  Linux's UDC uses VBUS session valid. A VBUS-cut cable is therefore not assumed to enumerate.
- No adapter was built and no measurement exists. No insertion experiment was performed.

---

## 4. Final E2 release (built offline, not installed)

- **Release:** `916aa30c239ad1a34c3a4422`, extension over frozen base `6258b2a5368a` (base unchanged).
- **Manifest sha256:** `919bcbf844867fb72d120bae3e7a7a815b07cdb5679ff095fb7df08a74be0536`;
  15/15 payload hashes match.
- Payload: extension `a10933fa…`, initramfs `32536951…`, release.conf `325fd2d2…`, dtb `4b82808d…`,
  zImage `e6d4ed30…`.
- Contents: helper 0755 13 559 B, admission 0644 5 473 B, receiver 0755 14 614 B, boot-select 0755
  1 960 B, `surface-lock` 0755 600 B + boot symlink, doas 0400 177 B.
- Demand ≈ 35.25 MiB (4 KiB) / 35.40 MiB (8 KiB) including the 15 MiB reserve.
- Every embedded file matches the repository source; previous bundles and the frozen base unchanged.

---

## 5. Baseline hardware state — not observed

The review allows a normal baseline power-on with the A-A cable **disconnected**, read-only. It has not
happened yet; there is no new hardware evidence to report. The prepared commands are in
`docs/agent-history/SF-004/hardware-session.md` step 0:

```sh
# OWNER: cable disconnected, one Power press, wait for the idle screen
getent hosts surface-rt        # then sweep for a 60:45:bd (Microsoft OUI) lease if stale
appliance/verify-boot.sh 406ba1402f888dcd70fff83c user@<lease>
ssh ... 'cat /proc/cmdline; uname -r; ip -br addr; ls /sys/class/udc'
```

This records the installed release, Wi-Fi lease, taint and absence of a UDC without mutating anything.

---

## 6. Go / no-go

| Action | Decision |
| --- | --- |
| Baseline power-on, A-A disconnected, read-only checks | **GO** (safe; needs only the owner's hand) |
| E2 install over APX/U-Boot UMS, cable attached only while off/APX/device-mode | **GO with owner approval**; existing rule unchanged, backup + receipt restore prepared |
| Software-triggered APX with the cable attached | **NO-GO** until a bench-verified reverse-blocking adapter exists (or the VBUS-off state is guaranteed) |
| Loading the experimental U-Boot candidate | **NO-GO**; offline artifact only, hash not pinned in `load-uboot.sh` |
| Lab DTB as the safety measure | **WITHDRAWN**; it cannot control firmware stages |

---

## 7. Approval needed

1. **Baseline:** disconnect the A-A cable and press Power once; I verify the installed release and
   pinned Wi-Fi SSH read-only.
2. **E2 session:** approve installing `916aa30c…` with the APX/UMS runbook (host backup + receipt
   restore), accepting that software APX remains deferred.
3. **Adapter (optional, separate):** authorize building and bench-testing the diode adapter; it is the
   prerequisite for the software-APX step, and no insertion will be attempted before it is measured.

---

## 8. Verification

- Host suite: **116 tests OK** (Nura scoping, boot-select lock, lab bundle, helper ownership, FIFO/
  symlink diagnostics, both lease orders).
- Bundle: 15/15 hashes; six key embedded files byte-identical to the repo; modes/owners checked.
- Independent review of the SF-005 deltas: **CONFIRMED** the Nura scoping, boot-select exclusion, lab
  bundle, helper ownership check, bundle hashes and U-Boot artifact; **CONTRADICTED** the first Track C
  diode claim (corrected: a single diode is insufficient; separate-VBUS topology) and the U-Boot trace
  wording (corrected). All findings are closed; no code change was needed after the review.

---

## 9. Evidence index

| Artifact | Path |
| --- | --- |
| Electrical protection requirements + Track C | `docs/agent-history/SF-005/electrical-protection.md` |
| Final E2 release record | `docs/agent-history/SF-005/e2-release.md` |
| U-Boot candidate manifest | `~/surface-uboot-candidates/sf005-no-host-usb/MANIFEST.md` |
| Session runbook (step 0 + UMS gate) | `docs/agent-history/SF-004/hardware-session.md` |
| Durable decisions | `docs/lab-decisions.tsv` |

## 10. Change log

- 2026-11-30T20:39–21:05 · LOCAL_AGENT · SF-005: Nura-scoped lease with fail-closed appliance path,
  boot-select maintenance exclusion, lab bundle + install-doc copy list, FIFO/symlink-safe diagnostics,
  root-owned lock validation, UMS exit gate and interrupted-install reconciliation, E2
  `916aa30c…` rebuilt; Track B U-Boot candidate built offline with the original preserved; Track C
  electrical requirements corrected twice (lab DTB withdrawn; single-diode overclaim withdrawn in
  favour of separate-VBUS). No device mutation, no measurement.
