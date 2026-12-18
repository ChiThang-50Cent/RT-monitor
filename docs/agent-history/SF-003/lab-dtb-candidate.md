# SF-003 — USB1-disabled lab DTB (candidate, not built)

Status: design candidate only. No DTS was changed, no DTB was built, no device was booted. Disabling a
controller is a *necessary* step for a permanently attached A-A cable, **not** proof of electrical
safety; only a VBUS measurement can establish that.

## Purpose

The stock DTB enables Tegra USB1 as an EHCI host (`tegra30-microsoft-surface-rt.dts:512-519`) and the
PHY enables its 5 V switch unconditionally at init (`phy-tegra-usb.c:1278`). With the A-A cable
attached and Linux booting normally, the Surface would drive 5 V against the PC's VBUS. A DTB that
leaves USB1 disabled keeps the PHY uninitialised, so `usb1_vbus` is never enabled and Wi-Fi remains
the management plane. That is the "lab mode" from AI-HANDOFF §3.8.

A kernel command line switch (`initcall_blacklist=tegra_usb_driver_init`) could avoid a DTB, but its
failure mode is silent: if the initcall name is wrong, USB1 binds anyway and the hazardous state is
back. A DTB is reviewable and its effect is directly observable in sysfs.

## Why this is not a one-line patch

The kernel builds one DTB per `.dts` file (`dtb-$(CONFIG_…) += tegra30-microsoft-surface-rt.dtb`,
`arch/arm/boot/dts/nvidia/Makefile:58-59`). A second DTB needs a second `.dts`. The base file is a
complete `.dts` with `/dts-v1/;`, so it cannot simply be `#include`d by another `.dts`.

Proposed structure (a mechanical move, no content change):

1. Move the body of `tegra30-microsoft-surface-rt.dts` into
   `tegra30-microsoft-surface-rt.dtsi` (everything after `/dts-v1/;`).
2. `tegra30-microsoft-surface-rt.dts` becomes:

   ```dts
   // SPDX-License-Identifier: GPL-2.0
   /dts-v1/;
   #include "tegra30-microsoft-surface-rt.dtsi"
   ```

3. New `tegra30-microsoft-surface-rt-usb1off.dts`:

   ```dts
   // SPDX-License-Identifier: GPL-2.0
   /dts-v1/;
   #define SURFACE_USB1_OFF
   #include "tegra30-microsoft-surface-rt.dtsi"
   ```

4. In the `.dtsi`, guard only the two board overrides (the SoC dtsi already marks both nodes
   `status = "disabled"`):

   ```dts
   #ifndef SURFACE_USB1_OFF
   	usb@7d000000 {
   		status = "okay";
   	};

   	usb-phy@7d000000 {
   		status = "okay";
   		vbus-supply = <&usb1_5v0_vbus>;
   	};
   #endif
   ```

5. Add the variant to `arch/arm/boot/dts/nvidia/Makefile`:

   ```make
   dtb-$(CONFIG_ARCH_TEGRA_3x_SOC) += tegra30-microsoft-surface-rt-usb1off.dtb
   ```

The base DTB must compile byte-identically after the move; that is the acceptance check for the
refactor (the proven DTB hash is `8ec8d60a2039c78bf9ffca75ea97290b0468e91326191caa14002564b6300ba9`).

## What the DT does and does not prove

- It stops the **kernel** from binding `ci_hdrc_tegra`/EHCI and from enabling `usb1_vbus`.
- It does not prove the port is at 0 V: the PMIC/EC and the boot firmware configure the VBUS switch
  before Linux, and the switch state must be measured with the cable attached.
- It says nothing about the cable itself (VBUS-to-VBUS topology, contact quality, current path).
- It removes the display path while the cable occupies the port; that is accepted for lab mode.

## Test plan (when built)

1. Boot the variant with no cable; read `/sys/bus/platform/drivers/tegra-usb` (no bound device),
   `/sys/class/udc` (empty), and the `usb1_vbus` regulator state (disabled).
2. Measure the A port with a USB power meter/multimeter: 0 V and no current into the PC.
3. Attach the A-A cable to the running Linux; confirm no enumeration on the PC and no regulator
   state change on the device.
4. Verify Wi-Fi SSH still works and `Xorg`/receiver behaviour is unchanged.
5. Verify APX still works from this image (the boot ROM ignores the DTB): power off, enter APX,
   load RAM U-Boot.
6. Roll back by booting the original bundle.

## Risks

- The refactor touches a device tree used by the proven image; a mistake can change Wi-Fi, display or
  boot behaviour. It must be a separate, reviewed commit and its base DTB compared byte-for-byte.
- A disabled controller is not a VBUS interlock. Until measured, the operating rule stays "cable only
  when off, in APX, or in a Linux that does not bind USB1", and the measurement is the evidence.
- The lab DTB must not be bundled with E2; it changes the boot DTB and needs its own release and
  rollback test.

## Status

Not implemented. The next offline step is the mechanical `.dtsi` split plus a kernel DTB build in a
scratch tree, comparing the base DTB hash before and after.
