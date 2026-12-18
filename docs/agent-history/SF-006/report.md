> **Archived 2026-11-30.** SF-006 handoff (live baseline + pstore fix). SF-007 is active in
> `/AI-HANDOFF.md`; the USB/E2 tracks are frozen by owner request.

# AI-HANDOFF

**Task:** SF-006 — Live Baseline and Pre-install Fix (baseline captured; E2 rebuilt)
**Status:** `OWNER_ACTION_REQUIRED`
**Next actor:** OWNER (approve the APX/UMS install session) → LOCAL_AGENT (execute with evidence)
**Date:** 2026-11-30T21:10–21:25, Asia/Saigon · **Author:** LOCAL_AGENT
**Hardware state:** **powered on and displaying**; USB **host** mode with a USB Ethernet adapter
(`35b5:3500`), `eth0 10.42.0.2/24`, PC `10.42.0.1` on `enp5s0`; Wi-Fi `mlan0` up at `192.168.1.165`;
A-A cable **not** in the path. Display running at ~30 fps throughout.
**Device mutations in SF-006:** none. No reboot, service change, deploy, or file write on the device.
**Repository state:** HEAD `e9a4847b917d…`; tracked edits: `.gitignore`, `doas.conf`, `verify-boot.sh`,
`surface-boot-select`, `lab/run_cursor.py`, `docs/install.md`, both `display_receiver.py` copies,
`tests/test_power_control.py`. New: helper, admission, `surface-lock`, `sysfs` override, tests.
Not committed.
**Archives:** SF-001–SF-005 handoffs under `docs/agent-history/*/report.md`.

---

## 1. Live baseline (VERIFIED_HARDWARE, 2026-11-30 21:10–21:20 +07)

Full record: `docs/agent-history/SF-006/live-baseline-2026-11-30.md`.

| Item | Observation |
| --- | --- |
| Release | `406ba1402f888dcd70fff83c`, kernel `7.0.1-postmarketos-grate #5`, armv7l |
| Uptime / load | ~33 min · 1.52 / 1.43 / 1.22 · tainted 512 (one WARN) |
| Memory / thermal | 1946 MB, 100 used, 1778 available · 39 / 45 / 49 °C |
| USB | host mode: `tegra-usb` bound at `7d000000.usb`; adapter `1-1 35b5:3500` 480 Mbps; `udc` empty; `usb1_vbus` **enabled** |
| Network | `eth0 10.42.0.2/24`, 100 Mbps carrier up; `mlan0 192.168.1.165/24` + IPv6, associated but unused |
| Rootfs | overlay rw on tmpfs; `ro_base`/`ro_extension` squashfs ro; boot p1 **ro**, 88 % used, **57.7 MiB free** |
| Display | Xorg 955, receiver 1000 (8 threads), cursor 1029, idle 975; 29.6–30.2 fps, 10.8–12.7 Mbps, wire ACK p50 60–65 ms, geometry 1366×768 / 1376 stride |
| Anomaly | one ACK reported `source-age-upper-ms=25 641 136.7` (≈7.1 h) with a 33-min uptime; the stream continued normally — sender metric bug, recorded not diagnosed |

Read-only limits: `extlinux.conf`, the release directory and `/sys/fs/pstore` are unreadable as `user`;
no `journalctl`, `dmesg` restricted, no `xrandr`; no VBUS meter.

---

## 2. New finding and fix: pstore blocked the E2 helper

The live mount table contains `none /sys/fs/pstore pstore rw,…`, mounted by Alpine's
`/etc/init.d/sysfs`. The SF-005 helper refuses any writable non-volatile fstype without a block backing,
so **the old E2 could never pass its own mount check**.

Fix (offline, in the new release): an appliance overlay `etc/init.d/sysfs` — Alpine's script with the
pstore block removed, everything else identical — so the runtime no longer mounts it. The helper's
policy is unchanged and stays fail-closed.

---

## 3. Final E2 release (built offline, not installed)

- **Release:** `018f3ed928e1ace29859ce3a`, extension over frozen base `6258b2a5368a` (base unchanged).
- **Manifest sha256:** `7b9f60d62aaee14eec82f7f0392e044b4efdcca53ab42ecebbc0a86c765b6e6b`; 15/15 hashes.
- Payload: extension `73030741…`, initramfs `d20e1e78…`, release.conf `01a4e1b0…`, dtb `4b82808d…`,
  zImage `e6d4ed30…`.
- Contents: helper 13 559 B, admission 5 473 B, receiver 14 614 B, boot-select 1 960 B, `surface-lock`
  600 B, `sysfs` 3 876 B, doas 0400 177 B; every embedded file matches the repo.
- Demand ≈ 35.25 MiB (4 KiB) / 35.40 MiB (8 KiB); live p1 free space 57.7 MiB, so it fits.
- **Host suite: 119 tests OK** (3 new for the sysfs override).
- Record: `docs/agent-history/SF-006/e2-release.md`.

---

## 4. Tracks B and C (unchanged from SF-005)

- **U-Boot candidate** `5fb10f1e…` (no `usb start` before UMS), original `269262c1…` preserved and still
  pinned in `load-uboot.sh`; not deployed.
- **Electrical:** the lab DTB and a single series diode are both insufficient; the target is a
  bench-verified separate-VBUS arrangement (data-only cable + current-limited, diode-isolated 5 V
  injector). Nothing built or measured. **Software-triggered APX remains NO-GO** with the cable attached.

---

## 5. Go / no-go

| Action | Decision |
| --- | --- |
| Baseline / read-only checks | **DONE** (this record) |
| E2 `018f3ed9…` install over APX/U-Boot UMS, cable only while off/APX/device mode | **GO with owner approval**; pstore blocker removed, live free space sufficient |
| E2 boot and Wi-Fi/Ethernet verification | **GO after install**, same session |
| Software-triggered APX with cable attached | **NO-GO** until the separate-VBUS injector is bench-verified |
| Loading the U-Boot candidate | **NO-GO** (offline artifact only) |

---

## 6. Approval needed

1. **Install E2 `018f3ed9…`** with the prepared runbook (`docs/agent-history/SF-004/hardware-session.md`):
   the session unplugs the USB Ethernet adapter, powers off, enters APX, loads RAM U-Boot, installs over
   UMS with a host-side backup + receipt restore, reboots into E2 and verifies it. The display session
   will be interrupted by design during the reboot.
2. **Accept the software-APX deferral**: step 8 is skipped until the separate-VBUS injector exists.
3. Optional, separate: authorize building and bench-testing that injector.

---

## 7. Evidence index

| Artifact | Path |
| --- | --- |
| Live baseline | `docs/agent-history/SF-006/live-baseline-2026-11-30.md` |
| Final E2 record | `docs/agent-history/SF-006/e2-release.md` |
| Session runbook | `docs/agent-history/SF-004/hardware-session.md` |
| Electrical requirements | `docs/agent-history/SF-005/electrical-protection.md` |
| U-Boot candidate | `~/surface-uboot-candidates/sf005-no-host-usb/MANIFEST.md` |
| Durable decisions | `docs/lab-decisions.tsv` |

## 8. Change log

- 2026-11-30T21:10–21:25 · LOCAL_AGENT · SF-006: captured the live baseline over pinned SSH without
  interrupting the display (host mode + USB Ethernet, Wi-Fi associated, 30 fps sustained); found the
  pstore mount conflict with the reboot helper; added the `sysfs` override; rebuilt E2 as
  `018f3ed9…`; 119 tests OK. No device mutation.
