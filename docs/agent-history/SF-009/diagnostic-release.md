# SF-009 — diagnostic boot-trace candidate (offline, not deployed)

Built strictly from the installed `406ba1402f888dcd70fff83c`; no E2 change, no kernel rebuild, no EFI
asset change, no device write.

## Identity

| Field | Value |
| --- | --- |
| Release | `15ee7e9b9f2cec2f5e5e0a58` |
| Bundle | `~/surface-releases/boot-diag-sf009/15ee7e9b9f2cec2f5e5e0a58` |
| extension / initramfs / descriptor | `95634434…` / `a7dbfc0f…` / `9c78ee6f…` |
| zImage / DTB / EFI assets | unchanged (`e6d4ed30…`, `4b82808d…`, same EFI hashes) |
| manifest | 15 files, `load_bundle` accepted, `sha256sum -c` 5/5 |

## Production-preserving initramfs init (verified)

The diagnostic `/init` is the **production script plus 48 added marker lines**; a semantic diff against
`appliance/initramfs/init` (identical to the 406ba production init) shows **0 removed or changed lines**:

```sh
diff appliance/initramfs/init <candidate-init>   # only '+' lines
```

The production mount-move block is intact (it had been removed in the previous candidate):

```sh
for lower in $(echo "$LOWERS" | tr ':' ' '); do
    mkdir -p "/sysroot$lower"
    mount --move "$lower" "/sysroot$lower" || rescue_shell "Failed to retain $lower"
done
mkdir -p /sysroot/overlay_tmpfs
mount --move /overlay_tmpfs /sysroot/overlay_tmpfs || rescue_shell "Failed to retain RAM overlay"
```

Markers added: `initramfs`, `modules`, `uuid` (+found), `boot_mount`, `release_parse`, `descriptor`,
`base_sha`, `extension_sha`, `base_mount`, `extension_mount` (full-image: `rootfs_sha`/`rootfs_mount`),
`tmpfs`, `overlay`, `media_move`, `mount_moves`, `initramfs_final` (before `/dev` unmount). No `/dev/mem`,
no TMR read, no experimental timer code.

## Userspace

One-shot sysinit service `surface-boot-mark` writes `userspace_start` and exits — **no polling sampler**.
Service timing is measured host-side and in the parser: `/proc/<pid>/stat` starttime / HZ=100
(kernel clock) vs protocol readiness (pinned SSH auth, `xset q`, sender's first validated ACK), so
dependency wait (userspace_start→process start) and start→ready are separate. No socket-existence or
TCP-port heuristics are used as readiness.

## Trace validation (fail closed)

`lab/boot-timeline.py` reports `validation.run_valid` only when all hold:

- harness and collector boot ids present and equal; harness `valid`;
- expected release present (CLI or harness) and collector release equal;
- all required markers present (extension branch or full-image branch);
- display evidence present (first validated ACK and Xorg readiness);
- journal records filtered by `_BOOT_ID` and run bounds (press → +2 h).

Any missing item yields a non-zero-exit measurement with `validation.reasons`.

## Sender ACK

`surface-gud/display_sender.py` logs `first validated ACK: seq=<n>` once per connection; the 100-frame
aggregate is no longer relabelled. Harness and tests consume the new line.

## Tests

**168 host tests OK**, including fail-closed parser tests, journal `_BOOT_ID` filtering, sender first-ACK
behavior, record/CRC/wrap tests, and the production-init diff check.

## Rollback (receipt-based)

`restore --backup "$BACKUP"` directly (no `inspect` prerequisite); whole-disk UMS unmount check; unplug the
A-A cable only after UMS exits. See `deployment-plan.md`.

## EFI

Separate research only: timer/pin facts, toolchain findings, real-boundary record library; no build, no
execution, not in this candidate. See `efi-observability.md`.
