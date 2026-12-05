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

Choose the parts you need. Each can be used independently:

### 1. Modern web interface ✅

[Setup guide](docs/customui-workflow.md) · [Source files](customui/)

A clean, mobile-friendly replacement for the camera's dated built-in web page. It
loads through the camera's own "update web files" feature. This has less risk than
replacing system firmware but still writes flash. Keep the factory Web UI for
recovery while the CGI server remains accessible. See the
[preparation and installation workflow](docs/customui-workflow.md).

Implemented:

- **Live video** directly from the camera, with connection status and recovery controls
- **Pan and tilt controls** with tap/hold arrow buttons, 16 saved positions (presets), and horizontal/vertical patrol
- **Picture settings** for brightness, contrast, mode, flip and resolution, with a live preview
- **Network settings** showing the current IP, gateway and DNS, with manual fields for a fixed IP address
- **Wi-Fi setup** for the network name, security type and password
- **Motion-detection schedule** with an hour-by-hour grid
- **Status and activity** with camera information and a recent activity log
- **User management** with row deletion and protection against removing the last administrator
- **DDNS, mail and FTP settings** with separate camera and service credentials
- **Backup and maintenance** for configuration backup/restore, Web UI updates and rebooting
- **Responsive layout** for desktops, phones and tablets
- **Stock-firmware compatibility** with the debug shell console omitted
- **Calendar build version** shown after the OEM Web UI version, such as `2.4.10.13 (2026.12.1)`

![Desktop view of the modern web interface](docs/images/desktop-ui.png)

![Mobile view of the modern web interface](docs/images/mobile-ui.png)

### 2. Home Assistant integration ✅

[Setup guide and configuration](ha-config/)

Drop-in configuration so [Home Assistant](https://www.home-assistant.io/) can show
the live picture and snapshots, drive pan/tilt and presets, reboot the camera, and
display its status. It talks directly to the camera, with no extra services or add-ons.
It's pure configuration (YAML); you fill in your own camera address and password.

### 3. Security and firmware fixes 🔬

**Advanced and optional.** [Analysis notes](docs/firmware-re.md) · [Tools](firmware/)

Reverse-engineering notes and tooling, plus optional on-device fixes for the worst
problems. These can prevent saved-password disclosure and block connections to
the maker's servers. They involve modifying the camera's internal software and are for advanced users only. **You supply your own
firmware** (see below); none is included here.

### 4. Frigate template

**Prepared; deployment testing pending.** [Setup guide and configuration](frigate-config/)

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
files are excluded from version control. Run `customui/get-baseline.sh` to download
the official image from Foscam's server and verify its integrity. The `firmware/`
folder ships only original analysis tools, notes, and fixes; you provide the firmware
yourself. "Foscam" and "FI8910W" are trademarks of their respective owner; this is an
independent, non-affiliated project for keeping your own camera working.

## Hardware

- Foscam FI8910W ("Pan & Tilt"), with its built-in web server
- Default web port: 80
- The stock CGI API passes login credentials in request URLs (`?user=…&pwd=…`).
  The modern UI provides a login form, but the camera API still uses these URLs.

## License

MIT. See [LICENSE](LICENSE).
