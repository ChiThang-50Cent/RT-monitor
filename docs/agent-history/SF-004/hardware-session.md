# SF-004 — final consolidated hardware session (one sitting, after approval)

Supersedes the SF-003 runbook. Every host-side step is prepared; the owner performs only the physical
moments in **bold**. Nothing here has been executed.

Electrical rules: `electrical-safety.md`. Further detail on the release: `e2-release.md`.

## Preconditions

- [ ] Owner approval for: install E2 (persistent), the physical APX/UMS sequence, and the electrical
      software-APX step (**C. defer**, or a bench-verified reverse-blocking adapter). The timed
      window and the "lab DTB makes insertion safe" claim are rejected.
- [ ] E2 bundle `~/surface-releases/internal-efi-sf004/018f3ed928e1ace29859ce3a` re-hashed (15/15).
- [ ] Host: `/dev/bus/usb`, pyusb, `journalctl -k`, pinned key and `surface-known-hosts` all work.
- [ ] Host: `surface-display.service` can be stopped/started; `appliance/load-uboot.sh` hash matches.
- [ ] Charger available (device idle for weeks); Surface Type/Touch Cover available if a console is
      ever required.
- [ ] A-A cable **unplugged** at the start.

## Step 0 — safe baseline power-on, A-A disconnected (optional, no writes)

This is a normal boot with the cable unplugged: no APX, no UMS, no persistent change. It is safe
without any electrical option and is the only way to capture the current hardware state.

| | |
| --- | --- |
| OWNER | Confirm the A-A cable is **not** connected anywhere; press **Power** once; wait for the idle screen. |
| HOST | Discover the Wi-Fi lease, then `appliance/verify-boot.sh 406ba1402f888dcd70fff83c user@<lease>` and read-only `ssh ... 'cat /proc/cmdline; uname -r; ip -br addr; ls /sys/class/udc'`. |
| EXPECT | Pinned SSH accepted, `result: PASS` for the installed release, `mlan0` up, no UDC, panel idle. |
| STOP | Any mismatch: do not continue to step 3; record the state and stop. |

## Step 1 — baseline boot (OWNER: one Power press)

| | |
| --- | --- |
| OWNER | Press and release **Power** once; wait for the idle screen (internal EFI has taken >5 min before). |
| HOST | Discover the Wi-Fi lease: `getent hosts surface-rt` first; if stale, sweep and match a **Microsoft OUI** (`60:45:bd:…`) address. |
| HOST | `appliance/verify-boot.sh 406ba1402f888dcd70fff83c user@<wifi-lease>` — the script pins `HostKeyAlias=10.42.0.2`. |
| EXPECT | `result: PASS` with the current release; `mlan0` up; no UDC; tainted bit 512 only. |
| STOP | No backlight → charge. No Wi-Fi after 15 min → stop with the panel state. Key mismatch → stop. |

## Step 2 — Wi-Fi verification (HOST only)

```sh
ssh -i ~/.ssh/surface_omp -o HostKeyAlias=10.42.0.2 -o UserKnownHostsFile=$PWD/surface-known-hosts \
    -o StrictHostKeyChecking=yes -o BatchMode=yes user@<wifi-lease> \
    'ip -4 addr show dev mlan0; ip route; ping -c 2 192.168.1.1; cat /proc/cmdline; uname -r'
```

EXPECT: lease on `mlan0`, gateway reachable, release id in the cmdline. Record everything.

## Step 3 — clean shutdown, then physical APX

| | |
| --- | --- |
| HOST | `ssh ... 'doas -n /sbin/poweroff'`; confirm `lsusb -d 0955:` stays empty. |
| OWNER | With the Surface off, hold **Power + Volume Up** until APX; then plug the A-A cable into the Surface and the PC. |
| EXPECT | `lsusb -d 0955:7130` within ~10 s. |
| STOP | No APX → unplug, power-cycle, retry once, then stop. |

## Step 4 — RAM U-Boot (HOST only, one attempt)

```sh
appliance/load-uboot.sh          # expect "U-Boot started", exit 0
lsusb -d 0955:7130               # expect empty afterwards
```

STOP on an incomplete upload: do **not** retry while APX remains (boot-ROM wedge); power-cycle, stop.

## Step 5 — install E2 over UMS (OWNER menu + HOST)

| | |
| --- | --- |
| OWNER | At the U-Boot menu select **mount internal storage** (option 0 is the default; **Power** selects). |
| HOST | `BUNDLE="$HOME/surface-releases/internal-efi-sf004/018f3ed928e1ace29859ce3a"; BACKUP="$PWD/nura/coldboot/internal-efi-backup-$(date +%Y%m%d-%H%M%S)"` |
| HOST | `python3 appliance/install/internal-efi-pc.py inspect --bundle "$BUNDLE"` — must print the target and verify UUID `17C0-8631` and the frozen base. |
| HOST | `python3 appliance/install/internal-efi-pc.py install --bundle "$BUNDLE" --backup "$BACKUP"` — wait for success. |
| EXPECT | `inspect` shows the target path and bundle id; install verifies every file and writes the receipt. |

**Whole-disk UMS unmount verification** (UMS exports `/dev/sdX`, not one partition; the UUID may not
appear in `findmnt`):

```sh
DEV=$(readlink -f /dev/disk/by-uuid/17C0-8631)
[ -b "$DEV" ] || { echo "target device not found"; exit 1; }
DISK=/dev/$(lsblk -n -o PKNAME "$DEV")
[ -b "$DISK" ] || { echo "whole disk not found"; exit 1; }
lsblk -n -o NAME,MOUNTPOINTS "$DISK"        # every partition must have no mountpoint
findmnt -n -o TARGET --source "$DEV"        # target partition
for part in "$DISK"*; do findmnt -n -o TARGET --source "$part"; done
while read -r src rest; do
    [ -n "$src" ] || continue
    srcdev=$(readlink -f "$src" 2>/dev/null) || continue
    case "$srcdev" in "$DISK"|"$DISK"[0-9]*) echo "MOUNTED: $src $rest" ;; esac
done < /proc/mounts                        # must print nothing
```

Also confirm the installer's `inspect` target path refers to the same `$DEV`, and that no
`*.surface-txn` staging file remains on the target.

**Never leave USB disk mode or unplug the cable while any associated filesystem is still mounted.**
If any check above printed a target, `MOUNTED:`, or `STILL-MOUNTED`, unmount by device and re-check:

```sh
udisksctl unmount -b "$DEV"      # or: umount "$DEV"
findmnt -n -o TARGET --source "$DEV"   # must be empty again
```

Only then leave UMS; exiting with a mounted target can leave the FAT dirty and the installer journal
half-applied. On an **interrupted or failed install**, keep the cable attached and the target mounted,
then restore from the receipt. **Do not run `inspect` as a precondition for restoring an existing
release** — `inspect` is a new-install preflight only:

```sh
# read-only: what the installer recorded
python3 - <<'PY'
import json, os, pathlib
receipt = pathlib.Path(os.environ['BACKUP']) / 'receipt.json'
print(json.loads(receipt.read_text()).get('phase') if receipt.exists() else 'no receipt')
PY
python3 appliance/install/internal-efi-pc.py restore --backup "$BACKUP"
```

`restore` validates the receipt checksum and manifest and returns every file to its recorded `before`
hash, including an interrupted install. Only when the restore completed (or the receipt phase is
`installed`) may the owner leave UMS and unplug.

| | |
| --- | --- |
| OWNER | Leave USB disk mode with a button press; **unplug the A-A cable**. |
| STOP | Wrong UUID, base mismatch, install error, any mount still associated, or a receipt phase other than `installed`/`restored` → stay in UMS, reconcile, stop. |

## Step 6 — boot E2 (OWNER: menu + Power)

| | |
| --- | --- |
| OWNER | Cable unplugged. At the menu select **reboot** (five Volume Down presses, then Power). |
| EXPECT | The internal EFI chain boots the new release (idle screen after several minutes). |
| STOP | Old release or Nura booted → stop and report the panel and cmdline. |

## Step 7 — verify E2 (HOST)

```sh
# rediscover the Wi-Fi lease; do not assume the old address
appliance/verify-boot.sh 018f3ed928e1ace29859ce3a user@<wifi-lease>
ssh ... 'test -x /usr/sbin/surface-reboot-rcm && echo helper-present
         ls -l /run/surface-reboot.lock; stat -c "%U %G %a" /run/surface-reboot.lock
         pgrep -af display_receiver || echo no-receiver'
```

EXPECT: `verify-boot.sh` PASS with `appliance.release=e23445…`; `helper-present`; the lock file exists
root:root 0644 (created by `surface-lock` at boot); no receiver running.

STOP if the release is not the new one, the helper is missing, or the lock file is absent/not root-owned
(the boot service did not run — admission must stay fail-closed).

## Step 8 — software reboot into APX (gated; only with option B or D)

The timed-window procedure and the "lab DTB makes insertion safe" claim are **rejected**
(`docs/agent-history/SF-005/electrical-protection.md`). Run this step only with a **bench-verified
separate-VBUS arrangement** (data-only cable + a current-limited, diode-isolated 5 V injector) or
another proven guarantee that the Surface cannot source VBUS. Otherwise **stop here** (option C), skip to step 9 and record the
deferral. A voltmeter alone is not a protective interlock.

Prerequisites: cable unplugged and verified; `systemctl --user stop surface-display.service`; no
receiver or lab process; no writable `efivarfs`/`pstore`; the chosen electrical option confirmed.

```sh
ssh ... 'grep -E " (efivarfs|pstore) " /proc/self/mountinfo || echo no-firmware-stores'
# E2 (018f3ed9…) omits the pstore mount; this check is a guard, not an expected failure.
lsusb -d 0955:7130                                  # empty
ssh ... 'doas -n /usr/sbin/surface-reboot-rcm'      # capture stdout
```

Expected stdout before any reset: `{"event":"rebooting","command":"forced-recovery"}`. A
`{"event":"syscall-returned",…}` line means the syscall returned and **no reset happened** — do not
insert, treat as failure. If the session drops after the `rebooting` line, the syscall was invoked.

- **Protected adapter:** insert through the adapter; expect `0955:7130` within 10 s. No APX → remove
  and wait for Wi-Fi (ordinary reboot = failure; no return after 15 min = unknown, power-cycle).
- Record the adapter's reverse-current measurement and the Surface-side voltage from the bench test;
  without them this step does not run.

Record: helper stdout, time to session loss, time to enumeration (or removal), post-state (APX /
Linux / unknown). Do not claim success from USB disappearance or SSH loss alone.

STOP and report if: the helper refuses (JSON reason, including "presentation session or reboot
transition is active"), `syscall-returned` appears, no APX within the window, or the device loops into
APX on a later boot.

## Step 9 — return to a known-good state (HOST)

After the device is back in Linux (or the session is abandoned): start `surface-display.service` again;
with no Ethernet adapter it keeps retrying, which is expected until the adapter is reconnected. Verify
the final release and Wi-Fi with `verify-boot.sh`.

## Positive evidence to capture

| Transition | Evidence (not "absence of X") |
| --- | --- |
| Baseline boot + Wi-Fi | pinned SSH accepted, `verify-boot.sh` PASS, cmdline release, `mlan0` lease |
| Physical APX | `0955:7130` enumeration |
| RAM U-Boot | `U-Boot started` + APX identity gone; menu visible |
| E2 install | installer receipt, verified file hashes, unmount-by-association output |
| E2 boot + Wi-Fi | panel idle screen, pinned Wi-Fi SSH, `verify-boot.sh` PASS for the new release, lock file root:root 0644 |
| Software APX | helper `rebooting` line, session loss, APX enumeration within the window, time recorded |
| Return to Linux | pinned SSH and `verify-boot.sh` PASS (or an explicit "not returned" with the observed state) |

## Time estimate

Baseline 5–10 min after the panel; APX + U-Boot 2–3 min; install 2–5 min; E2 boot 5–10 min; software
APX 1–2 min; return/recovery 5–15 min depending on the outcome.
