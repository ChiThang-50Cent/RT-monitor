# SF-004 — final E2 internal-EFI release (built offline, not installed)

Supersedes the SF-003 record. Built after the SF-003 review fixes; the release ID is content-addressed,
so a source change produces a new bundle.

## Identity

| Field | Value |
| --- | --- |
| Release ID | `e234459872e96dca6880050a` |
| Bundle path | `~/surface-releases/internal-efi-sf004/e234459872e96dca6880050a` |
| Bundle bytes | 14 253 173 |
| `manifest.json` sha256 | `e295fafed29abbceca5d635a7006472b02d8d23690c74bc227179362c2b8822e` |
| Frozen base | `6258b2a5368a`, sha256 `48e1fb2c68aade6b2ae28faa14482ed332f67bcd27a2a3dc27449d3eae13516f` (unchanged) |
| Format | `surface-internal-efi-v1`, one checked extension over the frozen base |

## Payload hashes (`SHA256SUMS`)

```
2a780251a8ac5880c6af9e4c46f5bf48e3cde1fe8a4ceddd0b842ca186ac4102  extension.squashfs
a726f4d690742eb6a421e0f1dbbbd08610cde5a5ad3b3bb2a2e46913813a5cee  initramfs
975f32697ddbb919c4022372c24ae60f1c6b31b2f878cbc323276bb3b255120c  release.conf
4b82808dc0a9df43700545677784a35925c02fe1cc29e3ad10d901c7f122ef01  tegra30-microsoft-surface-rt-efi.dtb
e6d4ed30a026743b26e61bb65f9b6555bac1c9d1b5c027ee999d5c53deefb1bf  zImage
```

All 15 manifest entries were re-hashed from disk after the build: no mismatch.

## Extension contents that matter

| Path | Mode / owner | Size | Purpose |
| --- | --- | --- | --- |
| `usr/sbin/surface-reboot-rcm` | 0755 root:root | 13 178 | hardened RESTART2 helper (flock on the boot-created file, mountinfo, fail-closed `/proc`, no efivarfs/pstore) |
| `etc/doas.conf` | 0400 root:root | 177 | adds `... cmd /usr/sbin/surface-reboot-rcm args` |
| `etc/init.d/surface-lock` | 0755 root:root | 600 | creates `/run/surface-reboot.lock` root:root 0644 at boot (truncate in place, never unlink) |
| `etc/runlevels/boot/surface-lock` | symlink | — | `/etc/init.d/surface-lock`, ordered before sshd |
| `home/user/surface_admission.py` | 0644 uids 10000 | 3 916 | shared lease API, fail-closed |
| `home/user/display_receiver.py` | 0755 uids 10000 | 14 614 | import-time lifetime lease |

No `lib/modules`, no whiteouts, no special files. Every embedded file was compared byte-for-byte with
the repository source after the build: all match.

## Change set relative to the installed `406ba…`

A new `appliance/e23445…/` namespace (6 files), a rewritten `startup.nsh`,
`surface-appliance-internal.id`, and the new extension. `EFI/**`, the frozen base, Nura files,
extlinux and p2 are untouched. The previously built bundles are untouched (15/15 hashes still match).

## Space

Installer demand: **36 966 400 B ≈ 35.25 MiB** at 4 KiB clusters, **37 117 952 B ≈ 35.40 MiB** at
8 KiB, including the installer's 15 MiB reserve. Last recorded p1 free space: 110 144 KiB. The
installer recomputes and refuses if it does not fit.

## Install and rollback (inside the physical session, after approval)

```sh
BUNDLE="$HOME/surface-releases/internal-efi-sf004/e234459872e96dca6880050a"
BACKUP="$PWD/nura/coldboot/internal-efi-backup-$(date +%Y%m%d-%H%M%S)"
python3 appliance/install/internal-efi-pc.py inspect --bundle "$BUNDLE"   # UMS target, UUID 17C0-8631
python3 appliance/install/internal-efi-pc.py install --bundle "$BUNDLE" --backup "$BACKUP"
# rollback:
python3 appliance/install/internal-efi-pc.py restore --backup "$BACKUP"
```

## Regression and validation state

- Host suite: **110 tests OK** (lock lease/concurrency, verify-boot target, efivarfs/pstore refusal,
  helper flow, admission, receiver guard placement).
- Offline: builder `load_bundle()`, 15/15 payload hashes, embedded-vs-source hash comparison.
- Not run: `inspect`/install preflight (needs UMS), any boot, any hardware check.
- Independent verification: CONFIRMED the final source and bundle — 15/15 hashes, the five key embedded
  files byte-identical to the repo, modes/owners, no `lib/modules`, and the fixed service/helper
  behaviour. (An earlier pass on the superseded build found the service inode replacement and the
  helper creation; both are fixed here.)
