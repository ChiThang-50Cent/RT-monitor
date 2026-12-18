# SF-002 — independent root-console / runtime-layout verification

Read-only pass requested by LOCAL_AGENT; separate extraction of the overlay and the built image; no
device touched. Reproduced here because it added two facts the first pass missed (`bbsuid`, Type Cover)
and confirmed the mount layout.

## (a) Interactive root login: NO

- `appliance/overlay/etc/inittab:7` — only console login: `tty1::respawn:/sbin/getty 38400 tty1`.
  busybox init + OpenRC; no getty on ttyS0 or tty2-7.
- `unsquashfs -cat …/out/rootfs.squashfs etc/shadow` (also the internal-EFI extension and frozen base):
  `root:*:19000:0:99999:7:::` and `user:*:19000:0:99999:7:::` — locked, no hash. `root` shell is
  `/bin/sh`.
- `etc/securetty:3` contains `tty1`, so root would be permitted on tty1, but there is no password to
  supply. No autologin option in inittab/getty.
- `etc/ssh/sshd_config`: `PermitRootLogin no`, `AllowUsers user`, `AuthenticationMethods publickey`.
- `su` and `login` exist but both use the real UID/password path; `getty` runs `login`, which cannot
  authenticate anyone at the console.
- doas: only two rules, neither a shell. `args` alone in `/sbin/poweroff args` means **no** arguments
  (OpenBSD doas.conf(5)); `surface-boot-select` takes one argument and only rewrites the extlinux
  `DEFAULT`.
- Setuid files: **three**, not two — `---s--x--x /bin/bbsuid` (4111, Alpine busybox-suid),
  `-rwsr-xr-x /usr/bin/doas` (4755), `-r-sr-xr-x /usr/libexec/Xorg.wrap` (4555). `bbsuid` dispatches
  by `argv[0]` to busybox `mount/umount/su/crontab/passwd/traceroute/vlock`; each applet gates on the
  real UID (`su`: `getuid()`; `passwd`: `getuid()`; `mount`: `nonroot`), so no root command is
  demonstrated. `Xorg.wrap` has `needs_root_rights=yes` but the default `allowed_users=console`, and an
  SSH user is not a console user.
- The untracked `surface-reboot-rcm` helper (mtime 00:43, not in the built image, no doas rule) is
  therefore unreachable today.

**Verdict: no interactive root login and no existing on-device root-command path.**

## (b) Runtime writable layout

From `appliance/initramfs/init`:

- `:52-54` p1 mounted read-only: `mount -t vfat -o ro,noatime,uid=0,gid=0,fmask=0177,dmask=0077
  "$BOOT_DEV" /media/boot`, then `:134` moved to `/sysroot/media/boot`. Remounted rw only transiently
  by `surface-boot-select`.
- `:122-131` the only tmpfs: `/overlay_tmpfs`, then `overlay` with
  `lowerdir=$LOWERS,upperdir=/overlay_tmpfs/upper,workdir=/overlay_tmpfs/work` on `/sysroot`.
- `:107-109` internal EFI: `/ro_base` and `/ro_extension` are `squashfs -o ro,loop`; non-EFI:
  `/ro_squash` likewise (`:119`).
- `/home/user`, `/run`, `/tmp` are **not** separate mounts; they are directories in the overlay upper
  (RAM). OpenRC's `bootmisc` only checks `/var/run` is tmpfs and cleans `/tmp`.
- `/etc/fstab` has only `noauto,ro` cdrom/usb entries; p2 is never referenced in `init`; the project's
  own check is `grep -c mmcblk0p2 /proc/mounts` → expected 0 (`appliance/verify-boot.sh:15`).

Expected `/proc/mounts`: `overlay / overlay rw`, `tmpfs /overlay_tmpfs tmpfs rw`, `squashfs ro` loops,
`/dev/mmcblk0p1 /media/boot vfat ro`, no p2. **All persistent storage is ro at rest; all writable
state is the RAM overlay.**

## (c) Initramfs rescue shell without a keyboard: NO

`appliance/initramfs/init:7-13`:

```
while true; do
    /bin/sh -i </dev/console >/dev/console 2>&1 || /bin/sh
done
```

It requires input on `/dev/console` and appears only on explicit boot-failure paths (missing p1, bad
release ID, checksum mismatch, overlay mount failure), not on a normal boot. There is no getty on
ttyS0 and no network path into it.

Keyboard options: the Surface Type/Touch Cover is an `hid-over-i2c` device on the cover connector
(`tegra30-microsoft-surface-rt.dts:165-189`, `CONFIG_I2C_HID=y`, `CONFIG_I2C_HID_OF=y`,
`CONFIG_I2C_HOTPLUG_GPIO=y`), so it could provide a local keyboard without using the single USB port —
source/DT evidence, not hardware-verified. A USB keyboard would displace the A-A cable. No serial
console is documented for the Surface RT (**NOT ESTABLISHED**).

**Net:** no keyboard → rescue shell unusable; keyboard → only after deliberately inducing a boot
failure. It is not a login and not a supported recovery path.
