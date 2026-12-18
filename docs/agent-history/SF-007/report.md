> **Archived 2026-11-30.** SF-007 handoff (boot investigation). SF-008 is active in
> `/AI-HANDOFF.md`; the measurement is prepared and awaiting one owner session.

# AI-HANDOFF

**Task:** SF-007 — Boot Performance Investigation (read-only, no implementation)
**Status:** `REVIEW_REQUIRED`
**Next actor:** CHATGPT (review direction) → OWNER (approve measurement reboots) → LOCAL_AGENT
**Date:** 2026-11-30T21:46–22:05, Asia/Saigon · **Author:** LOCAL_AGENT
**Hardware state:** powered on and displaying; USB host mode via a USB Ethernet adapter (`eth0
10.42.0.2/24`), Wi-Fi `mlan0 192.168.1.165`; display session continuous at ~30 fps.
**Device mutations in SF-007:** none. No reboot, deploy, service change or file write on the device.
**Frozen by owner:** the autonomous USB and E2 tracks. E2 `018f3ed9…` is built but not installed; the
U-Boot candidate is not deployed; electrical work is unchanged. Nothing below implements an optimization.

---

## 1. The measured boot (VERIFIED_HARDWARE)

Full analysis: `docs/agent-history/SF-007/boot-chain.md`.

Chain: UEFI → `BOOTARM.EFI` (bootmgfw) → BCD (one entry, timeout 0) → `bootshim-test.efi` → `shell.efi`
→ `startup.nsh` → namespaced zImage/initramfs/DTB → initramfs (hash + squashfs + overlay) → OpenRC.

Host-anchored kernel entry for this boot: **20:37:53.9** (±0.1 s). The device RTC is wrong (2013), so
`btime` is unusable; uptime + host clock is the only trustworthy anchor.

| Stage | t (kernel entry = 0) |
| --- | --- |
| udevd (first OpenRC process) | 11.07 s |
| eth0 reachable | ≤ 12.1 s |
| sshd listening | 15.47 s |
| Xorg started / socket | 15.57 s / 16.63 s |
| receiver started | 18.42 s |
| first visible frame | ~21.2 s (INFERRED from the first 100-frame batch) |
| **pre-kernel (firmware + EFI)** | **owner-reported >5 min for `4864cffb…`, unattributed** |

Derived: kernel+init ~2–3 s · initramfs ~5–7 s (dominated by the **167.2 MiB base SHA-256**) · OpenRC to
sshd 4.4 s · sshd→receiver 2.95 s (sender retries every ~8 s) · receiver→frame ~2.8 s.

## 2. Where the five minutes are not

BCD inspection (`hivexsh`): one entry, default = that entry, timeout bytes all zero → no boot-menu wait.
bootmgfw + BootShim + shell total < 3 MB. The shell has a startup.nsh countdown (seconds, not minutes).
So the pre-kernel time must be either the **Surface UEFI firmware itself**, an unattributed EFI-stage scan,
or a cold-only hardware initialization. Measuring it is opportunity #1; the 21 s Linux side cannot fix a
4.5+ min unknown.

## 3. Ranked opportunities (no implementation)

| # | Opportunity | Est. gain | Complexity | Key constraint |
| --- | --- | --- | --- | --- |
| 1 | Instrument and attribute the pre-kernel phase (host anchor, panel video, initramfs markers) | up to minutes, unknown | low | needs owner-approved reboots |
| 2 | Warm reboot via **kexec** (`CONFIG_KEXEC=y`; skip firmware/EFI) | >5 min → ~21 s (meets <30 s) | high | Tegra 3 kexec quirks, no `kexec` tool, fallback required |
| 3 | Skip the EFI shell (BootShim loads zImage directly; `-delay 0`) | 5–15 s if that stage is slow | medium | signed/retained EFI assets, UMS recovery |
| 4 | Cut the 167 MiB base hash (parallel SHA, leaner base, or verify-once attestation) | 3–6 s | medium–high | integrity gate is the recovery safety |
| 5 | Initramfs simplifications (module set, UUID wait, `quiet`) | 0.5–2 s | low | keep rescue shell + hash gate |
| 6 | Userspace ordering (sshd early, defer Wi-Fi) | 1–3 s | medium | Wi-Fi fallback must remain |
| 7 | Host reconnect cadence (8 s → 0.5–1 s) | 1–7 s of display latency | low (host) | none |
| 8 | Pre-seed GStreamer registry, drop/parallelise `surface-warmup` | 1–2 s | medium | image size |
| 9 | Kernel compression/console (XZ → LZ4/LZO, `quiet`) | 0.3–1 s | low | p1 free space 57.7 MiB |

## 4. Targets vs reality

- **Cold < 60 s** requires firmware+EFI ≤ ~38 s; the only estimate is >5 min and unattributed. Unproven,
  possibly unattainable with the stock UEFI path until measured.
- **Warm < 30 s**: the Linux side is already ~21 s; kexec is the only plausible route, because a normal
  reboot repeats firmware/EFI.
- Warm reboot currently has **no privileged user path** (doas allows `poweroff`; the E2 helper goes to
  APX, not Linux). Measuring warm boots needs a bounded helper or the kexec work first.

## 5. Recommendation

1. **Measure before optimizing**: 3 cold boots with a host-clock anchor and a 60 fps panel video. This
   decides whether the target is an EFI/firmware problem (opportunities 2–3), a Linux-side problem
   (4–6), or a hardware limit.
2. If pre-kernel dominates and the firmware is the cost, **kexec** becomes the warm-reboot answer, and the
   cold target depends on what the firmware allows.
3. Only then touch the hash path (4) or userspace (6) — together they are ~8–10 s, i.e. meaningful only
   once the pre-kernel phase is known.

## 6. What was not done

- No reboot, no install, no service change, no optimization implemented.
- No firmware measurement (needs a reboot), no kexec test, no hash benchmark (avoided interrupting the
  live display), no BCD/EFI modification.
- USB/E2 work frozen per owner instruction.

## 7. Evidence index

| Artifact | Path |
| --- | --- |
| Boot chain, timeline, ranking | `docs/agent-history/SF-007/boot-chain.md` |
| Live baseline (SF-006) | `docs/agent-history/SF-006/live-baseline-2026-11-30.md` |
| Session/runbook history | `docs/agent-history/SF-004/hardware-session.md` |
| Boot artifacts inspected | `surface-releases/internal-efi-sf006/018f3ed9…/payload/{EFI,startup.nsh}` |
| Kernel config | `surface-kernel.config` |

## 8. Change log

- 2026-11-30T21:46–22:05 · LOCAL_AGENT · SF-007: traced the full chain, anchored the current boot to the
  host clock, extracted per-stage process times, inspected the BCD/bootmgfw/BootShim/shell, measured the
  sender reconnect cadence, reviewed kernel compression/kexec/crypto config, and ranked nine
  optimization opportunities with estimates and recovery constraints. Read-only; no device change.
