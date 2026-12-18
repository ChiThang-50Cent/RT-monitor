# SF-008 — one controlled cold-boot measurement (procedure)

Status: prepared offline, **not executed**. One owner-approved shutdown/power-on session is requested.
No device, boot asset, LAN or sender change is made by this procedure.

## What is measured

| Event | Method | Why it is not the naive proxy |
| --- | --- | --- |
| Power press | owner presses at the harness `NOW`; video captures the panel response | the harness records the press time, the video bounds the human delay |
| Ethernet carrier | host `/sys/class/net/enp5s0/carrier` polled at 10 Hz | carrier-up is the Surface USB host + adapter enumerating, a device milestone |
| TCP readiness | host `connect(10.42.0.2:22)` at 5 Hz; first `refused` and first `open` recorded | `refused` proves the IP stack is up; `open` proves sshd accepts |
| Authenticated pinned SSH | real `ssh -i … -o HostKeyAlias=10.42.0.2 … cat /proc/uptime` | not the sshd process start; the first successful pinned auth is the readiness proof |
| Kernel entry | `auth_midpoint − /proc/uptime` | this is `start_kernel`; UEFI, EFI chain, EFI stub and decompression are inside the pre-kernel bucket, not claimed as "exact EFI time" |
| Xorg readiness | `DISPLAY=:0 XAUTHORITY=/home/user/.Xauthority xset q` succeeds over SSH | a real X client round trip, not the process start or the socket alone |
| Receiver startup | `/proc/<pid>` scan for `display_receiver.py` | process start, distinct from the first frame |
| First visible frame | **panel video is primary**; journal gives only an estimate | the first 100-frame batch is a 3.33 s aggregate; it is not an exact timestamp |
| Boot identity | `/proc/sys/kernel/random/boot_id` before and after | distinguishes the new boot from the previous session |

Kernel entry uncertainty: `uptime` starts at `start_kernel`; the EFI stub, initrd load and XZ
decompression happen before it. The harness reports `press → kernel_entry` as "pre-kernel (firmware +
EFI + stub + decompression)" and never splits it without video evidence. If the EFI stub prints on the
panel, the video may expose the stub/kernel boundary.

## Preflight (host, before the session)

```sh
cd /home/vmn/code/sureface
python3 -m unittest tests.test_boot_timing          # 6 tests, offline
python3 - <<'PY'                                     # read-only smoke test of the probe
import importlib.machinery, importlib.util, sys, pathlib
loader = importlib.machinery.SourceFileLoader('bt', 'lab/boot-timing.py')
spec = importlib.util.spec_from_loader('bt', loader); m = importlib.util.module_from_spec(spec)
sys.modules['bt'] = m; loader.exec_module(m)
r = m.probe_batch('10.42.0.2', 'user', str(pathlib.Path.home()/'.ssh/surface_omp'),
                  'surface-known-hosts', '10.42.0.2')
print(r.returncode, m.parse_batch(r.stdout)['release'])
PY
```

Preconditions: the owner approves one shutdown and one Power press; the display session may be stopped
(the sender keeps retrying and reconnects after boot); no other work on the device; a phone or camera
that can film the Surface panel **and** the PC monitor for the whole boot.

## Session (one run)

1. **Owner: stop using the display.** Keep the Surface powered on.
2. **Owner: start the video.** Put the phone where it sees the Surface panel and the PC monitor; start
   recording. Leave it recording until the desktop is visible.
3. **Operator: start the harness.**

   ```sh
   lab/boot-timing.py --shutdown --countdown 10 --timeout 600 \
       --carrier enp5s0 --out /tmp/sf008-boot.ndjson
   ```

   It records the previous `boot_id`, issues `doas -n /sbin/poweroff` (the approved shutdown), waits for
   carrier-down, prints a 10 s countdown, then prints `NOW — press Power now` and starts polling.
4. **Owner: press Power once at `NOW`.** Do not hold buttons; just the normal Power press.
5. Wait. The harness stops when Xorg is ready and the receiver is seen, then prints the summary and
   writes `/tmp/sf008-boot.ndjson` and `/tmp/sf008-boot.summary.json`.
6. **Owner: stop the video and say "done".** Keep the file; the operator may ask for its approximate
   stage timestamps or a copy.

## Validity checks (before accepting the run)

- carrier was `0` before the countdown (device really off) and `1` after Power;
- the new `boot_id` differs from `previous_boot_id`;
- the authenticated anchor has `uptime` well below the timeout (a fresh boot, not the old session);
- `appliance.release=406ba1402f888dcd70fff83c` in the cmdline;
- the video shows the panel from before the first light to the desktop;
- press within ±0.5 s of `NOW` (if not, the owner notes the delay and the video is used).

If any check fails, repeat **once**. A second repeat only if the first was invalid, not to average.

## Analysis (after the run)

1. Build the stage table: `press → kernel_entry` (pre-kernel), `kernel_entry → carrier`, `→ tcp refused`,
   `→ tcp open`, `→ pinned auth`, `→ Xorg ready`, `→ receiver`, `→ first batch`; video timestamps for
   logo/shell/kernel text/desktop.
2. Dominant phase = the largest of pre-kernel, initramfs (kernel_entry → sshd start, estimated from the
   batch starttimes), userspace (udev→Xorg), first-frame.
3. Apply the pre-registered decision rule:
   - **pre-kernel ≥ 60 % of total** → firmware/EFI dominates; evaluate the ARM/Tegra kexec contract
     (contingent section below) and the EFI-chain stages.
   - **initramfs ≥ 30 %** → the 167 MiB base hash is the target.
   - **userspace + first-frame ≥ 30 %** → service ordering / sender reconnect / receiver warmup.
4. Propose **one** optimization with estimated gain, risk, and acceptance criteria; do not implement it
   in SF-008.

## Contingent: ARM/Tegra kexec contract (only if firmware dominates)

Offline findings so far, all `VERIFIED_SOURCE`:

- `CONFIG_KEXEC=y`, `CONFIG_KEXEC_CORE=y`, `ARCH_SUPPORTS_KEXEC=y`,
  `arch/arm/kernel/machine_kexec.o` built, `CONFIG_ARM_APPENDED_DTB=y`.
- `CONFIG_KEXEC_FILE` is **not set** → no `kexec_file_load`; the legacy `kexec_load` path with kernel,
  initrd and DTB segments plus the ARM purgatory is required.
- No `kexec`/`kexec-tools` binary exists in the build caches or the appliance → it must be built for
  armv7 and shipped, or a small static loader written.
- ARM 32-bit kexec stops secondary CPUs, disables MMU/caches in the purgatory, and jumps to the zImage
  with the DTB; it **skips the boot ROM, UEFI, bootmgr, BootShim and the DragonBoard-style firmware
  init**. Tegra 3 specifics (PMC/clock/regulator state, eMMC controller, DRM/panel re-init, L2 cache
  behaviour) are unproven by `CONFIG_KEXEC=y` alone.
- A proof would be a RAM-only kexec of the same zImage/initramfs/DTB from the running system, with a
  normal reboot as fallback — a separate owner-approved experiment, not part of this measurement.

## What this procedure does not do

No kexec implementation, no EFI change, no hash weakening, no new release, no LAN or sender change, no
USB/E2/APX work. The only mutation is the approved clean poweroff followed by the owner's Power press.
