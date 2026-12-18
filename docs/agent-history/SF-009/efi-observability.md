# SF-009 Track B — early EFI instrumentation (separate research)

**Separate from the Linux diagnostic release.** The candidate `15ee7e9b9f2cec2f5e5e0a58` contains no
`/dev/mem` access and no TMR code; the earlier `tmr_start` marker was removed. Nothing here is built,
executed or inferred into the Linux measurement.

## Timer facts (VERIFIED_SOURCE, VERIFIED_HARDWARE)

- Cortex-A9 has **no ARMv8 generic timer**; the DTS exposes the A9 TWD (`timer@50040600`) and the Tegra
  TMR (`timer@60005000`, `nvidia,tegra30-timer`).
- The TMR counter is `0x60005010` (`NV_PA_TMRUS_BASE`, `u-boot/arch/arm/include/asm/arch-tegra/tegra.h`),
  **1 MHz**, **32-bit** (wrap 4294.967 s); clock gate `CLK_RST+0x320` bit 5; rate config at `+4`
  (`drivers/timer/tegra-timer.c`).
- Live Linux clocksource is `timer_us` (the same counter). That is an observation, **not** proof that an
  EFI application can read it; access must be proven by the probe itself.

## Toolchain investigation (VERIFIED_HOST)

| Finding | Evidence |
| --- | --- |
| Retained BootShim PE machine | **0x1c4 (ARMNT)** — read from the PE header |
| LLVM 22.1.8 clang | compiles `--target=armv7-windows-msvc` to an **ARMv7 COFF** object (machine 0x1c4) |
| `ld.lld` / multi-call `lld` | present, but fails: `libxml2.so.2` missing (system has only libxml2.so.16) |
| `lld-link` | not present; the multi-call `lld` can provide it once the library is available |
| `gnu-efi` | absent |
| `arm-none-eabi-ld` | ELF only (`armelf`), cannot emit PE |

Compilation is proven; **PE linking is blocked on a compatible `libxml2.so.2`** (or another PE/COFF
linker). No binary was produced and nothing was executed.

## Probe design (real boundaries, allocated memory)

- Hook `gBS->LoadImage` / `gBS->StartImage` (the retained BootShim already instrumented these
  boundaries) and mark **each real invocation**; the last kernel `StartImage` is the handoff. A function
  that reads the counter three times is explicitly not the probe.
- Record: `sf9_record.h/.c` — 40 bytes, stages `load_image`, `start_image`, `shell`, `handoff`, unused
  `0xffffffff`; magic **committed last**; CRC over the first 36 bytes including the magic value.
- Target memory: claim the page first with
  `AllocatePages(AllocateAddress, EfiLoaderData, 1, &address)` for a page **reserved by the diagnostic
  DTB** (`/reserved-memory`). No write to an unallocated hardcoded address; allocation failure means no
  write.
- No EFI runtime services, no variables, no `efi=runtime`.
- Offsets: **signed 32-bit** differences (`(int32_t)(after - before)`), valid for |Δ| < 2^31 µs
  (~35.8 min); forward/backward wrap tested in `record.py`.
- Continuity: proven only in the separate EFI experiment by reading the handoff TMR in that
  experiment's own initramfs and comparing it with the record. It is **not** inferred from Linux
  clocksource selection and **not** part of the Linux candidate.

## Validation state

- `record.py` contract tests: round-trip, magic/CRC/version/size rejection, unset stages, forward and
  backward wrap, kernel mapping (8 tests, host-only).
- `sf9_record.c` is source only; no PE image exists because linking is blocked.
- Timer access from EFI remains `UNVERIFIED` until the probe runs on hardware in a separate approved
  experiment with an electrically safe recovery path.

## Intervals still unobservable

- Firmware internal phases before its first output.
- bootmgr/BCD before BootShim.
- Any EFI stage not covered by a real hook (e.g., code before the hook is installed).
- EFI stub/decompression between the handoff record and `start_kernel`.
- The Linux candidate cannot observe any of these; it covers kernel/initramfs/userspace only.
