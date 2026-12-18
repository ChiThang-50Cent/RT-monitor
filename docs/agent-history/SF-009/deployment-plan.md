# SF-009 — diagnostic deployment and measurement plan (not executed)

Owner approval required for: one APX/UMS install, one cold boot, one rollback if needed. The display is
interrupted by the reboot. No E2 change, no EFI asset change, no vendor/APX retry.

## Constants (exact paths; no globs)

```sh
CAND="$HOME/surface-releases/boot-diag-sf009/15ee7e9b9f2cec2f5e5e0a58"
PROD="$HOME/surface-releases/internal-efi/406ba1402f888dcd70fff83c"
STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP="$PWD/nura/coldboot/sf009-diag-backup-$STAMP"
RUN=/tmp/sf009-boot-$STAMP.ndjson
SUMMARY=${RUN%.ndjson}.summary.json          # the harness writes this exact path
TRACE=/tmp/sf009-trace-$STAMP.txt
JOURNAL=/tmp/sf009-journal-$STAMP.json
VIDEO=/tmp/sf009-video-$STAMP.json
EXPECTED=15ee7e9b9f2cec2f5e5e0a58
```

## Preflight (host, no device writes)

1. `load_bundle(CAND)` passes; `sha256sum -c` 5/5.
2. `$PROD` and frozen base `6258b2a5368a` (`48e1fb2c…`) intact.
3. `lab/boot-timing.py --help`, `lab/boot-timeline.py --help`, `journalctl` available.
4. Owner: stop using the display and approve the session. The sender now logs the first validated ACK
   per connection; **restart the host sender service** so the new code is loaded before the run:
   `systemctl --user restart surface-display.service` (owner-approved display interruption).

## Deploy (owner + host)

1. Owner: power off, then **Power + Volume Up** to APX; connect the A-A cable.
2. `appliance/load-uboot.sh` (one attempt; never retry while APX remains).
3. Owner: U-Boot menu → **mount internal storage**.
4. Host:

   ```sh
   python3 appliance/install/internal-efi-pc.py inspect --bundle "$CAND"       # new install preflight only
   python3 appliance/install/internal-efi-pc.py install --bundle "$CAND" --backup "$BACKUP"
   ```

   Keep `$BACKUP`: it contains `receipt.json`, the authoritative rollback record.
5. Whole-disk unmount check (runbook step 5 corrected): `$DEV`, `$DISK`, every partition, resolved
   `/proc/mounts` sources. Do not leave UMS while anything is mounted.
6. Owner: leave UMS with a button press. **Unplug the A-A cable only after UMS has exited and the
   unmount check passed** — never while a partition is mounted. Then select **reboot** in U-Boot.

## Measure (one run)

1. Start the panel/PC video.
2. Host (record the press window for the journal):

   ```sh
   RUN_START=$(date +%s)
   lab/boot-timing.py --shutdown --countdown 10 --timeout 600 \
       --expected-release "$EXPECTED" --out "$RUN"
   ```

   The harness powers off (approved), waits for carrier-down, counts down, records press/carrier/TCP,
   the pinned-auth anchor, `xset q`, the receiver, the journal first batch, and the sender's
   **first validated ACK**. It writes `$RUN` and `$SUMMARY` (exact).
3. Owner: press Power at **NOW**.
4. After SSH is up and the display returns, capture the trace with the redirection on the **host**
   (outside the quotes), never on the Surface:

   ```sh
   ssh -i ~/.ssh/surface_omp -o HostKeyAlias=10.42.0.2 \
       -o UserKnownHostsFile="$PWD/surface-known-hosts" -o StrictHostKeyChecking=yes \
       user@10.42.0.2 'doas -n /usr/sbin/surface-boot-trace' > "$TRACE"
   ```

   Journal (host):

   ```sh
   journalctl --user -u surface-display.service --since "@$(stat -c %Y "$VIDEO" 2>/dev/null || date +%s)" \
       -o json > "$JOURNAL"
   ```

5. Build the timeline with the exact files:

   ```sh
   lab/boot-timeline.py --collector "$TRACE" --harness "$SUMMARY" \
       --journal "$JOURNAL" --expected-release "$EXPECTED" \
       --out /tmp/sf009-timeline-$STAMP.json
   # add --video "$VIDEO" only if a video-review JSON was produced
   ```

## Success criteria

- Candidate boots with `appliance.release=15ee7e9b…`; harness `valid=true`; boot id changed.
- Collector contains every required marker, the production mount-move block, `initramfs_final` and
  `userspace_start`; no `/dev/mem`/TMR marker.
- Timeline `validation.run_valid=true`; `service_timing` shows start→ready for sshd/Xorg/receiver; the
  pre-kernel bucket and the initramfs→userspace gap are explicit.
- Display returns at ~30 fps; no E2 files.

## Failure handling and receipt recovery

- Install interrupted: keep the cable and the target mounted; **restore from the receipt** (no
  `inspect` as a prerequisite):

  ```sh
  python3 appliance/install/internal-efi-pc.py restore --backup "$BACKUP"
  ```

  Then run the whole-disk unmount check, leave UMS, unplug the A-A cable only after UMS exits.
- Candidate boots but no trace: capture `doas -n /usr/sbin/surface-boot-trace`; if the helper is absent,
  the extension did not activate → restore and report.
- Candidate does not boot: return to U-Boot/UMS, restore, boot 406ba, verify.
- APX/nvflash wedge: never retry while APX remains; power-cycle, stop.

## Rollback to 406ba

1. In UMS: `restore --backup "$BACKUP"` (receipt-based; no inspect).
2. Whole-disk unmount check; leave UMS; unplug the A-A cable after UMS exits.
3. Boot; `appliance/verify-boot.sh 406ba1402f888dcd70fff83c user@<addr>` must PASS.

## Boundaries

No E2, no EFI asset edits (BOOTARM/BootShim/shell/BCD/fonts equal 406ba), no base/Nura writes beyond the
installer's namespace + startup.nsh, no persistent diagnostic files (trace is on the host; markers live in
the ring buffer). The TMR/EFI probe is a separate experiment and is not part of this deployment.
