# SF-002 — bounded host-side USB broker (design, not implemented)

Status: design for owner review. Nothing is installed, no systemd unit or socket exists yet.

## Why

SF-002 found that the DSH sandbox has no device-grant option: `dsh-sandbox-local` emits `--dev /dev`
plus a plain `--bind` for extra roots, and a plain bind of `/dev/bus/usb` is denied by bwrap's device
cgroup (`docs/agent-history/SF-002/sandbox-usb.md`). Staying sandboxed while touching USB therefore
requires a process **outside** the sandbox that owns the device and exposes only named operations.
That process is also the natural home for the Phase 4 controller's USB verbs.

## Position in the architecture

```
agent (bwrap, no /dev/bus/usb)
  │  newline-delimited JSON over AF_UNIX
  ▼
surface-usb-broker  (systemd user unit, outside the sandbox, group surfacectl)
  │  pyusb + fixed argv subprocesses
  ▼
/dev/bus/usb/…   APX 0955:7130   U-Boot 0955:701a
```

The agent can reach a UNIX socket under `$XDG_RUNTIME_DIR` because the sandbox only makes `/`
read-only; connecting to a socket is not a file write. The socket is created `0600` in a `0700`
directory, so only the same user can connect.

## Interface

One request per line, one JSON object response per line, one client at a time (exclusive lock with a
timeout). Every request carries `op`; unknown fields are rejected. Server-side timeouts bound every
operation, and every result is a structured event with a monotonically increasing `seq`.

| `op` | Arguments | Effect |
| --- | --- | --- |
| `status` | — | Reads USB metadata only: list of `{vid,pid,bus,address,product,serial}`, plus derived `state` (`APX`, `UBOOT`, `LINUX_GADGET`, `USB_ABSENT`) |
| `apx_load` | `sha256` | Refuses unless exactly one `0955:7130` is present and the U-Boot file's sha256 equals both the argument and `UBOOT_SHA256` from `appliance/load-uboot.sh`; then runs the existing script as a fixed argv with a timeout |
| `fastboot` | `verb` ∈ {`status`,`boot-appliance`,`boot-nura`,`recovery`,`reboot-apx`,`reset`} | Refuses unless exactly one `0955:701a` is present; sends `fastboot oem board:<verb>`; checks the textual OKAY response before reporting success |

Boot and reset are **two-phase**: `prepare` returns the resolved plan and the U-Boot side answers OKAY
without acting; the broker only sends `commit` after that round-trip succeeds. A lost response means
the action never happens, which is the "verify command-response completion" guarantee the review
asked for. This is needed because the U-Boot fastboot loop has no completion callback
(`fb_command.c:204-211`).

There is no `exec`, no shell, no path argument, no `download`, and no `flash`. The APX verb cannot
choose a U-Boot file; the Fastboot verb cannot choose a partition.

## Safety rules

- **Identity before action:** each verb re-enumerates and matches the exact VID/PID; a device that
  changes identity mid-operation aborts the verb.
- **One action at a time:** the lock covers enumeration + action; a second client waits or fails fast.
- **No retries on a wedged boot ROM:** `apx_load` performs at most one `nvflash` attempt, matching
  the existing `load-uboot.sh` rule. A failed upload is reported, not retried.
- **Bounded output:** stdout/stderr captured, truncated, and returned as text; the broker never
  streams an interactive session.
- **No privilege escalation:** the broker runs as the owner's user in group `surfacectl`; it needs no
  root. The udev rule in `lab/host/99-surfacectl.rules` grants group access to the two IDs only.
- **Host integrity:** the U-Boot file path is fixed at build/install time (not supplied per call);
  the hash check comes from the repository's own `load-uboot.sh` constant.

## Deployment (owner action, not performed)

1. Install the udev rule and group (`lab/host/99-surfacectl.rules`).
2. Install a user unit `surface-usb-broker.service` with `Restart=on-failure`,
   `NoNewPrivileges=yes`, `PrivateTmp=yes`, `ProtectSystem=strict`, `ProtectHome=no` (it reads the
   repo), `RestrictAddressFamilies=AF_UNIX`.
3. The unit runs `python3 <repo>/surfacectl/usb_broker.py --socket %t/surfacectl/usb.sock`.

## What is deliberately not decided yet

- Whether the broker exposes Fastboot at all before the RAM-only U-Boot variant exists (it would
  reject every verb on the current binary because `oem board` is not compiled in).
- Whether the broker should also own the APX *entry* request (it cannot: entering APX needs root on
  the device).
- The exact log retention policy; structured events should follow the Phase 4 controller format.
