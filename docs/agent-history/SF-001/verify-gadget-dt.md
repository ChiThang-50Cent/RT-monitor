# SF-001 — independent verification: gadget / device tree / VBUS (`verify-gadget-dt`)

Read-only pass requested by LOCAL_AGENT. It inspected `/tmp/sf-kern` (the pinned 7.0.1 tree), extracted
extra files into `/tmp/verify-gadget`, listed the frozen base rootfs with `unsquashfs -l`, and did
**not** touch hardware. All findings are `VERIFIED_SOURCE` unless marked. Report reproduced below with
headings added.

## Claim under test

A. "The current Surface RT device tree describes USB1 only as an EHCI host
(`compatible nvidia,tegra30-ehci`), so Linux can never expose a USB gadget/UDC on that port with the
current DTB."
B. "A device-tree change is sufficient to get a ChipIdea UDC on USB1: set the `usb@7d000000` node
compatible to `nvidia,tegra30-udc` and `dr_mode = "peripheral"` (as several in-tree Tegra30 boards
do). The kernel config already has the required support, and the gadget modules are in the frozen
appliance rootfs."
C. "With the current PHY DT property `vbus-supply = <&usb1_5v0_vbus>` (GPIO `TEGRA_GPIO(DD,6)` 5 V
switch), putting the port in device/peripheral mode would make Linux drive 5 V out of the Surface
port, which is unsafe against a PC host port over an A-to-A cable; a gadget-mode DTB must drop or
neutralise that supply."
D. "EHCI host mode and UDC device mode are mutually exclusive on the same controller, so a single
boot-time DTB choice (host vs gadget) is the practical way to switch roles; there is no in-tree
Tegra30 usb_role_switch / Type-C provider for this port."

## Verdicts

A) **CONFIRMED**. B) **CONFIRMED (two mandatory additions)**. C) **CONFIRMED**. D) **CONFIRMED, one
caveat**.

### A — USB1 is host-only today

- `tegra30.dtsi:1153-1166` `usb@7d000000 { compatible = "nvidia,tegra30-ehci"; ... nvidia,phy =
  <&phy1>; nvidia,needs-double-reset; status = "disabled"; }`
- `surface-rt.dts:512-519` only sets `status = "okay"` (+ PHY `vbus-supply`); compatible is inherited.
- `ci_hdrc_tegra.c:41-47` `tegra30_ehci_soc_info{ .dr_mode = USB_DR_MODE_HOST }`; `:70` match; `:327`
  `usb->data.dr_mode = soc->dr_mode;`
- `core.c:688-692` `if (!platdata->dr_mode) platdata->dr_mode = usb_get_dr_mode(dev); if
  (...UNKNOWN) ... = OTG;` → HOST is non-zero, DT `dr_mode` is ignored.
- `core.c:1162-1180` gadget init only for OTG|PERIPHERAL → no UDC, ever, with this DTB.

### B — DT switch to `nvidia,tegra30-udc` works in source

- `ci_hdrc_tegra.c:57-63/76-77` udc compat → `dr_mode = USB_DR_MODE_UNKNOWN` → DT `dr_mode` is
  honoured (`core.c:688`).
- `udc.c:2420-2446` `ci_hdrc_gadget_init()` → `udc_start()` → `usb_add_gadget_udc()` (`udc.c:2316`).
  Gadget name is `usb->data.name = "tegra-usb"` (`ci_hdrc_tegra.c:324`) → `/sys/class/udc/tegra-usb`.
- In-tree examples: `tegra30-asus-transformer-common.dtsi:1551-1564`, `tegra30-asus-tf600t.dts:2244-2257`,
  `tegra30-asus-p1801-t.dts:1840-1853` (peripheral), `tegra30-asus-nexus7-grouper-common.dtsi:1030-1043`
  and `tegra30-pegatron-chagall.dts:2592-2605` (otg), `tegra30-ouya.dts:4541-4549`,
  `tegra30-lg-x3.dtsi:1791-1805`.
- VBUS on those boards: the Transformers keep `vbus-supply = <&vdd_5v0_sys>` on the PHY, but that rail
  is `regulator-always-on; regulator-boot-on` (`tegra30-asus-transformer-common.dtsi:1715-1725`) — an
  always-on PMIC rail, not a switch. Nexus 7 / chagall put `vbus-supply` on the HDRC node
  (nexus7:1034, chagall:2596) for host-side VBUS. `tegra30-beaver.dts:1945-1953` has no USB1
  `vbus-supply` at all.
- **MANDATORY ADDITION 1:** `dr_mode` must also go on `usb-phy@7d000000`. `phy-tegra-usb.c:1555-1558`
  defaults the PHY to HOST when `dr_mode` is absent; T30 has `requires_usbmode_setup = true`
  (`:1483`) and `power_on` writes `USB_USBMODE_HOST` unless the mode is not HOST (`:709-717`);
  `power_on` re-runs on PHY resume (`:1175-1200`). Beaver omits this and is likely broken as a gadget.
- **MANDATORY ADDITION 2:** VBUS (claim C).

### C — the PHY enables VBUS unconditionally

- `phy-tegra-usb.c:1278` `err = regulator_enable(phy->vbus);` (no mode check), then `:1295`
  `power_on`; `:1102` disables it only in shutdown.
- `phy-tegra-usb.c:1566` `devm_regulator_get(&pdev->dev, "vbus")`; the chipidea core never requests it
  in peripheral mode (`core.c:694` `if (dr_mode != USB_DR_MODE_PERIPHERAL)`).
- Surface regulator: `surface-rt.dts:739-748` `gpio = <&gpio TEGRA_GPIO(DD, 6) GPIO_ACTIVE_HIGH>;
  enable-active-high; gpio-open-drain;` (no `always-on`/`boot-on`), referenced only at `:518`. So gadget
  mode with the current DT would assert the 5 V switch. Current host mode depends on exactly this.

### D — one role at a time; no provider

- `ci.h:278-303` `ci_role_start/stop` start exactly one role; `core.c:1206-1221` starts one role at
  probe; host role `host.c:473`, gadget role `udc.c:2420`.
- No provider: `drivers/usb/roles/` contains only `class.c` and `intel-xhci-usb-role-switch.c`;
  `# CONFIG_TYPEC is not set` (`surface-kernel.config:5354`); no extcon/`usb-role-switch` in
  `tegra30.dtsi` or the board DTS (grep exit 1).
- **CAVEAT:** chipidea *does* honour `usb-role-switch` (`core.c:804-805`) and always exposes a `role`
  sysfs attribute (`core.c:1006-1046`, `dev_groups` `:1503-1507`) whose store requires both roles; so a
  single DTB with `dr_mode="otg"` could switch host↔device at runtime with no external provider. But
  the initial role then comes from the OTG ID comparator (`otg.c:119-129`) and the A-port has no ID
  wiring, so a boot-time DTB choice is still the deterministic route. The conclusion stands for
  practice, not as an absolute.

## Config and image inventory

`surface-kernel.config`: 5168-5175 `CHIPIDEA=y`, `CHIPIDEA_UDC=y`, `CHIPIDEA_HOST=y`,
`CHIPIDEA_TEGRA=y`; 5280 `USB_GADGET=y`; 5302 `LIBCOMPOSITE=m`; 5303 `F_ACM=m`, 5306 `F_NCM=m`,
5308 `F_RNDIS=m`, 5305 `U_ETHER=m`; 5311 `USB_CONFIGFS=m` (with `CONFIGFS_ACM/NCM/RNDIS=y`);
5313-5322; 6904 `CONFIGFS_FS=y`; 5355 `USB_ROLE_SWITCH=y`; 5979 `EXTCON=y`; 5354 `TYPEC` not set.
`OF_OVERLOAD` / `OF_CONFIGFS` / `OF_DYNAMIC` are absent → no runtime DT overlay route; second DTB only.

Rootfs (`unsquashfs -l`, read-only):
`lib/modules/7.0.1-postmarketos-grate/.../gadget/{libcomposite,u_ether,usb_f_acm,usb_f_eem,usb_f_fs,usb_f_mass_storage,usb_f_ncm,usb_f_rndis}.ko.zst`
— all present (zstd), `modules.dep.bin` present. No UDC module: it is built-in.

## Minimal DT delta proposed by the verifier (new file; existing DTB untouched)

```
#include "tegra30-microsoft-surface-rt.dts"
/ {
    model = "Microsoft Surface RT (USB1 gadget mode)";
    compatible = "microsoft,surface-rt-gadget", "microsoft,surface-rt", "nvidia,tegra30";
    usb@7d000000 { compatible = "nvidia,tegra30-udc"; dr_mode = "peripheral"; };
    usb-phy@7d000000 { dr_mode = "peripheral"; /delete-property/ vbus-supply; };
};
```

- Keep `status = "okay"`, `nvidia,phy`, `nvidia,needs-double-reset` (the last is only used via
  `ci->hcd`, NULL in gadget mode, `ci_hdrc_tegra.c:150,238-243`).
- **Keep the `usb1_5v0_vbus` node;** do not delete it. `regulator/fixed.c:196-321` requests its GPIO
  with `GPIOD_OUT_LOW` (no `regulator-boot-on` → `enabled_at_boot=false`), so DD6 is actively driven
  low at probe; the regulator core then disables it again at `late_initcall`
  (`regulator/core.c:6835-6863`). Deleting the regulator node would leave DD6 unowned at whatever
  state firmware left — worse.
- Deleting `vbus-supply` is safe, not fatal: a missing supply yields the dummy regulator on a DT
  system (`regulator/core.c:130-133`, `:2430-2442`), and `regulator_enable(dummy)` returns 0 without
  touching hardware (`:3458-3469`).
- Prefer `peripheral` over `otg`: no ID pin.
- `arch/arm/boot/dts/nvidia/Makefile:58-59` is where a second dtb target would go.

## Risks noted by the verifier

1. **Electrical:** source proves Linux won't assert DD6, but the port's 5 V before/after boot is
   firmware- and cable-dependent — measure 0 V at the A port before an A-to-A cable is ever attached;
   two sourcing ends can back-feed even with Linux "off".
2. No current limit/OCP is described in DT for the `usb1` rail.
3. Modules are `=m`; nothing in the rootfs autoloads them — an init step must `modprobe` before
   configfs gadget creation.
4. `usb0` replaces the host-side Ethernet path; the gadget MAC is random unless set, and the PC-side
   `10.42.0.1` → `10.42.0.2` wiring, known-hosts entry and SSH pinning must be re-checked.
5. A second DTB needs a boot-time selection mechanism (extlinux/U-Boot) = persistent boot-partition
   change → out of scope, needs owner approval.
6. APX/RCM is boot-ROM, unaffected by the DT, but a non-booting gadget DTB must still leave a
   serial/menu way back.

## Must test on hardware (all currently UNVERIFIED)

1. Boot gadget DTB → `dmesg | grep -E 'ci_hdrc|udc|tegra-usb'`; `ls /sys/class/udc` must show
   `tegra-usb`; absence plus "doesn't support gadget" means `CAP_DCCPARAMS.DC` is not set
   (`udc.c:2425`).
2. Multimeter/USB power meter on the A port with no cable and with cable: 0 V, and no current drawn
   from the PC.
3. `modprobe libcomposite usb_f_ncm`; configfs NCM gadget; PC `lsusb` enumerates; `ip link` `usb0` +
   ping both directions.
4. Suspend/resume in gadget mode (the PHY re-writes USBMODE) and confirm re-enumeration.
5. Regression: the original host DTB still enumerates the USB Ethernet adapter.
6. Recovery: A-to-A APX/RCM entry still works with the new boot files present.

**Not verified:** actual DTB loaded on the device, real port wiring/ID pin, and whether the Tegra30
USB1 core reports device capability — source inspection only.
