> **Archived 2026-11-30.** SF-002 handoff as reviewed; SF-003 is active in `/AI-HANDOFF.md`.

# AI-HANDOFF

**Task:** SF-002 — Host Control Readiness (SF-001 review accepted with corrections)
**Status:** `OWNER_ACTION_REQUIRED`
**Next actor:** OWNER (two approvals + one cable action + one Power press) → LOCAL_AGENT
**Date:** 2026-11-30T00:36–01:05, Asia/Saigon · **Author:** LOCAL_AGENT
**Hardware state (unchanged since 00:36):** A-A cable connected, Surface panel black/off (owner), no
USB device, not on Wi-Fi. Host USB access works in this session.
**Device mutations in SF-002:** none. No power-on, reboot, flash, deploy or host security change.
**SF-001 report:** archived verbatim at `docs/agent-history/SF-001/report.md`; this file is now the
active interface.

---

## 1. Response to the SF-001 review

### 1.1 Decisions

| # | Decision | Response | Evidence / action |
| --- | --- | --- | --- |
| 1 | Use the existing `RESTART2 "forced-recovery"` mechanism; no PMC driver | **ACCEPT** | Already the SF-001 design; verified chain in `docs/agent-history/SF-001/verify-rcm-path.md`. The device-side helper is implemented (§3.2). |
| 2 | Separate host/gadget DTBs; preserve the host DTB | **ACCEPT** | Q5 and `verify-gadget-dt.md`; the gadget DTB also needs PHY `dr_mode` and VBUS-reference removal. Nothing is built yet. |
| 3 | Distinct, legitimately assigned VID/PID + stable serial | **ACCEPT, OPEN** | PID policy: a `pid.codes` (VID `0x1209`) allocation or an owner-owned VID is needed; `0x0955` is NVIDIA's and is not used. Serial from the Tegra chip UID that U-Boot already exports as `serial#`. |
| 4 | RAM-only Fastboot with an allowlist; no flash/format; verify response completion | **ACCEPT, REVISED** | `FASTBOOT_FLASH=n`, `FASTBOOT_CMD_OEM_FORMAT=n`, `FASTBOOT_OEM_BOARD=y`. The fastboot loop has **no completion callback** (`fb_command.c:204-211`), so a handler cannot reset after its OKAY is sent; the design is therefore a **two-phase prepare/commit** verb pair: the host receives OKAY for `prepare`, then sends `commit`, which performs the action (decision recorded in `docs/lab-decisions.tsv`). |
| 5 | Split E1 into independently observable transitions | **ACCEPT** | E1a/E1b/E1c/E1d in §4. |
| 6 | Keep `AI-HANDOFF.md` gitignored; preserve durable decisions | **ACCEPT** | Durable decisions now live in tracked `docs/lab-decisions.tsv` (12 rows); the handoff stays a working interface. |

### 1.2 Required corrections

| Correction | Response | Where applied |
| --- | --- | --- |
| Owner disconnects A-A before normal Linux power-on; do not assume the cable is safe | **ACCEPT** | §4 E1a and §5. The rule is now "off, APX, or a Linux that does not bind USB1". |
| USB non-enumeration with the cable disconnected proves nothing about APX | **ACCEPT** | §4 E1b: APX is proven only by the enumeration **after** the cable is attached; absence before attachment is not evidence. |
| Do not retry nvflash because APX is still enumerated | **ACCEPT, REVISED** | §4 E1b: at most one attempt; a failed upload is not retried while APX remains, per the script's existing rule that a failed nvflash call can wedge the ROM until APX is re-entered. The script itself is unchanged. |
| Quiesce and sync before `RESTART2`; confirm no writable persistent FS | **ACCEPT, IMPLEMENTED** | `surface-reboot-rcm` refuses on a rw block-device mount or an active receiver/lab workload, then `sync()`s (§3.2). |
| Do not leave A-A connected when returning to host-mode Linux | **ACCEPT** | §4 E1a prerequisite and E1c exit; §5. |
| Cold power-on and recovery from an early boot hang are unresolved | **ACCEPT** | §5; no software path exists and this is stated as unresolved, not merely physical. |
| Verify the cached cross-compiler before concluding a toolchain install is needed | **ACCEPT — review was right** | The cached toolchain exists in `build-deps/root` and reproduces the shipped binary byte-for-byte (§2.4). B4 in the archived SF-001 report is superseded. |

---

## 2. SF-002 findings — host control readiness

### 2.1 Sandbox: no narrow in-sandbox USB grant exists in this harness

Harness: DSH 0.2.3-alpha.2, profile `video-web`. The earlier restriction came from
`@deepseek-ai/dsh-sandbox-local`, which builds `bwrap --ro-bind / / --dev /dev --unshare-pid --proc
/proc --die-with-parent` plus `--tmpfs /tmp` and a plain `--bind` for each writable root. The policy
vocabulary is filesystem-only (`mode`, `workspaceRoot`, `additionalWritableRoots`); the provider
exposes only `runnerCommand`, `runnerFailureSignatures`, `probeTimeoutMs`. There is **no device grant**.

Throwaway experiments (no profile change):

| Invocation | Result |
| --- | --- |
| `--dev /dev` | `/dev` has no `bus` at all |
| `--bind /dev/bus/usb /dev/bus/usb` | nodes visible; `open()` → **EACCES** (device cgroup) |
| `--dev-bind /dev/bus/usb /dev/bus/usb` | `open()` **ok** |
| pyusb enumeration inside the sandbox | 11 devices with or without the bind — enumeration reads sysfs and proves nothing |

Conclusion: `additionalWritableRoots: ["/dev/bus/usb"]` would emit a plain `--bind` and still be
denied. A narrow in-sandbox grant is not available without changing the sandbox provider. Options:

- **A. Out-of-sandbox broker (recommended):** a fixed-verb UNIX-socket service outside bwrap; the
  agent stays sandboxed. Design: `docs/agent-history/SF-002/usb-broker-design.md`.
- **B. Per-call `danger-full-access`:** unconfined whole command, not narrow, and approval prompts are
  off. Owner-only, one-off.
- **C. Provider change (`runnerCommand` rewriting to `--dev-bind`):** global, fragile, not recommended.

Full detail: `docs/agent-history/SF-002/sandbox-usb.md`. The current session has full access because
the owner granted it; nothing in SF-002 depends on that remaining in place.

### 2.2 Broker (design only)

`docs/agent-history/SF-002/usb-broker-design.md`: one client, newline JSON, verbs `status`,
`apx_load` (hash-pinned, one attempt), `fastboot` (fixed verb set, two-phase prepare/commit). No
`exec`, no path argument, no `download`/`flash`. Not implemented or installed.

### 2.3 Access facts verified today

| Item | Result | Class |
| --- | --- | --- |
| Supplementary groups | `vmn` has `adm`, `plugdev`, `sudo`, `docker`; the process carries them | `VERIFIED_HOST` |
| udev APX path | `51-android.rules` gives **any** `0955` product `adb_user=yes` → `MODE="0660", GROUP="plugdev"` (lines 1083-1101). The SF-001 "no rule" reading was wrong and is corrected. | `VERIFIED_SOURCE` |
| Hotplug visibility | `NETLINK_KOBJECT_UEVENT` group-1 bind succeeds unconfined **and** inside bwrap | `VERIFIED_HOST` |
| pyusb | 1.3.1, enumerates 11 devices; opening a node is the only valid proof and awaits APX | `VERIFIED_HOST` |
| Least-privilege rule | proposed `lab/host/99-surfacectl.rules` (two IDs, dedicated `surfacectl` group, no `uaccess`); **not installed** | proposal |

### 2.4 Toolchain — the cached one is complete and reproducible

`build-deps/root/usr/bin/arm-none-eabi-gcc` 14.2.1 (self-contained, only libc), the **exact compiler**
found in all 656 U-Boot `.cmd` files and in `.config`. An offline scratch rebuild in `/tmp` with the
existing `.config`, the uncommitted bootmenu patch, `.git` present, and the build clock pinned
(`date -d @1792594951`) produced a **byte-identical** `u-boot-dtb-tegra.bin`
(`sha256 269262c1…`, `cmp` exit 0). Without `.git` or the pinned clock the banner changes the hash.

No install is needed. clang is not a substitute: this U-Boot has no `LLVM=1` support and its clang
path forces `-no-integrated-as`, so it still needs the GNU binutils already in `build-deps/root`.
Risk: any RAM-only variant has a new hash and must never replace the proven binary or
`load-uboot.sh`'s `UBOOT_SHA256`. Full report and rebuild recipe: `docs/agent-history/SF-002/toolchain.md`.

### 2.5 Root console — **none exists as built**

This is the most consequential finding.

| Check | Evidence |
| --- | --- |
| Console getty | `appliance/overlay/etc/inittab`: `tty1::respawn:/sbin/getty 38400 tty1` |
| Login accounts | `etc/shadow`: `root` and `user` both hold `*` (locked, no password hash). `sshd` already refuses root and allows only key-based `user`. |
| Setuid binaries | three: `/usr/bin/doas` (4755), `/usr/libexec/Xorg.wrap` (4555, default `allowed_users=console`, an SSH user is not console), and `/bin/bbsuid` (4111, Alpine busybox-suid). `bbsuid` dispatches `mount/umount/su/crontab/passwd` but each applet gates on the real UID; no root command is demonstrated. |
| `su`/`sudo` | `su` exists; no `sudo` package; no working password for any account |
| Rescue shell | `appliance/initramfs/init:7-13` runs `/bin/sh -i` on `/dev/console` as root, but only on explicit boot-failure paths, and input needs a local keyboard. A USB keyboard would displace the A-A cable; the Surface Type/Touch Cover is an `hid-over-i2c` device using the cover connector (`tegra30-microsoft-surface-rt.dts:165-189`, `CONFIG_I2C_HID=y`), so it could provide a keyboard without the USB port — source/DT evidence, not hardware-verified. Reaching the shell still requires deliberately inducing a boot failure; it is not a login. |
| Serial | `console=ttyS0` is in the cmdline, but no external UART is exposed or documented for this unit; reaching it would be a hardware modification. |
| Nura | p2 postmarketOS has the owner's `sudo` user, but reaching it needs the APX/U-Boot route (buttons). |
| PC-side root | UMS exposes p1 to the PC; that is the install/recovery route, not an on-device shell. |

An independent read-only pass (separate extraction of the overlay and the built image) confirmed every
point above and added the `bbsuid` and Type Cover details. It also confirmed the runtime layout: p1 is
`ro`, `/` is an overlay with a tmpfs upper, p2 is never mounted, and `/home/user`, `/run` and `/tmp`
are directories in that RAM overlay. That is exactly the condition `surface-reboot-rcm` checks before
rebooting.

Full report: `docs/agent-history/SF-002/root-console.md`.

**Consequence:** the `surface-reboot-rcm` helper cannot be run on the current image. It must ship in a
new release (E2), and the first APX entry must be physical. The earlier SF-001 assumption of an
"existing authorized root console" is withdrawn. The review's item 6 is answered: there is no such
console; the release helper replaces it.

### 2.6 E1 cannot run in its SF-001 order

Because of §2.5, the first hardware experiment changes shape: power-on, then a physical APX entry, then
the RAM U-Boot load, then the E2 install over UMS, and only then the software RCM test. The revised,
split sequence is §4. The E2 release is not built yet.

---

## 3. Offline implementation and the runtime invariant

### 3.1 Runtime writable layout (confirms the helper's precondition)

`initramfs/init` mounts p1 `ro` at `/media/boot` (later `/sysroot/media/boot`), mounts the root as
`overlay` with a tmpfs upper, and never mounts p2. `/home/user`, `/run` and `/tmp` are directories in
that RAM overlay, not separate mounts. Persistent storage is therefore read-only at rest; a helper
that refuses a rw block-device mount enforces the intended invariant without excluding the design's
own writable layer.

### 3.2 Device helper (source only; not deployed)

`appliance/overlay/usr/sbin/surface-reboot-rcm` — fixed-arg root helper:
- rejects any argument and any non-root caller;
- refuses when a rw **block-device** mount exists (tmpfs/overlay/ro mounts are the appliance design);
- refuses when a receiver or lab probe is running (`/proc/*/cmdline` markers);
- `sync()`s, then calls `reboot(2)` with `RESTART2` and `forced-recovery` via raw syscall 88 (musl's
  one-argument wrapper cannot pass the string);
- emits one JSON event per decision; a returned syscall reports `errno` and exits nonzero.

Proposed doas addition (line to add when the owner approves E2; **not applied**):

```
permit nopass user as root cmd /usr/sbin/surface-reboot-rcm
```

### 3.3 Tests

`tests/test_reboot_rcm.py`: 12 cases — arguments, non-root, rw persistent mount, ro block mount,
active receiver, active lab probe, unrelated processes, vanished pid, syscall error, mount parsing.
The full host suite is `73 tests OK` (was 61).

### 3.4 Decisions record

`docs/lab-decisions.tsv` (tracked) now carries the durable decisions from SF-001/SF-002, including
the RESTART2 choice, the two-DTB design, the PID policy, the Fastboot allowlist, the broker, the
electrical rule, and the toolchain finding.

---

## 4. Revised experiment — E1a → E1b → E1d → E1c

Each transition has its own approval, positive evidence, stop point and failure exit. "Positive
evidence" means an observation of the new state, never the absence of an old one.

### E1a — Power-on to Linux-ready (one button)

- **Prerequisite:** A-A cable **unplugged from both ends** (electrical rule); owner approval.
- **Action:** owner presses and releases **Power** once. This is the only button action here.
- **Positive evidence:** the panel reaches the idle screen **and** the host completes a pinned SSH
  session that reads `appliance.release=…` from `/proc/cmdline`, `uname -r`, and a clean mount table.
- **Address discovery:** `getent hosts surface-rt` first; the router DNS still answers the stale
  `192.168.1.165`, so a failed answer means sweep and look for a **Microsoft OUI** (`60:45:bd:…`)
  address, then verify with the pinned key and `HostKeyAlias=10.42.0.2`. No `ssh-keyscan`, no
  disabled host checking, no key discovered by scanning.
- **Stop/exit:** no backlight → charge and stop. No idle screen → report and stop. SSH key mismatch →
  stop, do not bypass. Do not attach the A-A cable in this state.

### E1b — APX → RAM U-Boot (host-only once APX exists; first APX entry is physical)

- **Prerequisite:** APX enumerated (`0955:7130`). The first time, this needs the physical
  **Power + Volume Up** entry because no helper exists yet (§2.5); later it comes from E1c.
- **Action (host):** `appliance/load-uboot.sh` **exactly once**, then the A-A cable stays attached only
  while the device is in APX/U-Boot.
- **Positive evidence:** `lsusb -d 0955:7130` shows the device before the load, the script prints
  `U-Boot started`, exit 0, and the APX identity disappears.
- **Stop/exit:** upload incomplete → **do not retry** while APX remains (boot-ROM wedge risk); record,
  power-cycle, stop. Script refuses if the hash does not match. No U-Boot → power cycle, stop.

### E1d — Install the E2 release over UMS (persistent; needs separate approval)

- **Prerequisite:** E1b passed; an E2 internal-EFI bundle containing the helper and the doas rule
  (built offline, not yet built); owner approval for the persistent change.
- **Action:** in the same U-Boot session choose **mount internal storage**; on the PC run
  `appliance/install/internal-efi-pc.py inspect --bundle …` then `install … --backup …`; unmount;
  leave USB disk mode; **unplug the A-A cable**; power off; press Power.
- **Positive evidence:** installer verification, a new `appliance.release=…` in `/proc/cmdline`, and
  the helper present with its doas rule.
- **Stop/exit:** any inspection or hash failure → do not install; restore from the saved backup and
  stop. Do not leave the A-A cable attached when Linux boots.

### E1c — Linux → APX by software (the Phase 1 acceptance test)

- **Prerequisite:** E1d installed; Linux running and reachable over Wi-Fi; **no A-A cable attached**;
  no active receiver or lab workload; `sync` done (the helper enforces the last two).
- **Action:** `doas -n /usr/sbin/surface-reboot-rcm` as `user` (or the owner's equivalent one-shot).
- **Positive evidence:** the SSH session dies; **after inserting the A-A cable**, `0955:7130`
  enumerates within ~10 s. Absence before insertion is not evidence.
- **Stop/exit:** syscall returns → read `errno` (`EPERM` vs `EFAULT`), stop. No APX after insertion →
  power-cycle, stop, do not retry with a different bit or a kernel patch. APX appears but the device
  loops back into APX on a later cold boot → load U-Boot, boot Linux, one normal reboot clears the
  PMC mode mask, verify, stop.
- **Out of scope:** no persistent write, no firmware/SPI/GPT/fuse/security action, no lab DTB.

### E2 release contents (build after approval)

Helper `surface-reboot-rcm` + the doas rule. The **lab DTB** (USB1 disabled) is deliberately *not*
bundled yet: it is the next step that makes a permanently attached cable safe during Linux, and it
changes the boot DTB, so it needs its own review. Without it, E1a/E1c keep the cable unplugged while
Linux runs.

---

## 5. Unresolved and explicitly not claimed

1. **Cold power-on** from off: no software path (PMIC `PWRON`/EC). Unresolved, not merely "physical".
2. **Recovery from an early boot hang** (before Linux or before the watchdog is armed): unresolved.
   The Tegra watchdog helps only after Linux arms it.
3. **VBUS safety** with the cable attached during a host-mode Linux boot: the software evidence (no
   over-current, no attach) is not a measurement; an inline USB meter is required. The rule remains
   "never boot the stock host-mode Linux with the cable attached".
4. **APX entry via `PMC_SCRATCH0` bit 1** on this Jan-2014 firmware: source-proven, not hardware-proven.
5. **No root console** as built (§2.5); E1c is blocked until E2 is installed.
6. **Lab DTB** not built or tested; gadget NCM not built.
7. **Gadget VID/PID** not allocated.

---

## 6. Owner actions — exact minimum

1. **Approve or reject E2** (the helper + doas rule release) and the persistent UMS install. Without
   it, E1c cannot run at all; with it, the software RCM test becomes possible. Reply in your own words.
2. **Approve the physical sequence**: unplug A-A, one Power press (E1a); later, one **Power + Volume Up**
   APX entry with menu selections for UMS and boot (E1b/E1d). Record that this is one physical session.
3. **Do E1a now if you are ready:** unplug the A-A cable from both ends, press and release **Power**
   once, and tell me the panel state. If nothing lights up, connect the charger and wait; the device
   has been off about five weeks.
4. **Optional, not blocking:** decide whether to adopt `lab/host/99-surfacectl.rules` and later the
   broker, or keep the current full-access session for now. No host setting is changed by this task.
5. **When E1a succeeds:** tell me the Wi-Fi state; I will verify the device read-only and report the
   exact next physical action.

---

## 7. Questions for review

1. Is the E2 release (helper + doas rule, no lab DTB) the right next deployment, or should the lab DTB
   ship with it so the cable can stay attached?
2. Is the two-phase prepare/commit Fastboot protocol acceptable as the "response completion" guarantee,
   or do you want a patched fastboot loop instead?
3. Do you accept `pid.codes` (VID `0x1209`) as the gadget VID source, with the serial from the Tegra
   chip UID?
4. Should the broker be built before or after E2? It is not needed while the owner's full-access
   session remains, but it is needed for a sandboxed, repeatable lab.
5. Is the "no root console" finding consistent with your understanding of the appliance? If you know
   an authorized console path the image does not show, state it and I will verify it.

---

## 8. Evidence index

| Artifact | Path |
| --- | --- |
| SF-001 full report (archived verbatim) | `docs/agent-history/SF-001/report.md` |
| SF-001 verifier reports | `docs/agent-history/SF-001/verify-rcm-path.md`, `verify-gadget-dt.md` |
| SF-001 host transcripts | `docs/agent-history/SF-001/host-observations-2026-11-29.md`, `…-11-30.md` |
| Sandbox / USB access findings and experiments | `docs/agent-history/SF-002/sandbox-usb.md` |
| Broker design | `docs/agent-history/SF-002/usb-broker-design.md` |
| Root-console / runtime-layout verification (independent) | `docs/agent-history/SF-002/root-console.md` |
| Toolchain verification and exact rebuild recipe (independent) | `docs/agent-history/SF-002/toolchain.md` |
| Least-privilege udev proposal | `lab/host/99-surfacectl.rules` |
| Durable decisions | `docs/lab-decisions.tsv` |
| Device helper | `appliance/overlay/usr/sbin/surface-reboot-rcm` |
| Helper tests | `tests/test_reboot_rcm.py` (12 cases; full suite 73 OK) |

## 9. Change log

- 2026-11-30T00:36–01:05 · LOCAL_AGENT · SF-002: SF-001 review processed (6 decisions, 7 corrections);
  harness sandbox investigated with bwrap experiments; broker designed; access/udev/hotplug/pyusb
  verified; cached ARM toolchain proven to reproduce the shipped U-Boot byte-for-byte; **no root
  console found as built**; helper + tests implemented offline; E1 split into E1a/E1b/E1d/E1c; durable
  decisions moved to `docs/lab-decisions.tsv`. No device mutation, no host security change.
