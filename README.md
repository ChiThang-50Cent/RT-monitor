# RT-monitor

RT-monitor turns a Microsoft Surface RT (NVIDIA Tegra 3) into a second monitor for a Linux PC. The PC adds a 1366x768 virtual monitor to the GNOME desktop, encodes it as H.264 on the NVIDIA GPU, and sends it over a direct ethernet link. The Surface decodes each frame on the Tegra video decoder and shows it at the panel's native resolution.

The Surface boots a minimal appliance OS built from this repository. That OS runs no desktop, only SSH, Xorg, and the receiver. Nura (formerly postmarketOS) stays installed as a fallback and recovery OS.

**Want to try it?** You need a Surface RT, a USB ethernet adapter, a USB A-to-A cable, and a GNOME PC with an NVIDIA GPU. Read [Before you start](docs/install.md#before-you-start) first: with this guide, each cold start needs the PC and the cable. The [experimental release](https://github.com/ChiThang-50Cent/RT-monitor/releases/tag/v0.2.0-alpha.1) has a prebuilt OS, so you do not have to compile a kernel.

> [!WARNING]
> RT-monitor has run on one Surface RT only, the developer's.

```mermaid
flowchart LR
	subgraph PC
		M[Mutter virtual monitor] --> P[PipeWire capture] --> N[NVENC H.264] --> S[display_sender.py]
	end
	S -- SSH over USB ethernet, or over Wi-Fi --> R
	subgraph Surface RT appliance
		R[display_receiver.py] --> V[Tegra VDE decoder] --> X[Xv overlay, every 2nd vblank]
	end
```

## What works

These numbers come from `lab/` runs on the appliance OS in October 2026, with GStreamer 1.28.7. The current build uses GStreamer 1.28.3; in daily use it also presents 30 frames per second, with a median of about 75 ms from capture to visible. The older `v0.1.0-alpha.1` OS reaches only about 21 frames per second while the image moves:

| Measurement | Result |
| --- | --- |
| Presented frames per second | 30.0 |
| Frame intervals that are exactly 2 vblanks | 94% |
| Decoder time per frame, median | 18.6 ms (stock kernel: 30.8 ms) |
| Capture to visible on the Surface, median and p95 | 80 ms and 99 ms |
| Decoded frames identical to the stock decoder | 300 of 300 |

The panel refreshes at 61.78 Hz, not 60 Hz. At 30 frames per second, about 6% of video frames wait 3 vblanks instead of 2, so video motion is not perfectly even. When nothing on the monitor changes for 2 seconds, the sender drops to 5 frames per second. In 20-second samples on the device, the receiver then used about 19% of one core, down from 63% when it repeated the image at 30 frames per second.

The current sender captures cursor metadata separately and sends it over a second pinned SSH connection. The Surface draws the cursor above keyed video without copying decoded pixels. Cursor movement no longer waits for video admission, decoding, or the presentation queue. Update both endpoints and build the host cursor helper before using this path.

## Limits

- Each cold start needs the PC: you load U-Boot over the A-to-A cable, then the Surface boots from its internal storage. The developer's own device starts with the Power button alone, in about 33 seconds, through an [internal EFI boot chain](docs/internal-efi.md). The same should be possible on other devices, but the tools for it are not finished; see [what is missing](docs/internal-efi.md#what-another-surface-still-needs).
- The Surface has one USB port, so the A-to-A cable and the ethernet adapter take turns.
- The microphone and the cameras do not work on the appliance. The speakers need a PC service and a release newer than `v0.2.0-alpha.1`; see [Play sound on the Surface](docs/operate.md#play-sound-on-the-surface). Touch input is not forwarded to the PC. The idle screen uses touch only for its own buttons, which choose a Wi-Fi network, pair a PC, and recover the connection; see [Read the idle screen](docs/operate.md#read-the-idle-screen). Wi-Fi is optional: the display uses it when the ethernet cable does not answer; see [Set up Wi-Fi](docs/install.md#set-up-wi-fi). Once the Surface is in a Wi-Fi network, you can also [connect a new PC without a cable](docs/operate.md#connect-a-new-pc-without-a-cable).
- On the ethernet cable, the PC and the Surface use the fixed private addresses `10.42.0.1` and `10.42.0.2`, and the Surface user is `user` with UID 10000. `./surface setup` stores the keys and settings of your Surface in `device/`, which Git ignores.

## Repository layout

| Path | Contents |
| --- | --- |
| `surface` | One command to set up, update, and repair the Surface from the PC |
| `surface-gud/` | PC sender, Surface receiver, Xv presenter, the PC user service, and the speaker output |
| `appliance/` | Build, install, boot-select, recovery, and verification scripts for the appliance OS |
| `appliance/overlay/` | Files copied over the Alpine root filesystem |
| `bootloader/` | Boot configuration table (BCT), U-Boot configuration, and the boot menu patch |
| `tegra-vde-cache-sync/` | Kernel patch that skips a redundant cache sync in the Tegra video decoder |
| `tps65910-shutdown/` | Kernel patch that stops the Surface from hanging when it shuts down or restarts |
| `wm8962-sysclk/` | Kernel patch that keeps the clock of the audio codec on, without which the speakers are silent |
| `lab/` | Latency, replay, and checksum tests |
| `tests/` | Tests that run on the PC without a Surface |
| `surface-kernel.config` | Kernel configuration, identical to the one Nura runs |

Git ignores these directories: `./surface setup` creates `device/`. `appliance/prepare.sh` creates `u-boot/`, `tegra30_debrick/`, `build-deps/`, and `.venv/`. `appliance/build.sh` writes finished builds to `releases/`. `nura/` holds the developer's images and device backups; you do not need it. `git clean -xfd` deletes all of them, so keep a copy of any release you still need.

## Documentation

- [Install RT-monitor](docs/install.md) sets up the PC, builds the appliance OS, and boots it for the first time.
- [Use and maintain RT-monitor](docs/operate.md) covers daily power-on, switching to Nura and back, recovery, updates, and measurements.
- [Internal EFI boot](docs/internal-efi.md) covers starting with the Power button alone, and what is missing for other devices.
- [Appliance design](appliance/DESIGN.md) explains why the appliance OS is built this way.
- [Decision log](appliance/decisions.tsv) records each build and test step with its evidence.
- [Display stream details](surface-gud/README.md) describes the sender and receiver protocol.

## License

Copyright (C) 2026 Thang Nguyen Chi. RT-monitor is licensed under the [GNU General Public License, version 2 only](LICENSE) (`GPL-2.0-only`), except for these files:

| File | License |
| --- | --- |
| `bootloader/u-boot-bootmenu.patch` | The license of the U-Boot file it changes |
| `tegra-vde-cache-sync/tegra-vde-cache-sync.patch`, `tps65910-shutdown/tps65910-shutdown.patch`, `wm8962-sysclk/wm8962-sysclk.patch`, `surface-kernel.config` | The Linux kernel's license, GPL-2.0 |
| `bootloader/surface-rt.bct` | Boot configuration data captured from the device. Not this project's work, and no license is granted for it. |

The build scripts download other software, such as Alpine packages and Wi-Fi firmware, under its own licenses. The files attached to a release contain such software too; the release notes say where its source is.
