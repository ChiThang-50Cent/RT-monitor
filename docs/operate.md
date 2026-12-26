# Use and maintain RT-monitor

These tasks assume a finished [installation](install.md). Commands run on the PC from the repository root. `<id>` is a release ID such as `6d9137e98e52`.

Most tasks go through one command:

| Command | What it does |
| --- | --- |
| `./surface status` | Shows the running release, the stored ones, free space, power, and the last confirmed picture |
| `./surface update` | Installs the newest published release and restarts the Surface |
| `./surface update <id>` | The same with a release from `releases/` on this PC |
| `./surface rollback` | Goes back to the other stored release and restarts the Surface |
| `./surface rescue` | Chooses another release for a Surface that no longer starts |
| `./surface ssh` | Opens a command line on the Surface, or runs one command there |
| `./surface setup` | Pairs this PC with the Surface and adds its Wi-Fi; safe to repeat |

## Power on the Surface

If you followed the [installation guide](install.md), load RAM U-Boot over the cable:

1. With the Surface fully off, hold **Volume Up**, press **Power** for about 2 seconds, release Power, then release Volume Up about 2 seconds later. The panel stays black in APX mode.
2. Connect the Surface's USB port to the PC with the A-to-A cable. `lsusb -d 0955:7130` must keep showing the device. If it appears and vanishes after about 5 seconds, power off fully and repeat step 1.
3. Load U-Boot:

	```sh
	appliance/load-uboot.sh
	```

	The script prints `U-Boot started`.

4. In the boot menu, select **boot Linux from internal storage**. Use the volume buttons to move and the power button to select.
5. Unplug the A-to-A cable and plug in the USB ethernet adapter.

The developer's Surface uses the [internal EFI boot chain](internal-efi.md) instead: leave the ethernet adapter connected, then press and release **Power**. The display is up in about 33 seconds (release `16e87bd88729a4fc5393e3a5`, 2026-12-19). RAM U-Boot stays the recovery path there.

The PC service `surface-display.service` connects once the network is up. GNOME shows the Surface monitor only while the Surface is connected: the monitor appears when the receiver starts. If the connection is lost, the monitor is removed after about 15 s.

## Reconnect USB Ethernet

If the USB Ethernet adapter disconnects while the appliance is running, the kernel removes the `eth0` network interface, but `ifupdown-ng` retains the configured state in `/run/ifstate`. Without clearing this stale state, reconnecting the adapter causes udev to run `ifup eth0`, which skips interface configuration because `/run/ifstate` already marks `eth0` configured.

The udev rule in `appliance/overlay/etc/udev/rules.d/90-network.rules` resets stale state on device add by ordering `/sbin/ifdown --force eth0` before `/sbin/ifup eth0`:

```udev
ACTION=="add", SUBSYSTEM=="net", KERNEL=="eth*", RUN+="/sbin/ifdown --force eth0", RUN+="/sbin/ifup eth0"
```

To exercise state reconciliation and simulated event dispatch against real `ifupdown-ng` in an isolated network namespace:

```sh
python3 tests/check_ethernet_hotplug.py
```

The check verifies that stale state is cleared, `10.42.0.2/24` and the default route `10.42.0.1` are restored, repeated add actions converge idempotently, and management routes remain intact. It simulates event dispatch with dummy netdevices and does not claim hardware PASS or replace physical USB reconnection testing on the Surface.

A loose contact can make the adapter disconnect and reappear several times in a row. After that, the Surface's USB controller can stop detecting the adapter at all, and replugging the cable or the adapter does not help. On the idle screen, tap **Reset USB adapter** twice. In the observed case the adapter reappeared within 2 seconds and the stream resumed within 5 seconds. If it does not recover, use **Restart Surface**.

## Choose a Wi-Fi network

1. Tap **Wi-Fi** on the idle screen of the Surface.
2. Tap your network and enter its password.

The Surface saves the network after it joined and received an address. If that fails, it says why and goes back to the earlier network. It supports WPA and WPA2 with a password. It lists other networks but cannot join them.

Anyone who can touch the lit idle screen can do this. The saved key is on the boot partition without encryption.

On the developer's Surface, joining from the screen took about 8 seconds. After a failed join, the Surface was back in the earlier network after about 22 seconds (December 2026). Not tested yet: a move to a different network.

## Connect a new PC without a cable

The Surface must already be in a Wi-Fi network, and the PC must be in the same local network.

1. On the PC, install the tools and clone the repository as in [Before you start](install.md#before-you-start).
2. On the Surface, tap **Pair a PC**. It shows an address and a code for 5 minutes.
3. On the PC, run the setup and enter both:

	```sh
	./surface setup
	```

4. [Start the second monitor](install.md#9-start-the-second-monitor).

The Surface shows one PC at a time. If an earlier PC is on, its picture covers the idle screen. Stop the display there first:

```sh
systemctl --user disable --now surface-display.service
```

The code proves to each side that it has the key of the other one, so another device in the network cannot take its place. It works once, and five wrong codes close the window. A paired PC has the same rights as the first one, including updates.

On the developer's Surface, a fresh clone of the repository paired over Wi-Fi in 2 seconds, on the same PC, and the pairing survived a restart of the Surface (December 2026). Not tested yet: a second computer.

## Use the display over Wi-Fi

A PC that you paired with a code already uses Wi-Fi. For a PC that you paired over the cable:

1. Connect the PC to the same local network as the Surface.
2. With the ethernet cable connected, run:

	```sh
	./surface setup
	```

	Without the cable, read the Wi-Fi address from the idle screen and give it to the PC:

	```sh
	./surface setup --wifi ADDRESS
	```

	The output says `Wi-Fi: done`. If Wi-Fi cannot be set up, it gives the reason.

From then on, every new connection tries the cable first and uses Wi-Fi when the cable does not answer. This includes the display and all `./surface` commands. The display does not move back to the cable while its Wi-Fi connection works. To move it back, run `systemctl --user restart surface-display.service`.

Setup stores the Surface's IPv6 link-local address in `device/ssh_config`, so a new DHCP address does not matter. Repeat step 2 when the PC uses another network interface, and once after you replace Nura with the appliance, because the two can have different addresses. Setup needs OpenSSH 9.4 or newer on the PC. Wi-Fi checks the same pinned host key as the cable. Do not run `ssh-keyscan`, disable host checks, or add an unchecked key.

The Wi-Fi subnet must not overlap `10.42.0.0/24`. The service delegates DHCP to the stock Alpine hook with `NO_GATEWAY` and `NO_DNS` for `mlan0`. Wi-Fi must not add a default route or change `/etc/resolv.conf`.

Wi-Fi is less steady than the cable. On the developer's network, a synthetic load of 30 frames per second at 9.6 Mbit/s ran for 15 minutes without a stall after its first half second. One earlier 5-minute run had delays of up to 10.9 seconds, with an unknown cause. The sender reconnects by itself after 10 seconds without a confirmed frame. `./surface update` over Wi-Fi has not been tested.

The `surface-wifi` OpenRC service starts independently of Ethernet, SSH, and Xorg. One background worker owns foreground supplicant and DHCP children. It waits for `mlan0`, retries failed sessions after five seconds, and lets the supplicant reconnect after AP loss. It does not configure Wi-Fi through `ifup` or the global `networking` service.

For status, credential reload, or private diagnostics, use an existing authorized root console. The ordinary appliance user has no added service-management or log-reading privilege:

```sh
rc-service surface-wifi status
rc-service surface-wifi restart
rc-service surface-wifi stop
```

Restart reloads the boot configuration. Stop terminates and reaps both clients, removes runtime credentials, and clears only `mlan0`. With a missing or invalid source file, the Surface scans but joins nothing until you choose a network. Parser and DHCP output stays in root-only `/run/surface-wifi/diagnostics.log` and can contain sensitive information. Do not publish that log or dump the configuration. Kernel diagnostics may require the root console too.

Verified on the developer's Surface in October 2026: firmware load, `mlan0`, WPA association, a DHCP lease, and strict-key SSH with USB Ethernet unplugged. Not tested there: recovery after the access point disappears, and repeated service restarts. The current build has an older Wi-Fi firmware package; with it, association, a DHCP lease, and strict-key SSH over Wi-Fi also work (December 2026).

## Play sound on the Surface

The speakers need a release that contains `wm8962-sysclk/wm8962-sysclk.patch`. The published `v0.2.0-alpha.1` does not contain it: sound plays there without an error, and the speakers stay silent. [Install your own build](#update-the-appliance) until a newer release is published.

1. Install the PC service once:

	```sh
	/usr/bin/python3 surface-gud/surface_audio.py install-host-service
	```

2. In GNOME Settings, open **Sound** and choose **Surface RT Speakers**.

The output exists only while the Surface answers. After a lost connection, it comes back within about 10 seconds. A player can pause when that happens. About 70% is a normal volume. If you move the checkout, run the command again.

If you hear nothing, read the log:

```sh
journalctl --user -u surface-audio-sender.service -f
```

## Adjust the colors

The PC corrects the colors before it encodes the picture. If white looks too yellow or too blue next to your PC monitor, change `WHITE` as described in [Color](../surface-gud/README.md#color).

## Read the idle screen

When no PC is connected, the appliance shows **Surface RT display** and one status line:

| Status line | Meaning |
| --- | --- |
| `Waiting for the PC (10.42.0.1) to connect.` | The cable link is up and the sender has not connected yet. |
| `Ready on Wi-Fi at ADDRESS. To use a new PC, tap Pair a PC.` | There is no cable link. A paired PC can connect over Wi-Fi. |
| `No network link. Tap Wi-Fi, or connect the ethernet cable to the PC.` | The adapter is present but has no link, and Wi-Fi has no address. |
| `No network. Tap Wi-Fi, or plug the USB ethernet adapter into the Surface.` | The Surface has no `eth0`, and Wi-Fi has no address. |

The idle panel blanks after 60 seconds. An admitted receiver wakes automatic idle blanking. A screen that you turned off with a short Power press stays off across frames and receiver reconnects.

Below the status line, the idle screen lists diagnostics, refreshed every second:
- the USB devices it sees (the adapter is `35b5:3500`);
- the `eth0` link state and packet counters;
- whether the PC answers ARP at `10.42.0.1` (rechecked continuously; a PC that just stopped answering can still read `answers` for up to about a minute);
- the Wi-Fi address;
- how long ago the PC last showed a picture.

When the connection is lost, take a photo of this screen before you recover. It records the state that the PC cannot see.

Five touch buttons sit at the bottom. **Wi-Fi** and **Pair a PC** open [their](#choose-a-wi-fi-network) [screens](#connect-a-new-pc-without-a-cable) at once. The other three are for recovery: **Restart network** (takes `eth0` down and up), **Reset USB adapter** (rebinds the USB controller that carries the adapter), and **Restart Surface**. Tap a recovery button once, then tap it again within 5 seconds to run it. The result appears under the diagnostics.

Touch works only while the lit idle screen is showing. It does nothing during streaming, during the shutdown confirmation, or after you turned the screen off with Power. A tap on a blanked idle screen only wakes it.

## Control the screen and shut down

Every current build has these controls. The old base release `6258b2a5368a` alone does not.

- Press and release **Power** before 3 seconds to toggle the backlight. Linux and the network stay running. This is not suspend.
- Hold **Power** for about 3 seconds to request shutdown. Release it when the confirmation appears. The original release does not cancel.
- The visible confirmation counts down for 30 seconds. Press **Power** again to cancel. The cancellation press and its release do not toggle the screen or start another hold.
- If you leave the confirmation alone, the appliance requests a clean shutdown when the countdown expires.
- After cancellation, the previous manual screen-off choice returns. The video sender reconnects because confirmation deliberately closes the video session to release its hardware overlay.

The countdown starts only after the controller establishes its rendering checks. If input, backlight, or presentation ownership fails, the appliance must not shut down behind an invisible warning.

Do not keep holding Power throughout the countdown. A hardware forced power cut can bypass software confirmation. The hardware hold duration has not been measured.

Do not use a forced power cut to shut down Nura. Nura writes to its ext4 partition. Shut it down with `sudo poweroff`.

## Switch to Nura

`surface-boot-select` changes the RAM U-Boot `extlinux` default. It does not change the internal EFI startup script.

1. While the appliance runs, make Nura the default boot entry:

	```sh
	./surface ssh doas /usr/sbin/surface-boot-select nura
	```

	The command prints `DEFAULT surface-rt`.

2. Power off the appliance, then load RAM U-Boot as described under [Power on the Surface](#power-on-the-surface). Select **boot Linux from internal storage**. Nura starts. To undo an internal EFI installation itself, restore its backup as described in [Internal EFI boot](internal-efi.md#restore-the-previous-boot-files).

## Switch from Nura to the appliance

This procedure selects a release that `surface-install.sh` added to extlinux. The 24-digit ID of an internal EFI bundle is not an extlinux label. To install a bundle, follow [Internal EFI boot](internal-efi.md) instead.

1. Shut down Nura with `sudo poweroff`.
2. Enter APX mode, connect the A-to-A cable, and run `appliance/load-uboot.sh`.
3. In the boot menu, select **mount internal storage**.
4. Make the appliance the default boot entry:

	```sh
	appliance/recovery-pc.sh select <id>
	```

5. Press a button on the Surface to leave the USB disk mode. Then select **boot Linux from internal storage**.

## Recover when the appliance does not boot

`recovery-pc.sh restore` undoes the first install's change to `extlinux.conf`: it puts back the saved file, or removes the file if Nura had none. It touches only the boot partition and needs no `sudo`.

This command does not restore overwritten EFI files. Use the internal EFI installer's verified backup to undo that installation.

1. Enter APX mode, connect the A-to-A cable, and run `appliance/load-uboot.sh`.
2. In the boot menu, select **mount internal storage**.
3. Restore the original boot configuration:

	```sh
	appliance/recovery-pc.sh status
	appliance/recovery-pc.sh restore
	```

	`restore` prints `DEFAULT surface-rt`, or says that it removed `extlinux.conf`.

4. Press a button on the Surface to leave the USB disk mode. Then select **boot Linux from internal storage**. Nura starts.

The restored file has no appliance entries. The release files stay in `/boot/appliance/`. To boot the appliance again, run `surface-install.sh` from Nura as in [Copy the OS to the Surface](install.md#7-copy-the-os-to-the-surface), then select the release.

## Update the appliance

This works on a Surface that starts with the Power button alone and already runs a release with network updates. Check with `./surface status`: it lists the stored releases, or says that updates are missing. For a Surface that starts through U-Boot, see [Update a Surface that starts through U-Boot](#update-a-surface-that-starts-through-u-boot).

1. Leave the ethernet cable connected and the Surface on its charger.
2. Install the newest published release:

	```sh
	./surface update
	```

	To install your own build instead, run `appliance/build.sh` and then `./surface update <id>` with the ID that it prints. From then on, always give an ID: without one, the command installs the newest published release, even if your build is newer.

The Surface shows the progress instead of the PC's picture, then shuts down and starts again by itself. If you turned its screen off with **Power**, the screen stays off during the update. On the developer's Surface, this restart took 80 seconds. The command waits up to 10 minutes and confirms that the new release runs.

Releases up to `d48a477e6833` hang with a black screen when they shut down or restart. This includes the shutdown at the end of an update that such a release receives. The new release is already stored at that point. If the screen is still dark after 2 minutes, hold **Power** for about 15 seconds, release it, wait 5 seconds, and press it once. On the developer's Surface, unplugging the charger for 5 seconds also works.

The Surface keeps two releases: the one that ran before the update and the new one. An update deletes older ones, except a release that `extlinux.conf` names. If the update stops halfway, or the cable or power fails, the Surface still starts a complete release. Run the same command again.

To go back to the previous release:

```sh
./surface rollback
```

There is no automatic rollback. If the new release does not start, or starts without a network:

1. Load U-Boot over the A-to-A cable as in [Load U-Boot on the Surface](install.md#2-load-u-boot-on-the-surface) and select **mount internal storage**.
2. Choose the previous release. The first command lists the stored ones:

	```sh
	./surface rescue
	./surface rescue <id>
	```

3. Press a button on the Surface to leave the USB disk mode, power it off, and start it with **Power**.

Updates were tested in an emulator, including damaged transfers, a full partition, and simulated power cuts. On the developer's Surface, six updates were sent, stored, and started (December 2026). The last one, to `90478f76a8a0`, took 2 minutes from the command to the new release, without a key press. No transfer was interrupted there.

An update replaces the kernel and the OS. It does not change the EFI boot files; those still need the [cable install](internal-efi.md).

## Update a Surface that starts through U-Boot

1. Get a new release: build it with `appliance/build.sh`, or download it.
2. [Switch to Nura](#switch-to-nura).
3. Stage the new release as in [Copy the OS to the Surface](install.md#7-copy-the-os-to-the-surface).
4. [Switch from Nura to the appliance](#switch-from-nura-to-the-appliance) with the new `<id>`.
5. Check the boot with `appliance/verify-boot.sh <id>`.

Old releases stay on the boot partition. To delete one, run this on Nura:

```sh
sudo rm -r /boot/appliance/<old-id>
```

Delete only releases that are not the current default and not listed in `/boot/extlinux/extlinux.conf`.

## Change the code on the Surface

Files under `appliance/overlay/` change only the root filesystem. `surface-kernel.config` and the kernel patches change the kernel.

`display_receiver.py`, `surface_xv.py`, `surface_protocol.py`, `surface_power.py`, and `surface_cursor.py` under `surface-gud/` have copies in `appliance/overlay/home/user/`. Update both copies before you build. Rebuild the PC helper with `sh surface-gud/build-cursor-capture.sh` after changing `surface_cursor_capture.c`. Update both endpoints together.

## Check the stream

The PC service logs one `receiver batch` line and one `visible ACK` line every 100 frames:

```sh
journalctl --user -u surface-display.service -f
```

These fields matter most:

| Field | Healthy value |
| --- | --- |
| `present_fps` | About 30 |
| `gap_ms.p50` | About 32.4, which is 2 vblanks of the 61.78 Hz panel |
| `gap_ms.p95` | 37 to 48. About 6% of frames wait 3 vblanks. |
| `capture-ACK-ms p50` | About 80 while the image moves. It counts from the arrival of a capture at the sender. |

After 2 seconds without a change on the monitor, the sender sends 5 frames per second until the image changes again. A batch then takes 20 seconds, and `present_fps`, `gap_ms`, and the ACK `fps` describe that idle rate. Judge smoothness only while something moves.

Cursor movement uses a separate SSH connection and is not represented by the
video frame-gap or capture-ACK fields. A missing cursor channel fails the
connection rather than silently reverting to an embedded cursor.

To exercise the current cursor sources on the Surface without installing them,
run this command from an active display session:

```sh
/usr/bin/python3 lab/run_cursor.py
```

Add `--hold 180` to keep the RAM-loaded sender running for a three-minute
physical pointer check before recovery. The recovery timer includes this hold.

The runner interrupts the display, loads receiver code in RAM through pinned
SSH, injects pointer motion, and tests leave, reentry, and channel reconnection.
It restores the baseline sender through a temporary PC service override. When
the running sender is already a recovery copy, that copy is preserved. Otherwise
the baseline comes from committed host sources. Logs and recovery sources stay
under `/tmp/surface-latency-results/<time>-cursor/`. The test checks software
presentation and does not photograph the panel. The restored process runs the
baseline sender until the next service restart. Before testing a committed host
update, make sure the baseline sources match the installed receiver.
It does not install the cursor receiver or change the boot release.

## Measure decoder and presentation performance

The `lab/` scripts stop `surface-display.service`, run a test, and start the service again. They write results to `/tmp/surface-latency-results/<time>-<tag>/`. The repository has no analysis script. The results are raw NDJSON.

1. Copy the probes and the test clip to the Surface. The appliance keeps `/home/user` in RAM, so repeat this after every boot:

	```sh
	./surface ssh mkdir -p surface-latency-lab
	scp -q -F device/ssh_config lab/checksum_probe.py lab/replay_probe.py lab/receiver_trace.py lab/trace_core.py \
		lab/vblank_probe.py lab/motion_video.py lab/clip.frames surface:surface-latency-lab/
	```

	Git does not track `lab/clip.frames`. To record a new clip, run `lab/run_live.py`, then copy `clip.frames` from its result directory in `/tmp/surface-latency-results/` to `lab/clip.frames`.

2. Run the test you need:

	```sh
	python3 lab/run_checksum.py --tag mytest --runs 2
	python3 lab/run_replay.py --tag mytest --runs 5 --matrix decode:0,xv:0
	python3 lab/run_live.py --credits 3 --vblank-step 2 --pump-fps 30
	```

	- `run_checksum.py` decodes the clip and hashes every frame. With the tested clip, every run prints `"combined": "6ee345a523c1039a936cbdadc3a85bc1f1c21cf6e02582e5b96e9dbb3cb712b1"`.
	- `run_replay.py` records the decoder time per frame in `trace.decoder_ms`. On the appliance, the median is about 18.6 ms.
	- `run_live.py` streams test scenes and records the vblank of every presented frame in `frames.ndjson`.
