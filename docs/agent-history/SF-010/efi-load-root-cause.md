# SF-010 — EFI image-load path: targeted root-cause pass (read-only)

Follow-up to `boot-root-cause.md`. No device change, no reboot, no EFI write. Synthetic emulation is
labelled `SYNTHETIC`; the 147 s interval remains `VERIFIED_HOST`/`VERIFIED_HARDWARE`.

## What was reused

- `nura/coldboot/decisions.tsv` (Oct 24–25 LoadImage/NvImageVerificationDxe rows)
- `nura/coldboot/nv-efi-kernel-probe/native-oem.json` (OEM verifier emulation)
- `nura/coldboot/nv-efi-kernel-probe/manifest.json` (exact kernel `e6d4ed30…`, 7,649,400 B)
- `nura/coldboot/efi-load-request-probe/manifest.json` + `native-smoke.json` (probe `bdbee2e3…`)
- `nura/coldboot/security-bootstrap-work/probe_nv_efi_package.py` (Unicorn harness, OEM PE
  `b1354146…` from firmware `aa5fd251…`)

## Production load path (VERIFIED_SOURCE + prior physical observations)

```
shell.efi (afa15699...) startup.nsh line 12
  -> gBS->LoadImage(\zImage, 7,649,400 B)
     -> firmware CoreLoadImage (retained core RVA 0x2ac8; call site 0x29ac)
        -> NvImageVerificationDxe (OEM PE, provider f6b52ac6-..., protocol dfcdd104-...)
           entry RVA 0x1554; hash-update site 0x65fdc; digest compare 0x17c4
        -> status 0x8000001A for the production kernel
  -> BootShim probe bdbee2e3 hook (hook RVA 0x205c, original call 0x20a0, error path 0x20c2)
     -> [Hook] Orig LoadImage returned %r
     -> [Hook] Falling back to ManualLoad
        -> ReadFileFromVolume(zImage) + PeCoff load/relocate
     -> kernel entry
```

The verifier **rejects** the production kernel; the chain boots only because the probe's ManualLoad
fallback bypasses the verifier. The published shim propagates the error and does not fall back
(decisions row 64); the installed probe is the fallback build.

## Synthetic measurement (SYNTHETIC — not hardware timing)

Instrumented the existing Unicorn harness (`/tmp/sf010_emulate.py`, 5-minute cap) on the exact production
kernel at buffer `0x06000000`:

| Metric | Value |
| --- | --- |
| Hash updates | **6** (offsets 0/156/224/4096/7647232/7647744; total **7,647,739 B**) |
| Digest compare | computed `4f7b…`, embedded `b4bc…`, **equal false** |
| Status | **0x8000001A** (security violation) |
| Basic blocks | 4,302,527 |
| Executed code bytes | 2,116,063,556 (≈705 M instructions at 3 B/instr) |
| A9 estimate | ≈0.8 s at 1.3 GHz/IPC 1.5; ≈2–4 s with IPC 0.5–0.8 |
| `Stall`/timer calls inside the verifier | **none observed** (the routine returned without a firmware wait) |

**Conclusion (SYNTHETIC):** one verifier pass is a few seconds at most on the A9, not 147 s. The 147 s is
**not explained by the hash computation itself**; it lies in the firmware CoreLoadImage wrapper
(retry/failure path or file read) or in the probe's ManualLoad read. The verifier rejects the image, so
the fallback is always taken on this release.

Two boots with the identical 7.6 MB image cannot distinguish a fixed timeout from a size-dependent
loader operation. The verifier's size-dependent work is bounded above; the remaining choices are a
**fixed firmware failure/retry timeout** or a **size-dependent storage/read path**. The `[Hook]` gap and
the panel's second-logo/restart observation separate them.

## Candidate remaining costs (ranked)

| Rank | Cost | Location | Status |
| --- | --- | --- | --- |
| 1 | Firmware CoreLoadImage failure/read path (before returning 0x8000001A) | firmware core RVA 0x2ac8, verifier call site 0x29ac; retry/wait not yet disassembled | **unknown**; the probe's `LoadImage called`→`Orig LoadImage returned` gap measures it |
| 2 | Probe ManualLoad file read | `ReadFileFromVolume` in the shim/probe `FileOps.c`; `FileSize2` is passed to `File->Read` **uninitialized** (upstream source) | potential code defect; the probe's `ManualLoad` gap measures it |
| 3 | Shell startup + 5 s startup.nsh delay | `shell.efi`, upstream README | bounded ~5–15 s |
| 4 | Kernel stub/XZ decompress | `zImage` | ~2–5 s |
| 5 | Verifier single pass | RVA 0x1554 | ~1–4 s (SYNTHETIC) |
| 6 | initramfs/OpenRC/receiver | `appliance/initramfs/init` | ~21 s (measured separately) |

The upstream `ReadFileFromVolume` bug (`UINTN FileSize2;` never initialized before `File->Read(File,
&FileSize2, Buffer)`) is a concrete defect in the manual-load path; whether the installed probe inherited
it is not proven. It would corrupt or slow the read, not the verifier.

## Historical link events are distinct sessions (VERIFIED_HOST)

- Last successful receiver batch before the 2026-11-28 08:54:18 link-down: **2026-11-24 23:36:39**
  (three days earlier). The 08:54:33 link-up is a new power-on/boot, not a link flap.
- The 2026-11-30 20:35:27 link-up is a separate session (current boot, uptime/btime match).
- Host boot 0 spans both; the Surface sessions are distinct. The fixed ≈147 s repeat is across two
  independent boots.

## Fix strategy

- **Do not** replace the BootShim or remove the shell. The verifier is doing its job; the production
  kernel simply does not satisfy its digest arithmetic (a pre-existing property of the signed image).
- If the `LoadImage called`→`Orig LoadImage returned` gap is the 147 s, the minimal lever is to make the
  **image** satisfy the OEM verifier (a correctly packaged/signed kernel), not to bypass the verifier.
  The emulator can test candidate layouts offline; the current embedded/standard digest differs by the
  OEM certificate-padding arithmetic, so this is not yet demonstrated to be achievable.
- If the `Orig LoadImage returned`→`ManualLoad returned` gap is the 147 s, the minimal fix is the
  one-line `FileSize2 = BufferSize;` initialization in the manual read (requires rebuilding the probe;
  EFI-asset change, separate approval).
- If the gap is a fixed firmware retry/timeout, no security-preserving image change will remove it; the
  only lever is the loader path, which is not approved.

## The one focused observation still needed

The production probe already prints every boundary. A **phone video of one unchanged cold boot**, panel
and clock in frame, lets us time:

```
[Hook] LoadImage called        (t0)
[Hook] Orig LoadImage returned (t1)   -> firmware CoreLoadImage/verifier/failure path
[Hook] Falling back to ManualLoad
[Hook] ManualLoad returned     (t2)   -> file read + PeCoff relocate
[Hook] -> calling entry        (t3)
```

- `t1−t0` ≈ 147 s → firmware LoadImage path (image read/verify/retry); the verifier hash itself is
  excluded by the SYNTHETIC bound unless it is called ~100×.
- `t2−t1` ≈ 147 s → ManualLoad read (the `FileSize2` bug is the first suspect).
- A second logo/restart before t0 → firmware boot retry, not image loading.

This is the smallest possible experiment: no software change, one reboot, normal power-cycle recovery.
Owner approval required for the reboot/display interruption.

## Not done

No firmware disassembly of CoreLoadImage retry code yet; no UEFI runtime; no `/var/log/dmesg` (0640
root); no device writes. The 147 s split remains unobserved on the panel.
