# HA-native integration for the Foscam FI8910W

No MQTT. No extra services. No new code. Three drop-in YAML files.

## What you get

- `camera.garage_cam` — live MJPEG view + snapshots
- `sensor.garage_cam_app_ver` / `sys_ver` / `alias` / `ddns_host`
- `binary_sensor.garage_cam_alarm` / `wifi_connected` / `upnp_active`
- `rest_command.foscam_garage_ptz_*` — PTZ + presets + reboot
- A Lovelace card with picture-glance + PTZ pad

## Deploy

1. **Enable packages** (one-time) in `<ha-config>/configuration.yaml`:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

2. **Add the secrets.** Append `secrets.example.yaml` to your `secrets.yaml` on the HA box and replace every `PASS` placeholder with the real password. Adjust the IP if `192.168.1.88` changes.

3. **Drop the package** at `<ha-config>/packages/foscam_garage.yaml`.

4. **Restart HA** (Settings → System → Restart). The `rest:` integration cannot be reloaded — it needs a full restart.

5. **Lovelace.** Open the dashboard → edit → add a manual card → paste `lovelace-card.yaml`.

## Verify

Settings → Devices & Services → Entities → search "garage cam". The 7 entities should show real values (not `unknown`). The picture-glance shows the live feed. PTZ buttons step the motors.

## How the regex-templates work

`get_status.cgi` returns JS assignments:

```
var sys_ver='11.37.2.65';
var app_ver='2.4.10.13';
var alias='Garage';
var alarm_status=0;
```

We poll every 30 s and `regex_findall_index` each value. Numeric flags coerce to bool for `binary_sensor`.

## Why secrets carry the full URL

HA's `rest_command` cannot compose URLs at call time without leaking the password into template-rendering state and logs. Putting prebuilt URLs in `secrets.yaml` keeps the secret out of the package YAML, out of logs, and out of git.

## Extend

- **More presets:** copy `foscam_garage_preset_1` block; change `command=` to `30 + 2·N` for preset N (0..15).
- **Continuous PTZ:** drop `onestep=1` from the URL and pair with a delayed `_ptz_stop` in a script.
- **Image controls:** new `rest_command` entries with `camera_control.cgi?param=N&value=V` — see `docs/cgi-api.md`.
- **Motion-detect toggle:** `set_alarm.cgi?motion_armed=0|1` wrapped in a `template:` switch.

## Security note

`get_params.cgi` leaks credentials in plain text (CVE). The camera must stay on a local-only VLAN — no port-forward, no internet exposure. HA reaches it over LAN.
