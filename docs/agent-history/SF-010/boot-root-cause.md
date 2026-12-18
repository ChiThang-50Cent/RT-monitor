# SF-010 — Surface RT boot root-cause investigation (read-only)

> **Follow-up:** `efi-load-root-cause.md` refines the leading hypothesis. Synthetic emulation of
> NvImageVerificationDxe (OEM RVA 0x1554) shows the production kernel is **rejected** (0x8000001A) after
> 6 hash updates (7,647,739 B); one verifier pass is only a few seconds on the A9, so the 147 s is in the
> firmware LoadImage failure/read path or the BootShim ManualLoad fallback, not the hash itself.

**Status:** `OWNER_ACTION_REQUIRED` — one approved cold boot with a phone video is needed to segment
the measured pre-Linux interval. No device change has been made; the display is untouched.

SF-009 profiler development is **suspended**; its candidate and documents remain on disk
(`docs/agent-history/SF-009/`, `~/surface-releases/boot-diag-sf009/`).

## Method

Public methodology reviewed: systematic-debugging (root cause before fixes), root-cause-tracing,
kernel-debugging, verification-before-completion. Adapted to this appliance: no root, no tracefs, no
reboot, no arbitrary physical memory, so evidence comes from `/proc`, `/run/openrc` mtimes, `/var/log`
that is world-readable, host journal history, and retained boot artifacts. REA MCP tools were not
advertised in this session; static analysis used local `objdump`/`hivex`/PE parsing instead.

## 1. Actual boot execution path (VERIFIED_SOURCE + VERIFIED_HARDWARE)

```
Power / EC + PMIC (USB VBUS -> Ethernet PHY link)
  -> Tegra 3 BootROM -> SPI SEC -> UEFI firmware 3.31.500 (OemkS EFI, 2014-01-24)
  -> \EFI\BOOT\BOOTARM.EFI (Windows Boot Manager, Microsoft-signed)
  -> BCD (one entry, timeout 0, default {df8d36fd-...}) -> \efi\boot\bootshim-test.efi
  -> BootShim  bdbee2e3...  (patched load-request probe built from WindowsRTBootShimPkg)
       hooks LoadImage/StartImage/GetVariable, prints [Load]/[Hook], ManualLoad fallback
  -> \EFI\BOOT\shell.efi  afa15699... (OpenRT ARM UEFI shell)
  -> startup.nsh: for fs0..fs9, find \surface-appliance-internal.id; run
       \appliance\406ba...\zImage initrd=... dtb=... console=... efi=noruntime
  -> shell LoadImage (gBS->LoadImage) of 7,649,400-byte zImage
  -> kernel EFI stub + XZ decompress -> start_kernel (/proc/uptime = 0)
  -> initramfs: mounts, sha256 base 167.2 MiB + extension, squashfs, overlay, switch_root
  -> OpenRC sysinit/boot/default -> sshd/Xorg/receiver -> first frame
```

Artifacts: frozen chain manifest `nura/coldboot/nv-efi-kernel-probe/manifest.json` (BOOTARM
`dbeb49f9…`, BootShim `bdbee2e3…`, shell `afa15699…`, BCD `81e3b067…`); installed release
`406ba1402f888dcd70fff83c`; kernel `e6d4ed30…` (7,649,400 B); EFI DTB `4b82808d…`.

## 2. Raw evidence

### Current boot (VERIFIED_HARDWARE, 2026-11-30)

- `btime` 1376816928 = 2013-08-18 09:08:48; RTC is old but advances with uptime, so
  `mtime - btime` = seconds since kernel entry.
- OpenRC `started` mtimes: devfs/dmesg/sysfs **+11 s**, udev/udev-trigger **+12 s**,
  fsck/localmount/modules/root/udev-settle **+14 s**, bootmisc/hostname/networking/identity/sysctl
  **+15 s**, sshd/surface-idle/surface-runtime/surface-xorg **+16 s**, local/warmup/wifi **+22 s**.
- `/var/log/Xorg.0.log` markers 15.764 → 17.980 s; `Time:` = btime + 16 s.
- `/var/log/dmesg` exists but is 0640 root:root — **not readable**; no root path is authorized.
- EFI: `/sys/firmware/efi` exists, efivars empty (no runtime), systab 0400, ESRT readable.
  `/proc/device-tree/chosen` retains `linux,uefi-mmap-*` and `linux,uefi-system-table` addresses.
  No firmware timestamp/performance record is exposed.

### Host history around the last two boots (VERIFIED_HOST)

| Event | Boot A (2026-11-28) | Boot B (2026-11-30) |
| --- | --- | --- |
| Ethernet PHY link up (USB VBUS/power) | 08:54:33 | 20:35:27 |
| Link down/up (Linux USB reset) | 08:57:02 / 08:57:03 | 20:37:56 / 20:37:58 |
| Kernel entry (link reset + SF-007 anchor) | ≈08:57:00 | 20:37:53.9 |
| First successful SSH / encoded caps | 08:57:21 (caps) | 20:38:06 refused; 20:38:15 caps |
| **Pre-Linux (link up → kernel entry)** | **≈147 s** | **146.9 s** |

`enp5s0` link events are the only host-side observable of the Surface's USB VBUS/PHY. The repeat of
**147 s** across two independent boots is the strongest datum: the pre-Linux interval is fixed, not
stochastic. The host dnsmasq started at the link-up but logged **no DHCP request**, so the firmware did
**not** attempt PXE/DHCP on the adapter; the firmware backup strings contain no tftp/pxe/dhcp either.

### Disproved or bounded

- **BCD boot-menu wait:** one entry, timeout `0`, default = that entry, displaybootmenu `0`
  (hivexsh). Not a source of minutes.
- **PXE/network boot:** no DHCP request in host dnsmasq; no network-stack strings in the retained
  firmware volumes. Disproved for this adapter.
- **Linux/initramfs:** kernel entry → sshd/Xorg 16 s, wifi 22 s; base SHA-256 ~6.25 s. Real but small.
- **Owner's >5 min:** `OWNER_REPORTED` for the older `4864cffb…` release, not the current 406ba boot;
  the measured current pre-Linux is 147 s (plus ~21 s Linux). The 5-min figure remains unverified.

## 3. Ranked bottlenecks and code locations

| Rank | Bottleneck | Exact location / trigger | Evidence | Est. cost |
| --- | --- | --- | --- | --- |
| 1 | **Firmware `gBS->LoadImage` freeze while loading the 7.6 MB kernel** (Surface-2-documented defect family) | UEFI 3.31.500 `LoadImage`; call sites: `shell.efi` via `startup.nsh` `\appliance\406ba…\zImage`; BootShim `Boot()`/hook `bdbee2e3` | fixed 147 s across 2 boots; 7.6 MB image; upstream WindowsRTBootShim README: Surface 2 freeze ≈1 min/MB, fixed by manual PeCoff load; RT path uses `gBS->LoadImage` | ~147 s |
| 2 | UEFI firmware init / logo / USB / eMMC before bootmgr | Surface UEFI 3.31.500 (closed) | 147 s is a bound; no firmware timestamp; video needed to split this from #1 | 0–147 s |
| 3 | EFI shell + startup.nsh | `shell.efi` startup, `for %a run (0 9)` scan, **5 s** startup delay (upstream README) | upstream README; shell is 738 KB; scan normally stops at first volume | ~5–15 s |
| 4 | BootShim probe overhead | `bdbee2e3` `[Hook]`/`[Load]` prints, `ManualLoad` fallback | binaries/strings; probe was built for tracing | seconds–tens |
| 5 | Kernel EFI stub + XZ decompress | `zImage` (7.6 MB) | Linux side starts at start_kernel | ~2–5 s |
| 6 | initramfs base SHA-256 + OpenRC + receiver | `appliance/initramfs/init`; service starts | measured 11 s devfs, 16 s sshd/Xorg | ~21 s total |

## 4. Strongest supported hypothesis

**The Surface RT UEFI loader spends ~147 s in `gBS->LoadImage` when the EFI shell loads the 7.6 MB
`zImage`.** The upstream WindowsRTBootShim project documents the same class of defect on the Surface 2
(`gBS->LoadImage` freeze ≈1 min/MB, worked around by manual PeCoff load). The RT path in that shim
deliberately uses the firmware `LoadImage`; the installed chain's shell does too. The measured
147 s ≈ 19 s/MB for the 7.6 MB image, fixed across boots, is consistent with a per-MB firmware loader
defect rather than a variable scan or network timeout. **Not yet proven for RT**: no video/log of the
shell phase exists; the firmware logo is the alternative.

The alternative (#2) is that UEFI firmware init itself is 147 s. The single missing observation
distinguishes them.

## 5. Fix candidate (conditional, not built or deployed)

Extend the upstream shim to use the **manual PeCoff load on Surface RT** (the code already exists for
Surface 2 in `Quirks.c: BootSurface2`) and boot the kernel directly from the shim with `cmdline.txt`,
skipping the EFI shell/startup.nsh:

```c
/* upstream Main.c Boot(): */
if (DeviceID == SURFACE_2 || DeviceID == SURFACE_RT) {
    BootManual(ImageHandle, cmdline);   /* renamed BootSurface2 */
    return EFI_SUCCESS;
}
```

Then the shim's `BootManual` reads `zImage`, `PeCoffLoaderLoadImage` + `RelocateImage`, installs the
cmdline/DTB, and jumps to the kernel entry — avoiding the firmware `LoadImage`. Build requires
EDK2 + GCC ARM (not present in the cached toolchain), a new `bootshim-test.efi`, BCD path unchanged
(integrity checks already disabled), and a rollback to the retained shim `bdbee2e3…`. This is an EFI
asset change, so it needs its own approval and a separate boot; it is **not** the first experiment.

## 6. The one focused hardware experiment (smallest, production release unchanged)

**Video cold boot, no software change, one reboot.**

1. Owner shuts down normally. Phone camera frames the Surface panel **and a visible clock** (PC
   `date` or a watch).
2. Start recording; press Power; record until the extended desktop/first frame appears.
3. Agent extracts frame timestamps (`ffmpeg` is available) and marks: first light, UEFI logo, BootShim
   `[Load]`/`[Hook]` text, shell `SURFACE INTERNAL EFI APPLIANCE`/scan text, kernel logs, Xorg, desktop.
4. Decision:
   - logo/black ≈147 s → firmware init (#2); kexec/alternate path is the only large win;
   - shell text, then a long pause at the kernel `[Hook] LoadImage`/load line → #1; build the manual-load
     shim;
   - long `fs0..fs9` scan text → startup.nsh (#3); fix the scan.
5. Recovery: normal power cycle; no partition or EFI write.

Approval needed: **one cold boot with the display interrupted**; nothing else.

## 7. Unresolved

- Pre-Linux segmentation (the video).
- Whether Surface RT shares the Surface 2 `LoadImage` defect (video).
- The owner's >5 min for `4864cffb…` vs the measured 147 s for `406ba…`.
- EDK2/ARM build availability for the shim fix.
