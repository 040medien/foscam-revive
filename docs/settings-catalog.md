# FI8910W settings catalog

Exhaustive inventory of every settable parameter. Foundation for the modern Web-UI (Task #4).

## How the stock Foscam UI exposes settings

Entry is `serverpush.htm` (MJPEG-stream mode; the alternative `live.htm` uses an ActiveX/OCX plug-in). 3-frame layout:

```
+ banner ----------------------------------------+
| content.htm  | live.htm or sub-page             |
+--------------+----------------------------------+
```

`content.htm` (left frame) holds the navigation that switches the right frame between sub-pages (alarm.htm, wireless.htm, ddns.htm, …) using `target="main"`. All submits are JS-built GET requests to `set_*.cgi` — no `<form action="…">`, so the URLs aren't visible in HTML alone.

## Inventory at a glance

- **Read CGIs (used by UI):** 7 — `get_status`, `get_params`, `get_camera_params`, `get_misc`, `get_log`, `get_factory_ddns`, `get_wifi_scan_result`
- **Write CGIs (used by UI):** 16 distinct `set_*.cgi` endpoints
- **Read variables exposed:** **239 distinct `var X=…` keys** across all read CGIs
- **CGIs in the binary but NOT in the UI:** 21 endpoints (see "Undocumented" section)

## Read-side schema

### `get_status.cgi` — runtime telemetry (no writes)

| Variable | Type | Meaning |
| --- | --- | --- |
| `id` | hex MAC | Device ID = MAC without colons |
| `sys_ver` | A.B.C.D | System firmware version |
| `app_ver` | A.B.C.D | Web-UI version |
| `alias` | string | User-set name |
| `now` | unix-ts | Camera-side time |
| `tz` | seconds | TZ offset |
| `alarm_status` | int | Motion alarm active count |
| `ddns_status` | 0/1 | DDNS bound |
| `ddns_host` | hostname | Current public hostname |
| `oray_type` | int | Oray DDNS variant |
| `upnp_status` | 0/1 | UPnP port mapping active |
| `p2p_status` | 0/1 | P2P traversal active |
| `p2p_local_port` | int | UDP port for P2P |
| `msn_status` | 0/1 | Legacy MSN (removed in 2.4.x) |
| `wifi_status` | 0/1 | Associated to WPA |
| `temperature` / `humidity` | float | Only on T&H models |
| `tridro_error` | string | Last error string |

### `get_camera_params.cgi` — image plane (writes via `camera_control.cgi`)

| Variable | Range | `camera_control.cgi?param=` |
| --- | --- | --- |
| `resolution` | 8 = QVGA 320×240, 32 = VGA 640×480 | 0 |
| `brightness` | 0..255 (step 16) | 1 |
| `contrast` | 0..6 | 2 |
| `mode` | 0=50Hz, 1=60Hz, 2=outdoor | 3 |
| `flip` | 0..3 | 5 |
| `fps` | 0..15 | — |

### `get_misc.cgi` — PTZ/LED (writes via `set_misc.cgi`)

| Variable | Range |
| --- | --- |
| `led_mode` | 1=on, 2=off (per stock ip.htm; written via set_misc.cgi) |
| `ptz_center_onstart` | 0/1 |
| `ptz_auto_patrol_interval` | seconds |
| `ptz_auto_patrol_type` | 0/1/2 |
| `ptz_patrol_h_rounds` / `ptz_patrol_v_rounds` | int |
| `ptz_patrol_rate` | 1..10 |
| `ptz_patrol_{up,down,left,right}_rate` | 1..10 |
| `ptz_disable_preset` / `ptz_preset_onstart` | 0/1 |

### `get_params.cgi` — full configuration (~200 vars)

#### Users — `set_users.cgi`
`user1..user8`, `pwd1..pwd8` (plain text!), `pri1..pri8` (0=visitor, 1=operator, 2/3=admin)

⚠ **`get_params.cgi` echoes every password in plain text** — classic FI8910W CVE.

#### Network — `set_network.cgi`
`ip`, `mask`, `gateway`, `dns`, `dhcp_vendor`, `port`

#### WiFi — `set_wifi.cgi`
`wifi_enable`, `wifi_ssid`, `wifi_encrypt` (4 = WPA2-PSK), `wifi_defkey`, `wifi_key1..4`, `wifi_authtype`, `wifi_keyformat`, `wifi_keyN_bits`, `wifi_mode`, `wifi_wpa_psk` (plain text), `wifi_country`, plus `channel` via JS

#### PPPoE — `set_pppoe.cgi`
`pppoe_enable`, `pppoe_user`, `pppoe_pwd`

#### UPnP — `set_upnp.cgi`
`upnp_enable`

#### DDNS — `set_ddns.cgi`
`ddns_service` (enum), `ddns_user`, `ddns_pwd`, `ddns_host`, `ddns_proxy_svr`, `ddns_proxy_port`

#### Mail / SMTP — `set_mail.cgi`
`mail_svr`, `mail_port`, `mail_tls`, `mail_user`, `mail_pwd`, `mail_sender`, `mail_receiver1..4`, `mail_inet_ip`

The setter uses `tls` rather than `mail_tls` and includes `mail_inet_ip`.
SMTP authentication off sends empty service `user`/`pwd`.

#### FTP — `set_ftp.cgi`
`ftp_svr`, `ftp_port`, `ftp_user`, `ftp_pwd`, `ftp_dir`, `ftp_mode` (0/1 = port/passive), `ftp_retain`, `ftp_upload_interval`, `ftp_filename`, `ftp_numberoffiles`, `ftp_schedule_enable`, `ftp_schedule_{sun..sat}_{0..2}` (3 bitmasks × 7 days = 24 h × 7)

Periodic uploads (`ftp_upload_interval`, written as `upload_interval`) and alarm
uploads (`alarm_upload_interval`) are separate. Clearing the FTP form resets
periodic uploads but does not change alarm actions. Set the alarm upload interval
to zero separately to disable that trigger.

#### Alarm engine — `set_alarm.cgi`
`alarm_motion_armed` 0/1, `alarm_motion_sensitivity` 0..10, `alarm_motion_compensation` 0/1, `alarm_input_armed` 0/1, `alarm_ioin_level` 0/1, `alarm_sounddetect_armed` 0/1, `alarm_sounddetect_sensitivity` 0..10, `alarm_iolinkage` 0/1, `alarm_preset` int, `alarm_ioout_level` 0/1, `alarm_mail` 0/1, `alarm_upload_interval` s, `alarm_http` 0/1, `alarm_msn` 0/1, `alarm_http_url` string, `alarm_schedule_enable` 0/1, `alarm_schedule_{sun..sat}_{0..2}`

#### Time — `set_datetime.cgi`
`ntp_enable`, `ntp_svr`, `tz`, `daylight_saving_time`

#### Multi-device — `set_devices.cgi`
For i ∈ 2..9: `devI_alias`, `devI_host`, `devI_port`, `devI_user`, `devI_pwd`

#### Legacy MSN — `set_msn.cgi` (removed in 2.4.x, vars still in dump)
`msn_user`, `msn_pwd`, `msn_friend1..10`

#### Decoder
`decoder_baud` (12 = baud-rate index)

## Write CGIs used by stock UI

| Endpoint | UI page | Params (from JS grep) | Risk |
| --- | --- | --- | --- |
| `set_alias.cgi` | alias.htm | `alias` | low |
| `set_datetime.cgi` | datetime.htm | `ntp_svr`, `tz`, `daylight_saving_time` | low |
| `set_misc.cgi` | ptz.htm | PTZ patrol + `led_mode` | low |
| `set_alarm.cgi` | alarm.htm | full alarm block | low |
| `set_users.cgi` | user.htm / User_editer.htm | `userN`,`pwdN`,`priN` ×8 | med (lockout) |
| `set_network.cgi` | ip.htm | `ip`,`mask`,`gateway`,`dns`,`port` | **high (lockout)** |
| `set_wifi.cgi` | wireless.htm | full wifi block + `channel` | med (lockout-WLAN) |
| `set_pppoe.cgi` | adsl.htm | `pppoe_user`,`pppoe_pwd`,`pppoe_enable` | low |
| `set_upnp.cgi` | upnp.htm | `enable` | low |
| `set_ddns.cgi` | ddns.htm | `service`,`user`,`pwd`,`host`,`proxy_svr`,`proxy_port`; camera auth `cam_user`/`cam_pwd` | low |
| `set_mail.cgi` | mail.htm | mail block | low |
| `set_ftp.cgi` | ftp.htm | ftp block + schedule | low |
| `set_msn.cgi` | msn.htm | msn block (defunct) | low |
| `set_devices.cgi` | multidev.htm | `dev2..9_*` | low |
| `camera_control.cgi` | camera.htm / live.htm | `param=N&value=V` | low |
| `decoder_control.cgi` | live PTZ-pad | `command=N&[onestep=1]` | low |
| `backup_params.cgi` | backup.htm | none → config dump | **high (leaks creds)** |
| `restore_params.cgi` | backup.htm | multipart | high |
| `upgrade_firmware.cgi` | upgrade.htm | multipart sys-firmware | **high (brick)** |
| `upgrade_htmls.cgi` | upgrade.htm | multipart web-ui | low (rollback) |
| `restore_factory.cgi` | reboot.htm | none | **high (wipe)** |
| `reboot.cgi` | reboot.htm | none | low |
| `wifi_scan.cgi` | wireless.htm | none — async | low |
| `test_ftp.cgi` | test_ftp.htm | tmp FTP creds | low |
| `test_mail.cgi` | test_mail.htm | tmp SMTP creds | low |

## Undocumented endpoints (in binary but not in stock UI)

These exist inside `/bin/camera` but no `.htm`/`.js` in the shipping Web-UI invokes them. Parameter sets below are hypotheses — confirm via Ghidra (`firmware/camera.raw`, load as raw ARM:LE:32, XREF the CGI-name strings).

| Endpoint | Likely purpose | Param hypotheses | Risk |
| --- | --- | --- | --- |
| `check_user.cgi` | Validate creds (echoes pw!) | — | low |
| `check_user2.cgi` | Variant | — | low |
| `comm_write.cgi` | Serial/UART write (debug?) | `port=`, `data=`? | **high — possible backdoor** |
| `erase_allparams.cgi` | Wipe all config | none | **destructive** |
| `get_factory_param.cgi` | Factory provisioning read | none | medium |
| `get_forbidden.cgi` / `set_forbidden.cgi` | IP block-list | `ip=`, `mask=`? | medium |
| `get_foscam.cgi` / `set_foscam.cgi` | Foscam-specific (P2P/push?) | unclear | medium |
| `get_p2p.cgi` / `set_p2p.cgi` | P2P-traversal config | `enable=`, server? | medium |
| `get_realip.cgi` | WAN-IP self-detect | none | low |
| `get_wifi_mac.cgi` / `set_mac.cgi` | WiFi MAC read / **rewrite** | `mac=` | **high — illegal in EU, breaks DHCP** |
| `set_extra_io.cgi` | GPIO write | `pin=`, `value=`? | medium |
| `set_factory_ddns.cgi` / `get_factory_ddns.cgi` / `restore_factory_ddns.cgi` | Factory DDNS provisioning | — | low |
| `set_factory_params.cgi` | Factory full-provision write | many | **destructive** |
| `set_decoder.cgi` | Set RS-485 decoder | `decoder_baud=`? | low |
| `new_ddns.cgi` | Create DDNS record | `host=`,`user=`,`pwd=`? | low |
| `video.cgi` | Alt to `videostream.cgi` | unclear | low |
| `get_ptz_idle_state.cgi` | PTZ idle flag (404 in 2.4.10.13) | — | low |

## UI section plan for the modern build (Task #4)

| Section | Read | Write | Risk gating |
| --- | --- | --- | --- |
| Live | `videostream` / `snapshot` | `decoder_control` | none |
| Image | `get_camera_params` | `camera_control` | none |
| Network | `get_params` | `set_network`, `set_pppoe`, `set_upnp`, `set_ddns` | confirm IP change |
| WiFi | `get_params`, `get_wifi_scan_result` | `set_wifi`, `wifi_scan` | confirm SSID/PSK |
| Time | `get_params` | `set_datetime` | none |
| PTZ patrol | `get_misc` | `set_misc` | none |
| Alarm | `get_params` | `set_alarm` | none |
| Multi-device | `get_params` | `set_devices` | none |
| Mail / FTP / MSN | `get_params` | `set_mail`, `set_ftp`, `set_msn`, `test_mail`, `test_ftp` | none |
| Users | `get_params` | `set_users` | confirm own-user changes |
| Backup / restore | — | `backup_params`, `restore_params` | warn (leaks creds in backup) |
| System | `get_status` | `reboot`, `restore_factory`, `upgrade_firmware`, `upgrade_htmls` | typed-confirm for destructive |
| **Advanced** (toggle) | `get_foscam`, `get_p2p`, `get_forbidden`, `get_realip`, `get_wifi_mac`, `get_factory_*` | `set_foscam`, `set_p2p`, `set_forbidden`, `set_mac`, `set_decoder`, `set_extra_io`, `comm_write`, `set_factory_*`, `new_ddns`, `erase_allparams`, `restore_factory_ddns` | section disabled by default; per-action typed-confirm |
