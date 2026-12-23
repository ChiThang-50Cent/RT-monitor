#!/bin/bash
# Usage: recovery-pc.sh status | select nura|<release-id> | restore
# Run on the PC while the Surface is in U-Boot "mount internal storage" (UMS).
# Touches only p1 (the vfat partition named in device.conf), mounted through udisks; never p2.
set -euo pipefail
die() { echo "recovery-pc: $*" >&2; exit 1; }
CONF=$(dirname "$(dirname "$(realpath "$0")")")/device.conf
[ -f "$CONF" ] || die "$CONF missing; copy device.conf.example and set BOOT_UUID"
BOOT_UUID=$(sed -n 's/^BOOT_UUID=//p' "$CONF")
[[ $BOOT_UUID =~ ^[0-9A-F]{4}-[0-9A-F]{4}$ ]] || die "BOOT_UUID in $CONF must look like 1234-ABCD"

dev=$(lsblk -rno PATH,UUID | awk -v u="$BOOT_UUID" '$2 == u { print $1 }')
[ -n "$dev" ] || die "no partition with UUID $BOOT_UUID; is the Surface in UMS mode?"
[ "$(wc -l <<< "$dev")" = 1 ] || die "more than one partition has UUID $BOOT_UUID: $dev"
[ "$(lsblk -dno TRAN "/dev/$(lsblk -no PKNAME "$dev")")" = usb ] || die "$dev is not on a USB disk"

mnt=$(lsblk -no MOUNTPOINT "$dev")
if [ -z "$mnt" ]; then
	udisksctl mount -b "$dev" --no-user-interaction >/dev/null
	mnt=$(lsblk -no MOUNTPOINT "$dev")
fi
conf=$mnt/extlinux/extlinux.conf
orig=$mnt/appliance/recovery/extlinux.conf.orig
absent=$mnt/appliance/recovery/extlinux.conf.absent
[ -f "$conf" ] || die "$conf missing"

case ${1:-} in
status)
	echo "device $dev mounted at $mnt"
	grep -E '^(DEFAULT|LABEL) ' "$conf"
	if [ -f "$orig" ]; then echo "recovery copy present: $(sha256sum < "$orig" | cut -c1-16)"
	elif [ -f "$absent" ]; then echo "Nura had no extlinux.conf; restore removes it"
	else echo "recovery copy MISSING"; fi
	;;
select)
	[[ $# = 2 && ( $2 = nura || $2 =~ ^[0-9a-f]+$ ) ]] || die "usage: recovery-pc.sh select nura|<release-id>"
	label=appliance-$2
	[ "$2" != nura ] || label=surface-rt
	grep -qx "LABEL $label" "$conf" || die "no LABEL $label"
	sed "s/^DEFAULT .*/DEFAULT $label/" "$conf" > "$conf.new"
	sync "$conf.new"
	mv "$conf.new" "$conf"
	;;
restore)
	if [ -f "$orig" ]; then
		cp "$orig" "$conf.new"
		sync "$conf.new"
		mv "$conf.new" "$conf"
	elif [ -f "$absent" ]; then
		rm "$conf"
	else
		die "$orig missing"
	fi
	;;
*) die "usage: recovery-pc.sh status | select nura|<release-id> | restore" ;;
esac
sync
if [ "$1" != status ]; then
	if [ -f "$conf" ]; then grep -E '^DEFAULT ' "$conf"; else echo "extlinux.conf removed; Nura boots as before the install"; fi
fi
udisksctl unmount -b "$dev" --no-user-interaction >/dev/null
echo "p1 unmounted; exit UMS on the Surface"
