# Foscam FI8910W — CGI-API Reference

Live device on 2026-06-07:
- System version: `11.37.2.65`
- App / Web-UI version: `2.0.10.15`
- Webserver: Boa/0.94.13

## Authentication

The tools use **query-string authentication**, following the factory Web UI:

    GET /get_status.cgi?user=CAMERA_USER&pwd=CAMERA_PASSWORD

For `set_ddns.cgi`, `set_mail.cgi` and `set_ftp.cgi`, the service account itself
uses `user`/`pwd`. Authenticate the camera with **`cam_user`/`cam_pwd`** instead;
do not append duplicate `user`/`pwd` keys. URL-encode all values. Browser HTTP
Basic behavior differs between routes: the owner could authenticate the DDNS
setter that way, while previous read-CGI tests returned 401. These tools use the
OEM query parameters and do not rely on a cached browser Basic login.

`set_ddns.cgi` expects the complete provider block: `service`, `user`, `pwd`,
`host`, `proxy_svr`, `proxy_port`, even when optional strings are empty. For None
(service 0), send empty provider strings and port 0. Factory DDNS is service 18
and uses fields from `get_factory_ddns.cgi`. Without `next_url`, the UI expects
an `ok.` acknowledgement instead of navigating to a factory redirect page.

`set_mail.cgi` expects `svr`, `port`, `tls`, `mail_inet_ip`, `user`, `pwd`,
`sender`, and `receiver1` through `receiver4`. The read variable is `mail_tls`,
but the write parameter is **`tls`**. Without SMTP authentication, send empty
service `user`/`pwd`. These names follow the pinned factory `mail.htm`.

`set_ftp.cgi` uses `upload_interval` for periodic uploads. Alarm-triggered FTP
has a separate `set_alarm.cgi` `upload_interval` (read as
`alarm_upload_interval`). Zero disables the corresponding upload trigger.
Clearing the FTP destination alone does not reset the alarm configuration.
The modern UI's empty-server save clears FTP credentials and periodic uploads;
it never changes the alarm block implicitly.

### Security notes

| Issue | Detail |
| --- | --- |
| Plaintext credential disclosure | `get_params.cgi` returns **every user's password and the WPA-PSK** in plain text. Camera must never be reachable from untrusted networks. |
| `check_user.cgi` echoes own password | Returns `var pwd='...'` |
| HTTP only | No TLS available |
| DDNS active | Device may still phone home to `*.myfoscam.org` |

## Endpoints

### Status / configuration (read)

| CGI | Returns | Notes |
| --- | --- | --- |
| `get_status.cgi` | Device id, firmware, alias, time, alarm/wifi/ddns/upnp/p2p status | Cheap, ~600 B |
| `get_params.cgi` | Full configuration dump — users (incl. passwords!), wifi (incl. PSK!), DDNS, mail, FTP, alarm schedule, MSN | **Returns plaintext credentials** |
| `get_camera_params.cgi` | resolution, brightness, contrast, mode (50/60 Hz), flip, fps | |
| `get_misc.cgi` | LED mode, PTZ patrol/preset config | |
| `get_log.cgi` | Newline-delimited log: motion events + user access | |
| `check_user.cgi` | Effective user/pri (and echoes pw) | Use for credential validation |
| `get_wifi_scan_result.cgi` | Most-recent scan result (empty if never scanned) | |

### Status / configuration (write) — not yet probed, in firmware

- `set_users.cgi` — `user1=...&pwd1=...&pri1=...&...`
- `set_network.cgi` — IP, mask, gateway, dns, port
- `set_wifi.cgi` — SSID, encryption, PSK
- `set_misc.cgi` — LED mode, PTZ patrol
- `set_alarm.cgi` — armed flags, sensitivity, schedule, http callback
- `set_datetime.cgi` — NTP server / TZ

### PTZ — `decoder_control.cgi`

    GET /decoder_control.cgi?command=N[&onestep=1]&user=&pwd=

Returns `ok.` (single line plain text). With `onestep=1` a single step is performed; without, motion continues until stopped.

| command | action |
| --- | --- |
| 0 | up |
| 1 | stop up |
| 2 | down |
| 3 | stop down |
| 4 | right (this firmware — mirrored vs common cheatsheet!) |
| 5 | stop right |
| 6 | left (this firmware — mirrored vs common cheatsheet!) |
| 7 | stop left |
| 25 | center / home (PTZ_CENTER) |
| 26 | start vertical patrol (PTZ_VPATROL) |
| 27 | stop vertical patrol (PTZ_VPATROL_STOP) |
| 28 | start horizontal patrol (PTZ_HPATROL) |
| 29 | stop horizontal patrol (PTZ_HPATROL_STOP) |
| 30 + 2·N (N=0..15) | **set** preset N+1 — even codes 30,32,… (stock `setpreset` = `decoder_control(preset.value)`) |
| 31 + 2·N (N=0..15) | **goto** preset N+1 — odd codes 31,33,… (stock `gopreset` = `decoder_control(preset.value+1)`) |

Preset commands can return `ok.` without acting when presets are disabled.
Check `get_misc.cgi` → `ptz_disable_preset`: turn **Disable presets** off in PTZ
settings, save and reboot before testing set/go. Save a position first, move away
with the arrows, then go to that position. The command mapping above is unchanged.
See the [FI8910W manual, PT settings](https://www.foscam.es/descarga/FI8910W%20user%20manual.pdf).

### Image controls — `camera_control.cgi`

    GET /camera_control.cgi?param=P&value=V&user=&pwd=

Returns `ok.`.

| param | meaning | value range |
| --- | --- | --- |
| 0 | resolution | 8 = QVGA 320×240, 32 = VGA 640×480 (per stock camera.htm + live device) |
| 1 | brightness | 0..255 (steps of 16) |
| 2 | contrast | 0..6 |
| 3 | mode | 0 = 50 Hz, 1 = 60 Hz, 2 = outdoor |
| 5 | flip | 0 normal, 1 flip, 2 mirror, 3 flip+mirror (bitfield) |
| 6 | special FX | — |

### Media

| CGI | Output |
| --- | --- |
| `snapshot.cgi` | Single `image/jpeg`, ~10 KB at 640×480 |
| `videostream.cgi` | `multipart/x-mixed-replace; boundary=ipcamera`. Each part: `Content-Type: image/jpeg` + `Content-Length:` + JPEG payload. ~7–8 fps at 640×480 in tests. |
| `videostream.asf` | Same content stream, ASF container (legacy WMP) |

**`HEAD` requests return RST** — Boa does not support HEAD on these endpoints. Always use `GET`.

### System actions

- `reboot.cgi` — soft reboot
- `restore_factory.cgi` — factory reset (**destructive**)
- `upgrade_firmware.cgi` — multipart POST, kernel firmware
- `upgrade_htmls.cgi` — multipart POST, **Web-UI only** (this is the safe one we'll use)

## Web-UI `.bin` format

Reverse-engineered from [dan-v/foscam-customweb](https://github.com/dan-v/foscam-customweb).

```
Offset 0   : 4 B magic "BD9A0C44"
Offset 4   : 4 B 32-bit checksum (additive sum of bytes from offset 12)
Offset 8   : 4 B total length (little-endian)
Offset 12  : 4 B version (e.g. 02 00 0A 0F = 2.0.10.15, big-endian per byte)
Offset 16+ : tree entries

Tree entry:
  4 B  name-length (little-endian)
  N B  name (e.g. "/index.htm")
  1 B  type — 0x00 = directory, 0x01 = file
  if file:
    4 B file-size (little-endian)
    M B raw file content
```

No signature, no encryption. Anything that re-packs cleanly will boot. Rollback = upload the unmodified original `.bin`.

Upload:

    curl -F "file=@foo.bin" \
        "http://CAM/upgrade_htmls.cgi?user=&pwd="

(Authentication can also be query-string here; some firmwares require `-u`.)

## Stream consumption — minimum-viable Python

```python
import requests
boundary = b"--ipcamera"
r = requests.get(STREAM_URL, stream=True, timeout=10)
buf = b""
for chunk in r.iter_content(8192):
    buf += chunk
    while True:
        i = buf.find(boundary)
        if i < 0: break
        # headers between boundary and \r\n\r\n; body is N bytes per Content-Length
        ...
```
