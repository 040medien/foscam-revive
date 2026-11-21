# foscam-revive

A revival kit for the old **Foscam FI8910W** pan/tilt Wi-Fi camera.

These cameras still work fine as hardware, but the maker abandoned them years ago:
the phone app no longer works, and the built-in software was left with serious,
never-fixed security holes (for example, it hands out your saved Wi-Fi and account
passwords in plain text to anyone who can log in). This project lets you keep using
the camera **on an isolated local network**. Updates still carry flash-write risk.

> [!IMPORTANT]
> **Golden rule:** never put this camera directly on the internet. Keep it on your
> home network (ideally on its own separate, isolated network). Everything here is designed
> for local use only.

## What's included

Four independent pieces — use any or all of them:

### 1. A modern web interface (`customui/`) — ✅ working

A clean, mobile-friendly replacement for the camera's dated built-in web page. It
loads through the camera's own "update web files" feature. This has less risk than
replacing system firmware but still writes flash. Keep the factory Web UI for
recovery while the CGI server remains accessible. See the
[preparation and installation workflow](docs/customui-workflow.md). Implemented:

- **Live video** view straight from the camera
- **Pan / tilt controls** with a directional pad, plus **16 saved positions (presets)** and **horizontal / vertical patrol**
- **Picture settings** — brightness (as a slider), contrast, mode, flip, resolution
- **Network page** that shows the camera's *current* IP, gateway and DNS, and only asks for manual settings if you choose a fixed (static) IP
- **Wi-Fi setup** (network name, security type, password)
- **Motion-detection schedule** — a simple hour-by-hour grid
- **Status page and recent activity log**
- **Backup / restore** of the camera's settings, and **reboot**
- **Works on phones and tablets** (responsive layout)
- The prepared stock-firmware interface omits the debug shell console.
- A calendar build version appears after the OEM Web UI version, e.g.
  `2.4.10.13 (2026.11.0)`.

![Desktop view of the modern web interface](docs/images/desktop-ui.png)

![Mobile view of the modern web interface](docs/images/mobile-ui.png)

### 2. Home Assistant integration (`ha-config/`) — ✅ working

Drop-in configuration so [Home Assistant](https://www.home-assistant.io/) can show
the live picture and snapshots, drive pan/tilt and presets, reboot the camera, and
display its status — talking to the camera directly, with no extra services or add-ons.
It's pure configuration (YAML); you fill in your own camera address and password.

### 3. Security & firmware fixes (`firmware/`) — 🔬 advanced / optional

Reverse-engineering notes and tooling, plus optional on-device fixes for the worst
problems — most importantly, stopping the camera from leaking saved passwords, and
stopping it from "phoning home" to the maker's servers. These involve modifying the
camera's internal software and are for advanced users only. **You supply your own
firmware** (see below); none is included here.

### 4. Frigate template (`frigate-config/`) — prepared, deployment testing pending

Video restreaming, object detection, recordings, snapshots and retention settings
targeting Frigate 0.18.3, plus Home Assistant CGI controls for PTZ/patrol/presets.
Native Frigate PTZ and two-way talk are not supported by this stock-camera setup;
an experimental listening-only ASF configuration is separate. No credentials are
included. See the [Frigate setup guide](frigate-config/README.md).

## Safety

- **Keep the camera off the internet.** Put it on an isolated home network.
- The web-interface swap does **not** replace the kernel or camera daemon, but
  flash writes still carry risk. A broken HTML page is normally recoverable through
  the CGI endpoint while the camera server works.

## No firmware redistributed

This repository contains **no Foscam firmware**. The factory image and any extracted
files are never stored here — `customui/get-baseline.sh` downloads the official image
from Foscam's own server when you run it, and checks it for integrity. The `firmware/`
folder ships only original analysis tools, notes, and fixes; you provide the firmware
yourself. "Foscam" and "FI8910W" are trademarks of their respective owner; this is an
independent, non-affiliated project for keeping your own camera working.

## Hardware

- Foscam FI8910W ("Pan & Tilt"), with its built-in web server
- Default web port: 80
- Login is passed in the web address itself (`?user=…&pwd=…`), not a normal login box —
  another reason to keep the camera off the internet

## License

MIT — see [LICENSE](LICENSE).
</content>
