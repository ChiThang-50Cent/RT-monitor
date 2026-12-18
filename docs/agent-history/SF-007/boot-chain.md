# SF-007 — boot chain, measured timeline and optimization ranking

Read-only investigation. The Surface stayed up as the extended display throughout; no reboot, deploy or
device change. All device timings are from the running system (`/proc`), anchored to the host clock.

## Evidence classes

- `VERIFIED_HARDWARE` — from the live device now.
- `VERIFIED_SOURCE` — repository source or inspected boot artifacts.
- `OWNER_REPORTED` — the >5 minute cold-boot estimate for release `4864cffb…` (`appliance/DESIGN.md:60`).
- `INFERRED` — arithmetic or timing estimates, marked.

## The chain as built

```
Power on
  → Surface UEFI firmware (Microsoft; unaudited, no settings UI exposed)
  → \EFI\BOOT\BOOTARM.EFI  (byte-identical to \EFI\Microsoft\Boot\bootmgfw.efi)
  → BCD store: one entry, timeout 0, path \efi\boot\bootshim-test.efi
  → BootShim (retained, ARMv7 PE, hooks LoadImage/StartImage)
  → \EFI\BOOT\shell.efi  (OpenRT ARM EFI shell; startup.nsh autorun prompt)
  → startup.nsh: scan fs0..fs9 for surface-appliance-internal.id, then load
      \appliance\<id>\zImage initrd=…initramfs dtb=…-efi.dtb … appliance.release=<id> efi=noruntime
  → Linux EFI stub → kernel decompress (XZ) → initramfs
  → initramfs: mount proc/sys/dev, insmod modules, find p1 by UUID,
      sha256 of 167.2 MiB base + 2.4 MiB extension, loop-mount both squashfs,
      tmpfs overlay, switch_root
  → OpenRC: sysinit (devfs, dmesg, udev, udev-trigger, udev-settle)
  → boot: modules, localmount, sysctl, bootmisc, hostname, networking,
      surface-identity
  → default: surface-runtime, sshd, surface-xorg, surface-idle, surface-warmup,
      surface-wifi
  → PC sender connects over USB Ethernet, starts display_receiver.py
  → Xorg/Xv + GStreamer first visible frame
```

Sources: `appliance/DESIGN.md:54-60`, BCD hive (`hivexsh`), `build-internal-efi.py:121-128`,
`appliance/initramfs/init`, `rc-status --all` on the device.

## Measured timeline of the current boot (VERIFIED_HARDWARE)

Kernel entry anchored with the host clock: host `date +%s.%N` before/after reading `/proc/uptime`
(4345.81 s) → **kernel entry 20:37:53.9 host time**, ±0.1 s. The device RTC is wrong (2013-08-18), so
`btime` is unusable; only host anchoring and uptime are trustworthy.

| Stage | t since kernel entry | Evidence |
| --- | --- | --- |
| Kernel entry | 0.00 s | host anchor |
| udevd (first OpenRC process) | 11.07 s | PID 449 starttime 1107 ticks |
| eth0 reachable (TCP RST) | ≤ 12.1 s | sender log "Connection refused" 20:38:06 |
| sshd listening | 15.47 s | PID 934 starttime 1547 |
| Xorg started | 15.57 s | PID 955 starttime 1557 |
| X socket present | 16.63 s | `/tmp/.X11-unix/X0` mtime − btime |
| receiver started | 18.42 s | PID 1000 starttime 1842 |
| encoder caps ready | ~21.1 s | sender log 20:38:15 |
| first visible frame | ~21.2 s (INFERRED) | first 100-frame batch |

Pre-kernel: **owner-reported >5 min** for `4864cffb…` (not instrumented, not attributed). For the
current release no power-on timestamp exists, so the firmware/EFI part is unknown.

Derived split (INFERRED):
- kernel decompress + init: ~2–3 s (XZ zImage, 4× Cortex-A9)
- initramfs: ~5–7 s (dominated by the 167.2 MiB SHA-256), plus mounts/switch_root
- OpenRC to sshd: 11.07 → 15.47 s = 4.4 s
- sshd → receiver: 2.95 s (sender retry cadence)
- receiver → first frame: ~2.8 s (GStreamer + encoder)

## Where the five minutes must be

BCD inspection: one entry, default = that entry, `25000004` timeout bytes are all zero → **no boot-menu
wait**; path points at BootShim. The EFI shell can wait for its startup.nsh prompt (the shell binary
contains "Press ESC in %d seconds to skip startup.nsh" and `-delay`); the default is seconds, not
minutes. bootmgfw + BootShim + shell load < 3 MB total.

Therefore the >5 min, if it still holds, is either:
1. **Surface UEFI firmware** itself (most likely; unaudited, historically slow on this device), or
2. an unattributed EFI-stage wait (BootShim volume scan, shell filesystem enumeration, retry loop, or a
   firmware boot-order search over the eMMC), or
3. a **cold-only** effect (eMMC power-on init, charger/EC handshake, panel power) that a warm reboot
   would not pay.

This is exactly what the measurement must separate; optimizing the 21 s Linux side while 4.5+ min
remains unexplained cannot meet the target.

## Alternative boot paths

| Path | Cold viable | Stages | Notes |
| --- | --- | --- | --- |
| Internal EFI (current) | yes | UEFI → bootmgfw → BCD → BootShim → shell → startup.nsh | proven, signed/retained assets; 4 EFI stages |
| BootShim launches the kernel directly | **maybe** | UEFI → bootmgfw → BCD → BootShim → zImage | skips shell + startup.nsh; needs BootShim to pass cmdline/initrd; signing unchanged |
| extlinux | no | needs U-Boot | only via APX/RAM U-Boot (`bootflow scan mmc0`), not a Power-only path |
| kexec warm reboot | n/a | running kernel → new kernel | `CONFIG_KEXEC=y`; skips firmware/EFI entirely; no `kexec` userspace tool installed |

## Measurement procedure (to be run with owner approval)

Cold boot, per run (3 runs):
1. On the PC: `date +%s.%N` immediately before the Power press (or film the panel at 60 fps).
2. After SSH is up: host `t0=$(date +%s.%N)`; `cat /proc/uptime`; `t1=$(date +%s.%N)`;
   `kernel_entry = (t0+t1)/2 − uptime`; **firmware+EFI = kernel_entry − press_time**.
3. Stage times from `/proc/<pid>/stat` field 22 (ticks/100): udevd, sshd, Xorg, receiver.
4. First frame from the sender journal (first `receiver batch` / `visible ACK` after the connection).
5. A phone video of the panel from power-on attributes stages visually: UEFI logo, bootmgr/shim
   output, shell text, kernel logs, Xorg, first frame.

Warm reboot: currently **no privileged user reboot path exists** (doas allows `poweroff` only;
`surface-reboot-rcm` goes to APX, not Linux). A measurement needs either a bounded `surface-reboot`
helper or the kexec path; both are design items, not implemented.

## Ranked optimization opportunities

Ranked by expected value against the 60 s cold / 30 s warm targets. None implemented.

| # | Opportunity | Evidence | Est. gain | Complexity | Constraints / recovery | Validation |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Instrument and attribute the pre-kernel phase** (host anchor + panel video + stage markers in the initramfs) | >5 min owner report vs 21.2 s measured Linux side; BCD timeout 0 | up to minutes, unknown | low (procedure) | needs owner-approved reboots; no device change if read-only video | 3 cold runs, stage table |
| 2 | **Warm reboot via kexec** (load the release zImage/initramfs/DTB from p1 and jump) | `CONFIG_KEXEC=y`; Linux side 21 s | >5 min → ~21 s, meets <30 s | high | ARM/Tegra kexec quirks, no `kexec` tool in the image, needs a fallback; EFI path stays recoverable | warm runs, fallback test, integrity checks |
| 3 | **Skip the EFI shell** (BootShim loads zImage directly, or `-delay 0` + direct application entry) | BCD → BootShim; shell has startup prompt; BootShim hooks LoadImage/StartImage | 5–15 s if the shell stage is slow | medium | signed/retained EFI assets; must keep UMS recovery; no signing key | cold runs + fallback |
| 4 | **Cut the 167 MiB base hash** (parallel/tree SHA-256 with 4 cores, leaner base, or verify-once attestation) | initramfs verifies base+extension every boot; 11.07 s to udevd; no `CONFIG_CRYPTO_DEV_TEGRA` | 3–6 s | medium–high | integrity gate is the recovery safety; a weaker check changes the threat model | corrupt-base refusal test, timing |
| 5 | **Initramfs simplifications** (only needed modules, skip the 15 s UUID loop when mmc0 is present, `quiet`/lower loglevel instead of serial console logging) | `init` script; cmdline `console=ttyS0,115200n8` | 0.5–2 s | low | must keep the rescue shell and hash gate | boot + rescue test |
| 6 | **Userspace ordering** (start sshd as soon as networking/identity are up, defer `surface-wifi`, avoid serial waits) | OpenRC 4.4 s udev→sshd; wifi starts at 21.6 s, unused by USB Ethernet | 1–3 s | medium | service dependencies; Wi-Fi fallback must remain | cold runs, Wi-Fi fallback test |
| 7 | **Host reconnect cadence** (retry every 8 s today; use 0.5–1 s while SSH is refused) | sender log attempts 20:37:32…20:38:09; receiver 2.95 s after sshd | 1–7 s of *display* latency (not boot) | low (host only) | none; display only | journal timing |
| 8 | **Pre-seed the GStreamer registry** (build it into the image; drop `surface-warmup` or run it in parallel) | `surface-warmup` runs `gst-inspect` after Xorg; receiver ready 2.8 s after start | 1–2 s | medium | image size; warmup is a mitigation already | first-frame timing |
| 9 | **Kernel compression/console** (XZ → LZ4/LZO; `quiet`) | `CONFIG_KERNEL_XZ=y`; 7.7 MB zImage | 0.3–1 s | low | p1 free space 57.7 MiB | cold runs |

## Targets vs reality

- **Cold < 60 s**: needs firmware+EFI ≤ ~38 s. The only owner estimate is >5 min; until measured this
  target is unproven and may be unattainable with the stock UEFI boot path.
- **Warm < 30 s**: the measured Linux side is ~21 s, so kexec is the only plausible route; a normal
  reboot repeats the firmware/EFI phase.
- Both targets assume the 167 MiB hash stays (3–6 s) unless opportunity 4 is taken.

## Open questions

1. What does the UEFI firmware itself cost before `BOOTARM.EFI`? (video + host anchor)
2. Does BootShim do a slow volume/FS scan, or does the shell's startup prompt actually wait?
3. Is the >5 min estimate still valid for `406ba…` or was it a first-boot/older-release artifact?
4. Does kexec work on this Tegra 3 kernel/DTB, and can it load a zImage + initramfs from p1?
5. Does a warm reset re-run the full UEFI firmware on this device?

## Commands used

`/proc/uptime`, `/proc/stat btime`, `/proc/<pid>/stat`, `/tmp/.X11-unix/X0` mtime, `rc-status --all`,
`/var/log/Xorg.0.log`, sender `journalctl --user -u surface-display.service`, `hivexsh/hivexget` on the
BCD, `strings -el` on shell/BootShim/bootmgfw, kernel `surface-kernel.config`.
