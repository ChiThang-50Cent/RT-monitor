# SF-004 — electrical safety: corrected analysis (timed window rejected)

Status: analysis only. No measurement exists. The earlier "10 s post-reset window" idea is **rejected**
below; the software-APX step may not run on that basis.

## The hazard

The stock appliance runs Tegra USB1 as an EHCI **host**; its PHY enables the port's 5 V switch
unconditionally at init. If the Surface is in that state while the PC also drives VBUS through the
A-to-A cable, two sources meet on one wire. The reboot helper avoids that state by resetting into the
boot ROM (RCM/APX, a USB device). **A failed trigger can produce an ordinary reboot instead**, and from
the host, "SSH disconnected" looks the same in both cases.

## What the host can actually observe

1. The helper prints `{"event":"rebooting","command":"forced-recovery"}` **before** calling `reboot(2)`.
   - If the syscall **returns**, it prints `{"event":"syscall-returned","result":…,"errno":…}` and exits
     2; the SSH session stays alive.
   - Only if the ctypes call **raises** does it print `{"event":"refused","reason":"reboot syscall
     failed",…}`.
   - A Wi-Fi drop after the `rebooting` line is therefore **inference**, not proof: the line is
     printed before the syscall, and the session can drop for unrelated reasons.
2. **No host-only signal confirms the reset reached the boot ROM.** Enumeration is the first positive
   evidence, but it requires inserting the cable — the action being gated.
3. APX enumeration (`0955:7130`) is positive success evidence once the cable is attached.
4. Linux returning on Wi-Fi is positive failure evidence (an ordinary reboot).

## Why the 10 s window is not safe

The earlier claim "USB1 is bound as host only by the Linux driver" is **false**:

- The boot ROM does not bind USB1, but **U-Boot does** (`usb start` → `ehci-tegra` host mode; see the
  UMS audit below).
- The Surface's **UEFI firmware is not audited** in this repository; it may bind USB1 and assert VBUS.
- A returned syscall (see above) can leave Linux live *with the cable already inserted*, which is
  exactly the hazardous state.

Without an independent proof of the device's state at insertion time, a time window only bounds the
risk, it does not remove it. The same applies to a one-shot multimeter reading: a 0 V snapshot can be
taken during a phase that later asserts VBUS.

## Options that are actually safe

| Option | Why it is safe | Cost |
| --- | --- | --- |
| **C. Defer software APX** (recommended) | No insertion after the trigger; the transition is not attempted. E2 install and E2 boot still proceed. | Acceptance is partial; finish after a lab-DTB release. |
| **D. Lab DTB first** (separate release, accepted DTSI design) | USB1 is never bound, so no state after the trigger can drive VBUS; insert freely, APX or not. | One extra release + UMS install cycle. |
| **B. Continuous VBUS observation** | Only if a person watches a meter at the port through the insertion and confirms 0 V at contact and after; a snapshot is not enough. | Meter + hands; still weaker than D. |
| ~~A. Timed 10 s window~~ | **Rejected**: depends on unaudited UEFI and on unconfirmed reset state. | — |

`ums` without `usb start` is a cheap U-Boot hardening for the future, not a solution for the trigger.

**Decision required from the owner:** C (defer, recommended), D (build the lab DTB first), or B
(continuous measurement). Without one, the software-APX test must not run.

## Procedure for option D (lab DTB installed)

1. Cable unplugged, `lsusb -d 0955:` empty, display service stopped, no receiver lease.
2. Trigger with `doas -n /usr/sbin/surface-reboot-rcm`; capture the `rebooting` line.
3. Wait for the session to drop; **no insertion decision is needed** — the lab DTB cannot drive VBUS.
4. Insert the cable; watch `lsusb -d 0955:7130` for 10 s.
5. APX → success (record time). No APX → remove the cable, wait for Wi-Fi; if Linux returns, the
   trigger failed; if it does not, treat as unknown and power-cycle.

## U-Boot UMS host-to-device audit

- Board tree: `usb@7d000000 { status = "okay"; dr_mode = "otg"; nvidia,vbus-gpio = <&gpio
  TEGRA_GPIO(DD, 6) GPIO_ACTIVE_HIGH>; }` (`u-boot/arch/arm/dts/tegra30-microsoft-surface-rt.dts:969-973`).
- Menu entry: `usb start && ums 0 mmc 0` (`u-boot/board/microsoft/surface-rt/surface-rt.env:7`).
- `drivers/usb/host/ehci-tegra.c:282-307` `set_up_vbus()`:
  - host mode on an OTG port with `VBUS_VLD_STS` set → prints "VBUS input active; not enabling as
    host" and returns **without touching the GPIO**;
  - otherwise host → drives the GPIO to `init == USB_INIT_HOST`;
  - device mode → drives the GPIO **low** (via `usb-uclass.c` → `set_up_vbus(USB_INIT_DEVICE)`).
- Conclusion: U-Boot attempts a real interlock and disables Surface VBUS for the gadget, but (i) the
  interlock's input (PHY VBUS sensor) is unverified on this unit, (ii) the early return does not clear
  a previously asserted switch, and (iii) no measurement exists. Historical UMS sessions are
  empirical, not proof.

## Not proven

- VBUS at the port at any moment (no measurement).
- Whether the boot ROM enumerates APX when VBUS was absent at reset.
- Whether the UEFI firmware binds USB1 or asserts VBUS.
- Whether the PHY VBUS sensor is wired (U-Boot interlock correctness).
- The cable's actual wiring beyond "A-to-A".
