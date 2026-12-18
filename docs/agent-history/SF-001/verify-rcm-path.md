# SF-001 — independent verification: RCM chain (`verify-rcm-path`)

Read-only pass requested by LOCAL_AGENT. It extracted the pinned kernel tarball independently into
`/tmp/verify-rcm`, inspected the U-Boot tree and the appliance config, and did **not** run any device
command. Report reproduced below with headings added; claim text was written by LOCAL_AGENT, verdicts
and citations by the verifier.

## Claim under test

"On this Surface RT, a running Linux can be made to reboot into NVIDIA APX / Tegra RCM (USB
0955:7130) without pressing buttons, by calling the Linux reboot syscall with
`LINUX_REBOOT_CMD_RESTART2` and the command string `forced-recovery`. The Tegra PMC driver's reboot
notifier writes `PMC_SCRATCH0` bit 1 (`MODE_RCM`, value 2) in the always-on PMC domain, then the
machine restarts (warm reset), and the Tegra boot ROM sees that bit and enters RCM."

## Verdicts

1. `forced-recovery` → `PMC_SCRATCH0` bit 1, other mode bits cleared — **CONFIRMED**.
   `drivers/soc/tegra/pmc.c:1239-1258` reads scratch0, does `value &= ~PMC_SCRATCH0_MODE_MASK`, then
   `if (strcmp(cmd,"forced-recovery")==0) value |= PMC_SCRATCH0_MODE_RCM;`. Defines: `MODE_RCM
   BIT(1)`; mask = bits 31|30|1 (`:99-104`).

2. Notifier registration condition — **CONFIRMED on T30; would be fatal if NULL**. tegra30
   `has_single_mmio_aperture=true` (`:3606`) → probe sets `pmc->scratch = base` (`:3126-3129`) →
   `if (pmc->scratch) devm_register_reboot_notifier(...)` (`:3167-3178`). DT node `pmc@7000e400` has
   `reg=<0x7000e400 0x400>` and **no reg-names** (`tegra30.dtsi:881-887`); reg-names is only used in
   the `!has_single_mmio_aperture` branch (`:3146-3155`), so absence is irrelevant here. Surface DTS
   marks it okay (`tegra30-microsoft-surface-rt.dts:404-414`). **If `pmc->scratch` were NULL, the
   notifier would not register and the whole mechanism would be dead; that is not the T30 path.**

3. scratch0 offset/access — **CONFIRMED**. `tegra20_pmc_regs.scratch0 = 0x50` (`:3452-3453`), used by
   tegra30 (`:3594`); `tz_only` is false on T30 so access is direct `readl/writel(pmc->scratch +
   offset)` (`:547-562`). `0x50` is inside the `0x400` PMC region.

4. Reset + priority — **CONFIRMED** (with caveat). `tegra_pmc_restart()` sets `PMC_CNTRL_MAIN_RST
   BIT(4)` and writes PMC_CNTRL (`:1272-1280`; comment "reset everything but PMC_SCRATCH0 and
   PMC_RST_STATUS" `:1276`). Registered at `SYS_OFF_PRIO_LOW`=-128 (`:3180-3184`;
   `include/linux/reboot.h:87`); chains run highest priority first (`kernel/notifier.c:27`), so PMC
   is last resort. No competing handler on this config: `# CONFIG_ARM_PSCI is not set`
   (`surface-kernel.config:478`); EFI registers only POWER_OFF (`drivers/firmware/efi/reboot.c:61-78`)
   and arch/arm has no EFI restart hook; Trusted Foundations ops have no restart
   (`drivers/firmware/trusted_foundations.c:200-206`); `tegra_wdt` only registers a watchdog. So PMC
   is the handler that runs. If a higher-priority handler existed, PMC MAIN_RST might not execute, but
   the scratch bit is already programmed before `machine_restart`; preservation then depends on the
   reset not removing AO power (inference, not measured).

5. `tegra_pmc_detect_tz_only()` — **CONFIRMED it does not run on T30**. `maybe_tz_only=false`
   (`:3589`), early init calls it only if true (`:4780-4781`); function at `:4691-4715`. It cannot
   disturb scratch0.

6. Restart plumbing — **CONFIRMED**. `kernel_restart_prepare()` →
   `blocking_notifier_call_chain(&reboot_notifier_list, SYS_RESTART, cmd)` (`kernel/reboot.c:100-102`);
   `kernel_restart(cmd)` (`:287-299`). `sys_reboot` RESTART2 does
   `strncpy_from_user(buffer, arg, 255)` then `kernel_restart(buffer)` (`:787-796`). UAPI MAGIC1
   `0xfee1dead`, MAGIC2 `672274793`, CMD_RESTART2 `0xa1b2c3d4` (`include/uapi/linux/reboot.h:9-10,34`);
   ARM syscall 88 (`arch/arm/tools/syscall.tbl:104`).

7. Boot ROM → RCM — **CORROBORATED for T30, UNVERIFIED on Surface RT**. U-Boot `enterrcm` writes 2 to
   `PMC_SCRATCH0` then resets (`u-boot/arch/arm/mach-tegra/cmd_enterrcm.c:40-42`; the shipped
   `u-boot-dtb-tegra.bin` contains "Entering RCM..."). HTC Endeavoru (Tegra 3) SPL:
   `tegra_pmc_writel(2, PMC_SCRATCH0); tegra_pmc_writel(PMC_CNTRL_MAIN_RST, PMC_CNTRL);`
   (`u-boot/board/htc/endeavoru/endeavoru-spl.c:67-69`). Exploit payload writes `(1<<1)` then jumps
   to ROM (`tegra30_debrick/payload/uart_payload.c:151-160`); README records APX re-enumeration
   afterward (`tegra30_debrick/README.md:197-207`). Surface RT APX `0955:7130` is documented
   (`docs/install.md:99,205`; `appliance/load-uboot.sh:13`).

8. Config — **CONFIRMED**: `CONFIG_ARM=y` (`:294`), `CONFIG_ARCH_TEGRA_3x_SOC=y` (`:5922`),
   `CONFIG_SOC_TEGRA_PMC=y` (`:5927`); `ARCH_TEGRA_3x_SOC` selects PMC (`drivers/soc/tegra/Kconfig:31`)
   and the Makefile builds `pmc.o` (`drivers/soc/tegra/Makefile:8`). `CONFIG_REBOOT` is not a Kconfig
   symbol in 7.0.1 (scan of all Kconfig found no `config REBOOT`), so nothing is missing.

9. musl userspace — **CONFIRMED**. musl 1.2.6-r6 (`appliance/packages.lock:178`) `reboot()` at
   `0x3f2dc` in the cached `libc.musl-armv7.so.1` is a 1-argument wrapper: `mov r2,r0;
   movw/movt r1,#0x28121969; movw/movt r0,#0xfee1dead; mov r3,r7; mov r7,#88; svc 0`. It supplies the
   cmd but no string arg (`r3` is saved `r7`), so `reboot(0xA1B2C3D4)` cannot deliver
   `forced-recovery` (likely `EFAULT`). A direct syscall is required.

10. Boot ROM clearing scratch0 / power-cycle requirement — **NOT FOUND / UNVERIFIED**. The tree only
    shows U-Boot preserving scratch0: "SCRATCH0 is initialized by the boot ROM and shouldn't be
    cleared"; it clears scratch1..23 only (`u-boot/arch/arm/mach-tegra/ap.c:179-186`). Nothing
    documents whether the ROM clears bit1 after consuming it.

## The one condition that could make the whole mechanism fail

The only source-level kill switch is `pmc->scratch == NULL` (no notifier, `:3167-3178`); on T30
`has_single_mmio_aperture=true` makes that impossible. The remaining single-point failure is the
unverified hardware link: the Surface RT boot ROM must honor `PMC_SCRATCH0` bit 1 as RCM on this
unit. Also: no root/`CAP_SYS_BOOT` → `EPERM`; musl's `reboot()` cannot pass the string; a future
higher-priority restart handler that power-cycles PMIC rails could lose scratch0 (none exists in this
config).

## Recommended smallest test (verifier's wording)

Root shell on the running Linux, A-to-A cable attached, PC ready:

```
python3 -c 'import ctypes; l=ctypes.CDLL(None,use_errno=True); l.syscall.restype=ctypes.c_long; r=l.syscall(88, ctypes.c_int(0xfee1dead), ctypes.c_int(672274793), ctypes.c_int(0xa1b2c3d4), ctypes.c_char_p(b"forced-recovery")); print("ret",r,"errno",ctypes.get_errno())'
```

Expected: immediate reset; on PC `lsusb -d 0955:7130` shows APX. If it returns, errno tells
`EPERM`/`EFAULT`/`EINVAL`. This is an approval-gated reset; the device will sit in APX until
power-cycled or a payload is loaded, so have `appliance/load-uboot.sh` ready. The current doas policy
does not permit this as `user`; it needs a root shell.

## Unproven without hardware

- Surface RT boot ROM actually checks scratch0 bit1 and enumerates `0955:7130` via this path (all
  positive evidence is other T30 devices / the exploit README).
- Whether the ROM clears bit1 after consuming it, or a power cycle is needed to leave APX.
- Whether Microsoft TZ/UEFI on this unit allows EL1 PMC scratch writes; the kernel sets
  `maybe_tz_only=false` for T30, so a silent TZ block would not be detected.
- The booted kernel really is this build (build-kernel.sh pins tarball SHA512 and config; the verifier
  did not inspect the device).
- AO-domain/electrical preservation across MAIN_RST on this board (inferred from the driver comment
  and the T30 SPL).
- bit0/warmboot interaction: Linux preserves non-mode bits; U-Boot/payload write exactly 2. No T30
  kernel/U-Boot code in these trees writes bit0, but the ROM's handling is undocumented.
