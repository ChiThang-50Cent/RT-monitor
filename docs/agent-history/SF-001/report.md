> **Archived 2026-11-30.** Superseded by `/AI-HANDOFF.md` (SF-002). Kept verbatim for the
> evidence trail; the active experiment order and the root-console assumption changed in SF-002.

# AI-HANDOFF

**Task:** SF-001 — Phase 0 ground truth, Phase 1 mechanism report, first-experiment proposal
**Status:** `OWNER_ACTION_REQUIRED` — the next step is physical (one cable action + one Power press).
The CHATGPT review of §4–§8 is still open and is not superseded by this update.
**Next actor:** OWNER (unplug + one Power press, §9) → LOCAL_AGENT (Wi-Fi verification) → CHATGPT
**Date:** 2026-11-29T23:37 – 2026-11-30T00:40, Asia/Saigon · **Author:** LOCAL_AGENT
**Hardware state now (2026-11-30T00:36):** A-A cable connected, Surface panel black/off (owner), no
USB device, not on Wi-Fi, host USB access working.
**Device mutations performed in SF-001:** none. No reboot, no APX entry, no `fusee`/`nvflash`, no
release build, no install, no boot-partition write. All device statements below are either read-only
observations from this session or cited prior evidence from `appliance/decisions.tsv` and
`nura/coldboot/decisions.tsv`.

---

## 1. Result in one paragraph

The software path for a host-controlled APX reboot exists and is small: this kernel's Tegra PMC
reboot notifier writes `PMC_SCRATCH0` bit 1 (the same value U-Boot's `enterrcm` writes) when
userspace calls `reboot(2)` with `LINUX_REBOOT_CMD_RESTART2` and the command `forced-recovery`, then
warm-resets. That is `VERIFIED_SOURCE`, not yet hardware-proven on this Surface. Three constraints
shape every later phase: (a) the Surface has one USB port, so "APX, U-Boot and Linux over one cable"
requires Linux to run that port as a **gadget**, which the current device tree does not expose; (b)
the appliance deliberately gives the unprivileged `user` almost no root surface (two `doas` rules),
so any RCM trigger must become a named root helper in a new release; (c) this agent session runs in a
bubblewrap sandbox with no `/dev/bus/usb`, so it cannot currently open the USB device at all — a host
prerequisite that must be solved before any APX work.

The first hardware experiment is therefore **not** a code deployment. It is a single software-triggered
reboot, with the USB cable inserted only after the device is already in RCM, followed by the unchanged
`appliance/load-uboot.sh`. It needs one owner approval, one owner root-console command, and cable
handling. It is specified in §7 and deliberately not executed.

**Update 2026-11-30:** the owner connected the A-A cable and reports a black panel. The device is
powered off, not enumerating on USB and not on Wi-Fi (§3.4–§3.5). The experiment now starts with one
cable unplug and one Power press, because the stock image would otherwise boot Linux in USB host mode
with the cable attached (§3.6). The hybrid USB + Wi-Fi strategy the owner asked for is recorded in
§3.8.

---

## 2. Repository and artifact state

| Item | Value |
| --- | --- |
| HEAD | `e9a4847b917d677f7583e0e567a7092f9c61773d` (`fix(appliance): restore Ethernet after USB adapter reconnect`, 2026-10-26) |
| Branch | `main`, tracking `origin/main`, no local branches |
| Working tree | clean before SF-001; now one tracked change: `.gitignore` adds `AI-HANDOFF.md` (same convention as the already-ignored `AGENTS.md`). New untracked evidence directory `docs/agent-history/SF-001/` (four files). |
| Untracked/ignored docs | `AGENTS.md` (ignored before SF-001), `AI-HANDOFF.md` (ignored by this task), and `docs/agent-history/SF-001/` (untracked evidence). None is committed. |
| Host tests | `python3 -m unittest discover -s tests` → **61 tests OK** (`VERIFIED_HOST`, run 2026-11-29 23:58 +07) |
| Local inputs used | `u-boot/` tree + `u-boot/u-boot-dtb-tegra.bin` (sha256 `269262c18d0f674afa53e62086a2fafca50d30e1e8356a2ccbe290091f025f6f`, U-Boot 2026.10-dirty), `~/.cache/surface-kbuild/linux-grate.tar.gz` (pinned `bfffc6d` kernel source), `~/.cache/surface-appliance/out/`, `~/surface-releases/` |
| Local releases | `~/surface-releases/6258b2a5368a/` (frozen base) and seven internal-EFI bundles: `1d91e570714d7dcc583ab9e4`, `3239c4eac30c8c31a2bc43e4`, `406ba1402f888dcd70fff83c`, `4864cffb6f74e79c22c52c17`, `596fde1a3a4e08235801b845`, `5bb46582e746c1673f4e383c`, `5fd0a5cf1f9b3f2575a5b470` |

Documents read in full for this task: `AGENTS.md`, `README.md`, `docs/install.md`, `docs/operate.md`,
`appliance/DESIGN.md`, `appliance/decisions.tsv` (both files), `appliance/load-uboot.sh`,
`bootloader/u-boot-bootmenu.patch`, `surface-kernel.config`, plus the U-Boot board environment,
U-Boot `.config`, the pinned kernel's Tegra PMC/USB/DTS/PHY/watchdog/RTC sources, and the relevant
`tegra30_debrick` payload source.

---

## 3. Host and device state at SF-001 time (2026-11-29T23:37–23:58 +07)

### 3.1 Surface — `OFF_OR_UNREACHABLE` (identity not determined)

| Observation | Command | Result |
| --- | --- | --- |
| No APX device | `lsusb` | no `0955:*` entry at all |
| USB Ethernet path absent | `ip -br addr`, `ip route` | `enp5s0` `DOWN`/`NO-CARRIER`; no `10.42.0.1/24`; no `10.42.0.0/24` route |
| Pinned SSH over Ethernet | `ssh … user@10.42.0.2` | `connect to host 10.42.0.2 port 22: Connection timed out` |
| Pinned SSH over Wi-Fi (last known lease `192.168.1.165`) | `ssh … -o HostKeyAlias=10.42.0.2 user@192.168.1.165` | `No route to host` (ARP unresolved; stale neighbour entry only) |
| Host sender | `journalctl --user -u surface-display.service` | service active, retrying every ~8 s: `ssh: connect to host 10.42.0.2 port 22: Connection timed out` |

`OFF_OR_UNREACHABLE` is the honest state: the device may be powered off, may be up with neither
management path working, or may be sitting at a boot menu. **Do not infer "powered off".** No USB
device is attached to the PC, so the PC cannot currently distinguish these cases.

### 3.2 Last device state with evidence (from the decision logs, not re-measured)

- Running release `406ba1402f888dcd70fff83c`, Wi-Fi SSH at `192.168.1.165`, Ethernet `10.42.0.2`,
  patched udev reconnect rule active — `OWNER_REPORTED` + read-only inspection,
  `appliance/decisions.tsv` rows `2026-10-26 ethernet-reconnect*` and `2026-10-26 wifi-independent`.
  It is an internal-EFI bundle on this PC, so the internal EFI chain is the expected boot path
  (`INFERRED` from the bundle location and the documented update procedure; `/proc/cmdline` on the
  device is the way to confirm it, see E1 step 1).
- Kernel `7.0.1-postmarketos-grate`, base release `6258b2a5368a`, `tainted=512` (a kernel `WARN`
  since boot; out-of-tree/unsigned bits clear) — `VERIFIED_HARDWARE`, `appliance/decisions.tsv` rows `2026-10-23T16:31:44Z`, `2026-10-23T16:34:36Z`.
- Internal Power-only cold boot confirmed by the owner for `4864cffb6f74e79c22c52c17`, taking more
  than five minutes from the Power press (an estimate, not instrumented) — `OWNER_REPORTED`,
  `nura/coldboot/decisions.tsv` rows `2026-10-25T02:52:19Z` … `2026-10-25T03:20:16Z`;
  `README.md:34`, `appliance/DESIGN.md:3`.
- Wi-Fi carried SSH while Ethernet was physically unplugged — `VERIFIED_HARDWARE`, `appliance/decisions.tsv` rows `2026-10-26 wifi-live`,
  `2026-10-26 wifi-independent`.

### 3.3 Host prerequisites found (these gate Phase 1)

| ID | Finding | Evidence | Class |
| --- | --- | --- | --- |
| B1 | **This agent cannot open USB devices.** The session runs under `bwrap` (PID 1) with a private devtmpfs; `/dev/bus/usb` does not exist. `lsusb` works only because it reads sysfs. pyusb/nvflash/fastboot therefore fail before they reach the device. | `cat /proc/1/comm` → `bwrap`; `grep udev /proc/mounts` → `udev /dev devtmpfs ro,…`; `ls /dev/bus` → `No such file or directory` | `VERIFIED_HOST` |
| B2 | Stale supplementary groups in this shell: `vmn` is in `plugdev` (`getent group plugdev` → `plugdev:x:46:vmn`) but the running process has no `plugdev` group; `sg plugdev` fails. Any future non-sandboxed USB access needs a fresh login. | `id`, `groups`, `getent group plugdev` | `VERIFIED_HOST` |
| B3 | **Corrected 2026-11-30.** APX access does not need a `7130`-specific rule: the NVIDIA block of `51-android.rules` falls through for any `0955` product to `ENV{adb_user}="yes"`, and the shared rule then applies `MODE="0660", GROUP="plugdev"` (`51-android.rules:1083-1101`). With `plugdev` membership this is sufficient; the earlier "no rule" reading was wrong. | `sed -n '1083,1101p' /usr/lib/udev/rules.d/51-android.rules` | `VERIFIED_HOST` |
| B4 | `arm-none-eabi-gcc` is not installed, so the proven U-Boot cannot currently be rebuilt for the Phase 2 RAM variant. | `which arm-none-eabi-gcc` → empty; `dpkg -l gcc-arm-none-eabi` → not installed | `VERIFIED_HOST` |
| B5 | pyusb is usable once USB nodes are visible: `.venv/bin/python -c 'import usb'` → `pyusb 1.3.1`. Pinned device key `~/.ssh/surface_omp` and `surface-known-hosts` (`10.42.0.2`, one ed25519 key) are present and unchanged. | — | `VERIFIED_HOST` |

**Status at 2026-11-30T00:34:** B1, B2 and B3 are resolved by the full host-access grant; pyusb now
sees 11 devices and `/dev/bus/usb` exists (§3.9). B4 (ARM toolchain) remains open.

### 3.4 Hardware state with the A-A cable connected (2026-11-30T00:14–00:36)

| Observation | Command | Result |
| --- | --- | --- |
| Panel | owner report, 00:33 | black / completely off |
| No USB device | `lsusb`, `lsusb -d 0955:`, pyusb 1.3.1 | no `0955`, no new device; device numbers unchanged from before the cable |
| No attach event | `journalctl -k --since "2026-11-29 20:00"` | no USB/xHCI events at all; last USB event was an unrelated phone on Nov 28 |
| No over-current | `/sys/bus/usb/devices/usb{1,2}/*/usb*-port*/over_current_count` | `0` on all 26 ports, `disable=0` |
| Not on Wi-Fi | ARP sweep of `192.168.1.0/24`, `getent hosts surface-rt`, pinned SSH | only five unrelated locally-administered MACs; `.165` `INCOMPLETE`; `surface-rt` DNS entry is stale |
| Surface MAC absent | OUI lookup | last known `60:45:bd:xx:xx:xx` is OUI `6045BD` = Microsoft; no live host has a Microsoft OUI |

Full transcript: `docs/agent-history/SF-001/host-observations-2026-11-30.md`.

### 3.5 State determination

`OFF_OR_UNREACHABLE`, with the owner observing a dark panel — that is the honest classifier, not
"measured power state". The absence of any USB attach event rules out APX and any U-Boot gadget; the
absence of Wi-Fi rules out a running appliance Linux; a boot that hangs before either would look the
same. The most probable state is **powered off**, which is also what a black panel plus no USB device
pull-up on the wire means. Caveat: the cable and the PC port have never carried a working device, so
"no attach event" also depends on them and is not a proof by itself.

Operational note: the device has been off for about five weeks. If a Power press produces no
backlight or logo, connect the magnetic charger and wait before treating it as a fault — a deeply
discharged battery is the cheapest explanation.

### 3.6 VBUS / electrical assessment with the cable attached

- With the Surface off, its `usb1_vbus` switch is unpowered/open, so the PC's VBUS feeds only an
  unpowered port. No contention exists now, and no over-current event has ever been recorded on any
  host port.
- The hazard is Linux host mode: `tegra_usb_phy_init()` enables `usb1_vbus` unconditionally
  (`phy-tegra-usb.c:1278`), so a running appliance puts 5 V against the PC's 5 V through the A-A
  cable.
- Software can show "no over-current, no connect, no enumeration"; it cannot show whether the far
  end is sourcing. Only an in-line USB power meter (or a VBUS-cut cable, whose APX behaviour is
  untested) turns this into a measurement. That limit is `UNVERIFIED` and must not be described as
  verified electrical safety.
- Rule adopted for this lab: the A-A cable may stay connected while the Surface is **off, in APX, or
  in a Linux that does not bind USB1**. It must not be attached while the stock appliance Linux runs
  its USB1 as host.

### 3.7 Can the next boot transition be performed entirely from the host?

**No, not for the next transition**, for three independent reasons:

1. **Power-on has no software path.** The PMIC `PWRON`/EC decides; USB cannot wake an unpowered
   Tegra. This is Q7.1 and is unchanged.
2. **The stock image makes the cable unsafe at boot.** The appliance binds USB1 as host during
   early boot (`ci_hdrc_tegra.c:41-47`, `phy-tegra-usb.c:1278`), so pressing Power with the A-A cable
   attached is exactly the forbidden configuration.
3. **Reboot-to-APX needs root.** `user` cannot call `RESTART2`; the appliance grants only
   `surface-boot-select` and `/sbin/poweroff` through doas (`appliance/overlay/etc/doas.conf`).

What the host can already do: every read-only check, Wi-Fi SSH once the device is up, and — proven
today — the APX→RAM-U-Boot step (`/dev/bus/usb` present, pyusb 1.3.1 enumerating, pinned U-Boot hash
matching `load-uboot.sh:9`). What remains physical: cold power-on, and the first APX entry or root
console until E2 is installed.

**Minimum physical action to move forward: unplug the A-A cable, then press and release Power once.**
The unplug is needed only because this boot binds USB1 as host; after Linux and Wi-Fi are up, the
cable can return once USB1 is unbound (root) or a USB-disabled/gadget DTB is installed.

### 3.8 Hybrid USB + Wi-Fi control loop (owner constraint, recorded)

Owner direction: keep the A-A cable for APX/U-Boot management, use the verified `mlan0` Wi-Fi path as
the Linux management plane, and prefer this hybrid loop over implementing Linux gadget networking
first. This is recorded as the working strategy; the constraint is one USB port.

- **Display mode:** Ethernet adapter in the port, A-A disconnected, Wi-Fi secondary
  (`appliance/decisions.tsv` `2026-10-26 ethernet-reconnect-acceptance`).
- **Lab mode:** A-A in the port, Wi-Fi is the only management plane, and the display stream is
  unavailable because there is no Ethernet adapter.

For lab mode to be safe indefinitely, Linux must never enable USB1 VBUS. Options, smallest first:

1. **Lab DTB (recommended next step):** `usb@7d000000 { status = "disabled" }` and
   `usb-phy@7d000000 { status = "disabled" }` in a DTB variant. The PHY never initialises, so
   `usb1_vbus` never enables; Wi-Fi, Xorg and everything else are unchanged. The A-A can stay
   attached; the device-side helper reboots to RCM; after reset the boot ROM is a USB device, so APX
   appears on the host.
2. **Gadget DTB (Phase 3, later):** USB1 as CDC-NCM/ACM with the PHY `vbus-supply` removed; one cable
   carries the network and APX/U-Boot, with no Wi-Fi dependency.
3. **Command-line variant, no DTB:** `initcall_blacklist=tegra_usb_driver_init` prevents the
   controller driver from registering. It needs an edit to the EFI payload cmdline on p1 (persistent,
   root/APX), so the DTB variant is cleaner.

Recorded consequence: in lab mode the RT-monitor display path cannot run. The appliance can be a
display or a lab target, not both at once, until gadget NCM replaces the Ethernet adapter.

### 3.9 Host capability change at 2026-11-30T00:34

The owner granted full host access. `/proc/1/comm` is now `systemd` (the bubblewrap sandbox is gone),
`/dev/bus/usb` exists, the process groups include `plugdev`, `journalctl -k` works, and pyusb
enumerates 11 devices with no NVIDIA device. `dmesg` remains blocked by
`kernel.dmesg_restrict=1`; use `journalctl -k`. This removes the execution blocker for the APX and
U-Boot steps; it does not change any device state.

---

## 4. Phase 0 answers

### Q1 — Current power, boot, USB and network state
See §3. Current state is `UNKNOWN`/`OFF_OR_UNREACHABLE`; the last evidenced state is §3.2. The host
sender is running and will reconnect by itself if the device returns on `10.42.0.2`.

### Q2 — Installed kernel and appliance release
Last verified: appliance release `406ba1402f888dcd70fff83c` (internal-EFI extension over frozen base
`6258b2a5368a`), Linux `7.0.1-postmarketos-grate`, booted through the internal EFI chain
(`startup.nsh` → namespaced `zImage`/`initramfs`/EFI DTB with `efi=noruntime`). This is
`OWNER_REPORTED` + prior `VERIFIED_HARDWARE`, **not re-measured today** because the device is
unreachable. The bundle is on this PC at `~/surface-releases/internal-efi/406ba1402f888dcd70fff83c/`
with manifest `release_id` and cmdline
`… console=ttyS0,115200n8 console=tty0 cpuidle.off=1 tegra_vde.skip_capture_cache_sync=1 tegra_vde.coded_buffer_min_kb=512 appliance.release=406ba1402f888dcd70fff83c efi=noruntime`.
All seven EFI bundles carry the same EFI kernel file
(`e6d4ed30a026743b26e61bb65f9b6555bac1c9d1b5c027ee999d5c53deefb1bf`); the frozen base release's
`zImage` differs because it is not the EFI-repackaged/signed variant
(`7695ad7927c89e53ca3bf724f549053083c8bf1b13f7cb14efd4cd4198c1716a`).

### Q3 — Does Linux support reboot into Tegra forced-recovery/RCM?
**Yes at source level, with two conditions.** Chain, all in the pinned kernel source:

1. `kernel/reboot.c:100-102` — `kernel_restart_prepare(cmd)` calls
   `blocking_notifier_call_chain(&reboot_notifier_list, SYS_RESTART, cmd)`, so the reboot command
   string reaches the PMC driver.
2. `drivers/soc/tegra/pmc.c:99-104` defines `PMC_SCRATCH0_MODE_RCM = BIT(1)`; `:1239-1258`
   `tegra_pmc_program_reboot_reason()` clears the mode mask and, for the string `forced-recovery`,
   sets that bit, then writes `PMC_SCRATCH0` (`:3453` → offset `0x50`, i.e. `0x7000e450` on T30).
3. `drivers/soc/tegra/pmc.c:1261-1270` registers this on the reboot notifier — **only when
   `pmc->scratch` is non-NULL** (`:3147-3159`). On T30 `pmc->scratch = base` because
   `tegra30_pmc_soc.has_single_mmio_aperture = true` (`:3606`), and `tegra30.dtsi:881-883` provides
   the single PMC region. The condition is satisfied.
4. `drivers/soc/tegra/pmc.c:1272-1289` performs the reset by setting `PMC_CNTRL_MAIN_RST`
   (`BIT(4)`), with the source comment "reset everything but PMC_SCRATCH0 and PMC_RST_STATUS".
   The handler is registered at `SYS_OFF_PRIO_LOW`, and nothing else competes in this config:
   `# CONFIG_ARM_PSCI is not set` (`surface-kernel.config:478`), EFI registers only a power-off
   hook, and Trusted Foundations has no restart op. The PMC handler is the one that runs, and the
   scratch bit is programmed before `machine_restart` in any case.
5. Corroboration from the board's own bootloader: `u-boot/arch/arm/mach-tegra/cmd_enterrcm.c:34-45`
   (`enterrcm`) writes the value **2** to `PMC_SCRATCH0` and resets — the identical bit. The
   `tegra30_debrick` exploit payload does the same
   (`tegra30_debrick/payload/uart_payload.c:150-157`: writes `(1 << 1)` then jumps back into the boot
   ROM "to trigger RCM mode after soft reset").

Conditions and caveats:
- The reset must be a **warm** reset. Anything that removes the PMC always-on rail (battery/PMIC
  power-off) is not this mechanism.
- Userspace must be able to pass a command string, and the appliance's libc cannot: the busybox
  `reboot` applet takes no command, and musl 1.2.6 (`appliance/packages.lock`) exports a
  **one-argument** `reboot(int)` wrapper that leaves the string register unset, so
  `reboot(0xa1b2c3d4)` cannot deliver `forced-recovery` (likely `EFAULT`). The portable route is the
  raw syscall, `syscall(88 /* __NR_reboot on arm */, 0xfee1dead, 672274793, 0xa1b2c3d4,
  "forced-recovery")`, via `ctypes` in the appliance's Python 3 or a tiny C helper.
  **`UNVERIFIED`** until executed.
- Failure is benign if the write is silently blocked: a rejected PMC write leaves an ordinary
  reboot, not a hang. Microsoft's Trusted Zone could in principle restrict the write and the kernel
  would not detect it (`maybe_tz_only = false` for T30).
- The ROM's behaviour on this Jan-2014 Surface firmware is `INFERRED` from the U-Boot/debrick
  convention, not measured. Whether the ROM clears `PMC_SCRATCH0` after consuming it is **UNKNOWN**;
  see the failure recovery in §7.

### Q4 — Does the physical USB port support Linux peripheral mode?
- The port is the Tegra 3 USB1 controller (`0x7d000000`), a UTMI OTG-capable block; the RCM/APX path
  already runs it in **device** mode, which is direct hardware evidence that the receptacle is wired
  for device operation (`VERIFIED_HARDWARE` by long practice on this device: APX is entered routinely
  per both decision logs and `docs/install.md:202`).
- Linux support exists: `CONFIG_USB_CHIPIDEA=y`, `USB_CHIPIDEA_UDC=y`, `USB_GADGET=y`,
  `USB_CONFIGFS=m` with `ACM/NCM/RNDIS/EEM/MASS_STORAGE/F_FS` functions (`surface-kernel.config`
  lines 5168-5175, 5271-5322), and `drivers/usb/chipidea/ci_hdrc_tegra.c:65-88` matches
  `nvidia,tegra30-udc` with `dr_mode = USB_DR_MODE_UNKNOWN` (`:57-63`).
- **But the current device tree does not expose a UDC.** `tegra30.dtsi:1153-1166` describes
  `usb@7d000000` as `nvidia,tegra30-ehci` (driver forces `USB_DR_MODE_HOST`, `:41-47`), and
  `tegra30-microsoft-surface-rt.dts:512-519` only enables that EHCI node and the PHY. With today's
  DTB the port is host-only. Peripheral mode is `VERIFIED_SOURCE` / `UNVERIFIED` on hardware.

### Q5 — Does gadget operation require DT or kernel changes?
- **DT: yes. Kernel config: no. Kernel code: not expected.**
  In-tree Tegra 3 boards do exactly this: `usb@7d000000 { compatible = "nvidia,tegra30-udc";
  dr_mode = "peripheral"; }` — e.g. `tegra30-beaver.dts:1947-1951`,
  `tegra30-asus-transformer-common.dtsi:1551-1564`, `tegra30-asus-tf600t.dts:2244-2257`,
  `tegra30-asus-nexus7-grouper-common.dtsi:1030-1043` (`otg`), `tegra30-lg-x3.dtsi:1791-1805`.
  The `nvidia,phy = <&phy1>` link comes from the SoC dtsi, so overriding `compatible`/`dr_mode` on
  the board node is what makes the driver register a ChipIdea gadget controller.
- `dr_mode = "otg"` is **not** usable here: the port is a Type-A receptacle with no ID pin, no
  `extcon`, no `vbus-gpio` and no `usb-role-switch` property in the Surface DTS, and no role-switch
  provider is registered for this port (`CONFIG_USB_ROLE_SWITCH=y`, but the tree has only the class
  plus an Intel xHCI provider). Forced `peripheral` is the only practical device mode.
- EHCI host and UDC device are mutually exclusive on the same controller/register block, so the
  realistic options are **two DTBs** (proven host-mode DTB as default; a gadget-mode variant selected
  at boot) or a kernel patch adding a mode parameter. A two-DTB split keeps the proven DTB and the
  Ethernet path untouched. `CONFIG_OF_OVERLAY` is not set (`surface-kernel.config:1798`), so runtime DT overlays are out.
  ChipIdea does honour a `usb-role-switch` and exposes a `role` sysfs attribute, so this is a practical
  conclusion rather than an impossibility — but the initial role for `dr_mode="otg"` comes from the
  OTG ID comparator, and this port has no ID wiring and no role-switch provider in the tree.
- **The gadget DTB needs two changes, not one** (verified by `verify-gadget-dt`, §6.2):
  1. `dr_mode = "peripheral"` on **both** `usb@7d000000` and `usb-phy@7d000000`.
     `drivers/usb/phy/phy-tegra-usb.c:1555-1558` defaults the PHY to HOST when the property is
     absent, and T30 (`:1483`, `requires_usbmode_setup = true`) then writes `USB_USBMODE_HOST` in
     `power_on` (`:709-717`). A gadget DTB that sets only the controller node is expected to fail.
  2. Remove the PHY's `vbus-supply` reference, **but keep the regulator node**:
     `tegra30-microsoft-surface-rt.dts:516-519` gives the PHY `vbus-supply = <&usb1_5v0_vbus>`
     (a GPIO `TEGRA_GPIO(DD,6)` 5 V switch, `:739-747`), and
     `drivers/usb/phy/phy-tegra-usb.c:1268-1282` enables it **unconditionally** in
     `tegra_usb_phy_init()`, with no host/device check. A peripheral-mode Linux would drive 5 V out
     of the port into the PC. Dropping only the reference leaves `regulator-fixed` owning DD6 and
     driving it low at probe; deleting the regulator node would leave the pin at whatever state
     firmware left it.
- The gadget modules already ship in the frozen base rootfs
  (`lib/modules/7.0.1-postmarketos-grate/kernel/drivers/usb/gadget/{libcomposite,function/usb_f_ncm,function/usb_f_acm,function/usb_f_rndis,function/u_ether}.ko.zst`), and
  `CONFIG_CONFIGFS_FS=y`. `VERIFIED_SOURCE`/`VERIFIED_HOST` (image inventory); runtime unproven.

### Q6 — Is the existing A-to-A cable and role transition electrically safe?
- An A-to-A cable joins VBUS to VBUS and has no ID pin. The Surface **can** source 5 V on that port
  (the `usb1_vbus` switch above). Therefore "A-to-A while the Surface is a USB host" is the unsafe
  combination: two 5 V sources on one wire. This is layout-level reasoning, `INFERRED`, and the
  margin has never been measured.
- Existing practice is device-mode-only and has been safe in practice: APX (boot ROM is a USB
  device) and U-Boot gadget modes (`ums`, `fastboot`) are the only ways the A-A cable has been used
  on this device; repeated APX cycles are recorded as working in both decision logs. `VERIFIED_HARDWARE` (no damage
  observed), but not an electrical guarantee. Note that U-Boot's `ums` boot-menu entry runs
  `usb start` (host mode) before switching to the mass-storage gadget, so VBUS is briefly driven
  with the cable attached; that has not damaged anything so far.
- Consequence for the target architecture: as long as the A-A cable is connected, the Surface must
  boot Linux in **peripheral** mode; it must not run `tegra-usb` as host with that cable attached.
  The USB Ethernet adapter then cannot be connected at the same time (single port), which is exactly
  why Phase 3 needs CDC-NCM over the same cable.
- Measured 2026-11-30 with the cable attached and the Surface off: no USB attach event on any port,
  no over-current count on any of the 26 host ports, and no NVIDIA device in the kernel log since the
  host booted. That is consistent with a safe state, but it is absence of evidence, not a VBUS
  measurement (§3.6).
- Unknown, must be measured before trusting a VBUS-cut cable: whether this port/PHY needs VBUS
  sensing for APX enumeration (the PHY has a `VBUS_WAKEUP_ID` register but the DTS wires no
  `vbus-gpio`).
- Practical rule for now: insert the A-A cable only when the Surface is off, in APX, or in a known
  gadget mode — never while Linux is running its USB as host.

### Q7 — Which operations currently need physical intervention, and why
1. **Cold power-on** — PMIC `PWRON`/EC; nothing in software can assert it (`ti,tps65911` is
   `ti,system-power-controller`, `tegra30-microsoft-surface-rt.dts:255-266`; the Surface EC is only a
   fuel gauge/charger monitor, `:226-234` and its binding).
2. **Entering APX when the device is off or hung** — the boot ROM samples the recovery state at
   reset; there is no software path from an unpowered SoC.
3. **Leaving APX** — the ROM sits in RCM; recovery requires loading RAM U-Boot and then either a
   menu choice (`bootmenu_delay=-1` waits forever, `surface-rt.env:14`) or a power cycle.
4. **Any U-Boot menu selection** — Volume/Power buttons only; no serial console is exposed.
5. **Cable swap** between the Ethernet adapter (host mode) and the A-A cable (device/APX).
6. **Persistent boot changes** (release install, `extlinux` DEFAULT, EFI bundle) — through
   APX→UMS or in-OS root, both gated.
7. **A slow internal-EFI cold boot** (owner-estimated >5 min, unattributed) currently forces an
   owner wait before any SSH-based check.

---

## 5. What this means for Phases 2–5 (evidence-backed, not yet built)

**Phase 2 — host-controlled RAM U-Boot.** The proven binary already contains Fastboot
(`CONFIG_FASTBOOT=y`, `USB_FUNCTION_FASTBOOT=y`, `CONFIG_CI_UDC=y`, VID/PID `0955:701a`,
`u-boot/.config:1212-1229,1881-1893`) and a boot-menu entry that starts it (`bootmenu_2`,
`surface-rt.env:9`). Two facts make it unusable as-is: (a) it only starts after a **button-driven**
menu choice (`bootmenu_delay=-1`); (b) its command surface is unsafe for an agent —
`CONFIG_FASTBOOT_FLASH=y`, `CONFIG_FASTBOOT_FLASH_MMC=y`, `CONFIG_FASTBOOT_CMD_OEM_FORMAT=y`
(`.config:1219-1229`) mean `fastboot flash`/`oem format` write the eMMC and GPT, while
`CONFIG_FASTBOOT_OEM_RUN` is *not* set (so `oem run` is compiled out — good). `fastboot reboot`,
`boot`, `continue` are `okay` no-ops in this version (`drivers/fastboot/fb_command.c:71-82` and the
`okay()` body at `:208-211`).
The recommended variant is therefore a **separately checksummed RAM-only U-Boot build** with
`FASTBOOT_FLASH=n`, `FASTBOOT_CMD_OEM_FORMAT=n`, `FASTBOOT_OEM_BOARD=y`, a boot command that goes
straight to `fastboot usb 0` (no menu), and a board override of the weak
`fastboot_oem_board(char *cmd_parameter, void *data, u32 size, char *response)`
(`drivers/fastboot/fb_command.c:577`) that matches a fixed verb table — e.g.
`fastboot oem board:state`, `:boot-appliance`, `:boot-nura`, `:recovery`, `:reboot-apx`, `:reset` —
and rejects everything else. The current binary, its sha256 and `load-uboot.sh` stay untouched as the
recovery default. Blocked on B4.

**Phase 3 — Linux gadget transport.** Feasible with a gadget-mode DTB as in Q5 (controller *and*
PHY `dr_mode`, VBUS reference removed, regulator node kept). The smaller intermediate for the hybrid
loop is a **lab DTB that disables USB1 entirely** (§3.8): no VBUS, no host role, Wi-Fi management, and
the A-A cable may stay attached. It buys safety and the host-driven loop without gadget work, at the
cost of the display path while the cable is connected. Target composition:
CDC-NCM for `usb0` plus CDC-ACM for a diagnostic console, fixed MAC/serial so the PC's address
binding is stable, and `10.42.0.2` over `usb0` so the existing pinned host key and sender keep
working. The gadget modules are `=m` and nothing autoloads them yet, so an init step must `modprobe`
`libcomposite`/`u_ether`/`usb_f_ncm` before composing through configfs. The display stream must be
re-validated over NCM (throughput, latency, 1366×768/present cadence); the USB Ethernet adapter path
stays as the documented host-mode fallback, and Wi-Fi stays the independent fallback. The ACM console
must not become a root shell.

**Phase 4 — controller.** The state machine can key off distinct USB identities: APX `0955:7130`,
U-Boot `0955:701a`, Linux gadget (choose a distinct PID so it cannot be confused with U-Boot), plus
SSH readiness. The current two `doas` rules define the entire privileged surface; the controller's
device-side verbs must be a small set of named root helpers (`surface-reboot-rcm` first), not a
remote shell. B1 means the controller cannot live inside this agent's sandbox.

**Phase 5 — unattended power/recovery.** No software path exists for cold power-on (Q7.1). Candidates
to test before external hardware: the Tegra watchdog (`CONFIG_TEGRA_WATCHDOG=y`,
`drivers/watchdog/tegra_wdt.c`) for hung-kernel recovery, and PMIC RTC alarm
(`rtc0 = &pmic`, TPS659110) for timed wake — but the RTC-alarm→`PWRON` wiring is unproven and
`poweroff`-to-`S5` wake is unlikely. A small RP2040/ESP32 button controller is the likely answer for
true cold-on and for recovery from a boot hang before Linux arms anything. Do not claim unattended
operation before that is measured.

---

## 6. Independent verification of the two load-bearing claims

Both verifier passes were run read-only against the pinned sources; neither could touch hardware.
Full reports are stored under `docs/agent-history/SF-001/`.

| Claim | Verifier | Verdict | Coverage / limits |
| --- | --- | --- | --- |
| §4 Q3 reboot-to-RCM chain | `verify-rcm-path` | see §6.1 | static source + config only |
| §4 Q4/Q5 gadget/DT/VBUS analysis | `verify-gadget-dt` | see §6.2 | static source + image inventory only |

### 6.1 RCM chain — `verify-rcm-path` (read-only; separate extraction of the same pinned tarball)

All eight source-level sub-claims **CONFIRMED**, with one hardware gap:
- reason parsing, mode-mask clear and `bit 1` set (`pmc.c:1239-1258`); definitions and mask
  (`:99-104`); notifier registration conditional on `pmc->scratch` (`:3167-3178`) and satisfied on
  T30 through `has_single_mmio_aperture=true` (`:3606`, `:3126-3129`) — the verifier adds that the
  DT's missing `reg-names` is irrelevant because the named-resource branch is only taken when the
  flag is false;
- scratch offset `0x50` via `tegra20_pmc_regs` (`:3452-3453`, used at `:3594`), direct access on T30
  because `maybe_tz_only=false` (`:3589`, and `tegra_pmc_detect_tz_only()` is only called when it is
  true, `:4780-4781`);
- restart by `PMC_CNTRL_MAIN_RST BIT(4)` (`:1272-1280`) with **no competing restart handler** in
  this config: `# CONFIG_ARM_PSCI is not set` (`surface-kernel.config:478`), EFI registers only
  power-off (`drivers/firmware/efi/reboot.c:61-78`), Trusted Foundations has no restart op
  (`drivers/firmware/trusted_foundations.c:200-206`);
- `kernel_restart_prepare()` → notifier with the command string (`kernel/reboot.c:100-102`), and
  `sys_reboot` RESTART2 copies the user string with `strncpy_from_user(..., 255)`
  (`kernel/reboot.c:787-796`); UAPI magics and ARM syscall number confirmed
  (`include/uapi/linux/reboot.h:9-10,34`; `arch/arm/tools/syscall.tbl:104`);
- **musl cannot pass the string**: the verifier disassembled the cached
  `libc.musl-armv7.so.1` `reboot()` and found a one-argument wrapper (`r3` = saved `r7`, syscall 88),
  so a direct syscall is required;
- independent T30 corroboration beyond the Surface's own U-Boot:
  `u-boot/board/htc/endeavoru/endeavoru-spl.c:67-69` writes 2 to `PMC_SCRATCH0` then
  `PMC_CNTRL_MAIN_RST` directly.

The verifier's own summary of the remaining gap: the only kill switch in source (`pmc->scratch ==
NULL`) is impossible on T30, so what is left is the hardware link — this unit's Jan-2014 boot ROM
honouring `PMC_SCRATCH0` bit 1 as RCM — plus the unproven question of whether the ROM clears that bit
after consuming it. It also notes the tree contains no evidence either way; U-Boot only preserves
scratch0 and clears scratch1..23 (`u-boot/arch/arm/mach-tegra/ap.c:173-186`).

### 6.2 Gadget/DT/VBUS — `verify-gadget-dt` (read-only source + image inventory)

Verdicts: A **CONFIRMED** (USB1 is host-only with the current DTB), B **CONFIRMED with two mandatory
additions**, C **CONFIRMED** (PHY enables VBUS unconditionally), D **CONFIRMED with one caveat** (a
`usb-role-switch` path exists in the ChipIdea core but has no provider or ID wiring here).

Findings adopted into §4 Q5:
- `usb@7d000000` is `nvidia,tegra30-ehci` (`tegra30.dtsi:1153-1166`), whose SoC data forces
  `USB_DR_MODE_HOST` (`ci_hdrc_tegra.c:41-47,327`); `core.c:688-692` lets a non-zero platform
  `dr_mode` win over the DT, and `core.c:1162-1180` only initialises the gadget for OTG/PERIPHERAL —
  so no UDC can appear with the current DTB.
- Switching the node to `nvidia,tegra30-udc` yields `dr_mode = USB_DR_MODE_UNKNOWN`, which lets the
  DT `dr_mode` decide (`core.c:688`), and the gadget registers as `/sys/class/udc/tegra-usb`
  (`udc.c:2420-2446`, name from `ci_hdrc_tegra.c:324`).
- **PHY `dr_mode` is mandatory** (see Q5.1). No in-tree T30 gadget board does this correctly, so a
  copy of a board example is not sufficient evidence.
- Dropping `vbus-supply` is safe: a missing supply becomes the dummy regulator when a DT is present
  (`regulator/core.c:130-133,2430-2442`), and enabling the dummy succeeds without touching hardware.
- Modules are `=m` (`libcomposite`, `u_ether`, `usb_f_ncm`, …) and nothing in the appliance
  autoloads them; a gadget init step must `modprobe` them before configfs composition.
- Coverage limits: no hardware was touched, no DTB was built or booted, port wiring/ID/VBUS state
  were not measured. The verifier's own hardware checklist (UDC sysfs entry, 0 V at the A port, NCM
  enumeration and ping, suspend/resume re-enumeration, host-DTB regression, APX recovery) is the
  acceptance list for Phase 3 and is **NOT RUN**.

---

## 7. Proposed smallest reversible experiment — E1, **not executed**

**Purpose:** decide Phase 1's central unknown — does a running appliance Linux actually re-enter APX
from a `RESTART2 "forced-recovery"` reboot on this firmware — and confirm the unchanged RAM U-Boot
load still works. Nothing is installed, no boot file is written, and the trigger lives in `/home/user`
(RAM-backed tmpfs, gone after reboot).

### 7.1 Prerequisites
1. **Owner approval** (recorded verbatim in this file, with its date) for: one A-A cable unplug, one
   Power press, one A-A cable re-insertion after the reset, one root-console command on the Surface,
   and one U-Boot menu selection. (§9)
2. **A management path after step 2.** The device is off now (§3.5) and must come back on Wi-Fi. The
   historical `192.168.1.165` lease is stale, so the address must be re-discovered, not assumed
   (§7.2 step 3). If Wi-Fi does not associate, E1 stops at step 3 with the panel as the only feedback.
3. **Root console on the Surface** at the moment of the trigger, or the E2 helper already installed.
   `user` cannot call `RESTART2`. If neither exists, E1 stops at step 4 and the only route to APX is
   the physical **Power + Volume Up** entry.
4. **Host USB access.** Resolved 2026-11-30T00:34 (§3.9): `/dev/bus/usb` is present and pyusb 1.3.1
   enumerates devices. Re-check with `lsusb -d 0955:` before the run.
5. **Battery.** If the Power press produces no backlight or logo, charge the Surface first; it has
   been off for about five weeks.

### 7.2 Sequence (stop at the first unexpected observation)
1. **Pre-flight (read-only).** On the PC: `lsusb -d 0955:` empty, `/dev/bus/usb` present, pyusb sees
   devices, and `journalctl -k` records no attach event. On the Surface (not reachable yet): nothing.
   Capture host output to `docs/agent-history/SF-001-e1/`.
2. **Unplug and power on (owner).** Unplug the A-A cable from both ends, then press and release
   **Power** once. This is the only button action needed to get Linux running (step 9 still needs a
   U-Boot menu selection). Wait for the internal EFI chain; the owner estimated more than five
   minutes to the display. Watch for the idle screen.
3. **Re-discover the Wi-Fi lease.** `getent hosts surface-rt` first (the router DNS may be stale — it
   currently answers `192.168.1.165`, which is not live). If it does not answer, sweep
   `192.168.1.0/24` and look for a **Microsoft OUI** (`60:45:bd:…`) MAC, never a randomised one.
   Verify identity with the pinned key before trusting any address:
   `ssh -i ~/.ssh/surface_omp -o UserKnownHostsFile=$PWD/surface-known-hosts -o StrictHostKeyChecking=yes -o HostKeyAlias=10.42.0.2 user@<addr>`.
   Do not run `ssh-keyscan`, do not disable host checking, and do not accept a key discovered by
   scanning.
4. **Verify the device state (read-only SSH).** `cat /proc/cmdline` (the `appliance\<id>\…` paths mean
   the internal EFI chain; `/boot/…`/`root=UUID` means extlinux), `uname -r`,
   `cat /proc/sys/kernel/tainted`, `ls /sys/class/udc/` (expect empty), the `tegra-usb` platform
   driver binding, `/sys/class/regulator/*/name` + `state` for `usb1_vbus`, `ps -o comm= -A`, and
   `lsusb`. Record the `usb1_vbus` state; it is the on-device half of the VBUS check.
5. **Trigger (root console, cable still unplugged).** On the Surface, as root:
   `python3 - <<'PY'` … `syscall(88, 0xfee1dead, 672274793, 0xA1B2C3D4, b"forced-recovery")` … `PY`
   (exact script in the appendix, §11.4). Expected: the SSH session dies immediately; no clean
   shutdown, no filesystem flush beyond what already happened. If the call **returns**, `errno`
   separates `EPERM` (no `CAP_SYS_BOOT`) from `EFAULT`/`EINVAL` (bad ABI/string) — record it and stop.
6. **Observe APX with no cable.** On the PC, `lsusb -d 0955:7130` for up to 10 s → still empty
   (nothing is connected). This separates "reset happened" from "USB enumerated".
7. **Insert the A-A cable into the Surface and the PC.** The Surface is now a USB device; the PC
   sources VBUS. Expected within ~5 s: `lsusb -d 0955:7130` → `NVIDIA Corp. APX`.
8. **Load RAM U-Boot.** `appliance/load-uboot.sh` → expected final line `U-Boot started`, exit 0,
   APX disappears. This is acceptance criterion 2 and must reproduce the existing workflow exactly.
9. **Exit, owner-driven.** At the U-Boot menu, choose **power off** (menu 6) and then press Power for
   the normal internal-EFI boot; or choose **boot Linux from internal storage** (menu 3) to come back
   through extlinux. Record which was used and what the panel showed.
10. **Post-check.** `appliance/verify-boot.sh <release>` if the internal EFI chain booted, or the
   equivalent read-only checks for an extlinux release. Then confirm a **normal** reboot from Linux
   (`doas -n /sbin/poweroff` is *not* this; use the confirmed Power gesture or `reboot` as root)
   returns to Linux and not to APX — that clears `PMC_SCRATCH0` through the same notifier.

### 7.3 Expected observations (and what would falsify the claim)
- PASS: APX `0955:7130` appears within ~10 s of inserting the cable, with no button press after the
  reboot was requested; `load-uboot.sh` prints `U-Boot started`; the device returns to Linux.
- FAIL signals: no Power-on at all (charge the battery, then re-check); no APX after insertion (ROM
  needs VBUS at reset, or the bit is wrong for this firmware); APX appears but requires a power cycle
  (the reset was not a warm reset); U-Boot loads but the device cannot leave APX without a
  battery/power removal.
- A "wrong" result is still evidence: record it and stop; do not retry with a different bit or a
  kernel patch before review.

### 7.4 Failure recovery (each with an exit that needs only buttons the owner already uses)
- **No backlight or logo after the Power press:** connect the magnetic charger and wait; a five-week
  idle battery is the first hypothesis. Do not hold Power repeatedly.
- **Device hangs instead of resetting:** long Power hold, then Power to boot; nothing was written.
- **APX appears but U-Boot does not start:** `load-uboot.sh` already refuses when the upload is
  incomplete; retry once, then power cycle and boot normally. (A second nvflash attempt is safe only
  while APX is still enumerated — the script's own rule.)
- **Device returns to APX on every cold boot** (bit persists): load RAM U-Boot, choose **boot Linux
  from internal storage**, then perform one normal reboot from Linux — the PMC notifier clears the
  mode mask (`pmc.c:1244-1245`). Then verify a normal cold boot.
- **Device unreachable after returning:** use the Wi-Fi path; if that is also down, the Ethernet
  adapter plus `10.42.0.2` remains the documented fallback, and APX/U-Boot is always available.

### 7.5 Out of scope for E1
No persistent write, no doas/sshd change, no gadget DTB, no release build, no U-Boot rebuild, no
SPI/eMMC/GPT/fuse/security-variable action, no autonomous loop.

### 7.6 E2 (only after E1 passes) — the production path
A new appliance release adding `/usr/sbin/surface-reboot-rcm` (fixed argv, no arguments, refuses if
an appliance job is active) plus one `doas` rule for it, so the trigger no longer needs a root
console. Ship it with the **lab DTB** from §3.8 so the A-A cable can stay attached safely. This is a
persistent appliance change and needs its own approval, host tests, bundle build and UMS/APX install
cycle.

---

## 8. Questions for CHATGPT review

1. Is the `RESTART2 "forced-recovery"` mechanism the right first experiment, or should the project
   prefer a reboot-to-APX path that does not depend on a kernel reboot notifier (e.g. an in-image
   helper writing `PMC_SCRATCH0` through a driver we control)?
2. Do you accept "gadget at boot via a second DTB; host-mode DTB stays the default" as the Phase 3
   architecture, given a single port and no ID pin? If not, what is the alternative — kernel patch
   with a mode parameter, or a runtime `usb_role_switch` shim?
3. Should the gadget PID be distinct from U-Boot's `0955:701a` (recommended for state detection), and
   which value do you want to standardise on?
4. For Phase 2, is "disable flash/format in the RAM-only U-Boot and add one board OEM allowlist" the
   right safety envelope, or should the control protocol avoid Fastboot entirely?
5. Do you want E1 split so that the first run stops after `load-uboot.sh` (no menu selection), with
   the extlinux/power-off exit deferred to a second approved session?
6. Do you accept the **lab DTB** (USB1 disabled) as the immediate hybrid-loop step, ahead of gadget
   NCM? It removes the VBUS hazard for an attached A-A cable but gives up the display path while the
   cable is connected; the alternative is to wait for gadget NCM and keep swapping cables.
7. Any objection to ignoring `AI-HANDOFF.md` in Git exactly like `AGENTS.md`? If the reviewer needs
   it in Git history, say so and I will track it instead.

---

## 9. Owner actions required (in order)

1. **Approve the exact E1 sequence** in your own words: unplug the A-A cable, one Power press, a
   root-console `RESTART2` trigger, re-insert the A-A cable after the reset, one U-Boot menu choice.
   A review by CHATGPT is not approval.
2. **Do the physical part when you are ready:** unplug the A-A cable from both ends, then press and
   release **Power** once. If nothing lights up, connect the charger and wait (§7.4). Tell me when it
   is pressed and what the panel does.
3. **Tell me the panel state after boot** (idle screen, EFI logo, black, other). The internal EFI
   path is owner-estimated at more than five minutes.
4. **Confirm a root console is available** for the one-shot trigger (how you reach it, and whether
   you prefer to run the command yourself). Today `user` cannot run it.
5. Later, and separately: install `gcc-arm-none-eabi` for the Phase 2 RAM U-Boot rebuild, and approve
   the E2 release with the lab DTB (§7.6) when E1 is done.

---

## 10. Evidence index

| Artifact | Where |
| --- | --- |
| Read-only host observation transcript (lsusb, ip, ssh, journal, sandbox/`/dev`, group state) | [`docs/agent-history/SF-001/host-observations-2026-11-29.md`](docs/agent-history/SF-001/host-observations-2026-11-29.md) |
| Independent RCM-chain verification (full report) | [`docs/agent-history/SF-001/verify-rcm-path.md`](docs/agent-history/SF-001/verify-rcm-path.md) |
| Independent gadget/DT/VBUS verification (full report) | [`docs/agent-history/SF-001/verify-gadget-dt.md`](docs/agent-history/SF-001/verify-gadget-dt.md) |
| A-A cable connected, Surface off: USB, VBUS-indicator, ARP/Wi-Fi and host-capability transcript | [`docs/agent-history/SF-001/host-observations-2026-11-30.md`](docs/agent-history/SF-001/host-observations-2026-11-30.md) |
| Kernel source extracts used for Q3–Q5 | `$HOME/.cache/surface-kbuild/linux-grate.tar.gz` (read-only extraction under `/tmp/sf-kern`; no repo change) |
| U-Boot board env / config / enterrcm / fastboot table | `u-boot/board/microsoft/surface-rt/surface-rt.env`, `u-boot/.config`, `u-boot/arch/arm/mach-tegra/cmd_enterrcm.c`, `u-boot/drivers/fastboot/fb_command.c` |
| Installed-bundle inventory and hashes | `~/surface-releases/internal-efi/406ba1402f888dcd70fff83c/manifest.json`, `~/surface-releases/6258b2a5368a/SHA256SUMS` |
| Historical device evidence | `appliance/decisions.tsv` rows `2026-10-23T16:23:37Z`–`2026-10-23T16:59:47Z` (UMS/boot/restore) and `2026-10-25`–`2026-10-26` (Wi-Fi, Ethernet reconnect); `nura/coldboot/decisions.tsv` `2026-10-25T03:20:16Z` |
| Host unit tests | `python3 -m unittest discover -s tests` → 61 OK |

## 11. Appendix

### 11.1 U-Boot menu (proven binary, `surface-rt.env:7-14`)
`0 mount internal storage` · `1 mount external storage` · `2 fastboot` · `3 boot Linux from internal
storage` (`bootflow scan mmc0`) · `4 reboot RCM` (`enterrcm`) · `5 reboot` (`reset`) ·
`6 power off` · `bootmenu_delay=-1` (waits forever).

### 11.2 USB identities relevant to the state machine
APX `0955:7130` (boot ROM), U-Boot `0955:701a` (gadget, both `ums` and `fastboot`), Linux gadget —
PID not chosen yet. Distinguish U-Boot `ums` from `fastboot` by interface class, not by VID/PID.

### 11.3 Key source locations
- `drivers/soc/tegra/pmc.c`: 99-104 (bit defs), 1239-1258 (reason), 1261-1270 (notifier),
  1272-1289 (restart), 3126-3159 (scratch aperture + registration), 3453 (`scratch0=0x50`),
  3579-3607 (T30 SoC data, `has_single_mmio_aperture=true`).
- `kernel/reboot.c`: 100-102, 289-299.
- `drivers/usb/chipidea/ci_hdrc_tegra.c`: 33-63 (per-compatible `dr_mode`), 65-88 (match table).
- `drivers/usb/phy/phy-tegra-usb.c`: 1268-1282 (unconditional `regulator_enable(vbus)`).
- `arch/arm/boot/dts/nvidia/tegra30.dtsi`: 1153-1195 (USB1 EHCI + PHY).
- `arch/arm/boot/dts/nvidia/tegra30-microsoft-surface-rt.dts`: 226-234 (EC), 255-278 (PMIC),
  512-519 (USB1 nodes), 592-639 (keys), 739-747 (`usb1_5v0_vbus`).
- `u-boot/arch/arm/mach-tegra/cmd_enterrcm.c`: 34-45; `u-boot/board/microsoft/surface-rt/surface-rt.env`: 1-15; `u-boot/drivers/sysreset/sysreset_tegra.c`: 12-25.

### 11.4 The one-shot trigger script (for review; do not run before approval)
```sh
# Run as root inside the appliance. No files are written.
python3 - <<'PY'
import ctypes
libc = ctypes.CDLL(None, use_errno=True)
libc.syscall.restype = ctypes.c_long
rc = libc.syscall(ctypes.c_int(88),              # __NR_reboot on arm
                  ctypes.c_uint32(0xfee1dead),   # LINUX_REBOOT_MAGIC1
                  ctypes.c_uint32(672274793),    # LINUX_REBOOT_MAGIC2
                  ctypes.c_uint32(0xa1b2c3d4),   # LINUX_REBOOT_CMD_RESTART2
                  ctypes.c_char_p(b"forced-recovery"))
print("reboot syscall returned", rc, "errno", ctypes.get_errno())
PY
```

## 12. Change log

- 2026-11-29/30 · LOCAL_AGENT · SF-001 created; Phase 0 read-only investigation; `AGENTS.md` extended
  with the SF-series collaboration rules; `AI-HANDOFF.md` added and ignored like `AGENTS.md`; evidence
  and both verifier reports stored under `docs/agent-history/SF-001/`. No device mutation.
- 2026-11-30T00:14–00:40 · LOCAL_AGENT · Owner connected the A-A cable and reported a black panel.
  Recorded USB enumeration (none), kernel log (no attach, no over-current), Wi-Fi discovery (Surface
  not associated; `.165` stale), state determination (`OFF_OR_UNREACHABLE`, owner-observed off), VBUS
  assessment, the host-driven-transition analysis, and the hybrid USB + Wi-Fi strategy with the lab
  DTB option (§3.4–§3.9, §7). The owner also granted full host access, which resolved B1/B2/B3.
  Status changed to `OWNER_ACTION_REQUIRED`; no device mutation, no reboot, no flash.
