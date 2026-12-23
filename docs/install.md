# Install RT-monitor

This guide turns a Microsoft Surface RT into a second monitor for a Linux PC. You build a small OS on the PC and add it to the Surface next to an existing Nura (postmarketOS) installation. Nura stays installed as the fallback.

Plan two to three hours, mostly downloads and one kernel build.

## Before you start

Know these limits first:

- **Every cold start needs the PC and a USB cable.** The Surface's own firmware does not start this OS. After each full power-off you load a boot loader over USB, which takes about a minute. The Surface can stay on; its screen turns off by itself. The developer's device boots without a cable, but that setup [cannot be reproduced from this repository](internal-efi.md).
- **Installing Nura erases Windows RT.** RT-monitor itself never formats or repartitions the Surface.
- **The boot data comes from one device.** `bootloader/surface-rt.bct` describes the memory of the developer's Surface. A unit with different memory chips may not start U-Boot with it. It is only loaded into RAM, so a power-off undoes it.
- **What was tested:** the build from an empty Ubuntu 26.04 system, and the installer against the boot partition of the official Nura image `20261217-1755`. The hardware runs an earlier build of the same OS with slightly different package versions. This exact path has not yet been completed on a second Surface. Please [report](https://github.com/ChiThang-50Cent/RT-monitor/issues) how it goes.

You need this hardware:

- A Microsoft Surface RT, the first model with Tegra 3. Surface 2 does not work.
- A USB ethernet adapter that Linux supports, and an ethernet cable to the PC. The tested adapter is `35b5:3500`.
- A USB A-to-A cable.
- A PC with an NVIDIA GPU, a free wired ethernet port, and about 25 GB of free disk space.

The PC runs GNOME on Wayland. The tested system is Ubuntu 26.04 on x86-64; the build scripts use its package names. Install the tools:

```sh
sudo apt install git curl docker.io build-essential pkg-config zstd cpio kmod \
	libssl-dev libdw1t64 libxml2-16 python3-dev python3-setuptools python3-venv \
	libpipewire-0.3-dev libspa-0.2-dev python3-gi gir1.2-gst-plugins-base-1.0 \
	gstreamer1.0-tools gstreamer1.0-pipewire gstreamer1.0-plugins-base \
	gstreamer1.0-plugins-bad usbutils
sudo usermod -aG docker,plugdev "$USER"
```

Log out and back in. Then check that GStreamer finds the NVIDIA encoder:

```sh
GST_REGISTRY=/dev/null gst-inspect-1.0 nvh264enc | head -3
```

## 1. Prepare the PC

Clone the repository to any directory and run the preparation script:

```sh
git clone https://github.com/ChiThang-50Cent/RT-monitor.git
cd RT-monitor
appliance/prepare.sh
```

It downloads the pinned kernel source, compiler, boot tools, and Alpine packages, about 2.5 GB, and builds the U-Boot boot loader. It does not need `sudo` and does not touch the Surface. If a download fails, run it again.

If it reports that a package `was replaced on the Alpine mirror`, Alpine has published a newer build within the same stable release. Pin the current versions and continue:

```sh
appliance/lock.sh --refresh
```

## 2. Load U-Boot on the Surface

You repeat this step after every full power-off.

1. With the Surface fully off, hold **Volume Up**, press **Power** for about 2 seconds, release Power, then release Volume Up about 2 seconds later. The panel stays black. This is APX mode.
2. Connect the Surface's USB port to the PC with the A-to-A cable.
3. Load U-Boot:

	```sh
	lsusb -d 0955:7130
	appliance/load-uboot.sh
	```

	`lsusb` must show the device. The script prints `U-Boot started`, and the Surface shows a boot menu. Use the volume buttons to move and the power button to select.

U-Boot runs from memory. Nothing on the Surface has changed yet.

> [!WARNING]
> Run `load-uboot.sh` only while the Surface is in APX mode. If `lsusb` shows the device and it vanishes after about 5 seconds, power off fully and start again.

If the script reports a checksum mismatch, your compiler produced a different binary than the tested one. Use the versions from Ubuntu 26.04.

## 3. Install Nura on the Surface

Skip this step if the Surface already runs Nura from its internal storage.

Follow the [Nura page for the Surface RT](https://wiki.nura.eco/wiki/Microsoft_Surface_RT_(microsoft-surface-rt)). The boot menu entry **mount internal storage** from step 2 exposes the internal storage to the PC as a USB disk, so you can write a `microsoft-surface-rt` image to it as the [Tegra page](https://wiki.nura.eco/wiki/Nvidia_Tegra_armv7_(nvidia-tegra-armv7)) describes. This erases Windows RT. Check the disk name twice before you write.

Then select **boot Linux from internal storage** in the boot menu. RT-monitor needs this from Nura:

- the user `user` with `sudo`, which the official images have;
- partition 1 as the FAT boot partition, mounted at `/boot`;
- an SSH server. Log in on the Surface and start it:

	```sh
	sudo systemctl enable --now sshd
	```

## 4. Connect the PC and the Surface

The Surface has one USB port. Unplug the A-to-A cable, plug in the ethernet adapter, and connect it to the PC.

1. On the PC, find the name of the wired connection and share it. The PC then has the address `10.42.0.1`:

	```sh
	nmcli connection show
	nmcli connection modify "Wired connection 1" ipv4.method shared
	nmcli connection up "Wired connection 1"
	```

2. On the Surface, set the address `10.42.0.2`:

	```sh
	sudo nmcli connection add type ethernet ifname eth0 con-name rt-monitor \
		ipv4.method manual ipv4.addresses 10.42.0.2/24 ipv4.gateway 10.42.0.1
	sudo nmcli connection up rt-monitor
	```

3. On the PC, run `ping -c 3 10.42.0.2`.

RT-monitor uses these two addresses throughout. They are private to this cable.

## 5. Set up SSH

The PC logs in with its own key and accepts only your Surface's host key:

```sh
ssh-keygen -t ed25519 -f ~/.ssh/surface_omp -N ''
ssh-copy-id -i ~/.ssh/surface_omp.pub user@10.42.0.2
ssh-keyscan -t ed25519 10.42.0.2 > surface-known-hosts
alias surface='ssh -i ~/.ssh/surface_omp -o UserKnownHostsFile=surface-known-hosts -o StrictHostKeyChecking=yes user@10.42.0.2'
surface true
```

The last command must finish without a question. The new OS takes over this host key, so `surface-known-hosts` stays valid. Git ignores the file.

## 6. Build the OS

```sh
appliance/build.sh
```

The first run compiles a kernel, which took about 11 minutes on the tested PC. Later runs skip it. The last line names the release, for example `published /home/you/surface-releases/0123456789ab`. Below, `<id>` stands for that last part.

## 7. Copy the OS to the Surface

```sh
surface mkdir -p appliance-release
scp -r -i ~/.ssh/surface_omp -o UserKnownHostsFile=surface-known-hosts \
	~/surface-releases/<id> user@10.42.0.2:appliance-release/
ssh -t -i ~/.ssh/surface_omp -o UserKnownHostsFile=surface-known-hosts user@10.42.0.2 \
	sudo sh appliance-release/<id>/surface-install.sh appliance-release/<id>
```

Enter the Nura password when `sudo` asks. The installer refuses to run on anything but a Surface RT. It adds files to the boot partition and does not change Nura's. The output ends like this:

```text
staged appliance-<id>; Nura boot files unchanged
on the PC, set BOOT_UUID=1234-ABCD in device.conf
DEFAULT surface-rt
LABEL surface-rt
LABEL appliance-<id>
```

Create `device.conf` on the PC with the value that *your* Surface printed. The PC scripts find the Surface's disk only by this value:

```sh
cp device.conf.example device.conf
"${EDITOR:-nano}" device.conf
```

## 8. Start the OS

1. On the Surface, run `sudo poweroff`. Never cut the power while Nura runs.
2. [Load U-Boot](#2-load-u-boot-on-the-surface) and select **mount internal storage**.
3. On the PC, make the new OS the default:

	```sh
	appliance/recovery-pc.sh status
	appliance/recovery-pc.sh select <id>
	```

	`select` prints `DEFAULT appliance-<id>`.

4. Press a button on the Surface to leave the disk mode, then select **boot Linux from internal storage**.
5. When the screen shows **Surface RT display**, replace the A-to-A cable with the ethernet adapter.
6. Check the result:

	```sh
	appliance/verify-boot.sh <id>
	```

	The last line is `result: PASS`.

If the OS does not start, follow [Recover when the appliance does not boot](operate.md#recover-when-the-appliance-does-not-boot).

## 9. Start the second monitor

```sh
sh surface-gud/build-cursor-capture.sh
surface-gud/install-service.sh
```

GNOME shows a new 1366x768 monitor within a few seconds, and the Surface displays it. The service starts with your desktop session. If you move the checkout, run `install-service.sh` again.

If no monitor appears, read the log:

```sh
journalctl --user -u surface-display.service -f
```

Daily use, updates, and recovery are in [Use and maintain RT-monitor](operate.md).

## Provision optional Wi-Fi debugging

Use a WPA-PSK AP whose IPv4 subnet does not overlap `10.42.0.0/24`, including wider prefixes. Wi-Fi does not install a gateway or change DNS. The display sender continues to use USB Ethernet at `10.42.0.2`. A captive portal, enterprise authentication, or WPA3-only setup needs an operator-managed standard supplicant configuration and is not supported by the WPA-PSK helper.

1. Create a configuration outside the checkout. The hidden prompt accepts an ASCII passphrase or a 64-digit hexadecimal PSK:

	```sh
	python3 appliance/provision-wifi.py --ssid 'YOUR_WIFI_SSID' \
		--output "$HOME/.config/surface-appliance/wpa_supplicant.conf"
	```

	The helper derives the PSK without writing the passphrase or printing either secret. The resulting PSK is password-equivalent. Do not put it in Git, command arguments, a release directory, or a bug report.

2. After separately authorizing installation and verifying the Surface boot partition by the `BOOT_UUID` in `device.conf`, set `BOOT` to its mounted root. Do not use partition 2, a guessed device, or an unverified mount. Copy the configuration as an explicit owner action:

	```sh
	sudo install -d -m 0700 "$BOOT/appliance/identity"
	sudo install -m 0600 "$HOME/.config/surface-appliance/wpa_supplicant.conf" \
		"$BOOT/appliance/identity/wpa_supplicant.conf"
	sync
	```

	The image builder and bundle installer do not perform this step. FAT does not enforce per-file modes or encrypt secrets. The initramfs mounts the boot volume root-only with `fmask=0177,dmask=0077`, and the service copies the config into root-only `/run/surface-wifi` with mode `0600`.

3. Install the image as described above, then follow [Connect over built-in Wi-Fi](operate.md#connect-over-built-in-wi-fi). Without a configuration, Wi-Fi stays disabled. An absent device, unavailable AP, or bad credentials cannot delay SSH or the display runlevel.

Hardware Wi-Fi remains unverified until a separately authorized Surface boot proves firmware load, association, DHCP, pinned SSH without USB Ethernet, reconnect, and cold-boot recovery. Building an image does not establish any of those results.
