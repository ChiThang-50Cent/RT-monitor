# Internal EFI boot

This is how the developer's own Surface boots without a cable: press **Power**, and the display is up in about 33 seconds.

> [!IMPORTANT]
> The build and install steps below work only for the developer's Surface today. They need boot files that are not in Git, and some of those are not this project's to redistribute. On any other Surface, follow [Install RT-monitor](install.md). [What another Surface still needs](#what-another-surface-still-needs) lists the gaps.

## How it works

The Surface RT starts only software that Microsoft signed. The boot chain therefore passes through several programs:

1. The firmware starts Microsoft's Windows Boot Manager, which it trusts.
2. A debug policy, installed once from a USB stick, lets the Boot Manager start a program that Microsoft did not sign.
3. That program is [BootShim](https://github.com/Evan-Haug/surface-rt-linux-bootshim). When the firmware refuses a file as a security violation, BootShim loads the file itself.
4. `surface-boot.efi`, from this repository, starts the kernel. It replaced an EFI shell that waited about 130 seconds, which cut the cold boot from about 169 to 33 seconds.
5. The kernel starts the appliance OS.

BootShim helps only when the refusal is a security violation. A kernel that is not a well-formed signed file is refused as invalid, and the boot stops. `appliance/efi_kernel.py` therefore signs the kernel. The firmware does not have to trust the key, so each build makes a new one and throws it away.

A Surface that is prepared like this accepts untrusted boot software. Do not keep sensitive data on it.

## What another Surface still needs

The chain does not depend on anything unique to the developer's device, so it should work on another Surface RT. Nobody has tried. These parts are missing:

| Gap | Planned change |
| --- | --- |
| The installer requires `extlinux/extlinux.conf`, which a fresh Nura installation does not have | Drop that requirement for full bundles |
| The SSH keys of the Surface and the PC reach the boot partition only through Nura | Create the keys on the PC and install them with the bundle |
| No tool collects the boot files | Download what is public, and check the Microsoft files that the user supplies |
| The steps for the one-time USB unlock are not written | Add them to the installation guide |

The boot files come from these places:

| File | Source | Can this project ship it? |
| --- | --- | --- |
| Windows Boot Manager, its two fonts, the boot configuration template, and the debug policy | The [Tegra Jailbreak USB](https://windows-rt-devices.gitbook.io/windows/tools/tegra-jailbreak-usb) package | No, they belong to Microsoft |
| BootShim | [Its v1.0.0 release](https://github.com/Evan-Haug/surface-rt-linux-bootshim/releases/tag/v1.0.0), GPL-2.0. The developer's Surface runs a build that only adds logging. | Yes, with its source |
| The EFI shell that `surface-boot.efi` falls back to | An OpenRT image of about 1 GB | Unclear, so it should be downloaded from there |
| `surface-boot.efi`, kernel, and OS | This repository | Yes, except that `surface-boot.efi` contains the shell above |

About the USB unlock:

- It needs a USB stick, but no cable to the PC and no Windows on the Surface.
- It does not turn Secure Boot off. The policy is stored in the firmware's own variables, so erasing the internal storage should not remove it. That order has not been tested.
- According to the Tegra Jailbreak USB guide, a Surface that received Windows updates after October 2016 refuses the policy until its internal storage is erased. The built-in recovery is not enough.

## What you need

- The tested Surface and its rescue USB stick. Keep that stick unchanged. This procedure does not update firmware and is not a general installer.
- The proven boot files in `nura/coldboot/nv-efi-kernel-probe/`: `manifest.json` and the complete `package/`. The builder verifies their hashes. Do not commit device backups or private recovery material.
- `sbsigntool`, `openssl`, `device/device.conf` from `./surface setup`, and the LLVM toolchain that `appliance/prepare.sh` downloads.

There are two kinds of bundle:

| Bundle | Built from | Needs on the boot partition |
| --- | --- | --- |
| Full | A release from `appliance/build.sh` | About 195 MiB free |
| Extension | The source overlay, above the frozen base `6258b2a5368a` | The base, and about 27 MiB free |

After a full bundle with network updates runs, later releases do not need this page: [`./surface update`](operate.md#update-the-appliance) sends them over Ethernet. Install a bundle again only to change the EFI boot files.

**Use a full bundle.** The developer's Surface runs one, `3f74638703d6aeda2afbb7c4`, since 2026-12-24. It boots with the Power button and passes `verify-boot.sh`. Power confirmation and touch have not been checked in it.

Another extension can hardly be built. That takes the base `rootfs.squashfs`, the matching `~/.cache/surface-appliance/out/kernel/`, and the Alpine edge packages in `appliance/packages-6258b2a5368a.lock`. The PC copies of the packages are lost, and Alpine has deleted many of them. The installer still accepts extension bundles and restores their backups.

## Make room for the first full bundle

The developer's boot partition held two full releases, `6258b2a5368a` and the older `6e2b4c361472`. The older one had to go before a full bundle fit. These steps were done on 2026-12-24. The partition has 47 MiB free again, so the next full bundle needs room too. Copy everything to the PC before you delete anything.

1. Bring the Surface to **mount internal storage** as in steps 3 to 5 of [Build and install](#build-and-install).
2. Copy the whole boot partition to the PC and check the base. The mount is read-only:

	```sh
	P1=/dev/disk/by-uuid/$(sed -n 's/^BOOT_UUID=//p' device/device.conf)
	udisksctl mount -b "$P1" -o ro
	mkdir -p releases
	cp -r "$(findmnt -no TARGET "$P1")" releases/p1-backup
	udisksctl unmount -b "$P1"
	(cd releases/p1-backup/appliance/6258b2a5368a && sha256sum -c SHA256SUMS)
	cp -r releases/p1-backup/appliance/6258b2a5368a releases/
	```

	Continue only if every line says `OK`. `releases/p1-backup` contains the Surface's private SSH host key and Wi-Fi key; do not share it.

3. Make sure the older release is not the RAM U-Boot default, then delete it:

	```sh
	appliance/recovery-pc.sh select 6258b2a5368a
	udisksctl mount -b "$P1"
	rm -r "$(findmnt -no TARGET "$P1")/appliance/6e2b4c361472"
	udisksctl unmount -b "$P1"
	```

	Its RAM U-Boot menu entry stays but no longer starts. Every existing backup under `nura/coldboot/` records this release as a protected file, so `restore` refuses those backups until you copy `6e2b4c361472` back from `releases/p1-backup`. The backup of the next install does not have this limit.

## Build and install

1. From the PC checkout, build a release and package it:

	```sh
	appliance/build.sh
	python3 appliance/build-internal-efi.py --release releases/<release-id> --out releases/internal-efi
	```

	The builder prints the bundle's own release ID and path. It does not install anything onto the Surface. Packaging the same release twice gives the same ID. The bundle contains Microsoft files; do not publish it.

	Without `--release` it builds an extension. `--payload-from releases/internal-efi/<old-id>` reuses the extension, initramfs, kernel, and device tree of an old extension bundle and changes only the shared EFI files.

2. Set `BUNDLE` to the printed path and choose a new backup directory on the PC:

	```sh
	BUNDLE="$PWD/releases/internal-efi/<id>"
	BACKUP="$PWD/nura/coldboot/internal-efi-backup-$(date +%Y%m%d-%H%M%S)"
	```

3. Enter APX on the Surface and connect the A-to-A cable.
4. Run `appliance/load-uboot.sh`.
5. Select **mount internal storage** in the U-Boot menu.
6. Inspect the target and bundle:

	```sh
	python3 appliance/install/internal-efi-pc.py inspect --bundle "$BUNDLE"
	```

	The tool must identify the USB-exposed internal FAT partition with the `BOOT_UUID` from `device/device.conf` and report enough free space. For an extension it also verifies the preserved base. Do not substitute a guessed `/dev/sdX` path.

7. Install the candidate:

	```sh
	python3 appliance/install/internal-efi-pc.py install --bundle "$BUNDLE" --backup "$BACKUP"
	```

	The backup stays on the PC. Keep it for recovery. The installer changes only its declared files on the boot partition. It does not format, repartition, change firmware variables, or write partition 2.

8. Wait for successful verification and unmount before leaving USB disk mode.
9. Power off the Surface, disconnect the A-to-A cable, and reconnect the ethernet adapter.
10. Press and release **Power** without a Volume button or boot USB.

## Check the new boot

A bundle stays a candidate until these checks pass on the Surface. Building and testing on the PC does not prove them. Record any check you did not observe as unverified.

1. Linux starts without menu input, and pinned SSH reports the new `appliance.release` in `/proc/cmdline`.
2. The display stream resumes with advancing real visible ACKs.
3. A short Power press while streaming toggles the backlight without losing the network.
4. Holding Power for about 3 seconds shows the confirmation. Releasing it then does not cancel.
5. Pressing Power again before the 30-second countdown expires cancels, restores the screen state, and reconnects the stream.
6. After the checks above, an expired countdown shuts the Surface down cleanly, and Power alone starts it again.

## Continue after an interrupted install

If the cable, the power, or the PC fails during an install or a restore, do not start the Surface from the Power button.

1. Mount the internal storage again as in steps 3 to 5 of [Build and install](#build-and-install).
2. Repair the file system, and delete what the repair salvaged:

	```sh
	P1=/dev/disk/by-uuid/$(sed -n 's/^BOOT_UUID=//p' device/device.conf)
	udisksctl unmount -b "$P1"    # only if the desktop mounted it
	sudo fsck.vfat -a "$P1"
	udisksctl mount -b "$P1"
	rm -f "$(findmnt -no TARGET "$P1")"/FSCK*.REC
	udisksctl unmount -b "$P1"
	```

3. Repeat the same command with the same `BUNDLE` and `BACKUP`, or restore from `BACKUP`.

If `BACKUP` has no `receipt.json`, the install stopped before it wrote anything to the Surface. Choose a new `BACKUP` directory and install again; there is nothing to restore.

## Restore the previous boot files

Enter APX again, load RAM U-Boot, select **mount internal storage**, and run:

```sh
python3 appliance/install/internal-efi-pc.py restore --backup "$BACKUP"
```

Wait for verification and unmount before leaving USB disk mode. The restore uses the saved hashes and original absences. It refuses unknown changes rather than delete unrelated files.

`recovery-pc.sh restore` is a different command: it restores `extlinux.conf`, not the EFI chain. Changing its `DEFAULT` affects RAM U-Boot boots only.
