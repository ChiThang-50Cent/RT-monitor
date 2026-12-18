# SF-006 — final E2 internal-EFI release (built offline, not installed)

Supersedes SF-005 `916aa30c…`: the live baseline showed Alpine's `sysfs` mounts **pstore rw**, which the
reboot helper refuses as persistent storage. This release overrides `/etc/init.d/sysfs` without the
pstore block, so the helper's policy and the runtime agree.

## Identity

| Field | Value |
| --- | --- |
| Release ID | `018f3ed928e1ace29859ce3a` |
| Bundle | `~/surface-releases/internal-efi-sf006/018f3ed928e1ace29859ce3a` |
| Bundle bytes | 14 253 169 |
| `manifest.json` sha256 | `7b9f60d62aaee14eec82f7f0392e044b4efdcca53ab42ecebbc0a86c765b6e6b` |
| Frozen base | `6258b2a5368a`, sha256 `48e1fb2c…` (unchanged) |

## Payload hashes

```
730307410d2e05084c95b2b895f1ada474caddb355f38bdbedc34490823b5d2b  extension.squashfs
d20e1e78580c89feeb9511c046d638898ea32a6e84454cb4cb483464d661c1e0  initramfs
01a4e1b0001f69879e7061f0477698da814c94d86bb13a16a0ff75fa2bb348f1  release.conf
4b82808dc0a9df43700545677784a35925c02fe1cc29e3ad10d901c7f122ef01  tegra30-microsoft-surface-rt-efi.dtb
e6d4ed30a026743b26e61bb65f9b6555bac1c9d1b5c027ee999d5c53deefb1bf  zImage
```

All 15 manifest entries match.

## What changed since SF-005

- New `etc/init.d/sysfs` (0755 root:root, 3 876 B): Alpine's script with the
  `mount -t pstore` block removed. It keeps sysfs, securityfs, debugfs, tracefs, configfs, fusectl,
  efivarfs and bpf handling byte-identical.
- Everything else unchanged: helper 13 559 B, admission 5 473 B, receiver 14 614 B, boot-select 1 960 B,
  `surface-lock` 600 B, doas 0400 177 B.

## Why

Observed live on `406ba…` at 2026-11-30 21:10: `/proc/mounts` contains
`none /sys/fs/pstore pstore rw,nosuid,nodev,noexec,relatime 0 0`, mounted by Alpine's
`/etc/init.d/sysfs`. The helper treats any writable non-volatile fstype without a block backing as
"unknown backing" and refuses the transition, so the old image could never pass its own mount check.
`pstore` can carry crash state across a reset and is not used by the appliance.

## Validation

- Host suite: **119 tests OK** (3 new: sysfs override present, pstore mount absent, other misc
  filesystems preserved).
- 15/15 payload hashes; every embedded file byte-identical to the repo; modes/owners confirmed.
- Not run: install, boot, hardware transition, USB measurement.
