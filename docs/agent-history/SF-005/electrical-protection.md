# SF-005 — USB electrical protection requirements (supersedes the SF-004 options)

Status: analysis only. No adapter built, no measurement taken, no insertion experiment performed.

## Correction to SF-004

The SF-004 option "D. install the USB1-off lab DTB and insert freely" is **wrong** and is withdrawn.
A Linux DTB controls Linux only. It cannot constrain the boot ROM, the Surface UEFI firmware, or U-Boot.
With the lab DTB, a failed trigger still reboots through UEFI (unaudited) and then Linux (USB1 off);
the cable is safe only in the Linux phase, not in the firmware phases before it. The same applies to
the Track B U-Boot candidate: it removes the U-Boot host-mode window but says nothing about UEFI or the
ROM.

Continuous voltage observation (SF-004 option B) is also **not a protective interlock**. Once the two
ports are connected, PC-provided VBUS is present on the same wire as any Surface output; a voltmeter
cannot distinguish "Surface not driving" from "Surface driving and being back-fed", and it cannot see
reverse current into the PC.

## The requirement

A connection is only safe across all boot stages if it guarantees, electrically:

1. **No reverse current into the PC.** The Surface's VBUS switch output must never source current into
   the PC's port, in any Surface state (ROM, UEFI, U-Boot, Linux).
2. **VBUS present for the Surface when it is a device.** APX/UMS attach may require the Surface's UDC
   to see VBUS; the boot ROM is closed-source, so this is an assumption to be tested, not assumed away.
3. **No two sources driving the same node.** At the Surface's port pin, either its own switch or the
   PC's VBUS may be present, never both with a current path between them.
4. **Data lines untouched**, USB 2.0 full/high speed, no added capacitance that breaks enumeration.

## Why a single series diode is not enough

A diode oriented PC → Surface blocks the Surface from back-feeding the PC, but it does **not** keep the
two sources apart:

- If the Surface's host-mode switch is on and the PC's VBUS is higher by more than Vf (PC 5.0–5.25 V vs
  Surface ~5.0 V is plausible), the diode conducts **PC → Surface into the switch output**: two sources
  on the Surface's port node, and the Surface rail can be back-driven.
- USB 2.0 requires **4.40 V minimum at the device**. A plain Schottky from a 4.75 V host drops to
  4.35–4.45 V worst case — marginal, so "4.6 V, above the 4.0 V minimum" was wrong on both counts.

So the earlier "never both sources" and "the Surface never sees the PC's 5 V while driving" claims are
withdrawn: the diode protects one direction only.

## Smallest topology that avoids shared VBUS

The only arrangement that does not depend on the Surface's switch state is one where **the PC and the
Surface never share a VBUS node**:

```
PC ── D+ / D- / GND ── Surface        (VBUS wire cut: data-only cable)
external 5 V ──▶|── Surface VBUS      (Schottky, anode injector, cathode Surface; polyfuse in series)
```

- The PC's VBUS is not connected to the cable at all, so the Surface can never feed the PC.
- The injector's diode blocks the Surface's output when its switch is on; when the switch is off, the
  Surface sees the injector's VBUS (≈4.6–4.8 V with a low-Vf part) and the UDC can attach.
- No node ever has two active sources: the Surface pin sees either its own switch or the diode, and the
  diode is reverse-biased while the Surface drives.

Requirements: 5 V ±5 %, current-limited (polyfuse / 500 mA source), Schottky Vf < 0.3 V at load,
D+/D-/GND untouched, common ground, no VBUS connection to the PC.

Bench tests before any use: (a) with the Surface in Linux host mode, zero current from the Surface into
the injector and into the PC; (b) ≥4.40 V at the Surface with the injector as the only source;
(c) APX enumerates; (d) UMS enumerates; (e) no heating at the diode.

Open assumptions: the boot ROM attaches APX with external VBUS (closed ROM, unverified); the Surface's
switch tolerates the injector's voltage while off (a device port is designed for VBUS input, but this
PMIC path is unverified); the injector's diode rating and Vf.

Status: **nothing built, nothing measured.** This is a hypothesis, not a proven solution.

## What is proven vs assumed

| Claim | Class |
| --- | --- |
| Linux host mode asserts the port VBUS switch | VERIFIED_SOURCE (`phy-tegra-usb.c` host init) |
| A series diode blocks only one direction; PC→Surface conduction is possible when the PC is higher | VERIFIED_SOURCE (electronics) |
| USB 2.0 device minimum is 4.40 V | VERIFIED_SOURCE (USB 2.0 spec) |
| U-Boot host mode can assert it; device mode drives it low | VERIFIED_SOURCE (`ehci-tegra.c:282-307`, `:865-897`) |
| `ums` does not need `usb start` | VERIFIED_SOURCE (`cmd/usb_mass_storage.c`) |
| A reverse-biased diode blocks current | VERIFIED_SOURCE (electronics) |
| The Surface's switch tolerates external VBUS while off | UNVERIFIED |
| The boot ROM requires/does not require VBUS to attach | UNVERIFIED (closed ROM) |
| UEFI drives or does not drive VBUS | UNVERIFIED (unaudited) |
| APX/UMS enumerate with a separate current-limited VBUS injector | UNVERIFIED (needs bench test) |
| The Surface's switch cannot be back-driven in host mode | UNVERIFIED (and not assumed) |

## Consequence for the session

- **GO**: normal baseline power-on with the A-A cable disconnected; read-only verification.
- **GO with the existing rule**: APX/U-Boot/UMS install, where the cable is attached only while the
  Surface is off, in the boot ROM, or in U-Boot device mode (never in Linux or UEFI).
- **NO-GO**: software-triggered APX with the cable attached, until the separate-VBUS injector is built
  and bench-verified (or the Surface's VBUS-off state is guaranteed in every firmware stage). No
  passive cable is proven sufficient.
