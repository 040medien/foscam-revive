# Custom Web-UI workflow

End-to-end-verified pipeline for replacing the camera's Web-UI without bricking it.

## Tools

| Path | Role |
|---|---|
| `customui/webui_pack.py` | `info`/`unpack`/`pack`/`verify`/`upload` for the `.bin` container |
| `customui/get-baseline.sh` | Download official Foscam-EU firmware, extract `2.4.10.13.bin`, MD5-verify, unpack to `customui/baseline/` |
| `customui/factory-2.4.10.13.bin` | Rollback bin (gitignored; reproducible via `get-baseline.sh`) |

## Workflow

```bash
cd customui && ./get-baseline.sh                  # one-time → baseline/ + factory-2.4.10.13.bin
cp -r baseline build                              # iterate: working copy
$EDITOR build/index.htm                           # apply changes
python3 webui_pack.py pack build hello.bin        # repack
python3 webui_pack.py verify hello.bin            # cksum/magic sanity
python3 webui_pack.py upload hello.bin --host 192.168.1.88 --user admin --pass …
# rollback:
python3 webui_pack.py upload factory-2.4.10.13.bin --host … --user … --pass …
```

## Observed behavior (verified 2026-06-07)

1. `POST /upgrade_htmls.cgi` returns `HTTP 200` body `ok.` within ~1 s.
2. Camera goes unreachable on `:80` for **~60–80 s** while it writes flash.
3. Port 80 flaps briefly during the transition (`nc -z` succeeds intermittently).
4. After return: `get_status.cgi`, `snapshot.cgi`, `videostream.cgi` all functional.
5. Configuration (alias, users, WiFi PSK, DDNS) **preserved** — Web-UI bin contains only static HTML/JS/images.
6. `sys_ver` unchanged; only `app_ver` flips (e.g. `2.0.10.15` → `2.4.10.13`).

## Hello-World validation result

- **Pre:**  `app_ver=2.0.10.15`, `<title></title>` (empty)
- **Mod:**  added `<title>FI8910W · foscam-revive HELLO</title>` + `<!-- foscam-revive: hello-world build marker -->`
- **Pack delta:** +82 bytes; cksum `0x0698dfe4` → `0x0698fafb`
- **Post upload:** `app_ver=2.4.10.13`, both markers visible in `curl /`
- **Rollback (re-upload factory):** title back to `<title></title>`, no markers

Round-trip, visible-mod, and rollback all pass.

## Safety notes

- The bin format has **no signature**; the additive checksum is the only integrity field. Our `verify` subcommand catches malformed bins before upload.
- A bricked Web-UI would still leave the underlying `camera` daemon functional (CGIs work; only the HTML/JS frontend would be missing). Recovery = re-upload `factory-2.4.10.13.bin`.
- We have **no** `.bin` for the prior `2.0.10.15` revision; this is a one-way transition. The factory `2.4.10.13.bin` is now our floor.
- Don't upload during PTZ motion or stream consumption from other clients — the flash write blocks the daemon briefly.
