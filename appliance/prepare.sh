#!/bin/bash
# Usage: prepare.sh
# Fetches the pinned inputs of the appliance build and builds the RAM U-Boot, without sudo.
# Safe to re-run: finished steps are skipped. Tested on Ubuntu 26.04, x86-64.
set -euo pipefail
REPO=$(dirname "$(dirname "$(realpath "$0")")")
K=$HOME/.cache/surface-kbuild
B=$REPO/build-deps/root
LIB=/usr/lib/x86_64-linux-gnu
UBOOT_COMMIT=55084065
DEBRICK_COMMIT=7b4356720d39e54295f6c509321c41df9c5752f3
LLVM=LLVM-22.1.8-Linux-X64

step() { echo "== $*"; }
# Unpacks Ubuntu packages into a directory instead of installing them.
unpack_debs() {
	local dest=$1 debs
	shift
	debs=$(mktemp -d)
	(cd "$debs" && apt-get download "$@")
	mkdir -p "$dest"
	for deb in "$debs"/*.deb; do dpkg -x "$deb" "$dest"; done
	rm -r "$debs"
}

missing=()
for tool in git curl docker cc make patch python3 pkg-config zstd cpio /usr/sbin/modinfo /usr/sbin/depmod; do
	command -v "$tool" >/dev/null || missing+=("$tool")
done
for lib in libxml2.so.16 libdw.so.1; do [ -e "$LIB/$lib" ] || missing+=("$lib"); done
[ -e /usr/include/openssl/ssl.h ] || missing+=(libssl-dev)
if [ ${#missing[@]} -gt 0 ]; then
	echo "missing: ${missing[*]}; install the packages listed in docs/install.md" >&2
	exit 1
fi

step "host build tools"
if [ ! -x "$B/usr/bin/arm-none-eabi-gcc" ]; then
	unpack_debs "$B" bc bison flex m4 swig mtools libelf-dev libzstd-dev \
		gcc-arm-none-eabi binutils-arm-none-eabi
	ln -sf "$LIB/libelf.so.1" "$B$LIB/libelf.so.1"
	ln -sf "$LIB/libzstd.so.1" "$B$LIB/libzstd.so.1"
fi

step "kernel source and LLVM"
mkdir -p "$K/shimlib"
if [ ! -f "$K/linux-grate.tar.gz" ]; then
	# build-kernel.sh checks the SHA-512 of this file.
	curl -fL --retry 5 --retry-all-errors -o "$K/linux-grate.tar.gz.part" \
		https://codeberg.org/libre-tegra/linux/archive/bfffc6d6656e87f3de3aa4c09d852849081ef088.tar.gz
	mv "$K/linux-grate.tar.gz.part" "$K/linux-grate.tar.gz"
fi
if [ ! -x "$K/$LLVM/bin/clang" ]; then
	curl -fL --retry 5 -C - -o "$K/$LLVM.tar.xz" \
		"https://github.com/llvm/llvm-project/releases/download/llvmorg-22.1.8/$LLVM.tar.xz"
	tar -xJf "$K/$LLVM.tar.xz" -C "$K"
	rm "$K/$LLVM.tar.xz"
fi
[ -e "$LIB/libxml2.so.2" ] || ln -sf "$LIB/libxml2.so.16" "$K/shimlib/libxml2.so.2"
[ -x "$K/pahole-root/usr/bin/pahole" ] || unpack_debs "$K/pahole-root" pahole libdwarves1

step "APX loader"
if [ ! -d "$REPO/tegra30_debrick" ]; then
	git clone -q https://github.com/tofurky/tegra30_debrick.git "$REPO/tegra30_debrick"
	git -C "$REPO/tegra30_debrick" checkout -q "$DEBRICK_COMMIT"
	git -C "$REPO/tegra30_debrick" submodule update -q --init
fi
if ! "$REPO/.venv/bin/python" -c 'import usb' 2>/dev/null; then
	python3 -m venv "$REPO/.venv"
	"$REPO/.venv/bin/pip" install -q pyusb
fi

step "RAM U-Boot"
if [ ! -f "$REPO/u-boot/u-boot-dtb-tegra.bin" ]; then
	rm -rf "$REPO/u-boot"
	git clone -q https://github.com/u-boot/u-boot.git "$REPO/u-boot"
	git -C "$REPO/u-boot" checkout -q "$UBOOT_COMMIT"
	git -C "$REPO/u-boot" apply "$REPO/bootloader/u-boot-bootmenu.patch"
	# U-Boot embeds the build time. This fixed time reproduces the binary that was proven on
	# the hardware, which load-uboot.sh pins by hash.
	shim=$(mktemp -d)
	printf '#!/bin/sh\nTZ=Asia/Ho_Chi_Minh exec /bin/date -d @1792594951 "$@"\n' > "$shim/date"
	chmod +x "$shim/date"
	(
		export M4=$B/usr/bin/m4 BISON_PKGDATADIR=$B/usr/share/bison
		SWIG_LIB=$(echo "$B"/usr/share/swig/*)
		export SWIG_LIB LD_LIBRARY_PATH=$B$LIB PATH=$shim:$B/usr/bin:$PATH CROSS_COMPILE=arm-none-eabi-
		cd "$REPO/u-boot"
		make -s surface-rt_defconfig
		scripts/kconfig/merge_config.sh -m .config "$REPO/bootloader/u-boot.config" >/dev/null
		make -s olddefconfig
		make -s -j"$(nproc)"
	)
	rm -r "$shim"
fi
pinned=$(sed -n 's/^UBOOT_SHA256=//p' "$REPO/appliance/load-uboot.sh")
echo "$pinned  $REPO/u-boot/u-boot-dtb-tegra.bin" | sha256sum -c --quiet ||
	{ echo "this U-Boot is not the tested binary, so load-uboot.sh will refuse it" >&2; exit 1; }

step "Alpine packages"
"$REPO/appliance/lock.sh"
echo "prepared; next: appliance/build.sh"
