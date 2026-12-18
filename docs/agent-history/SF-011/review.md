# SF-011 — Repository review (read-only)

Date: 2026-12-18 · Author: LOCAL_AGENT · HEAD `e9a4847b917d677f7583e0e567a7092f9c61773d`, tree dirty (see `git status`).
Scope: whole working tree except ignored vendor/backup trees. No device, network, build, or service command run.
Host tests: `python3 -m unittest discover -s tests` → 168 tests OK (VERIFIED_HOST). `tests/check_*.py` are not unit tests and were NOT RUN.

All findings are VERIFIED_SOURCE unless marked otherwise.

## HIGH

1. **`surface-boot-select` argument injection** — `appliance/overlay/etc/doas.conf:1` has no `args` clause, so `user` may pass any argument. `appliance/overlay/usr/sbin/surface-boot-select:22,24,37,50` interpolates `$1` into `grep -qx "LABEL $label"` (regex) and `sed "s/^DEFAULT .*/DEFAULT $label/"` (sed program). `surface-boot-select '.*'` passes the label check whenever Nura is default and persists `DEFAULT appliance-.*` on p1. Using BRE `\|` plus an embedded newline can append sed commands such as `w /media/boot/<file>` (subagent trace; INFERRED for busybox/musl regex, not executed on Alpine). Fix: allowlist `^[0-9a-f]{12,24}$` / `nura` / `--list`, compare with `grep -Fx`, and build the new line without sed interpolation.
2. **First install skips SSH identity when Wi-Fi is provisioned first** — `docs/install.md:309-312` creates `$BOOT/appliance/identity` before installation; `appliance/install/surface-install.sh:43` captures host keys and `authorized_keys` only `if [ ! -d "$ident" ]`. Following the documented order leaves the appliance without its pinned host key and authorized key. Fix: check individual identity files, not directory existence.

## MEDIUM

3. **Boot selection now fails during normal streaming; docs not updated** — the receiver holds `LOCK_SH` on `/run/surface-reboot.lock` for its lifetime (`surface-gud/display_receiver.py:20-26`), and `surface-boot-select:35` requires `flock -n` exclusive. `docs/operate.md:124-129` still says to run it "while the appliance runs" without stopping the host sender.
4. **Unapproved privilege is in the default overlay** — `appliance/overlay/etc/doas.conf:3` adds `surface-reboot-rcm`. SF-002/SF-003 record this E2 rule as awaiting owner approval, but any `appliance/build.sh` from this tree now ships it. `AGENTS.md:194` still says "exactly two root paths".
5. **Half-finished working tree** — tracked `display_receiver.py` changes import the untracked `surface_admission.py`; committing tracked changes alone breaks receiver startup. `surface-gud/README.md:107-112` deployment `scp` omits `surface_admission.py` (`docs/install.md` was updated).
6. **Backlight restore value is lost on `surface-idle` restart** — `Backlight.saved` is memory-only (`appliance/overlay/usr/libexec/surface-idle:256-282`). Restarting after a manual screen-off reads brightness 0, so `set(True)` raises "original positive panel brightness is unknown"; `respawn_max=0` lets the daemon crash-loop on every wake attempt. Panel stays dark until reboot (hardware behaviour of `actual_brightness` UNVERIFIED).
7. **Full rootfs builds are not reproducible** — `appliance/build-rootfs.sh:51` installs unpinned edge build tools; `:104` runs `mksquashfs` without `-mkfs-time/-all-time`; `:77` tars the overlay including working-tree `__pycache__/` (currently `usr/sbin/__pycache__`, `usr/libexec/__pycache__`, `home/user/__pycache__`, created by tests). Release IDs change for identical inputs; host `.pyc` files ship in the image. `build-internal-efi.py` already excludes caches and fixes timestamps.
8. **`startup.nsh` is not bound to the release identity** — `appliance/install/internal-efi-pc.py:126-144` only checks that `manifest['cmdline']` appears somewhere in the script; its hash is outside `identity`. Integrity gap, not an authentication claim.
9. **SF-009 boot-diagnostic markers are wrong** — `lab/boot-diag/init.d/surface-boot-mark:13` writes `op=userspace_start point` but `lab/boot-timeline.py:19` requires `phase=point`; `lab/boot-diag/init:34-36` emits `modules begin/end` after module loading; `lab/boot-timeline.py:272-274` accepts a required stage with only a begin marker. `tests/test_boot_diag_init.py:35` (`'userspace_start' if False else 'initramfs'`) skips the broken marker.
10. **Lab runners report success on failure** — `lab/run_replay.py:36-50` never propagates the probe exit status or SCP failure; `lab/checksum_probe.py:50-54` treats a 10 s pull timeout as end of stream and never checks bus errors or `decoded_frames == input_frames`; `lab/run_checksum.py` does not fail on mismatch.

## LOW

11. `surface-reboot-rcm:325-336` checks workloads once; lab probes (`checksum_probe.py`, `replay_probe.py`) do not take the shared lease, so they can start between the scan and `reboot(2)`.
12. Two appliance-mode detectors: `surface_admission.appliance_mode()` uses `/proc/cmdline`, the receiver uses `$XDG_RUNTIME_DIR/surface-appliance-active`.
13. Uncommitted `.gitignore` change ignores `AI-HANDOFF.md`, which AGENTS.md defines as the canonical shared handoff.
14. `tests/test_sender_ack.py:49-56` relies on a fixed 300 ms sleep; several admission/sysfs tests assert source text rather than behaviour.
15. `surface-boot-select:45-48` remounts p1 rw before installing the restore trap and leaves `extlinux.conf.new` on a failed rewrite.

## Checked and found OK

Framing limits and sequence checks; three-credit ACK accounting and fresh state per reconnect; SSH/subprocess teardown; Xv stride/visible-width separation; initramfs fails closed to a rescue loop (never boots an unverified root); EFI manifest path/symlink validation and journaled install; Wi-Fi PSK handling; receiver copies under `appliance/overlay/home/user/` identical to `surface-gud/`.
