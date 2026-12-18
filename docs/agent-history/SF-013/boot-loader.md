# SF-013: Replace the slow UEFI shell step with `surface-boot.efi`

Status: REVIEW_REQUIRED / OWNER_ACTION_REQUIRED (install not approved). Date: 2026-12-19, Asia/Saigon. Author: LOCAL_AGENT.

## Evidence: where the boot time goes

Source: OWNER cold-boot video `~/Downloads/Telegram Desktop/video_2026-12-19_00-38-19.mp4`. Frames were extracted to `/tmp/bootvid/`, which is not kept. Classification: VERIFIED_HARDWARE (owner video).

| Video time | Screen |
|---|---|
| 0:00 | UEFI Interactive Shell v2.2 banner, mapping table, "Press ESC in 1 seconds to skip startup.nsh" |
| 0:00–2:12 | static; the cursor stays on the next line |
| ~2:12–2:14 | `Shell> echo -off`, `SURFACE INTERNAL EFI APPLIANCE`, probe trace (`LI …`, `DP=1 n=4 f=1 \appliance\406ba…\zImage`), `Orig LoadImage returned: Security Policy Violation`, `Falling back to ManualLoad`, `[Load] machine=0x1C2 SizeOfImage=7653376 EntryRVA=0x9944 PrefBase=0x0 LoadAt=0xFA390000`, `[Hook] LoadOptions=0xFD53D010 size=700`, `-> calling entry` |
| ~2:20 | kernel log |
| ~2:32 | OpenRC |
| ~2:36 | idle screen |

Host anchors for this boot (VERIFIED_HOST, journal):
- `enp5s0` link up 00:34:19.
- Link down/up 00:36:48/49, the USB reset at kernel start.
- `Connection refused` 00:36:58 and 00:37:01.
- `first validated ACK: seq=0` 00:37:08.

Power to first visible frame is about 169 s.

Conclusion:
- About 130 s pass inside the EDK2 shell, between its startup countdown and the first `startup.nsh` command.
- Firmware `LoadImage`, the verifier rejection, and the BootShim's ManualLoad of the 7.6 MB `zImage` take about 1–2 s.
- This refutes the SF-010 ranking (LoadImage/ManualLoad cost).
- The in-shell cause is unproven. A loader that never runs the shell avoids it whatever it is.

`LoadOptions size=700` is (349 + 1) × 2: the whole 349-character `startup.nsh` kernel line, image path included, as UCS-2 with NUL. `/proc/cmdline` on the running device starts with `\appliance\406ba…\zImage`, which confirms this (VERIFIED_HARDWARE, read-only ssh 2026-12-19).

## Change

- `appliance/efi-loader/surface-boot.c` and `build.sh` build a freestanding ARM PE with the cached LLVM 22: `thumbv7-pc-windows-msvc`, `lld-link`, `/Brepro`, `-mfpu=none` (firmware runs with VFP/NEON off), and `-mno-movt`.
  - `-mno-movt` makes every relocation HIGHLOW (type 3). The BootShim defines `IMAGE_REL_BASED_ARM_MOV32T` as 5 and silently skips type 7, which is what clang's movw/movt pairs emit. The independent verifier caught this; the first build had 32 type-7 relocations.
  - The machine field is patched 0x01C4 → 0x01C2.
  - The proven shell (`afa15699…`) is linked in with `.incbin`.
  - The build is deterministic.
- Behaviour:
  1. `SetWatchdogTimer(0)`, as the shell does.
  2. One `Read` of `\startup.nsh`, limited to 8 KiB.
  3. Find the first line that starts with `\appliance\`; it must be printable ASCII, shorter than 1024 bytes, and have a first word ending in `\zImage`.
  4. Build a file device path on its own `DeviceHandle`, then `gBS->LoadImage(FALSE, self, path, NULL, 0)`. This is the same request shape as the shell's, so the BootShim hook reads the file and sets `DeviceHandle` the same way.
  5. Set `LoadOptions` to the whole line as UCS-2, then call `StartImage`.
  6. On any failure, `LoadImage` the embedded shell from memory and start it. That shell then runs `startup.nsh`, the old slow path.
- `appliance/build-internal-efi.py`:
  - packages the loader as `EFI/BOOT/shell.efi`, so the installer contract and shared-name set are unchanged;
  - adds `startup_script()`;
  - adds `--payload-from BUNDLE`, which reuses a verified bundle's namespaced payload unchanged. Its identity records `payload_release_id` and copies the source build-input digests.
- `tests/test_efi_loader.py`:
  - tests the parser on the builder's real `startup.nsh`, CRLF line endings, and rejection cases;
  - tests the PE: deterministic build, machine 0x1C2, Thumb entry bit, EFI subsystem, no imports, HIGHLOW-only relocations, and the embedded proven shell.
- Docs: `appliance/DESIGN.md` (EFI handoff) and `docs/install.md` (builder note and `--payload-from`).

## Candidate bundle

`~/surface-releases/internal-efi/aba42071374552e93a3b8d30`, built with `--payload-from …/406ba1402f888dcd70fff83c`.
- Compared with the installed 406ba, the only differences are `EFI/BOOT/shell.efi` (`afa15699…` → `aa28ead4…`), `startup.nsh` and the marker (release ID only), and a new namespace holding byte-identical payload files (10.9 MB).
- p1 has 59 MB free (VERIFIED_HARDWARE, `df`).

## Offline verification (VERIFIED_HOST)

- `python3 -m unittest discover -s tests` → 173 OK.
- QEMU 8 `virt`/cortex-a15 with AAVMF32 (Ubuntu 24.04 container), FAT disk with the release payload, the loader at `\EFI\BOOT\BOOTARM.EFI`:
  - Normal, with `efi=debug` added: `surface-boot: \appliance\…\zImage`, `EFI stub: Booting Linux Kernel…`, `Loaded initrd from command line option`, `Using DTB from command line`, `Exiting boot services…`. This is the same stub sequence as the proven shell running the same `startup.nsh`.
  - After ExitBootServices, the loader run takes a Data Abort: a write to DFAR `0x7caa9000`, a permission fault on the first code page of the firmware-loaded `surface-boot.efi`, directly above the kernel image. The `zImage` decompressor writes past its PE `SizeOfImage` (its stack and heap sit after `_end`). AAVMF write-protects code pages of images it loads itself.
    - A variant that allocates 4 MiB of pool before `LoadImage` (not kept) runs past this point with no abort, the same as the shell case.
    - On the Surface, every image is placed by the BootShim's ManualLoad (`AllocatePages`, no page protection in 2014 firmware). The hook's 7.6 MB file buffer is allocated just before the kernel's pages and freed afterwards. The same is true on today's shell path. [INFERRED: firmware allocates top-down; not observed.]
  - No `startup.nsh`: the loader reports `0x8000000e`, then the embedded shell starts.
  - No `zImage`: `LoadImage kernel failed: 0x8000000e`, then the embedded shell starts and runs `startup.nsh` up to its "not recognized" error.
- The QEMU firmware does not run the BootShim hooks, so ManualLoad of the loader itself is covered only by the static PE checks.

## Independent verification (fresh `task` agents, no repository edits)

- First pass: FAIL. The PE had 32 type-7 relocations, which the BootShim skips. Fixed with `-mno-movt`; the PE now has 31 HIGHLOW relocations plus one ABSOLUTE pad.
- Second pass: the parser skipped a bare `\appliance\` line and accepted a kernel path followed only by spaces. Fixed: the first `\appliance\` line is always the one taken, and it must have a non-space argument. Tests were added for both cases.
- Second pass confirmed:
  - deterministic build;
  - `--payload-from` packaging, `load_bundle` acceptance, and a byte-identical namespace;
  - static compatibility with the BootShim ManualLoad;
  - the same EFI stub messages as the shell baseline up to "Exiting boot services".
- Post-ExitBootServices behaviour in QEMU differs (the abort above). The verifier records it as an unresolved hardware risk, not an equivalence. LOCAL_AGENT's explanation (QEMU image page protection) is INFERRED for the Surface.

## Not verified

- Hardware boot with the loader: install, ManualLoad of `surface-boot.efi` by the BootShim, kernel start, and the boot time. These need OWNER approval for the p1 write and the cold boot.
- The fallback shell on hardware.

## Install and rollback (requires OWNER approval)

Use the existing documented path in `docs/install.md` §internal EFI:
1. APX.
2. `appliance/load-uboot.sh`.
3. Mount internal storage.
4. `internal-efi-pc.py inspect`, then `install --bundle ~/surface-releases/internal-efi/aba42071374552e93a3b8d30 --backup <new dir>`.
5. Power off, then Power-only cold boot.

Rollback is the same APX/UMS path with `internal-efi-pc.py restore --backup <dir>`. If the loader fails before the kernel, it falls back to the old shell path on its own.
