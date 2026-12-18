# SF-003 — consolidated physical hardware session (one sitting)

Goal: take the Surface from powered-off to "E2 installed, booted, and software-rebooted into APX"
in one owner session, with every host-side step already prepared. Nothing here has been executed.

Legend: **OWNER** = physical action, **HOST** = agent commands, **EXPECT** = positive evidence,
**STOP** = exit if the expectation is not met.

## Preconditions (checked before the owner is asked to touch anything)

- [ ] E2 bundle built and re-hashed: `~/surface-releases/internal-efi-sf003/3ebafb05ec29945c1ca55b23`
      (15/15 manifest entries verified).
- [ ] Host: `/dev/bus/usb` present, pyusb sees devices, `journalctl -k` readable, `lsusb` works.
- [ ] Host: `appliance/load-uboot.sh` hash line matches the installed U-Boot binary.
- [ ] Host: the pinned key `~/.ssh/surface_omp` works and `surface-known-hosts` is present.
- [ ] Host: `surface-display.service` can be stopped and restarted.
- [ ] Owner: charger available (the Surface has been off for weeks), Surface Type/Touch Cover
      available if a console is ever needed.
- [ ] Owner approval for: one power-on, one clean shutdown, one physical APX entry, one UMS install,
      one software reboot into APX.
- [ ] No A-A cable attached at the start. It is attached only in step 4 and removed in step 6.

## Step 1 — baseline boot (OWNER: one Power press)

| | |
| --- | --- |
| OWNER | Press and release **Power** once. Wait for the idle screen; the internal EFI path has taken over five minutes before. |
| EXPECT | Panel shows **Surface RT display**; the host can reach the device on Wi-Fi. |
| HOST | `getent hosts surface-rt`; if stale, sweep and match a **Microsoft OUI** address; then `ssh -i ~/.ssh/surface_omp -o UserKnownHostsFile=$PWD/surface-known-hosts -o StrictHostKeyChecking=yes -o HostKeyAlias=10.42.0.2 user@<addr> 'cat /proc/cmdline; uname -r; cat /proc/sys/kernel/tainted; ip -br addr; ls /sys/class/udc'` |
| EXPECT | `appliance.release=<current 406ba…>` in cmdline, `mlan0` up, no UDC. Record the address and the state. |
| STOP | No backlight → charge and stop. No Wi-Fi after 15 min → stop with the panel state. SSH key mismatch → stop; do not bypass. |

Optional read-only baseline: `appliance/verify-boot.sh 406ba1402f888dcd70fff83c` if that is the
running release.

## Step 2 — Wi-Fi verification (HOST only)

```sh
ssh ... 'ip -4 addr show dev mlan0; ip route; ping -c 2 192.168.1.1'
```

EXPECT: lease on `mlan0`, no default route change from Wi-Fi, gateway reachable. Record
`/proc/cmdline`, `uname -r`, `tainted`, release ID.

## Step 3 — clean shutdown, then physical APX entry

| | |
| --- | --- |
| HOST | `ssh ... 'doas -n /sbin/poweroff'` — wait for the host sender to lose the device, then confirm `lsusb -d 0955:` is empty. |
| OWNER | With the Surface off, hold **Power + Volume Up** until the device enters APX (the ROM does not show a screen). Then plug the A-A cable into the Surface and the PC. |
| EXPECT | `lsusb -d 0955:7130` shows the APX device within ~10 s of plugging. |
| STOP | No APX after holding both buttons and plugging → unplug, power-cycle, retry once, then stop. |

## Step 4 — RAM U-Boot (HOST only, exactly one attempt)

```sh
appliance/load-uboot.sh          # prints "U-Boot started", exit 0
lsusb -d 0955:7130              # expect empty afterwards
```

EXPECT: the script's hash check passes, `U-Boot started`, APX disappears.

STOP on an incomplete upload: **do not retry while APX remains** (boot-ROM wedge). Power-cycle and
stop; record the full output.

## Step 5 — install E2 over UMS (OWNER menu + HOST)

| | |
| --- | --- |
| OWNER | At the U-Boot menu, select **mount internal storage** (option 0 is the default; press **Power** to select). |
| HOST | `python3 appliance/install/internal-efi-pc.py inspect --bundle "$BUNDLE"` — must identify UUID `17C0-8631` and verify the frozen base. |
| HOST | `python3 appliance/install/internal-efi-pc.py install --bundle "$BUNDLE" --backup "$BACKUP"` — wait for success. |
| EXPECT | `inspect` shows the target and the bundle ID; `install` verifies every file and writes the receipt. |
| STOP | Wrong UUID, base mismatch, unreadable target, or any install error → do not force; leave USB disk mode and stop. The previous release is still the boot default. |

Then: confirm the installer unmounted (`findmnt | grep -c 17C0` → 0), leave USB disk mode with a
button press (the device returns to the boot menu), and **unplug the A-A cable**.

## Step 6 — boot E2 (OWNER: menu + one Power press)

| | |
| --- | --- |
| OWNER | Cable unplugged. At the menu select **reboot** (option 5: five Volume Down presses, then Power). |
| EXPECT | The internal EFI chain boots the new release. |
| STOP | If it boots the old release or Nura, stop and report the panel and `/proc/cmdline`. |

## Step 7 — verify E2 (HOST)

Wait for the idle screen, rediscover the Wi-Fi address (do not assume the old one), then:

```sh
appliance/verify-boot.sh 3ebafb05ec29945c1ca55b23
ssh ... 'test -x /usr/sbin/surface-reboot-rcm && echo helper-present; ls -l /run/surface-reboot.lock 2>&1'
```

EXPECT: `verify-boot.sh` PASS with `appliance.release=3ebafb…`; `helper-present`; no maintenance lock.
Record the new release and the Wi-Fi address.

STOP if the release is not the new one, or the helper is missing.

## Step 8 — software reboot into APX (HOST, the Phase 1 acceptance test)

Prerequisites: **cable unplugged**; no receiver or lab runner active; no writable persistent mount
(by design); host sender stopped so no new receiver is admitted.

```sh
systemctl --user stop surface-display.service     # host; the receiver exits
ssh ... 'pgrep -af display_receiver || true'       # expect empty
ssh ... 'doas -n /usr/sbin/surface-reboot-rcm'    # SSH drops; the helper syncs and resets
sleep 5
lsusb -d 0955:7130                                 # expect empty (no cable)
# OWNER: plug the A-A cable into the Surface and the PC
lsusb -d 0955:7130                                 # expect the APX device within ~10 s
```

EXPECT: the trigger returns no output (the device resets), then APX appears only after the cable is
inserted. Then `appliance/load-uboot.sh` may be run once to prove the RAM path again.

STOP and record if:
- the helper prints a refusal (read the JSON `reason`),
- the syscall returns with an `errno`,
- APX does not appear within 10 s of insertion (do not retry the trigger; power-cycle and report),
- the device returns to APX on a later cold boot (load U-Boot, boot Linux, one normal reboot clears
  the PMC mode mask, then verify).

## Step 9 — restore the display service (HOST)

After the device is back in Linux (or if the session is abandoned): `systemctl --user start
surface-display.service`. With no Ethernet adapter the sender keeps retrying; that is expected until
the adapter is reconnected.

## What to capture for the log

- Every command and its full output (host transcript), the install receipt path, the backup path.
- Panel photos at: idle screen, APX entry attempt, U-Boot menu, E2 boot, post-APX.
- `/proc/cmdline`, `uname -r`, `tainted`, `ip addr`, `lsusb` at each state.
- Total elapsed time per step (the EFI boot is the long one).

## Time estimate

| Step | Estimate |
| --- | --- |
| 1–2 baseline | 5–10 min after the panel appears |
| 3–4 APX + U-Boot | 2–3 min |
| 5 install | 2–5 min (FAT writes + verification) |
| 6–7 E2 boot | 5–10 min (owner-estimated EFI boot plus Wi-Fi) |
| 8 software APX | 1–2 min |
