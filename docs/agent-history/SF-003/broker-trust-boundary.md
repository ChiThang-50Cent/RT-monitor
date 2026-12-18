# SF-003 — USB broker trust boundary (review of the SF-002 design)

Status: design correction for owner review. The broker is **not implemented or installed**. The
current full-access agent session is a temporary convenience, not the production security model.

## The risk the SF-002 design had

SF-002 proposed running `python3 <repo>/surfacectl/usb_broker.py` as a user service and letting
`apx_load` execute `<repo>/appliance/load-uboot.sh`. The repository is writable by the agent (it is
the working tree). A broker outside the sandbox executing repository content would turn "agent can
write files" into "agent runs code with host USB access" — a sandbox escape. The design is corrected
below.

## Trust boundary

```
agent (sandboxed, workspace-write)         untrusted input
  │ AF_UNIX, newline JSON, 0600 socket
  ▼
broker (user service, no repo access)      validates every field, owns the lock
  │ fixed argv, absolute paths, scrubbed env
  ▼
pinned artifacts under /usr/local/lib/surfacectl (root-owned, 0444/0755)
  │
  ▼
/dev/bus/usb  (group surfacectl, only 0955:7130 and 0955:701a)
```

Rules, all mandatory:

1. **Nothing is executed from the repository at runtime.** The broker, the loader scripts and the
   payloads are installed to `/usr/local/lib/surfacectl/` by an owner-run installer, owned by root,
   not writable by the agent's user. The service's `WorkingDirectory` is `/`, and `ProtectHome=yes`
   keeps `/home` out of its view entirely.
2. **Integrity pinning.** The installer writes `/usr/local/lib/surfacectl/artifacts.sha256` (mode
   0444) listing every installed file. The broker re-hashes every artifact at service start and
   before each use; a mismatch is a hard failure, never a fallback. The U-Boot binary keeps its
   proven hash `269262c1…`; a future RAM-only variant gets its own pinned entry, never a replacement.
3. **Fixed commands only.** `apx_load` runs one fixed argv built from absolute installed paths
   (fusee launcher, payload, nvflash, BCT, U-Boot); `fastboot` runs one fixed argv with a verb from a
   closed set. No `PATH` lookup, no shell, no user-supplied path, no `oem run`.
4. **Environment is rebuilt, not inherited.** The broker runs children with a minimal environment
   (`PATH=/usr/bin:/bin`, `HOME=/`, `LC_ALL=C`) and closes inherited descriptors.
5. **Input validation.** One JSON object per line, ≤ 4096 bytes, unknown keys rejected, `op` and
   `verb` from closed sets, one client at a time, per-call timeout. The socket lives in a `0700`
   directory and is `0600`; peer credentials are checked (`SO_PEERCRED` uid must equal the service
   owner).
6. **Two-phase destructive verbs** (prepare/commit, SF-002 decision 4), with the states
   `PREPARED`, `COMMIT_SENT`, `UNKNOWN_OUTCOME`, `VERIFIED_TRANSITION`. An ambiguous commit is never
   retried automatically; it is reported for owner action.
7. **Unit hardening.** `NoNewPrivileges=yes`, `PrivateTmp=yes`, `ProtectSystem=strict`,
   `ProtectHome=yes`, `RestrictAddressFamilies=AF_UNIX`, `ReadWritePaths=/run/user/1000/surfacectl`.
   The broker needs no root; `group surfacectl` is the only privilege it has.

## Install layout (owner action)

```
/usr/local/lib/surfacectl/
  usb_broker.py               0755 root:root   (the only executable)
  load_uboot.py               0755 root:root   (fixed-argv loader wrapper; no repo imports)
  u-boot-dtb-tegra.bin        0444 root:root   sha256 269262c1…
  surface-rt.bct              0444 root:root
  fusee-launcher.py           0555 root:root
  uart_payload_n7.bin         0444 root:root
  nvflash                     0555 root:root
  artifacts.sha256            0444 root:root
/usr/local/share/surfacectl/
  receipt.json                0444 root:root   (install time, source commits, hashes)
```

The installer verifies `artifacts.sha256` after copying and refuses to finish if any file differs.
`surfacectl/artifacts.sha256` is generated at build time from the reviewed sources; the owner reviews
the diff before installing.

## Retiring the temporary full-access session

The owner granted this session `danger-full-access` so USB could be reached. Once the broker exists,
the production path is `workspace-write` + broker. Retire the grant when:
1. the broker is installed and passes `status` with a known USB device;
2. the udev rule is installed and the group verified;
3. one APX load and one Fastboot round-trip have been performed through the broker.

Until then the grant is documented as temporary in the handoff, and no security setting is changed
by this task.

## Residual risks

- The broker grants the agent indirect control of the two USB identities. A confused-deputy attack is
  bounded by the verb set, not eliminated.
- The udev group sees the two device nodes; another local user in `surfacectl` could bypass the
  broker. The group should contain only the owner's account.
- USB device firmware is outside this boundary; loading a U-Boot variant is still an owner-approved
  action.
- A broker crash leaves no USB control; the service restarts, and an in-progress commit state is
  reported as `UNKNOWN_OUTCOME`, never retried.
