# SF-001 — host observation transcript (read-only)

Date: 2026-11-29T23:37–23:58 +07:00 (Asia/Saigon)
Host: `vmn-ubuntu`, workspace `/home/vmn/code/sureface`, HEAD `e9a4847b917d677f7583e0e567a7092f9c61773d`.
All commands below are read-only. No device command was issued; the Surface was not touched.

## Repository

```
$ git rev-parse HEAD
e9a4847b917d677f7583e0e567a7092f9c61773d
$ git status --porcelain=v1
(clean at start; later: M .gitignore)
$ python3 -m unittest discover -s tests
Ran 61 tests in 0.938s
OK
```

## USB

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
(no output)
```

No NVIDIA/APX device was present. `enp5s0` had no carrier, so a USB Ethernet adapter was not
connected to the PC either.

## Network

```
$ ip -br link
lo               UNKNOWN        00:00:00:00:00:00 <LOOPBACK,UP,LOWER_UP>
enp5s0           DOWN           00:00:5e:00:53:02 <NO-CARRIER,BROADCAST,MULTICAST,UP>
wlx-redacted  UP             00:00:5e:00:53:03 <BROADCAST,MULTICAST,UP,LOWER_UP>
tailscale0       UNKNOWN        <POINTOPOINT,MULTICAST,NOARP,UP,LOWER_UP>
docker0          DOWN           00:00:5e:00:53:0a <NO-CARRIER,BROADCAST,MULTICAST,UP>
br-3221edce0f8b  UP             00:00:5e:00:53:0b <BROADCAST,MULTICAST,UP,LOWER_UP>

$ ip -br addr
enp5s0           DOWN           (no address)
wlx-redacted  UP             192.168.1.157/24 ...

$ ip route
default via 192.168.1.1 dev wlx-redacted proto dhcp src 192.168.1.157 metric 600
192.168.1.0/24 dev wlx-redacted proto kernel scope link src 192.168.1.157 metric 600
(no 10.42.0.0/24 route, no 10.42.0.1/24 address)
```

## Reachability

```
$ ping -c 2 -W 1 10.42.0.2
2 packets transmitted, 0 received, 100% packet loss
$ ping -c 3 -W 1 192.168.1.165
3 packets transmitted, 0 received, 100% packet loss
$ ssh -F /dev/null -i ~/.ssh/surface_omp -o UserKnownHostsFile=$PWD/surface-known-hosts \
      -o StrictHostKeyChecking=yes -o HostKeyAlias=10.42.0.2 -o BatchMode=yes -o ConnectTimeout=4 \
      user@10.42.0.2 'echo OK'
ssh: connect to host 10.42.0.2 port 22: Connection timed out
$ ssh ... user@192.168.1.165 'echo OK'
ssh: connect to host 192.168.1.165 port 22: No route to host
$ ip neigh show dev wlx-redacted
192.168.1.165 lladdr 60:45:bd:xx:xx:xx STALE|DELAY   (no successful ARP exchange)
```

## Host sender

```
$ journalctl --user -u surface-display.service -n 15
Nov 29 23:37:53 vmn-ubuntu python3[1190201]: receiver disconnected: receiver output closed
Nov 29 23:38:01 vmn-ubuntu python3[1721558]: ssh: connect to host 10.42.0.2 port 22: Connection timed out
Nov 29 23:38:09 vmn-ubuntu python3[1721640]: ssh: connect to host 10.42.0.2 port 22: Connection timed out
...
```

The service is active and retrying every ~8 s.

## Sandbox and privileges (the Phase 1 blocker)

```
$ cat /proc/1/comm
bwrap
$ grep ' /dev ' /proc/mounts
udev /dev devtmpfs ro,nosuid,nodev,relatime,size=7712588k,... 0 0
$ ls /dev/bus
ls: cannot access '/dev/bus': No such file or directory
$ ls /proc/1/root/dev/bus/usb
ls: cannot access '/proc/1/root/dev/bus/usb': No such file or directory
$ readlink /proc/self/ns/mnt /proc/1/ns/mnt
mnt:[4026532752]
mnt:[4026532752]

$ id
uid=1000(vmn) gid=1000(vmn) groups=1000(vmn),65534(nogroup) x8
$ getent group plugdev
plugdev:x:46:vmn
$ sg plugdev -c 'id -nG'
sg: setgid() failed: Invalid argument
```

`vmn` is a `plugdev` member in the group database, but the running process does not carry that
supplementary group, and `/dev/bus/usb` is absent inside the bubblewrap mount namespace. pyusb,
fastboot and nvflash cannot open a USB device from this session.

```
$ .venv/bin/python -c "import usb; print(usb.__version__)"
1.3.1
$ which arm-none-eabi-gcc
(empty)
$ dpkg -l gcc-arm-none-eabi
(not installed)
```

## udev

```
$ grep -n -A10 'idVendor.*0955' /usr/lib/udev/rules.d/51-android.rules | head
# Nvidia
ATTR{idVendor}!="0955", GOTO="not_Nvidia"
ATTR{idProduct}=="7000", SYMLINK+="android_fastboot"
ATTR{idProduct}=="7100", GOTO="user"
ATTR{idProduct}=="cf05", GOTO="adbmtp"
ATTR{idProduct}=="cf09", GOTO="adb"
ATTR{idProduct}=="b442", SYMLINK+="android_fastboot"
$ grep -rl 7130 /etc/udev/rules.d /usr/lib/udev/rules.d
(no files)
```

No rule mentions APX product `0x7130`.

## Release artifacts (read-only)

```
$ sha256sum u-boot/u-boot-dtb-tegra.bin
269262c18d0f674afa53e62086a2fafca50d30e1e8356a2ccbe290091f025f6f

$ strings -a u-boot/u-boot-dtb-tegra.bin | grep -E 'U-Boot 20'
U-Boot 2026.10-dirty (Oct 21 2026 - 22:02:31 +0700)

$ sha256sum ~/surface-releases/6258b2a5368a/zImage
7695ad7927c89e53ca3bf724f549053083c8bf1b13f7cb14efd4cd4198c1716a
$ sha256sum ~/surface-releases/internal-efi/*/payload/appliance/*/zImage
e6d4ed30a026743b26e61bb65f9b6555bac1c9d1b5c027ee999d5c53deefb1bf  (x7, every EFI bundle)
$ python3 -c "...manifest.json..."
406ba1402f888dcd70fff83c cmdline: \appliance\406ba1402f888dcd70fff83c\zImage ...
  ... appliance.release=406ba1402f888dcd70fff83c efi=noruntime
```

## Notes

- `systemctl --user status surface-display.service` failed from this shell ("Failed to connect to
  user scope bus"), while `journalctl --user` worked. Not investigated; it does not affect the
  sender, which the journal shows running.
- The stale supplementary groups and the missing `/dev/bus/usb` may be the same sandbox boundary:
  the group list is part of the session's credentials, not the group database.
