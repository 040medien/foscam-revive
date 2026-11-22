# Firmware Reverse Engineering — FI8910W

## TL;DR

- **OEM platform:** ReeCam (Foscam rebadge); webserver Boa/0.94.13
- **CPU:** ARM with **Faraday** core (FR chipset, MMU-less); **Winbond** SoC family (build host `Redhat73.winbond`, dev user `mcli`)
- **OS:** uClinux 2.4.20 with gcc 3.0 (build 2013-10-10)
- **WiFi:** Ralink (`wetctl`, `wpa_supplicant`)
- **Sensor:** "DVM CMOS"
- **Daemon:** monolithic `/bin/camera` (482 KB BFLT v4 gzip → 1.04 MB raw ARM) — *everything* runs here: webserver, all 55 CGIs, MJPEG streamer, motion detect, PTZ control
- **No standalone `boa`, no `.cgi` files** — CGI dispatch is inside `camera`
- **ONVIF: not exposed.** `<wsse:Password>` strings in the binary are for *outbound* SOAP calls (Foscam DDNS, legacy MSN), not a hosted ONVIF endpoint. Port scan: only `:80/tcp` open; `554/1900/3702/8000/8080` all filtered. P2P port 26874 reported in `get_status` but not on TCP — likely UDP/on-demand.

## Firmware container

File: `lr_cmos_11_37_2_65.bin` (1,743,820 B). Two-stage container:

```
+ 0x00       4 B  magic "BNEG"
+ 0x04       4 B  version (1)
+ 0x08       4 B  payload count (1)
+ 0x0C       4 B  ZIP payload size (LE)  = 0xB4BB0  = 740,272 B
+ 0x10       4 B  ROMFS payload size (LE)= 0xF5000  = 1,003,520 B
+ 0x14       …    ZIP (single entry: linux.bin = compressed uClinux kernel, 1,547,720 B)
+ 0x14+0xB4BB0 …  ROMFS (volume "rom 52601301", 1,003,200 B)
```

Extract with `firmware/extract_romfs.py` (custom, ~80 lines of Python).

## Userland inventory (`rootfs/bin/`)

| Binary | Size | Format | Role |
| --- | --- | --- | --- |
| `camera` | 482,661 | BFLT v4 gzip | **THE daemon** — webserver + CGIs + streaming + motion + PTZ |
| `wpa_supplicant` | 96,327 | BFLT | WPA auth |
| `mypppd/pppd` | 95,008 | BFLT | PPP daemon |
| `rc_p2p` | 57,972 | BFLT | P2P NAT-traversal daemon |
| `wetctl` | 48,520 | BFLT | Ralink wireless extension control |
| `dhcpcd` | 44,792 | BFLT | DHCP client |
| `iwconfig` | 38,300 | BFLT | wireless tools |
| `sh` | 36,894 | BFLT gzip | shell (busybox-style) |
| `iwpriv` | 33,640 | BFLT | wireless tools |
| `route` | 28,824 | BFLT | net routing |
| `ifconfig` | 21,610 | BFLT | net iface |
| `init` | 234 | sh script | mounts ramfs, launches `camera&` |

`/etc`, `/flash`, `/home` are empty in the ROM — populated from a separate MTD partition at runtime (user settings live there, including credentials in plain text).

### Leftover developer artifact

`bin/.init.swo` is a Vim swap file the Foscam developer **forgot to delete**:

```
Vim swap file, version 6.1, pid 18656, user mcli,
host Redhat73.winbond, file ~mcli/romdisk/bin/init, modified
```

→ Build host: **Red Hat 7.3** on a machine in a **`winbond.*` DNS subdomain**, build user **`mcli`**, romdisk-staging-style build flow. Strongly suggests the platform was developed at or with Winbond.

## Full CGI surface — 55 endpoints

Extracted from `strings camera.raw | grep '\.cgi$'`. Many are **not documented** in any user manual.

### Status / params (read)

`get_status.cgi`, `get_params.cgi`, `get_camera_params.cgi`, `get_misc.cgi`, `get_log.cgi`, `get_factory_ddns.cgi`, `get_forbidden.cgi`, `get_foscam.cgi`, `get_p2p.cgi`, `get_realip.cgi`, `get_wifi_mac.cgi`, `get_wifi_scan_result.cgi`

### Config (write)

`set_alarm.cgi`, `set_alias.cgi`, `set_datetime.cgi`, `set_ddns.cgi`, `set_decoder.cgi`, `set_devices.cgi`, `set_extra_io.cgi`, `set_factory_ddns.cgi`, `set_factory_params.cgi`, `set_forbidden.cgi`, `set_foscam.cgi`, `set_ftp.cgi`, `set_mac.cgi`, `set_mail.cgi`, `set_misc.cgi`, `set_msn.cgi`, `set_network.cgi`, `set_p2p.cgi`, `set_pppoe.cgi`, `set_upnp.cgi`, `set_users.cgi`, `set_wifi.cgi`

### Auth / users

`check_user.cgi`, `check_user2.cgi`

### Media

`snapshot.cgi`, `video.cgi`, `videostream.cgi`

### Control

`decoder_control.cgi`, `camera_control.cgi`, `wifi_scan.cgi`

### System / lifecycle (⚠ dangerous)

`backup_params.cgi`, `restore_params.cgi`, `erase_allparams.cgi`, `restore_factory.cgi`, `restore_factory_ddns.cgi`, `reboot.cgi`, `upgrade_firmware.cgi`, `upgrade_htmls.cgi`, `new_ddns.cgi`, `test_ftp.cgi`, `test_mail.cgi`, `comm_write.cgi`

### Interesting unknowns to probe in Ghidra

- `comm_write.cgi` — name suggests serial/comm bus write; potential backdoor or debug interface
- `set_mac.cgi` / `get_wifi_mac.cgi` — MAC reprogramming
- `set_extra_io.cgi` — GPIO-style control beyond PTZ
- `set_factory_params.cgi` — factory provisioning; may bypass auth checks
- `get_foscam.cgi` / `set_foscam.cgi` — Foscam-specific (vs ReeCam-generic)

## Ghidra workflow

```bash
brew install ghidra      # installs OpenJDK 21 + Ghidra 12.1.x
ghidra                   # launch
```

Then in Ghidra:
1. Create a new project, file → import `firmware/camera.raw`
2. Format: **Raw Binary**, Language: **ARM:LE:32:v4 default** (uClinux on ARMv4/v5 little-endian)
3. Base address: `0x00000000` (BFLT load address; `data_start` = `0xc6920`, see `bflt_extract.py` output)
4. Run auto-analyze (takes a few minutes)
5. Cross-reference CGI names (string XREFs) → CGI dispatch table → handler functions

Hot targets for review:
- The string `Server: ReeCam IP Camera` XREFs into the HTTP response builder; nearby is the URL dispatcher.
- String `check_user.cgi` XREFs into the credential check — the path to find the **plain-text password leak** logic.
- String `comm_write.cgi` XREFs to its handler — what does it actually write?

## `get_params.cgi` credential leak — patch (Task #12, SOLVED & flashed)

**Status: DONE. The comprehensive 11-site patch is flashed on the live camera (192.168.1.88) and verified (2026-06-07).** All credential fields in `get_params.cgi` now render empty — including the two that were live-leaking, `wifi_wpa_psk` and `ddns_pwd` (both showed real plaintext values before the patch). The camera rebooted cleanly (~32 s, no brick), `snapshot.cgi` still returns a 640×480 JPEG, `get_camera_params.cgi` works, and auth is still enforced (401 on wrong password). Stored credentials are untouched — only the CGI output is neutered. Built reproducibly via `firmware_pack.py patch … patches/get_params_pwd_neuter.py …` + the emulated trailer; flashed via `upload_firmware.py`.

**Problem.** `get_params.cgi` returns plaintext secrets to *any* authenticated user (including the lowest-privilege "Visitor" tier). The full set of leaked fields:

```
var user1_pwd='…';  … user8_pwd      (login passwords)
var dev2_pwd='…';   … dev9_pwd       (linked-camera passwords)
var wifi_key1..4='…';                (WEP keys)
var wifi_wpa_psk='…';                (WPA pre-shared key)
var pppoe_pwd='…'; ddns_pwd='…'; mail_pwd='…'; ftp_pwd='…'; msn_pwd='…'
```

This is the FI8910W variant of the well-known Foscam credential-leak CVE family.

**Goal.** Patch `/bin/camera` so every credential field emits an empty string while preserving the response shape, so the custom UI's editors keep parsing correctly (they treat empty `pwd` as "leave unchanged" on save). The stored credentials are untouched — only the CGI *output* is neutered, so authentication keeps working.

### Address map convention used below

`camera.raw` is the gunzipped BFLT payload produced by `firmware/bflt_extract.py rootfs/bin/camera`. The BFLT header is **not** included in `camera.raw`, so:

- Offsets in this section are **file offsets in `camera.raw`** (= image offsets with the 64-byte BFLT header excluded).
- Relocation-target pool entries in this build are stored **big-endian** as `camera.raw`-relative offsets (an idiosyncrasy of the OEM's BFLT linker — instructions are little-endian, pool pointers are not).
- ARM-LE everywhere else; verify in Ghidra by importing `firmware/camera.raw` as **Raw Binary, ARM:LE:32:v4, base = 0**.

### Response builder for `get_params.cgi`

One monolithic function at `camera.raw:0x28b08+` builds the entire `get_params.cgi` body sequentially. Its literal pool sits at `0x28a40–0x28b04` and references every format string (`var %s='` wrapper at `0xcdecc`, closing `';\n` at `0xcdedc`, plus per-field keys like `user%d_name` / `user%d_pwd` / `dev%d_pwd` and full `var <name>=%d;\n` templates for ints).

**Eleven leak sites**, all following the same emit-loop pattern. Each credential field is emitted by: load the key name → `sprintf` it → emit `var <key>='` → byte-escape loop over the value → emit `';\n`. The escape loop begins with a first-byte `LDRSB` and an empty-string fast path. Patch = replace that first `LDRSB` with `MOV r3, #0`, which forces the empty path every time.

The block shape (wifi_wpa_psk example, Capstone-verified):

```
0x29b40  ldrsb r3, [r5]      ; first byte of value           <-- PATCH TARGET
0x29b44  cmp   r3, r6        ; r6 = per-field emit index = 0 at field start
0x29b48  beq   0x29b90       ; empty-value fast path -> emit "';\n"
0x29b4c.. byte-escape loop (handles ' \ \r \n), then "';\n"
```

`r6` is provably 0 at the first-byte check — unset fields already emit `''` correctly in the stock firmware, which only happens if the `cmp`/`beq` empty path fires with `r6==0`. So `MOV r3,#0` → `cmp 0,0` → `beq` taken → empty string emitted. (The user/dev pwd blocks use `cmp r3,#0` instead of `cmp r3,r6`; identical effect.)

### The patch — full site map (11 × 4 bytes, each `LDRSB → MOV r3,#0`)

Replace each first-byte `LDRSB` (4 bytes) with `MOV r3, #0` = `00 30 a0 e3` (`0xe3a03000`). All sites preserve instruction length and touch no pool entries → **no relocation-table updates**. Implemented in `firmware/patches/get_params_pwd_neuter.py`.

| Field            | camera.raw offset | Original bytes (LE) | Original mnemonic       |
| ------------------ | ------------------- | --------------------- | ------------------------- |
| `user1-8_pwd`    | `0x28fd4`         | `d0 30 d4 e1`       | `LDRSB r3, [r4]`        |
| `dev2-9_pwd`     | `0x292e8`         | `d4 30 96 e1`       | `LDRSB r3, [r6, r4]`    |
| `wifi_key1`      | `0x29854`         | `d0 30 d4 e1`       | `LDRSB r3, [r4]`        |
| `wifi_key2`      | `0x298e4`         | `d0 30 d1 e1`       | `LDRSB r3, [r1]`        |
| `wifi_key3`      | `0x29974`         | `d0 30 d1 e1`       | `LDRSB r3, [r1]`        |
| `wifi_key4`      | `0x29a00`         | `d0 30 d2 e1`       | `LDRSB r3, [r2]`        |
| `wifi_wpa_psk`   | `0x29b40`         | `d0 30 d5 e1`       | `LDRSB r3, [r5]`        |
| `pppoe_pwd`      | `0x29c94`         | `d0 30 d2 e1`       | `LDRSB r3, [r2]`        |
| `ddns_pwd`       | `0x29df0`         | `d0 30 d1 e1`       | `LDRSB r3, [r1]`        |
| `mail_pwd`       | `0x2a134`         | `d0 30 d1 e1`       | `LDRSB r3, [r1]`        |
| `ftp_pwd`        | `0x2a5fc`         | `d0 30 d1 e1`       | `LDRSB r3, [r1]`        |

`msn_pwd` (MSN messenger — dead feature, field always empty) emit site not located; harmless. The currently-flashed device build applies only the first two rows; the comprehensive script applies all eleven.

### Verified on the live device (2026-06-07)

After flashing the comprehensive 11-site build, every credential field renders empty:
```
var user1_name='admin';   var user1_pwd='';    (was a real password)
var user2_pwd='' … user8_pwd='';   var dev2_pwd='' … dev9_pwd='';
var wifi_key1..4='';   var wifi_wpa_psk='';     (was the real WPA-PSK)
var pppoe_pwd='';   var ddns_pwd='';            (was the real DDNS password)
var mail_pwd='';   var ftp_pwd='';   var msn_pwd='';
```
Authentication with the real admin password still works — the patch only neuters CGI output, not stored credentials. Imaging (`snapshot.cgi`), camera params, PTZ, and the MJPEG stream are unaffected.

### Audit results — get_params.cgi is the only plaintext-credential CGI

- **`backup_params.cgi`** — returns a 5436-byte **encrypted** blob (same custom-Blowfish cipher, key `"jiierk883420jkmi8324"`), not plaintext. No patch needed.
- **`check_user.cgi`** — auth-gated (401 on bad creds), only echoes the *caller's own* password. Not a practical leak. `check_user2.cgi` returns only `pri`.
- **`get_misc.cgi`** (LED + PTZ patrol) and **`get_foscam.cgi`** (reserve_params) — no credentials.

### The re-flash chain (all implemented and proven)

1. **BFLT v4 repack** — `firmware/bflt_pack.py`. Re-gzips the patched camera payload (Python `zlib`; output ~1 KB smaller than the OEM 2013 gzip, but a valid BFLT the kernel `binfmt_flat` loader accepts). Header fields and the 14404-entry relocation table are preserved byte-for-byte.
2. **ROMFS repack** — `firmware/romfs_pack.py`. Re-emits the `-rom1fs-` volume with corrected per-entry and header checksums; handles the `/bin/camera` size delta.
3. **BNEG outer container** — `firmware/bneg_pack.py`. Rewrites the size table; the 8-byte trailer is replaced (see below), not preserved, for patched builds.
4. **End-to-end chain** — `firmware/firmware_pack.py {info,roundtrip,patch}`. Round-trip is byte-exact on both eu456 and fc121 source bins. `patch` takes a script defining `apply(payload)->bytes`.
5. **Validator trailer — SOLVED.** See the dedicated section below.

Flash via `firmware/upload_firmware.py <bin> --host <ip> --user <u> --pass <p>` → `POST /upgrade_firmware.cgi`. NOT `/upgrade_htmls.cgi` (web-UI only).

### `comp_firmware_checksum` — the trailer cipher (SOLVED)

The 8-byte trailer gates flashing. The validator at `camera.raw:0x7504` is `comp_firmware_checksum(path=r0, seek_offset=r1, byte_sum=r2)`:

- The caller (upgrade handler at `0x2be40`) accumulates `byte_sum = sum(first (filesize-8) bytes)` while writing `/swap/firmware.bin`, and passes `seek_offset = filesize-8` (where the trailer lives).
- `chk1 = (50997·byte_sum + 0x4ae) mod 2³²`
- `chk2 = ((39009·byte_sum + 0x56ce) ^ 0x13b09ad8) mod 2³²`  — the XOR constant is the **little-endian** read of the bytes `d8 9a b0 13` at `camera.raw:0x7618` (a non-relocated raw constant; relocated pool pointers are big-endian, raw constants are LE).
- `(L, R) = blowfish_encrypt(chk1, chk2, key="pingbangball-18-vinda")`; the expected trailer is `struct.pack('<II', L, R)`.
- The Blowfish is OEM-customized: S-boxes at `camera.raw:0xc7c04/0xc8004/0xc8404/0xc8804` (5 byte-level tweaks vs the canonical π-derived constants), and the P-array is **initialized to zero** (not π digits) before the key XOR.
- **Safe failure:** a wrong trailer → camera prints `error: error checksum`, unlinks `/swap/firmware.bin`, returns, does NOT flash. No brick. This makes empirical iteration risk-free.

**How it was cracked.** Hand-reimplementing the cipher in Python (`firmware/firmware_trailer.py`) kept producing the wrong trailer — two compounding hand-decode errors (wrong chk2 coefficients; and chasing eu456's trailer, which this v65 camera does not actually validate). The fix was to stop reimplementing and **emulate the real ARM code**: `firmware/emulate_validator.py` runs the actual `polynomial`/`key_schedule`/`cipher` functions out of `camera.raw` under Unicorn. Correct by construction. The trailer for any body is:

```python
from emulate_validator import Validator
trailer = Validator().trailer(sum(open(bin).read()[:-8]) & 0xFFFFFFFF)
```

This was confirmed by the live flash succeeding (`ok.`) where every hand-rolled attempt got `error: error checksum`.

### Redacting proxy — explicitly rejected

A redacting proxy is off the table: it only stops leaks for clients routed through it, while anything on the LAN can still hit `cam:80` directly. On-device patching removes the data at source unconditionally. On-device fixes only.

## `*.myfoscam.org` DDNS phone-home neuter (flashed & verified)

The factory DDNS client phones home to Foscam to keep `your-cam.myfoscam.org` pointed at the camera's IP. Two hardcoded hostnames in `camera.raw` are the update-server targets (both fed to `gethostbyname` at `0xbceac`, whose NULL result branches to a no-connection error path):

| Offset | Original | Patched to |
| --- | --- | --- |
| `0xc92f0` | `ddns.myfoscam.org` (factory update via `twupdate.aspx?…&acod=`) | `127.0.0.1` (NUL-padded) |
| `0xc975c` | `www.myfoscam.org` | `127.0.0.1` (NUL-padded) |

In-place overwrite (lengths preserved → no pool/reloc changes). The resolver now returns loopback (request hits the camera's own webserver, never leaving the device) or fails — either way no external phone-home. The camera still *knows* its registered name (`get_factory_ddns.cgi` → `factory_ddns_host='your-cam.myfoscam.org'`, that's config in flash), it just can't reach the update server.

Implemented in `firmware/patches/all_fixes.py`, which bundles this with the 11-site get_params credential neuter so a single flash carries both. Flashed and verified on the live device 2026-06-07: `ok.` → rebooted ~24 s → credentials still empty, imaging OK. **Definitive outbound check is DNS-side** (no queries to `*.myfoscam.org` should appear at the resolver/firewall).

`get_factory_ddns.cgi` also leaked `factory_ddns_pwd` in plaintext (a separate CGI from get_params) — **now patched**: same escape-loop neuter at `camera.raw:0x336c4` (`LDRSB r3,[r1]` → `MOV r3,#0`), bundled into `all_fixes.py`. Flashed & verified 2026-06-07 (`factory_ddns_pwd=''`). The `factory_ddns_user` field (account name, not a secret) is still shown.

Other cloud hosts present (not patched — only `*.myfoscam.org` was in scope): `demo.tridro.com`, `hphwebservice.oray.net`, `members.meishow.org`, plus the user-configurable `members.dyndns.org` / `dynupdate.no-ip.com` / `members.3322.org`.

## Debug network shell (`nshell`) — TEMPORARY, working

A bind shell added to the firmware for on-device debugging. **Flashed and verified working
2026-06-08**: `nc <camera-ip> 9999` → root Sash prompt (`/>`); `cat /proc/version` →
`Linux version 2.4.20-uc0 (gcc 3.0) … 2013`.

⚠ **Unauthenticated root shell on TCP 9999.** Debug-only, for a VLAN-isolated camera. Remove
it by re-flashing the production build (`all_fixes`, no nshell) or the stock eu456 bin.

How it's built:
- `firmware/nshell/shell.s` — hand-written ARMv4 / OABI bind shell (`socket`→`bind`→`listen`→
  `accept`→`dup2`×3→`execve("/bin/sh")`), zero relocations (constants in the literal pool,
  structs built on the stack), assembled with `clang -target armv4t-linux-gnueabi`.
- `firmware/nshell/build.py` — extracts `.text` from the ELF, wraps it in a BFLT v4 header,
  **gzip'd with `flags=0x5` (RAM|GZIP)** to match the stock binaries.
- `firmware/romfs_pack.py:add_file` — inserts `/bin/nshell` into the ROMFS `/bin` directory.
- `firmware/build_debug_fw.py` — layers `all_fixes` (security patches) + `/bin/nshell` +
  an `init` edit (`/bin/nshell &` after `camera&`), recomputes the trailer, emits a flashable bin.

Two findings that took several flash cycles to nail (debugged via a *reverse* shell that
connected back to a listener for observability — the camera webserver allows no path
traversal and no serial console was attached):
1. **Sockets go through `socketcall(102)`**, not direct socket syscalls (matches OABI; the
   camera binary's syscall set has 102 and none of 281–285).
2. **The listener must retry.** `init` launches `nshell` right after `camera&`, before the
   network stack settles, so a single-shot `bind`/`listen` fails permanently. Retrying
   socket/bind/listen every 1 s rides out the window. (`accept` also needs non-NULL
   peer-addr/addrlen pointers — NULL there faults this kernel.)

Limitations: single connection per boot (no-MMU ⇒ no `fork`, so the listener can't re-`accept`
after the shell exits — reboot for a fresh session). Sash is minimal (one command per line,
no `;`, few external binaries — `cat` works, `id`/`uname` absent).

## CGI dispatcher anatomy + admin-toggle hook (T1, design-validated 2026-06-08)

End goal: make the shell daemon **admin-toggleable from the UI, off by default**
(see [implementation plan](plans/daemon-toggle.md)). The analysis below validates
the lowest-risk on-device hook for it.

### The dispatcher is a flat `strcmp` if-else chain (not a jump table)

The CGI router is one function whose literal pool sits at `camera.raw:0x27930` (54 big-endian,
relocated pointers to the `.cgi` name strings — this is the pool, *not* a separate name/handler
table). For each CGI the chain is identical:

```
mov  r0, r4               ; r4 = requested CGI name
ldr  r1, [pc, #..]        ; = &"<name>.cgi"
bl   0xbc700              ; strcmp(name, "<name>.cgi")
cmp  r0, #0
bne  <next CGI>
mov  r0, r5               ; r5 = connection/request handle
mov  r1, r6               ; r6 = caller privilege level (int)
bl   <handler>            ; handler(conn, priv)
b    0x27928              ; -> mov r0,#0; ldmdb fp,{...,pc}  (return 0)
```

So **the handler, not the dispatcher, writes the HTTP response.** Unknown CGIs fall through to
a 404 emitter (`bl 0x26218`, `r1=0x194`=404).

### Handler calling convention (from `set_msn` handler `0x2e550`)

`handler(r0=conn, r1=priv)`. The handler self-enforces auth: `cmp priv,#2; bgt <work>` — privilege
**> 2 = admin**; below that it re-checks `cam_user`/`cam_pwd` query params and bails to a
not-authorized responder (`0x26078`) if they fail. **Admin-gating is therefore free**: an injected
handler replicating `cmp r1,#2; bgt ok; <reject>` is admin-only by construction.

### Reusable in-binary thunks (confirmed via xref + disasm)

| Addr | Function | Signature |
| --- | --- | --- |
| `0x25ec8` | get_query_param | `(char *name) -> char* value or 0` |
| `0xbc700` | strcmp | `(a, b)` |
| `0xbc6e4` | memset | `(dst, val, len)` |
| `0xbc8e0` | strncpy/copy | `(dst, src, len)` |
| `0x26078` | "not authorized" responder | `(conn)` |
| `0x26218` | status responder | `(conn, status, ...)` |

(File-I/O for the sentinel uses **direct OABI syscalls** — `open`/`creat`/`unlink` via `swi #0x9000xx`,
the path already proven by `nshell` — so the hook depends on none of libc's file thunks.)

### The validated T1 hook — one 4-byte BL retarget + a dead-code cave

1. **Hook (length-preserving, 1 word):** at `camera.raw:0x27468` the chain does `bl 0x2e550`
   (the `set_msn.cgi` handler). `set_msn` is dead (MSN shut down 2014; phone-home already neutered).
   Re-encode this single BL to point at an injected handler. No pool/string/relocation/length change —
   strictly smaller surface than the already-flashed 11-site `get_params` patch. The orphaned
   `0x2e550` body is left untouched (harmless).
2. **Injected handler → code cave:** the MSN *client* subsystem (`msn_thread_function 0x3aaf0`,
   `msn_login 0x3c5d0`, `msn_oss_get_tickets 0x3d37c`, `msn_get_ns_info 0x3e29c`) is ~14 KB of
   provably-dead, reachable-only-from-MSN code (`0x3aaf0..~0x3e400`) — ample room. Handler logic:
   `cmp r1,#2; ble reject` → `get_query_param("enable")` (`0x25ec8`) → `creat`/`unlink`
   `/tmp/run/nsh.on` via syscall → emit `ok.` → `bx lr` (returns into `0x2746c: b 0x27928`).
   Can be hand-asm or compiled with `firmware/toolchain/fltcc.py` and spliced at the cave's fixed
   image address (BL targets to the thunks above are then constant).
3. **Supervisor `nsd` (to build):** a `fltcc.py` freestanding daemon, launched from `init` via the
   same proven one-line edit, polling `/tmp/run/nsh.on` (~2 s) to spawn/kill `nshell`. Because
   `/tmp` is ramfs, the sentinel is **absent at every boot → daemon off by default, and every reboot
   disables it** — the fail-safe that makes an unauthenticated shell defensible.

Net camera-binary change for the toggle: **one 4-byte BL + writes into dead code.** Persistent
storage (`/proc/flash_4m`, zoned+checksummed) is deliberately *not* used — ramfs auto-off is the
safer default for a debug shell.

### T1 hook — built & emulator-verified (2026-06-08), NOT yet flashed

Implemented in `firmware/patches/` + `firmware/nsd/`; build artifact `/tmp/fw_daemon_toggle.bin`
(`firmware/build_daemon_toggle_fw.py`). **No flash performed** — the live camera still runs the
secured production fw.

- **Final hook:** `camera.raw:0x27468` `eb001c38` (`bl 0x2e550`) → `eb005529` (`bl 0x3c914`).
- **Cave = `0x3c914`** (148-byte handler). The plan's "0x3aaf0.. = ~14 KB dead" was imprecise:
  the *lower* MSN functions (`0x3a0e0–0x3a8xx`) are **live** (config accessors called from boot &
  CGIs). 0x3c914 is a deep MSN-SOAP routine, **doubly dead**: `msn_start` (0x3a868) spawns the
  client thread only if the config gate (global `@0x0e2780`) is set, and `set_msn.cgi` — the only
  setter — is now repurposed; and the SOAP routine needs a live login to MSN's dead servers. Sole
  caller `0x3c460` is internal to the dead region.
- **Load-safe:** 0 relocation-table entries fall in `[0x3c914,0x3c9a8)` or the hook word, so the
  BFLT loader's reloc pass can't corrupt the handler; the handler itself is reloc-free
  (PC-relative BLs/ADRs, linked at 0x3c914 via `--defsym`).
- **Handler bytes** (`firmware/patches/daemon_toggle_handler.bin`, from `daemon_toggle_handler.s`):
  ```
  30402de9 0040a0e1 020051e3 150000da 5c008fe2 66a5ffeb 0050b0e1 0b00000a
  0050d5e5 310055e3 0600001a 47008fe2 691fa0e3 080090ef 000050e3 0300004a
  060090ef 010000ea 2b008fe2 0a0090ef 0400a0e1 c810a0e3 2b208fe2 2a308fe2
  27a6ffeb 010000ea 0400a0e1 bca5ffeb 3080bde8  + "enable\0/tmp/run/nsh.on\0OK\0ok.\0"
  ```
  = admin-gate (`cmp r1,#2; ble reject`) → `get_query_param("enable")` → `creat`/`unlink`
  `/tmp/run/nsh.on` (OABI syscall) → `status_responder(conn,200,"OK","ok.")`; reject →
  `not_authorized(conn)`; return `pop {r4,r5,pc}` into `0x2746c`.
- **Verification:** `nsd/emulate_nsd.py` (supervisor state machine), `patches/build_handler.py`
  (encodings + thunk/syscall targets), `patches/daemon_toggle.py __main__` (splice/reloc),
  `patches/emulate_handler.py` (4 behaviour scenarios) — all PASS.

## Platform capabilities & build feasibility (on-device recon, 2026-06-08)

Gathered live via the `nshell` root shell (`/proc`, filesystem):

| | |
| --- | --- |
| SoC | Winbond **W90N745** rev 1 — ARM7TDMI (ARMv4T), **no-MMU**, ~80 MHz (BogoMIPS 39.83) |
| RAM | 14.5 MB total, ~6 MB free |
| Flash | 4 MB; `/dev` has `mtd0/mtd1`, `nftla` (NAND+NFTL), `rom0` (romfs block) |
| Kernel | Linux **2.4.20-uc0** (uClinux), gcc 3.0, built 2013. **No loadable modules** (`/proc/modules` absent), no sysfs |
| Root / FS | `root=/dev/rom0`, **read-only romfs**; all writable mounts are **volatile ramfs** (`/etc /flash /tmp /home /usr /var/run`) — persistent config lives on a raw MTD/NFTL region, not a writable FS |
| Userland | **No `/lib`** — every binary is static / self-contained flat (BFLT). Shell = `sash` (minimal: one cmd/line, no `;`, few utils) |
| Built-in drivers | `video_capture` (V4L, maj 81), `sound`/wb-audio, `i2c`, `ppp`, `usb-ohci`, `ttyUSB`, **`ptz` (maj 200, IRQ 14)**, `raw`, `Blkmem`. Wi-Fi = Ralink **RT2870** |
| Serial | `ttyS0-3` present (the J2 UART console) |

### (a) Custom userspace software — FEASIBLE (proven)

Already demonstrated: `nshell` is a custom ARM/OABI flat binary we built, added to ROMFS, flashed, and ran as root. So userspace extension is **done, not theoretical**.

- Constraints: no shared libc (`/lib` absent) ⇒ **static-link or syscall-only**; flat BFLT format (we own the toolchain — `bflt_pack`/`romfs_pack.add_file`/`firmware_pack`); no-MMU ⇒ **no `fork()`** (single-process / `vfork`+`exec`); ~6 MB free RAM for new processes.
- **C → BFLT toolchain: built (`firmware/toolchain/fltcc.py`).** Pipeline: `clang -target armv4t-linux-gnueabi -fno-pic -fropi -ffreestanding -nostdlib` → `ld.lld` with a flat link script (everything at vaddr 0, `_start` first) → extract the `PT_LOAD` image → gzip BFLT v4 (`flags=0x5`, `entry=0x40`) — the exact packaging `nshell` already proved on hardware. `crt0.s` reads `argc/argv` off the stack and calls `main`. The reloc step classifies ELF relocations by type: PC-relative ones (`R_ARM_CALL/REL32/PC24/JUMP24`) need no fixup; only `R_ARM_ABS32`-class ones become BFLT reloc-table entries — so **`-fropi` + no writable globals ⇒ zero relocations**, the proven path. Verified with `toolchain/ctest.c`: emulated in Unicorn it prints a banner and `/proc/version` via raw OABI syscalls and `exit(0)` cleanly. On-hardware run = fold `/bin/ctest` into the next debug flash (same path as `nshell`); not yet flashed because the live camera runs the secured production fw. *Caveat:* the ABS32 reloc-table emission path is unverified on hardware — keep programs at zero relocs until it's proven.
- **Rich libc programs** (busybox, dropbear) still want a full ARMv4/no-MMU **uClibc + `elf2flt`** toolchain; but a small freestanding control daemon (e.g. the admin-toggleable shell) needs only `fltcc.py`.
- Delivery is solved end-to-end (build chain + trailer cipher + `upgrade_firmware.cgi`). **Verdict: high feasibility — freestanding C is now a one-command build.**

### (b) Custom kernel — delivery solved, build hard

- **Delivery: solved.** The BNEG container's `linux.bin` *is* the gzip'd uClinux kernel; we can rebuild BNEG with a new `linux.bin`, recompute the trailer, and flash. Budget: 4 MB flash (current kernel ZIP ~740 KB, romfs ~1 MB).
- **No loadable modules** ⇒ can't add kernel code incrementally; any change means rebuilding the whole kernel.
- **Building the kernel is the blocker:**
  - Needs the **Winbond W90N745 BSP** for uClinux 2.4.20 (vendor tree with the board + custom drivers: `ptz` maj 200, wb-audio, the V4L sensor, RT2870). W90N745 was **never in mainline**, and modern kernels dropped ARMv4 no-MMU board support — so a **modern kernel is effectively infeasible** (no board support, and you'd lose every custom driver).
  - Needs the **gcc 3.x arm-elf/arm-uclinux** toolchain (a 2.4.20 kernel won't build with modern gcc).
- **Realistic kernel work:** (i) **binary-patch `linux.bin`** for small targeted changes — same technique we use on `/bin/camera`, and the flash path already works; or (ii) full 2.4.20 rebuild *only if* the vendor BSP source surfaces. **Verdict: low feasibility for a useful from-source kernel; targeted binary patches are practical.**
- For almost any goal, **userspace or a `/bin/camera` patch beats a kernel rebuild** here.

## Notes for downgrade / rollback

- Read me: **"After upgrading to this new firmware version, you cannot downgrade to previous versions."**
- 11.37.2.63 cannot upgrade to 65 (so 65 may be a delta jump)
- ZIP payload `linux.bin` dated **2013-10-10** even in the 2015 release → kernel was frozen, only userspace evolved
- Keep `firmware/eu456-extract/` and `firmware/fc121-extract/` as a baseline — both are 11.37.2.65 but with different file timestamps (EU 2015-07, US 2015-06)

## Rollback procedure (use when patched firmware misbehaves)

The eu456 source bin (`firmware/eu456-extract/System firmware/lr_cmos_11_37_2_65_63To65.bin`, sha256 `681ea6a4a7720e491d611f8013076fd5d608c063ad87cb79ad37a56c6a5ccc97`) is the **rollback floor**. It's the OEM's officially-distributed delta-upgrade artifact and we know its trailer passes `comp_firmware_checksum` (the camera came up on 11.37.2.65 in the first place).

### Pre-flash checklist (before any patched-firmware upload)

1. Make a backup of the camera's current configuration via `backup_params.cgi` (writes an encrypted blob — useful even if we can't decrypt it, since `restore_params.cgi` accepts it back).
2. Note the current `sys_ver` and `app_ver` from `get_status.cgi` for post-flash comparison.
3. Have the second machine on the same LAN ready to re-upload the original bin via `firmware/upload_firmware.py` if needed.
4. Confirm the patched bin passes the pre-flight checks (`firmware/firmware_pack.py info`, payload byte-diff matches the patch script's `PATCHES` list, kernel ZIP identical, ROMFS structure unchanged except for `/bin/camera` size).

### If the camera comes back but breaks something

- `get_status.cgi` succeeds but PTZ/MJPEG/etc. broken → upload the original eu456 bin to restore. Camera flash cycle is ~60–80 s.
- `get_status.cgi` returns but wrong values → same, upload original.
- `get_params.cgi` shows `userN_pwd=''` for every slot → patch worked, can now `set_users.cgi` to set new credentials. (Custom UI treats empty pwd as "leave unchanged" — set new ones via the user editor.)

### If the camera doesn't come back

- Wait the full 80 s before declaring the device dead — flash writes block port 80.
- ICMP ping the device (`ping 192.168.1.88`). If pings respond but port 80 is dead, the kernel is up but the camera daemon failed to start — recover over the **serial console** (see below). If pings also fail, the kernel itself failed to boot — same serial path. The kernel was never modified by our patch chain, so a no-boot is unlikely unless the BFLT is corrupted in a way the loader accepts but the kernel rejects (very narrow window).

### Serial console recovery (hardware unbrick)

This is the bootloader-level recovery path. It **bypasses `/upgrade_firmware.cgi` and the `comp_firmware_checksum` validator entirely** — the bootloader writes raw flash images directly, so it works even when the camera daemon or the whole userland is dead.

Source: [grenville.wordpress.com serial-interface writeup](https://grenville.wordpress.com/2011/12/02/serial-interface-for-my-clone-foscam-fi8908w-camera/) for the **FI8908W** (the older, non-PT sibling). The platform is the same Winbond W90N-class / uClinux 2.4.20 family as our FI8910W, and its on-flash layout is `linux.bin` + `romfs.img` as discrete images — the same two payloads our BNEG container wraps. **Pinout and bootloader version are 8908W-derived and must be verified on the actual 8910W board before relying on them.**

**UART:** 4-pin header (`J2` on the 8908W), TTL levels, **115200 baud**. Pin order on the 8908W: `VCC · GND · TX · RX`. Connect a 3.3 V USB-serial adapter (do **not** wire VCC if the camera is self-powered — use GND/TX/RX only). macOS/BSD: `cu -l /dev/cu.usbserial-XXXX -s 115200`; Linux: `screen /dev/ttyUSB0 115200`.

**Drop to the bootloader:** power-cycle and **press ESC** during the countdown → "W90P710 Command Shell v1.0" (`bootloader >`), no auth.

**Useful bootloader commands:**
- `LS` — list flash images + their addresses/sizes (use this first to learn the 8910W's real flash map; the 8908W showed `linux.bin @0x7F020000`, `romfs.img @0x7F0E0000` on a 4 MB flash).
- `FT` — program flash via TFTP (preferred — fast; needs a TFTP server on the LAN).
- `FX` — program flash via Xmodem over the serial line (slow but no network needed).
- `MT` / `MX` — download to RAM via TFTP / Xmodem (`BL buffer base 0x00300000`).
- `RUN <addr>` — execute an image; `UNZIP` — decompress; `CHK` — bootloader's own flash checksum (separate from `comp_firmware_checksum`); `BOOT` — reboot; `SET` — MAC/IP/baud/etc.

**Recovery flow:** `LS` to confirm addresses → re-flash the original `linux.bin` and `romfs.img` with `FT`/`FX` → `BOOT`. To extract the stock `linux.bin`/`romfs.img` for this purpose, unpack the eu456 bin with `firmware/bneg_pack.py unpack` (gives `kernel.zip` → the `linux.bin` ZIP, and `romfs.bin`).

**Bonus:** the same serial console drops to a root-equivalent Sash shell (`/>`, no login) after boot — far more access than the CGI surface, and an alternate way to write a patched `romfs` directly (no trailer cipher needed).

### Why bricking risk is low (but not zero)

Our patch chain modifies only:
- 33 bytes in the camera ARM binary (11 × `LDRSB → MOV r3, #0`, one per credential field)
- ROMFS entry sizes/offsets/checksums for the new camera bin
- BNEG outer-container sizes + the recomputed 8-byte trailer

It does NOT touch:
- The kernel ZIP payload (byte-identical to original)
- The BFLT header fields (entry, data_start, bss_end, reloc_count, flags — all preserved)
- The 14404 relocation entries (byte-identical to original)
- The init script, busybox, network configuration tools, or anything else in `/bin/*`

The `comp_firmware_checksum` validator gates `/upgrade_firmware.cgi` before flash and rejects bins with bad trailers — that's the primary brick safeguard. The validator must explicitly PASS before any flash write begins.
