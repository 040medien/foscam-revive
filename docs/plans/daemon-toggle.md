# Plan — Admin-toggleable shell daemon (off by default)

**Status:** design validated (T1), implementation not started.
**Owner context:** read `docs/firmware-re.md` §"CGI dispatcher anatomy + admin-toggle hook (T1)"
and §"Debug network shell (`nshell`)" first — they hold every offset this plan refers to.
Memory: `project-daemon-toggle-goal`.

## Objective

Turn the always-on unauthenticated `nshell` (TCP :9999 root bind shell) into an **admin-gated,
off-by-default feature**: an admin toggles it from the custom UI; it is off at every boot and
after every reboot. This is what makes an unauthenticated shell defensible on a VLAN-isolated cam.

## Hard guardrails

- **Do NOT flash the live camera (192.168.1.88).** It runs the secured production firmware
  (port 80 open; 9999/23 closed). This plan ends at a *dry-run, emulator-verified* build artifact.
  Flashing is a separate, explicit, user-initiated step.
- On-device fixes only — no proxy/sidecar (`feedback_no_bridge`).
- Every camera-binary patch must be **length-preserving** and verified against expected bytes
  before write, exactly like `firmware/patches/get_params_pwd_neuter.py`.

## Architecture (3 pieces)

1. **Daemon binary** — `nshell` (done) / any freestanding C via `firmware/toolchain/fltcc.py`.
2. **Supervisor `nsd`** — new `fltcc.py` C daemon, launched from `/bin/init`, polls the ramfs
   sentinel `/tmp/run/nsh.on` (~2 s) and spawns/kills `nshell` accordingly. Ramfs ⇒ sentinel
   absent at boot ⇒ **off by default + reboot disables**.
3. **Admin trigger (T1)** — one 4-byte BL retarget at `camera.raw:0x27468` (dead `set_msn.cgi`
   handler) → an injected handler in the dead MSN-client code cave (`0x3aaf0+`, ~14 KB) that:
   admin-gates (`cmp priv,#2; bgt ok` — convention is `handler(r0=conn, r1=priv)`), reads
   `get_query_param("enable")` (`0x25ec8`), `creat`/`unlink`s `/tmp/run/nsh.on` via OABI syscall,
   emits `ok.`, `bx lr`.

## Steps

### Phase 1 — `nsd` supervisor (no camera patch; safe to iterate)  ✅ done 2026-06-08
- [x] Write `firmware/nsd/nsd.c` (freestanding, `fltcc.py` conventions; mirror `ctest.c`).
      Loop polls `open("/tmp/run/nsh.on")` (existence check); present + no child → `vfork`+`execve`
      `/bin/nshell` (no-MMU path, no `fork`); absent + child → `kill(child, SIGTERM)` + blocking
      reap; WNOHANG-reaps a child that exited on its own; `nanosleep` 2 s between polls. Also
      `mkdir("/tmp/run", 0755)` at startup so the sentinel dir exists for the Phase-2 handler.
- [x] Build with `firmware/toolchain/fltcc.py nsd/nsd.c nsd/nsd.bflt`; **zero abs-relocs**,
      valid BFLT v4 (magic `bFLT`, entry=0x40, reloc_count=0, flags=0x5), 387 B.
- [x] Emulated the spawn/kill loop in Unicorn (`firmware/nsd/emulate_nsd.py`, mirrors
      `emulate_validator.py`): traps `swi`, models a sentinel timeline + fake child. Scenario A
      (absent→on→on→off) proves no early spawn, one `vfork` on toggle-on, no re-spawn while the
      child runs, `kill(SIGTERM)`+reap on toggle-off; scenario B proves the child path execs
      `/bin/nshell`. Both PASS.

### Phase 2 — injected T1 handler + BL retarget  ✅ done 2026-06-08
- [x] Authored as hand-written ARM (form (a)): `firmware/patches/daemon_toggle_handler.s`,
      linked at the cave by `firmware/patches/build_handler.py` (`-Ttext=0x3c914` +
      `--defsym` for the three thunks, so the BLs/ADRs resolve PC-relatively). Output
      `daemon_toggle_handler.bin` (148 B). Behaviour: `cmp r1,#2; ble reject` →
      `get_query_param("enable")` (0x25ec8) → `creat`/`unlink` `/tmp/run/nsh.on` via OABI
      syscall (creat=8/close=6/unlink=10) → `status_responder(conn,200,"OK","ok.")` (0x26218);
      reject path `not_authorized(conn)` (0x26078); returns via `pop {r4,r5,pc}` into 0x2746c.
- [x] **Cave is 0x3c914**, not the whole MSN cluster: recon showed the *lower* MSN functions
      (0x3a0e0–0x3a8xx, config accessors) are **live** (called from boot/CGIs). 0x3c914 is a deep
      MSN-SOAP function, doubly dead: `msn_start` (0x3a868) only spawns the client thread if the
      config gate (global @0x0e2780) is set — and `set_msn.cgi`, now repurposed, is the only way
      to set it — and the SOAP routine is reached only after a live login to MSN's dead servers.
      Sole caller 0x3c460 is internal to the dead region.
- [x] `firmware/patches/daemon_toggle.py` `apply(payload)`: verifies `0x27468 == eb001c38`
      (`bl 0x2e550`) and the 148 cave bytes match the eu456 original, splices the handler, and
      re-encodes the BL to `eb005529` (`bl 0x3c914`). Length-preserving.
- [x] Capstone unit-verify (`daemon_toggle.py` `__main__`): hook → `bl 0x3c914`, handler BLs →
      0x25ec8/0x26218/0x26078, **zero stray byte changes**. Confirmed **0 relocation-table
      entries** fall in the cave or hook word, so the BFLT loader can't corrupt the handler.
- [x] Behaviour emulated in Unicorn (`firmware/patches/emulate_handler.py`): all four scenarios
      (non-admin reject; admin enable=1 → creat+close+200; enable=0 → unlink+200; no param → 200)
      PASS.

### Phase 3 — assemble the debug build (dry run only)  ✅ done 2026-06-08
- [x] Cloned to `firmware/build_daemon_toggle_fw.py`: layers `all_fixes` **then** `daemon_toggle`
      on `/bin/camera`, adds `/bin/nsd` + `/bin/nshell`, and changes the `init` edit to
      `/bin/nsd &` (supervisor, not the shell). (Stock `init` already does `mkdir /tmp/run`, so
      the sentinel dir is guaranteed at boot.) Old `build_debug_fw.py` left intact.
- [x] Recomputes the `comp_firmware_checksum` trailer (`emulate_validator.Validator`) and writes
      **`/tmp/fw_daemon_toggle.bin`** (1 743 516 B). **Did not upload.**
- [x] Self-verification all PASS: kernel ZIP identical, `/bin/nsd` + `/bin/nshell` present,
      `init` launches `/bin/nsd &` (no direct nshell), get_params + ddns patches present,
      daemon_toggle BL retarget + handler splice present, ROMFS header checksum == 0.

### On-device results — FLASHED 2026-06-08 (partial: auth works, supervisor unreliable)

Flashed `/tmp/fw_daemon_toggle.bin` to 192.168.1.88 via `upgrade_firmware.cgi` (cipher trailer
accepted, clean reboots, no brick). What was verified live:

- **Security fixes active:** `get_params.cgi` now returns `user1_pwd=''` etc. (the build also
  closes `wifi_wpa_psk` + `ddns_pwd`, which the previously-flashed fw still leaked). Camera is in a
  *more* secure state than before.
- **Admin gate works:** `set_msn.cgi?enable=1&cam_user=admin&cam_pwd=<pwd>` → HTTP 200; the same
  without `cam_user`/`cam_pwd` → HTTP 401. **Key correction to the design:** the dispatcher's
  connection `priv` (r6) is NOT the account level — admin requests arrive with priv ≤ 2, so the
  handler must re-authenticate `cam_user`/`cam_pwd` via `authenticate(0x138cc)` exactly like the
  stock set_msn/upgrade handlers (mirrored in `daemon_toggle_handler.s`). The original
  "priv > 2 = admin" note was wrong; admin's stored `user1_pri=2`.
- **Sentinel creation works:** `/tmp/run/nsh.on` is created by the handler (confirmed via shell).
- **nsd loads + can spawn nshell:** a boot-time diagnostic (nsd `vfork`+`execve`s nshell at
  startup) reliably opened `:9999`. Also required bumping `fltcc.py` `stack_size` 0x4000 → 0x64000
  (match nshell/camera) — at 16 KB nsd faulted on this no-MMU kernel.

**RESOLVED 2026-06-08 — nsd dropped, gating moved into nshell.** The `nsd` poll-loop's `vfork`-spawn
was unreliable on this no-MMU kernel (clean nsd never opened `:9999` on `enable=1`; a build that
`vfork`'d at boot first did once — and a priming `vfork`+`_exit` did NOT fix it). Rather than fight
`vfork`, the supervisor was eliminated: **`init` launches `/bin/nshell &` directly (the proven
path) and `nshell` self-gates on the sentinel** (`firmware/nshell/shell.s`, rewritten):
- sentinel absent → sleep 2 s, don't bind (`:9999` closed);
- sentinel present → bind/listen, then **non-blocking `accept`** (`fcntl F_SETFL O_NONBLOCK`) that
  re-checks the sentinel every ~1 s — so `enable=0` closes the listener within ~1-2 s;
- on a connection → `execve(/bin/sh)`.

No `vfork` anywhere. **Verified live 2026-06-08:** off-by-default at boot; `enable=0` reliably closes
an idle listener; `enable=1` → connect → root shell. **Limitation:** single shell session per boot
(no fork → `nshell` can't re-`accept` after `execve(sh)`); after a session ends, reboot to reconnect.
The toggle still gates bind/unbind freely *until* the first connection. `nsd` files remain in the
repo as a documented dead-end but are no longer used by the build.

**Camera left safe:** running this firmware with the shell **off** (`enable=0`), all credential
leaks closed. The toggle feature is the only unreliable part and it is off.

### Phase 4 — UI toggle (customui, independent of flashing)
- [ ] Add an admin-only toggle in `customui/build_modern/index.htm` that calls
      `set_msn.cgi?enable=1` / `enable=0` (the repurposed CGI) and reflects on/off state.
      Label it clearly as a debug/maintenance shell with the security caveat.

## Definition of done (this plan)
- A reproducible `/tmp/fw_debug.bin` whose only camera-binary delta vs the production build is the
  one BL retarget + cave write, all Capstone-verified; `nsd` packs clean; UI toggle wired.
- A short note appended to `docs/firmware-re.md` recording the final handler bytes + cave address.
- **No flash performed.** Flashing remains a separate user-initiated action.

## Open questions to resolve during impl
- Exact no-MMU spawn primitive available to `nsd` (`vfork`+`execve` vs `execve` semantics on
  uClinux 2.4.20). Check how `sh` launches `camera`.
- The `ok.` response: reuse which in-binary responder, or write raw to the conn fd? (Inspect a
  simple handler's tail, e.g. `reboot.cgi`, for the common send-response thunk.)
- Confirm `set_msn.cgi` is genuinely unreachable from any retained UI/automation before repurposing.
