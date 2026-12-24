# RT-monitor

RT-monitor turns a Microsoft Surface RT (NVIDIA Tegra 3) into a second monitor for a Linux PC. The PC adds a 1366x768 virtual monitor to the GNOME desktop, encodes it as H.264 on the NVIDIA GPU, and sends it over a direct ethernet link. The Surface decodes each frame on the Tegra video decoder and shows it at the panel's native resolution.

The Surface boots a minimal appliance OS built from this repository. That OS runs no desktop, only SSH, Xorg, and the receiver. Nura (formerly postmarketOS) stays installed as a fallback and recovery OS.

**Want to try it?** You need a Surface RT, a USB ethernet adapter, a USB A-to-A cable, and a GNOME PC with an NVIDIA GPU. Read [Before you start](docs/install.md#before-you-start) first: with this guide, each cold start needs the PC and the cable. The [experimental release](https://github.com/ChiThang-50Cent/RT-monitor/releases/tag/v0.1.0-alpha.1) has a prebuilt OS, so you do not have to compile a kernel.

> [!WARNING]
> RT-monitor has run on one Surface RT only, the developer's. The prebuilt OS in the experimental release has booted in an emulator, not yet on a Surface.

```mermaid
flowchart LR
	subgraph PC
		M[Mutter virtual monitor] --> P[PipeWire capture] --> N[NVENC H.264] --> S[display_sender.py]
	end
	S -- SSH over USB ethernet, 10.42.0.1 to 10.42.0.2 --> R
	subgraph Surface RT appliance
		R[display_receiver.py] --> V[Tegra VDE decoder] --> X[Xv overlay, every 2nd vblank]
	end
```

## What works

These numbers come from `lab/` runs on the appliance OS in October 2026, with GStreamer 1.28.7. The current build uses GStreamer 1.28.3; in daily use it also presents 30 frames per second, with a median of about 75 ms from capture to visible. The published `v0.1.0-alpha.1` OS reaches only about 21 frames per second while the image moves, because of a receiver bug that is fixed in this repository:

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
- Speakers, microphone, and cameras do not work on the appliance. Touch input is not forwarded to the PC. The idle screen uses touch only for its own network diagnostics and recovery buttons; see [Read the idle screen](docs/operate.md#read-the-idle-screen). Built-in Wi-Fi is available as an optional image configuration for [LAN-local SSH debugging](docs/install.md#provision-optional-wi-fi-debugging).
- The PC and the Surface use the fixed private addresses `10.42.0.1` and `10.42.0.2`, and the Surface user is `user` with UID 10000. Settings of one particular Surface are in `device.conf` and `surface-known-hosts`, which Git ignores.

## Repository layout

| Path | Contents |
| --- | --- |
| `surface-gud/` | PC sender, Surface receiver, Xv presenter, the PC user service, and the audio tunnel |
| `appliance/` | Build, install, boot-select, recovery, and verification scripts for the appliance OS |
| `appliance/overlay/` | Files copied over the Alpine root filesystem |
| `bootloader/` | Boot configuration table (BCT), U-Boot configuration, and the boot menu patch |
| `tegra-vde-cache-sync/` | Kernel patch that skips a redundant cache sync in the Tegra video decoder |
| `lab/` | Latency, replay, and checksum tests |
| `tests/` | Tests that run on the PC without a Surface |
| `surface-kernel.config` | Kernel configuration, identical to the one Nura runs |

Git ignores these directories: `appliance/prepare.sh` creates `u-boot/`, `tegra30_debrick/`, `build-deps/`, and `.venv/`. `appliance/build.sh` writes finished builds to `releases/`. `nura/` holds the developer's images and device backups; you do not need it. `git clean -xfd` deletes all of them, so keep a copy of any release you still need.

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
| `appliance/overlay/etc/init.d/sysfs` | Modified from OpenRC, [BSD 2-Clause](LICENSES/OpenRC-BSD-2-Clause.txt) |
| `bootloader/u-boot-bootmenu.patch` | The license of the U-Boot file it changes |
| `tegra-vde-cache-sync/tegra-vde-cache-sync.patch`, `surface-kernel.config` | The Linux kernel's license, GPL-2.0 |
| `bootloader/surface-rt.bct` | Boot configuration data captured from the device. Not this project's work, and no license is granted for it. |

The build scripts download other software, such as Alpine packages and Wi-Fi firmware, under its own licenses. The files attached to a release contain such software too; the release notes say where its source is.
