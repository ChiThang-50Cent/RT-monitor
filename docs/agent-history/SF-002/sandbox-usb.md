# SF-002 — sandbox and USB access findings (read-only)

Date: 2026-11-30T00:38–00:50 +07:00. Host: DSH 0.2.3-alpha.2, profile `video-web`.
No host security setting, profile, or udev rule was changed. Everything below is inspection or a
throwaway `bwrap` invocation.

## Naming

The review refers to the "OMP sandbox". The agent harness in this session is DeepSeek Harness (DSH)
0.2.3-alpha.2; the repository's older note "OMP forbids remote deployment"
(`nura/coldboot/decisions.tsv`, 2026-10-25) refers to a previous environment that is not present in
this checkout. The analysis below covers the harness that actually produced the earlier
`/dev/bus/usb` restriction (bubblewrap under DSH).

## How the restriction was produced

The first SF-001 session ran with `/proc/1/comm` = `bwrap`, a private devtmpfs, and no
`/dev/bus/usb`. The sandbox provider is `@deepseek-ai/dsh-sandbox-local`, whose profile function
builds (source: `node_modules/@deepseek-ai/dsh-sandbox-local/lib/index.js:24-40`):

```
--ro-bind / /
--dev /dev
--unshare-pid
--proc /proc
--die-with-parent
[--tmpfs /tmp, then --bind <writable root> for workspace-write]
```

`--dev /dev` installs a **new** devtmpfs with only the basic nodes, so the host's `/dev/bus/usb`
disappears inside the sandbox. The vocabulary is filesystem-only: the policy service
(`@deepseek-ai/dsh-sandbox-policy`) exposes `mode`, `workspaceRoot` and `additionalWritableRoots`;
the local provider exposes only `runnerCommand`, `runnerFailureSignatures`, `probeTimeoutMs`
(`docs/config-catalog.md`). There is **no** device-grant option.

## Experiments (throwaway bwrap, no profile change)

| Invocation | Result |
| --- | --- |
| `--dev /dev`, list `/dev` | `core fd full null ptmx pts random shm stderr stdin stdout tty` — no `bus` |
| `--dev /dev --bind /dev/bus/usb /dev/bus/usb`, `ls` | nodes visible, owned `nobody:nogroup` |
| same, `open("/dev/bus/usb/001/001", O_RDONLY)` | **EACCES** — bwrap's device cgroup denies char 189:* |
| `--dev /dev --dev-bind /dev/bus/usb /dev/bus/usb`, same open | **ok** — `--dev-bind` adds the device to the allowlist |
| `--bind` without `--dev` | **EACCES** |
| pyusb enumeration inside the sandbox (with or without the bind) | 11 devices — enumeration reads sysfs; it does **not** prove device access |

The last row matters: `usb.core.find(find_all=True)` can list devices without opening them. The only
valid proof of USB access is opening the node (or a real descriptor read) once an APX device exists.

## Conclusion

1. **No narrow in-sandbox USB grant exists in this version.** `additionalWritableRoots:
   ["/dev/bus/usb"]` would make DSH emit `--bind`, which the experiment shows is denied by the
   device cgroup; only `--dev-bind` works, and no DSH setting emits it.
2. The options are therefore:
   - **A. Out-of-sandbox broker (recommended).** A small host service outside bwrap owns USB access
     and exposes a fixed-verb UNIX socket. The agent stays sandboxed and can reach the socket
     because `/run/user/1000` is visible under `--ro-bind / /`. This is the least-privilege design
     and matches the Phase 4 controller.
   - **B. Per-call `danger-full-access`.** Runs the whole command unconfined; it is not "narrow" and
     the approval prompt is currently disabled. Acceptable only as an owner-driven one-off.
   - **C. A DSH provider change** (custom `runnerCommand` that rewrites the bind to `--dev-bind`).
     It asserts full enforcement and is global to every sandboxed command; not recommended.
3. The owner's current session grant is `danger-full-access` (whole session unconfined). It works —
   `/dev/bus/usb`, pyusb and `journalctl -k` are available — but it is broader than the USB need.
   Returning to `workspace-write` plus broker A is a security-setting change that needs the owner's
   decision; this document does not change it.

## Impact on this session

USB access is currently available because the owner granted full file access; `udevadm`, pyusb and
`/dev/bus/usb` all work. Nothing in SF-002 depends on that grant remaining in place: the broker is
specified so the lab can run sandboxed.
