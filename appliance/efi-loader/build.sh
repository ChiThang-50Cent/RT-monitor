#!/bin/bash
# Usage: build.sh OUTPUT.efi
# Builds surface-boot.efi with the cached LLVM toolchain and links in the proven EDK2 shell as
# its fallback. The output is deterministic for identical inputs.
set -euo pipefail
OUT=${1:?usage: build.sh OUTPUT.efi}
HERE=$(dirname "$(realpath "$0")")
REPO=$(dirname "$(dirname "$HERE")")
K=$HOME/.cache/surface-kbuild
LLVM=$K/LLVM-22.1.8-Linux-X64/bin
# Same libxml2 shim as build-kernel.sh: the cached lld links against libxml2.so.2.
export LD_LIBRARY_PATH=$K/shimlib
SHELL_EFI=$REPO/nura/coldboot/nv-efi-kernel-probe/package/EFI/BOOT/shell.efi
SHELL_SHA=afa15699f51027433d9bc11c77f703bb893d8a30903aa18342e891c968ef70fb

[ "$(sha256sum "$SHELL_EFI" | cut -d' ' -f1)" = "$SHELL_SHA" ] || { echo "proven shell.efi checksum mismatch" >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$LLVM/clang" --target=thumbv7-pc-windows-msvc -O2 -ffreestanding -fno-builtin -fno-stack-protector \
	-mno-stack-arg-probe -mfpu=none -mno-movt -Wall -Wextra -Werror -DSHELL_EFI_PATH="\"$SHELL_EFI\"" \
	-c "$HERE/surface-boot.c" -o "$work/surface-boot.obj"
"$LLVM/lld" -flavor link /nologo /subsystem:efi_application /entry:efi_main /nodefaultlib /machine:arm \
	/Brepro /dynamicbase /out:"$work/surface-boot.efi" "$work/surface-boot.obj"
# -mno-movt: addresses come from literal pools (HIGHLOW relocations). The BootShim's ManualLoad applies
# HIGHLOW (3) and treats type 5 as Thumb MOV32; it silently skips type 7, which movw/movt pairs need.
# UEFI loads ARM images as IMAGE_FILE_MACHINE_ARMTHUMB_MIXED (0x01c2); lld-link writes ARMNT (0x01c4).
python3 - "$work/surface-boot.efi" <<'EOF'
import struct, sys
path = sys.argv[1]
data = bytearray(open(path, 'rb').read())
pe = struct.unpack_from('<I', data, 0x3c)[0]
if data[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', data, pe + 4)[0] != 0x01c4:
    sys.exit('unexpected PE header')
struct.pack_into('<H', data, pe + 4, 0x01c2)
open(path, 'wb').write(data)
EOF
install -m 0644 "$work/surface-boot.efi" "$OUT"
