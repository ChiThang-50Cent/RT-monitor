# SF-003 — E2 internal-EFI release (built offline, not installed)

Status: built and validated offline; **not installed**. Installation needs owner approval and the
physical session in `hardware-session.md`.

## Identity

| Field | Value |
| --- | --- |
| Release ID | `3ebafb05ec29945c1ca55b23` |
| Bundle path | `~/surface-releases/internal-efi-sf003/3ebafb05ec29945c1ca55b23` |
| Bundle bytes | 14 249 076 (14 MiB) |
| `manifest.json` sha256 | `81a8385bbd56fd0b9e9d30f592845f007de37719247fa0aa7ede8002a9562ca8` |
| Frozen base | `6258b2a5368a`, sha256 `48e1fb2c68aade6b2ae28faa14482ed332f67bcd27a2a3dc27449d3eae13516f`, 175 341 568 B (unchanged) |
| Format | `surface-internal-efi-v1` (one checked extension over the frozen base) |

## Payload hashes (`SHA256SUMS` in the namespace directory)

```
d011b0baf45ff0b07121c427df32ef2ef322bbb11309fd72ba7e4eb19f3dc484  extension.squashfs
f62d884f0ce1bc9edaa8814309ac82a33913ace8b4ef9da91752791fc5fd9932  initramfs
c80577d2a3f39c9b3281dbb827e92917f8a825d8c58dcf015883e27e2e926693  release.conf
4b82808dc0a9df43700545677784a35925c02fe1cc29e3ad10d901c7f122ef01  tegra30-microsoft-surface-rt-efi.dtb
e6d4ed30a026743b26e61bb65f9b6555bac1c9d1b5c027ee999d5c53deefb1bf  zImage
```

All 15 manifest entries were re-hashed from disk after the build: **no mismatch**.

## What the extension contains that matters

| Path | Mode / owner | Purpose |
| --- | --- | --- |
| `usr/sbin/surface-reboot-rcm` | 0755 root:root, 12 821 B | hardened RESTART2 helper |
| `etc/doas.conf` | 0400 root:root, 177 B | adds `permit nopass user as root cmd /usr/sbin/surface-reboot-rcm args` |
| `home/user/surface_admission.py` | 0644 uids 10000, 2 573 B | maintenance-lock guard |
| `home/user/display_receiver.py` | 0755 uids 10000, 14 423 B | import-time guard, before `import gi` and `--cursor-channel` |

The extension contains **no** `lib/modules` (the builder refuses it), no whiteouts, and no special
files. Everything else is the existing appliance overlay (services, sshd config, identity wiring).

## Change set relative to the currently installed bundle (`406ba1402f888dcd70fff83c`)

| Target | Change |
| --- | --- |
| `appliance/3ebafb…/*` (6 files) | new release namespace (zImage, initramfs, DTB, extension, descriptor, SHA256SUMS) |
| `startup.nsh` | rewritten for the new namespace and `appliance.release=3ebafb…` |
| `surface-appliance-internal.id` | new release ID |
| `EFI/**` (BCD, bootmgfw, shell, shim, fonts) | **unchanged** (shared payload hashes identical) |
| Frozen base, Nura files, extlinux, p2 | **untouched** |

No file outside `appliance/`, `EFI/`, `startup.nsh` and `surface-appliance-internal.id` is written by
the installer.

## Space

Installer `capacity()` demand (cluster-rounded sizes + largest rounded + directory/inode allowance +
15 MiB reserve): **36 962 304 B ≈ 35.25 MiB** at 4 KiB clusters, **37 109 760 B ≈ 35.39 MiB** at
8 KiB clusters. The last recorded free space on p1 was 110 144 KiB; the installer recomputes and
refuses if it does not fit. The new release coexists with the previous one; nothing is deleted.

## Install (owner-approved, inside the physical session)

```sh
BUNDLE="$HOME/surface-releases/internal-efi-sf003/3ebafb05ec29945c1ca55b23"
BACKUP="$PWD/nura/coldboot/internal-efi-backup-$(date +%Y%m%d-%H%M%S)"
python3 appliance/install/internal-efi-pc.py inspect --bundle "$BUNDLE"   # target mounted over UMS
python3 appliance/install/internal-efi-pc.py install --bundle "$BUNDLE" --backup "$BACKUP"
```

`inspect` must identify the USB-exposed FAT partition with UUID `17C0-8631` and verify the frozen
base. `install` writes a verified host-side receipt before replacing any file.

## Rollback

```sh
python3 appliance/install/internal-efi-pc.py restore --backup "$BACKUP"
```

The backup contains the replaced files and their original absences. Restore refuses unknown changes.
The previous bundle (`406ba…`) and the frozen base remain on disk and are verified unchanged, so a
rollback can also reinstall the old bundle with the same tool.

## Preservation evidence (checked after the build)

- Frozen base sha256 still `48e1fb2c…` — unchanged.
- `~/surface-releases/internal-efi/406ba1402f888dcd70fff83c`: all 15 manifest hashes still match.
- The build wrote only under `~/surface-releases/internal-efi-sf003/`; the existing `internal-efi/`
  bundles are untouched.
- The retained EFI source package (`nura/coldboot/nv-efi-kernel-probe`) was read, not modified.

## Validation limits

- The builder itself runs `load_bundle()` (manifest schema, paths, hashes) and the offline re-hash
  above passed.
- `internal-efi-pc.py inspect` cannot run offline: it needs the target mounted over USB UMS and fails
  with `expected exactly one internal UUID on USB UMS`. The on-device preflight (Nura layout, base
  hash, free space, staging-file absence) therefore still has to run in the physical session.
- Nothing has booted this bundle.
- The bundle was rebuilt after the independent verification of the first build found defects in the
  helper lock and the receiver guard; this is the fixed build. Its payload hashes were re-checked by
  LOCAL_AGENT (15/15) and every embedded helper/admission/receiver/doas file now hashes identically to
the repository source (verified after the final build).
