# SF-001 — host observation transcript, 2026-11-30 (A-A cable connected)

Date: 2026-11-30T00:14–00:36 +07:00 (Asia/Saigon)
Context: the owner connected the USB A-to-A cable between the workstation and the Surface RT and
reported the Surface panel as **black / completely off**, with no button pressed since connecting.
All commands below are read-only. Nothing was rebooted, flashed or written on the Surface, and no USB
transfer was attempted.

## Capability change during this session

At 00:14 the agent ran inside a bubblewrap sandbox with a private `/dev` (no `/dev/bus/usb`) and stale
supplementary groups. At 00:34 the owner granted full access. Same commands, after the change:

```
$ cat /proc/1/comm
systemd                                  # was: bwrap
$ id
uid=1000(vmn) gid=1000(vmn) groups=1000(vmn),4(adm),24(cdrom),27(sudo),30(dip),46(plugdev),100(users),114(lpadmin),984(docker)
$ ls -ld /dev/bus/usb
drwxr-xr-x 4 root root 80 Nov 28 08:50 /dev/bus/usb
```

`dmesg` is still blocked by `kernel.dmesg_restrict`, but `journalctl -k` now works (group `adm`).

## USB enumeration

```
$ lsusb
Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub
Bus 001 Device 002: ID 32c2:0012 HS6209 UGREEN Mouse
Bus 001 Device 003: ID 3554:fa09 CX 2.4G Wireless Receiver
Bus 001 Device 004: ID 05e3:0608 Genesys Logic, Inc. Hub
Bus 001 Device 005: ID 174c:2074 ASMedia Technology Inc. ASM1074 High-Speed hub
Bus 001 Device 006: ID 0b05:19af ASUSTek Computer, Inc. AURA LED Controller
Bus 001 Device 007: ID 214b:7260 Huasheng Electronics USB2.0 HUB
Bus 001 Device 009: ID 1111:1111 Pandora International Ltd. FLASH
Bus 001 Device 010: ID a69c:8d81 AICSemi AIC 8800D80
Bus 002 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub
Bus 002 Device 002: ID 174c:3074 ASMedia Technology Inc. ASM1074 SuperSpeed hub

$ lsusb -d 0955:
(no output; exit 1)

$ pyusb 1.3.1 enumeration
pyusb visible devices: 11
NVIDIA present: False
```

The device numbers are unchanged from the pre-cable observation (no new device, no re-enumeration),
so the PC's port saw no connect at all.

## Kernel USB log

```
$ journalctl -k --since "2026-11-29 20:00" | grep -iE "usb [0-9]|xhci|over-current|overcurrent"
(no output)

$ journalctl -k | grep -c 0955
0
```

The last USB events in the ring buffer are from `Nov 28 08:53` (a Samsung phone). There is **no**
attach event around the cable connection, **no over-current event ever**, and no NVIDIA device has
ever enumerated on this host.

## Port electrical indicators

All 16 ports of the USB2 bus and all 10 ports of the USB3 bus:

```
over_current_count = 0
disable            = 0
```

Ports carrying the existing peripherals are `1-5`, `1-6`, `1-8`, `1-9`, `1-11`; the rest have no
device. This is the only electrical signal the host exposes in software; it shows no fault, but it
cannot show whether the far end is sourcing VBUS.

## Wi-Fi discovery of the Surface

```
$ getent hosts surface-rt
192.168.1.165    surface-rt.lan          # router DNS still maps the old lease

$ ping -c 2 -W 1 192.168.1.165
2 packets transmitted, 0 received, 100% packet loss

$ ssh -i ~/.ssh/surface_omp -o UserKnownHostsFile=$PWD/surface-known-hosts \
      -o StrictHostKeyChecking=yes -o HostKeyAlias=10.42.0.2 -o BatchMode=yes \
      -o ConnectTimeout=5 user@192.168.1.165 'echo OK'
ssh: connect to host 192.168.1.165 port 22: No route to host

$ ip neigh show dev wlx-redacted | grep 192.168.1.165
192.168.1.165 INCOMPLETE
```

A parallel ICMP sweep of `192.168.1.1–254` populated the neighbour table. Live hosts (ARP resolved):

| Address | MAC | Notes |
| --- | --- | --- |
| 192.168.1.1 | 00:00:5e:00:53:01 | gateway |
| 192.168.1.24 | 00:00:5e:00:53:05 | locally administered (randomised) |
| 192.168.1.141 | 00:00:5e:00:53:06 | locally administered |
| 192.168.1.154 | 00:00:5e:00:53:07 | locally administered |
| 192.168.1.169 | 00:00:5e:00:53:08 | locally administered |
| 192.168.1.234 | 00:00:5e:00:53:09 | locally administered |

The Surface's Wi-Fi address in the previous session was `192.168.1.165` with MAC
`60:45:bd:xx:xx:xx` (OUI `6045BD` = Microsoft, per `/var/lib/ieee-data/oui.txt`). No live host has a
Microsoft OUI; every live host uses a locally-administered (randomised) MAC. `.165` never answered
ARP.

`arp-scan` was attempted first and refused (`CAP_NET_RAW` missing before the capability change); the
ping sweep is the fallback and is sufficient because ARP is below ICMP filtering.

## What the sweep does and does not prove

- The AP does not isolate clients (the host reached five other clients), so the absence of an ARP
  reply is meaningful.
- The Surface was **not associated** to the 2.4/5 GHz network at observation time. A stale router DNS
  entry does not override that.
- The sweep cannot see a device that is off, in a bootloader, or associated to a different SSID/VLAN.

## Time line

| Time (+07) | Event |
| --- | --- |
| 00:14 | first observation after the owner connected the cable: no USB device, no Wi-Fi |
| 00:14–00:20 | ARP sweep, DNS check, pinned SSH attempts |
| 00:33 | owner reports the panel is black/off |
| 00:34 | full host access granted; `/dev/bus/usb` and `journalctl -k` work; pyusb enumerates 11 devices |
| 00:36 | final check: still no `0955` device |
