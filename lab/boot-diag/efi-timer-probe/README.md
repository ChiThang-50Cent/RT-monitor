# SF-009 EFI timer probe — separate research artifact

Not part of the Linux diagnostic release. Not built, not executed. The Linux candidate contains no
/dev/mem or TMR code.

## Design

- **Record** (`sf9_record.h/.c`): 40 bytes; magic committed last; unused stages 0xFFFFFFFF; CRC over the
  first 36 bytes. Written only at real boundaries.
- **Boundaries**: a hook on `gBS->LoadImage` / `gBS->StartImage` (the same boundaries the retained
  BootShim instrumented) marks each real invocation; the shell→kernel handoff is the last `StartImage`.
  A standalone "read the counter three times" function is not used.
- **Memory**: the hook first calls
  `AllocatePages(AllocateAddress, EfiLoaderData, 1, &address)` for a page reserved in the **diagnostic
  DTB** (`/reserved-memory`), so the target is allocated and kernel-reserved, not an unallocated
  hardcoded address. Allocation failure means no write.
- **No runtime services, no variables.**
- **Timer**: TMR 0x60005010, 1 MHz, 32-bit; intervals use signed 32-bit differences
  (`(int32_t)(after - before)`), valid for |Δ| < 2^31 µs (~35.8 min); boot runs are far shorter.
- **Continuity proof**: only in the separate EFI experiment, by reading the handoff TMR in that
  experiment's own initramfs and comparing it with the record. It is not inferred from Linux clocksource
  selection, and it is not in the Linux candidate.

## Toolchain findings (VERIFIED_HOST)

| Tool | Status |
| --- | --- |
| `clang` 22.1.8 (LLVM cache) | compiles `--target=armv7-windows-msvc` to **ARMv7 COFF** (machine 0x1c4) |
| Retained BootShim PE | machine **0x1c4** (ARMNT) — matches the target |
| `ld.lld` / `lld` | binary exists (multi-call), but fails: `libxml2.so.2` missing (system has libxml2.so.16 only) |
| `lld-link` symlink | absent; the multi-call `lld` can provide it once the library is available |
| `gnu-efi` | not present |
| `arm-none-eabi-ld` | ELF only (`armelf`) |

So compilation is proven; linking a PE32 ARMNT EFI image is blocked on a compatible `libxml2.so.2`
(or a different PE/COFF linker). Once linked, offline validation is `file` plus the PE header
(`machine 0x1c4`, subsystem EFI application), and execution remains a separate owner-approved experiment.

## Stage semantics

`load_image` and `start_image` may be hit many times; the record keeps the first hit per stage; a future
version can store an array if per-image detail is needed. The handoff stage is the last kernel
`StartImage`. Record writers must not write after commit.
