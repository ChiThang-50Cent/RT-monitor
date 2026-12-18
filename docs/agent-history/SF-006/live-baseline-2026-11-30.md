# SF-006 — live hardware baseline (2026-11-30 21:10–21:20 +07)

Method: pinned SSH (`HostKeyAlias=10.42.0.2`, `StrictHostKeyChecking=yes`, `surface-known-hosts`) as
`user` to the running appliance, plus read-only host observations. **No mutation**: no reboot, no
service change, no file written on the device. The display session ran throughout (host sender log and
receiver PIDs unchanged before/after).

Evidence class: every value below is `VERIFIED_HARDWARE` unless marked otherwise.

## Connectivity and topology

- Host: `enp5s0` = `10.42.0.1/24`; ping to `10.42.0.2` 0.43–0.75 ms.
- Surface: **USB host mode**, not gadget. `eth0` is a USB Ethernet adapter on the Tegra USB1 host
  controller: `1-1 35b5:3500 "SZNX LAN 100M"` (Naxiang), USB 2.0 480 Mbps, serial `REDACTED`,
  `eth0` MAC `00:00:5e:00:53:04`, link 100 Mbps, carrier up, `10.42.0.2/24`.
- `/sys/class/udc` is **empty**; `/sys/bus/platform/drivers/tegra-usb/7d000000.usb` is bound; root hub
  `1d6b:0002`; `usb1_vbus` regulator **enabled** (host mode sources 5 V to the adapter).
- **The A-A cable is not in the path**: the single A port holds the Ethernet adapter. There is no
  device-side USB, so no VBUS conflict exists in this state.
- Wi-Fi: `mlan0` up, `60:45:bd:xx:xx:xx`, `192.168.1.165/24` plus a global IPv6 address;
  `surface-wifi` + `wpa_supplicant` + `udhcpc` running. It is associated but not used by the stream.

## System

| Item | Value |
| --- | --- |
| Release | `406ba1402f888dcd70fff83c` (cmdline `appliance.release=…`, dtb `…-efi.dtb`, `efi=noruntime`) |
| Kernel | `7.0.1-postmarketos-grate #5-postmarketosOS SMP Fri Oct 23 23:06:35 +07 2026 armv7l` |
| Uptime / load | 2002.9 s (~33 min) · load 1.52 / 1.43 / 1.22 |
| Taint | 512 (a kernel WARN happened since boot; no out-of-tree/unsigned bit) |
| Memory | 1946 MB total, 100 MB used, 1778 MB available, no swap |
| Thermal | skin 39 °C, cpu 45 °C, tsensor0 49.4 °C |
| Rootfs | overlay rw on tmpfs (928 KiB used), `ro_base` + `ro_extension` squashfs loops ro |
| Boot partition | `/dev/mmcblk0p1` vfat **ro**, 486.0 MB, 428.4 MB used, **57.7 MiB free (88 %)** |

## Mount table (writable entries)

`/` overlay, `/run` tmpfs, `/overlay_tmpfs` tmpfs, `/dev` devtmpfs, `/dev/shm` tmpfs, plus rw kernel
interfaces: `securityfs`, `debugfs`, `tracefs`, `configfs`, **`pstore`**, `bpf`.

`pstore` was mounted rw at `/sys/fs/pstore` by Alpine's `/etc/init.d/sysfs`. This is a real conflict
with the SF-005 reboot helper, which refuses a transition while pstore is mounted writable. Fixed
offline in SF-006 by overriding `sysfs` without the pstore block (see `e2-release.md`); the running
release still has it, so the old image cannot pass the helper's mount check.

## Display pipeline

| PID | Process | RSS / threads |
| --- | --- | --- |
| 955 | `Xorg :0 -seat seat0 -auth /home/user/.Xauthority -nolisten tcp -noreset -s 0 vt7 -novtswitch` | 36 996 kB / 2 |
| 1000 | `python3 /home/user/display_receiver.py` (video) | 30 968 kB / 8 |
| 1029 | `python3 /home/user/display_receiver.py --cursor-channel surface-cursor-…` | 10 012 kB / 1 |
| 975 | `python3 /usr/libexec/surface-idle` | 11 320 kB / 1 |
| 1052/1079/1080 | `surface-wifi` / `wpa_supplicant` / `udhcpc` | — |

Host sender journal (last 20 s): `visible ACK` every ~3.3 s at **29.6–30.2 fps**, payload
**10.8–12.7 Mbps**, wire ACK p50 **60–65 ms**, p95 69–88 ms, geometry `1366×768` visible / `1376` stride,
`visible_count` climbing 100 frames per batch. The sender also reports
`source-age-upper-ms n=1 p50≈25.8e6` on most ACKs. The value is ~7.18 h and grows 1:1 with wall time;
7.18 h ≈ UTC+7 (Asia/Saigon), so this is a mixed clock domain in the sender's age metric (a local-time
epoch compared against a monotonic/UTC timestamp), not device latency. `n=1` means only one frame per
window carries a timestamp. The stream itself is healthy (fps, ACK latency and payload are normal).

`xrandr` is not installed on the appliance, so geometry was confirmed from the sender's ACK fields, not
from an X query.

## Limits of this baseline

- As `user`: `/media/boot/extlinux/extlinux.conf`, `/media/boot/appliance/`, and `/sys/fs/pstore` are
  not readable (permission denied), so the boot entries and the pstore contents were not inspected.
- `journalctl` is absent and `dmesg` is restricted; kernel errors could not be read over SSH.
- No USB power measurement; `usb1_vbus` state is from sysfs, not a meter.
- The A-A cable state is inferred from the adapter occupying the single port, not observed directly.

## Commands used (read-only)

`verify-boot.sh 406ba1402f888dcd70fff83c user@10.42.0.2`; `uname -a`, `uptime`, `/proc/loadavg`,
`/proc/sys/kernel/tainted`, `free -m`, `/proc/mounts`, `df -h`, `ip link show`, `ip addr show`,
`ip route`, `/sys/class/net/*`, `/sys/class/udc`, `/sys/bus/platform/drivers/tegra-usb/`,
`/sys/bus/usb/devices/*`, `lsusb`, `/sys/class/regulator/*`, `/sys/module/tegra_vde/parameters/*`,
`/sys/class/thermal/*`, `ps -eo …`, `/proc/<pid>/{cmdline,status}`, `cat /media/boot/...` (denied).
