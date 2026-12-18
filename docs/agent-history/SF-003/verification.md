# SF-003 — independent verification (two read-only passes)

Requested by LOCAL_AGENT; the verifier inspected the helper, the admission guard, both receiver
copies, the tests and the bundle, and did not touch a device or modify files outside `/tmp`.

## Pass 1 — defects found (first build)

| # | Defect | Severity | Fix |
| --- | --- | --- | --- |
| 1 | Stale-lock TOCTOU: two helpers could both treat an `O_EXCL` lock as stale, unlink each other's fresh lock, and run concurrently | high (mutual exclusion + admission signal) | replaced with an advisory `flock(LOCK_EX\|LOCK_NB)`; the kernel releases it on death, so there is no staleness to judge |
| 2 | Lock leak if writing the lock content failed after `O_EXCL` create; unparsable content was treated as live → permanent denial | medium | write-failure now unlocks/closes; content is diagnostic only |
| 3 | Guard was `__main__`-gated, so `python3 -c 'import display_receiver; …'` bypassed admission; name-based scan missed it | high | guard moved to import time; marker `display_receiver` added; residual name-based evasion documented |
| 4 | Mountinfo `UnicodeDecodeError` was not caught (only `OSError`) | low (still fail-closed via `finally`) | `read_mountinfo()` converts decode/read errors to `InspectionError`; `main` refuses |
| 5 | Empty mount table accepted | low | `persistent_writable_mounts` raises on an empty table; `main` refuses |

## Pass 2 — fixes confirmed, two residual issues found

- Confirmed the flock lock removed the stale-lock race and the leak; confirmed the import-time guard
  closes the `import display_receiver` path; confirmed 100 tests OK at that point; confirmed the then
  current bundle's contents (15/15 hashes, doas 0400, no `lib/modules`).
- Residual 1: `release_lock` unlinked the path before unlock/close, allowing new openers to lock a
  different inode while the old one was still locked. **Fix:** never unlink on release; the file is
  diagnostic, and the guard admits when it is unlocked.
- Residual 2: `os.open(O_RDONLY)` on a FIFO could block, and a dangling symlink admitted. **Fix:**
  open with `O_NONBLOCK|O_NOFOLLOW` and require a regular file; both cases now fail closed.
- Residual 3: the then current bundle was built from pre-fix sources (one-line diff). **Fix:** rebuilt
  after all code and test changes.

## Final state

- Host suite: **103 tests OK**.
- Final bundle `3ebafb05ec29945c1ca55b23`: 15/15 manifest hashes verified; every embedded
  helper/admission/receiver/doas file hashes identically to the repository source (checked after the
  final build).
- The independent pass did not re-verify the final rebuild; that last check (source/bundle hashes) was
  performed by LOCAL_AGENT and is mechanically repeatable with the commands above.

## Still UNCERTAIN (hardware only)

doas parsing/enforcement on Alpine armv7, root execution of the helper and the `RESTART2` syscall on
the device, live flock behaviour under a real reboot, the installer preflight/install/rollback, and the
boot of this bundle. The Surface stayed powered off throughout.
