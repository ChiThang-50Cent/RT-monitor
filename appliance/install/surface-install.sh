#!/bin/sh
# Usage (as root on Nura): surface-install.sh RELEASE_DIR
# Copies a verified release to p1:/appliance/<id>, captures the SSH identity once,
# saves the original extlinux.conf once, and adds LABEL appliance-<id>.
# DEFAULT is left alone; use surface-boot-select for that.
set -eu
die() { echo "surface-install: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "must run as root"
[ $# = 1 ] || die "usage: surface-install.sh RELEASE_DIR"
src=$(cd "$1" && pwd)

grep -q 'Surface RT' /proc/device-tree/model 2>/dev/null || die "this is not a Surface RT"
dev=$(awk '$2 == "/boot" && $3 == "vfat" { print $1 }' /proc/mounts)
[ -b "$dev" ] || die "/boot is not a mounted vfat partition"
boot_uuid=$(blkid "$dev" | sed -n 's/.* UUID="\([^"]*\)".*/\1/p')
echo "$boot_uuid" | grep -qxE '[0-9A-F]{4}-[0-9A-F]{4}' || die "cannot read the UUID of $dev"
conf=/boot/extlinux/extlinux.conf
[ ! -f "$conf" ] || grep -qx 'LABEL surface-rt' "$conf" || die "Nura label surface-rt missing from $conf"

id=$(sed -n 's/.*"id": *"\([0-9a-f]*\)".*/\1/p' "$src/manifest.json")
[ -n "$id" ] || die "no id in $src/manifest.json"
(cd "$src" && sha256sum -c SHA256SUMS) || die "release checksums do not match"

nura_sums() { (cd /boot && sha256sum vmlinuz initramfs dtbs/tegra30-microsoft-surface-rt.dtb); }
before=$(nura_sums)

mkdir -p /boot/appliance/recovery /boot/extlinux
recovery=/boot/appliance/recovery/extlinux.conf
if [ ! -f "$conf" ]; then
	# Nura's own images boot from /loader/entries. U-Boot prefers extlinux.conf once it
	# exists, so it must also offer Nura, with the options Nura already uses.
	options=$(sed -n 's/^options[[:space:]]\{1,\}//p' /boot/loader/entries/*.conf)
	case $options in
	*pmos_root_uuid=*) ;;
	*) die "no usable boot options in /boot/loader/entries" ;;
	esac
	[ "$(echo "$options" | wc -l)" = 1 ] || die "more than one boot entry in /boot/loader/entries"
	[ -f "$recovery.orig" ] || : > "$recovery.absent"
	cat > "$conf.new" <<EOF
DEFAULT surface-rt
TIMEOUT 30
MENU TITLE Surface RT Linux

LABEL surface-rt
    MENU LABEL Nura
    LINUX /vmlinuz
    INITRD /initramfs
    FDT /dtbs/tegra30-microsoft-surface-rt.dtb
    APPEND $options
EOF
	sync
	mv "$conf.new" "$conf"
fi
[ -f "$recovery.orig" ] || [ -f "$recovery.absent" ] || cp "$conf" "$recovery.orig"

dst=/boot/appliance/$id
if [ -d "$dst" ]; then
	(cd "$dst" && sha256sum -c SHA256SUMS >/dev/null) || die "$dst exists with different contents"
	echo "release $id already staged"
else
	rm -rf "$dst.tmp"
	mkdir -p "$dst.tmp"
	(cd "$src" && cp $(awk '{print $2}' SHA256SUMS) SHA256SUMS "$dst.tmp/")
	sync
	(cd "$dst.tmp" && sha256sum -c SHA256SUMS >/dev/null) || die "copy to $dst.tmp is corrupt"
	mv "$dst.tmp" "$dst"
	sync
fi

ident=/boot/appliance/identity
# Wi-Fi provisioning may have created the directory already, so check for the keys themselves.
if [ ! -f "$ident/ssh_host_ed25519_key" ] || [ ! -f "$ident/authorized_keys" ]; then
	[ -f "$src/known_hosts" ] || die "release has no known_hosts to check the host key against"
	rm -rf "$ident.tmp"
	mkdir -p "$ident" "$ident.tmp"
	for k in /etc/ssh/ssh_host_*_key; do
		grep -qF "$(cut -d' ' -f2 "$k.pub")" "$src/known_hosts" || continue
		cp "$k" "$k.pub" "$ident.tmp/"
	done
	[ -f "$ident.tmp/ssh_host_ed25519_key" ] || die "the ed25519 host key here does not match the pinned known_hosts"
	cp /home/user/.ssh/authorized_keys "$ident.tmp/authorized_keys"
	sync
	mv "$ident.tmp"/* "$ident/"
	rmdir "$ident.tmp"
	sync
fi

if ! grep -qx "LABEL appliance-$id" "$conf"; then
	cmdline=$(sed -n 's/.*"cmdline": *"\([^"]*\)".*/\1/p' "$src/manifest.json")
	[ -n "$cmdline" ] || die "no cmdline in manifest"
	cp "$conf" "$conf.new"
	cat >> "$conf.new" <<EOF

LABEL appliance-$id
    MENU LABEL Surface display appliance $id
    LINUX /appliance/$id/zImage
    INITRD /appliance/$id/initramfs
    FDT /appliance/$id/tegra30-microsoft-surface-rt.dtb
    APPEND $cmdline appliance.boot_uuid=$boot_uuid
EOF
	sync
	mv "$conf.new" "$conf"
	sync
fi

[ "$before" = "$(nura_sums)" ] || die "Nura boot files changed during install"
echo "staged appliance-$id; Nura boot files unchanged"
echo "on the PC, set BOOT_UUID=$boot_uuid in device.conf"
grep -E '^(DEFAULT|LABEL) ' "$conf"
