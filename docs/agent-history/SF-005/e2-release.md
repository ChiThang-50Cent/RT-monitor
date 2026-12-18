> **Superseded 2026-11-30 by SF-006 `018f3ed9…`** (pstore mount fix). Kept for history.

# SF-005 — final E2 internal-EFI release (built offline, not installed)

Supersedes the SF-004 record. Content-addressed: any source change yields a new ID.

## Identity

| Field | Value |
| --- | --- |
| Release ID | `916aa30c239ad1a34c3a4422` |
| Bundle | `~/surface-releases/internal-efi-sf005/916aa30c239ad1a34c3a4422` |
| Bundle bytes | 14 253 172 |
| `manifest.json` sha256 | `919bcbf844867fb72d120bae3e7a7a815b07cdb5679ff095fb7df08a74be0536` |
| Frozen base | `6258b2a5368a`, sha256 `48e1fb2c68aade6b2ae28faa14482ed332f67bcd27a2a3dc27449d3eae13516f` (unchanged) |

## Payload hashes

```
a10933fa6176d2c98d7ff677a8291ed036a39a514ed2b07e571ab8b4f8259fa0  extension.squashfs
3253695118ce77c6ba49365beb7f49de8d24e88d1e804da9d07358eac8ed14ad  initramfs
325fd2d2393a497d82e543a509575104c0607a5ac75b10b82fefd78175d3393d  release.conf
4b82808dc0a9df43700545677784a35925c02fe1cc29e3ad10d901c7f122ef01  tegra30-microsoft-surface-rt-efi.dtb
e6d4ed30a026743b26e61bb65f9b6555bac1c9d1b5c027ee999d5c53deefb1bf  zImage
```

All 15 manifest entries re-hashed from disk: no mismatch.

## Extension contents that matter

| Path | Mode / owner | Size | Purpose |
| --- | --- | --- | --- |
| `usr/sbin/surface-reboot-rcm` | 0755 root:root | 13 559 | flock on the boot-created lock, root-owned regular check, mountinfo, fail-closed `/proc`, no efivarfs/pstore |
| `usr/sbin/surface-boot-select` | 0755 root:root | 1 960 | boot-entry write under the same exclusive lock |
| `etc/surface-lock` init | 0755 root:root | 600 | creates `/run/surface-reboot.lock` root:root 0644 (truncate in place) |
| `etc/runlevels/boot/surface-lock` | symlink | — | before sshd |
| `etc/doas.conf` | 0400 root:root | 177 | adds the zero-argument helper rule |
| `home/user/surface_admission.py` | 0644 uids 10000 | 5 473 | appliance-scoped lifetime shared lease, safe diagnostics |
| `home/user/display_receiver.py` | 0755 uids 10000 | 14 614 | import-time lease |

No `lib/modules`, no whiteouts, no special files. Every embedded file was compared byte-for-byte with
the repository source after the build: all match.

## Space and rollback

Installer demand ≈ 36 966 400 B (35.25 MiB) at 4 KiB / 37 117 952 B (35.40 MiB) at 8 KiB including the
15 MiB reserve. Rollback: `internal-efi-pc.py restore --backup <dir>` from the receipt; the previous
bundle and frozen base remain on disk and unchanged.

## Validation

- Host suite: **116 tests OK**.
- Builder `load_bundle()`, 15/15 payload hashes, embedded-vs-source hashes, modes/owners.
- Not run: `inspect`/install preflight, any boot, any hardware check, any VBUS measurement.
