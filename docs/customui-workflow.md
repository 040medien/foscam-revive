# Custom Web-UI workflow

Pipeline for replacing the camera's Web UI. Local checks reduce risk but cannot
guarantee device compatibility or recovery after a failed flash write.

## Prepared modern interface (stock system 11.37.2.65 / Web UI 2.4.10.13)

```bash
bash customui/get-baseline.sh
python3 customui/prepare_modern.py
python3 -m unittest discover -s customui -p 'test_*.py'
node customui/test_modern.cjs
node --test customui/test_runtime.cjs
```

The preparation script accepts only the pinned factory Web UI, proves a
byte-identical factory round-trip, overlays `build_modern/index.htm` in a temporary
directory and verifies that this is the sole changed entry. Outputs (gitignored):

- `customui/modern-2.4.10.13-2026.12.1.bin`: modern interface, no system firmware or shell.
- `customui/factory-2.4.10.13.bin`: original Web UI to keep locally for recovery.

The modern image is larger than stock. Container checks do not prove available
Web UI flash capacity. The OEM container/CGI version remains 2.4.10.13.
The header and Status page show `2.4.10.13 (2026.12.1)`. The value in
`customui/BUILD_VERSION` uses `YYYY.M.PATCH`: year, month, then release number
starting at 0 for that month. Increment it for each new release; it is not the
camera's clock or an automatically changing timestamp. The build script injects
it into the page and includes it in the filename. Older `.bin` files are retained.
The baseline download bundle is marked for a .63-to-.65 **system** upgrade; only
its separately pinned **Web UI** file is extracted. Never use that system image
to upgrade a .55 camera.

Login credentials live only in page memory; legacy localStorage credentials are
removed. Reloading requires login again. The debug console is absent. If firmware
returns an empty password, password-bearing forms require re-entry before save;
they do not assume empty means unchanged. All named users need passwords before
saving the user table, and at least one nonblank named Administrator with a
password must remain. Otherwise the entire save is rejected before any request
is sent. Administration can be transferred to another slot in the same save.
This guard is in the web interface; it does not secure direct CGI calls.
This conservative behavior also blocks saving passwordless
mail/FTP settings. HTTP/query-string authentication remains a stock limitation.

### Runtime behavior (2026.11.2)

Each view owns its read requests, waiting timers, stream retries and document
listeners. Leaving a view aborts those reads, releases the live image source and
ignores late replies. Wi-Fi scan polling and the clock stop with their view. A
diagonal PTZ operation does not start its second step after leaving Live & PTZ;
any step already sent may still finish on the camera. Existing patrols are not
automatically stopped by navigation. Closing/signing out stops application
resources too. Back/forward-cache restoration reloads the page for fresh login.

Reads have a 10-second deadline, including response-body loading. Commands have a
30-second response deadline and are not cancelled merely by switching views.
No command is automatically retried: a timeout cannot prove whether a command
was applied, so check camera status before manually repeating it. Header polling
does not overlap. Video errors schedule at most one retry at once, with delays
of 1.5, 3, 6, 12 and 15 seconds; after five failed retries use **Reconnect video**.
Sleep/resume recovery also handles interrupted streams without an image error
(see below). A stalled MJPEG connection during normal active use still cannot
be detected from frame progress through the image element.

CGI replies are parsed as data assignments, never evaluated as JavaScript. Both
quote styles, escaped quotes/backslashes, control-character escapes, hex/Unicode
escapes and numeric values are supported. Scan arrays use the same decoder.
Malformed or unsupported response syntax produces an error rather than silently
loading partially missing settings; error messages omit response values.
The log viewer does not decode the same string a second time.

These changes only affect the browser interface. Test navigation, offline/reconnect
behavior and settings with special characters on the camera after upload. A
legitimate response format outside the parser's supported subset will need a
parser adjustment. The alarm editor deliberately remains hour-based: one enabled
cell writes four enabled quarters, including when an old partial-hour schedule
is displayed as an enabled hour.

### Web UI upload (2026.11.3, corrected in 2026.11.5 and 2026.11.7)

The orange `card warning-zone` Web-UI upgrade block sends a multipart upload with
`fetch` instead of navigating to an authenticated form action. It checks the
selected file's Web UI magic, size and additive checksum before sending. These
basic browser checks do not replace the build tool's structural verification.
The credentials remain part of the camera's HTTP request protocol, visible to
network/debugging tools, but are not placed in the browser's address bar by this
form. Server responses and exception URLs are not echoed into the progress UI.

During upload, a blocking progress panel prevents duplicate submission and other
UI actions; background status reads are paused. The countdown stays hidden while
uploading. Only after the camera returns `ok.` and the accepted message is shown
does the full three-minute countdown start. Upload time does not consume this wait.
After the countdown, the page probes the normal page without query parameters,
using `cache: no-store` and a 10-second deadline. HTTP success or **404** means
that the server is answering; a response body is not required. Static pages can
return 404 when given cache-busting query parameters, so probes omit them.
Network errors/timeouts and temporary HTTP errors such as 503 keep waiting:
checks repeat five seconds after each failed probe, with no overlapping requests.
A manual **Open camera page** link is also offered.

Once the server responds, `location.reload()` explicitly reloads the current GET
document, preserving its clean URL/hash. The manual recovery link does the same.
Neither path uses a `ui_reload` query or a same-URL/hash-only replacement, which
can leave the old document and overlay intact. Login is requested again.
Availability proves that the HTTP server responds, not that a particular
firmware version is installed or all camera functions work.

An explicit authentication/checksum rejection restores the controls and shows a
message. A lost connection, unexpected response or redirect is ambiguous because
flash writing may already have started. The upload has a separate five-minute
response deadline. If acknowledgement is lost or unexpected, no accepted-countdown
is shown; wait another three minutes before automatically checking availability.
The POST is never repeated. Config restore and full system-firmware upload are
separate forms and retain their existing behavior.

The corrected readiness/reload flow takes effect once 2026.11.7 (or later) is installed.
Uploading it from an older version still uses that older page's uploader; after
its write finishes, manually reopen the normal camera URL if necessary.

### Live view and presets (2026.11.4)

The Live card has a compact LED next to its title instead of a visible status
paragraph. Green indicates the image load event, orange connecting/retrying,
and red exhausted retries. Hover/focus-accessible status text is in the title
and accessible label. The reconnect button is hidden until an image error and
hides again when video loads. The top-right refresh button still updates camera
status only; it does not restart video.

Desktop preset buttons use equal grid columns and a fixed height, with width
bounded between that height and twice that height. Mobile buttons keep their
responsive touch layout. From 2026.11.8, set buttons have transparent backgrounds
and muted text, becoming more visible on hover/keyboard focus; go buttons retain
their filled appearance. The Live page reads `get_misc.cgi` before enabling
presets and rechecks before each set/go action. When `ptz_disable_preset=1`, the
buttons are disabled and a message links to PTZ settings. Turn off **Disable
presets**, save, reboot the camera, then save a position before testing go.
No setting or reboot is performed automatically. An accepted command is not
reported as proof of physical movement or a verified stored position.

The OEM command mapping is unchanged: set preset 1 is 30 and go preset 1 is 31.
If preset commands are accepted but the camera does not move, check **Disable presets**,
save the setting, reboot, then set and recall a position.
See [Foscam FI8910W manual, PT settings](https://www.foscam.es/descarga/FI8910W%20user%20manual.pdf).

### User deletion (2026.11.6)

Each user row has a `⌫` button with tooltip **Delete user**. It clears that row's
name and password and resets its role to Visitor locally; **Save users** is still
required to apply the change to the camera. Manually emptying a username also
clears its password and role when saving, so an unused slot never sends its old
password or elevated role. The last-administrator guard still rejects the whole
save if no named Administrator with a password remains.

From 2026.11.9, status refresh also updates the browser title to
`<camera alias> · Foscam revive`, falling back to `FI8910W · Foscam revive`
when the alias is empty. The alias is assigned as text, not HTML.

### Image preview, fields and DDNS (2026.11.10)

Image has the same live preview/LED/reconnect behavior as Live & PTZ. Its stream
is released on navigation, so switching views does not keep a second stream.
Changes are applied by **Save**, not automatically while editing. Image commands
are sent sequentially; schema Save buttons prevent duplicate submission while
waiting. Fields use a consistent desktop width, including the slider/readout;
user rows have three equal columns and mobile controls remain responsive. The
user-deletion hint now sits directly below **Users (max 8)**.

The stock `ddns.htm`, `mail.htm` and `ftp.htm` use `cam_user`/`cam_pwd` for camera
authentication because `user`/`pwd` are the external service credentials. The
request builder now follows this, without duplicate `user`/`pwd` parameters or
depending on browser-cached HTTP Basic authentication. Read CGIs and other
controls retain their normal `user`/`pwd` camera authentication.

DDNS now sends all OEM fields: `service`, `user`, `pwd`, `host`, `proxy_svr`,
`proxy_port`. The missing host/proxy fields were absent in previous builds.
**None** clears the service fields and sends port 0, without requiring a provider
password. Supported custom providers require username/password/hostname; proxy
fields are normalized as in stock. Factory service 18 reads provisioned fields
from `get_factory_ddns.cgi` only when saving and refuses missing factory secrets.
An unknown configured provider is shown as such until the user selects a
supported one, rather than silently selecting None. Saving may reboot the camera.
Request fields follow the factory UI and are covered by offline tests. After
saving, verify the camera response and provider registration before relying on DDNS.

### Mail and FTP settings (2026.11.11)

Mail writes now match the pinned factory `mail.htm`: `tls` (read back as
`mail_tls`) and `mail_inet_ip` are included alongside all sender/receiver fields.
The SMTP authentication checkbox allows a relay without authentication; unchecked
sends empty service credentials. Authenticated SMTP and named FTP accounts still
require a password when saving an active server.

Mail and FTP have a **⌫ Clear settings** button that only edits the form until
**Save**. Saving an empty server also clears that service's other form fields,
credentials and, for mail, sender/recipients. Ports return to 25/21. FTP clearing
also sends periodic `upload_interval=0`, empty `filename` and `numberoffiles=0`.

Alarm actions are separate: clearing a host does not reset `alarm_mail` or
`alarm_upload_interval`. To turn off alarm FTP, set **Motion & alarm → Upload
interval (s)** to 0 and save. Periodic FTP is controlled by the FTP page's
own interval. No alarm fields are changed by saving/clearing mail or FTP.
Requests and local clearing are covered by offline tests. After saving, verify
SMTP delivery or FTP uploads with a working server.

### Hint spacing (2026.11.12)

Hints immediately below action buttons now have a positive top margin, including
the mail/FTP clearing hint.

### Live video after sleep (2026.12.0)

When the page becomes hidden, the stream source is released and pending retries
are cancelled. The LED becomes amber and **Reconnect video** is available.
Returning to the page opens a fresh stream. The browser's `resume` lifecycle
event also reconnects; a local timer checks every five seconds for a gap longer
than twenty seconds to cover sleep without visibility or image-error events.
Normal checks make no camera requests. A long browser/main-thread pause can
also trigger this recovery.

During recovery the LED stays amber and the reconnect button stays visible until
the image reports a successful load. If the connection fails, the existing
bounded retry sequence applies. This behavior is shared by Live & PTZ and the
Image preview. Navigating away, signing out or starting an update removes the
listeners and timers with the view's resource scope. Recovery only reconnects
video; it does not reload the document, discard form edits or resend commands.

Offline tests simulate visibility changes, lifecycle resume, missing image error
events and a wall-clock jump during sleep. After uploading, verify actual device
sleep/wake in the browser: confirm recovery or the reconnect button, then check
navigation and image preview. The LED reflects image connection events, not
continuous verification of every MJPEG frame.

### Hold-to-move PTZ (2026.12.1)

Tap a direction arrow for one bounded step, or hold it with a mouse, pen or touch
to repeat steps. Release to stop sending further steps. An already accepted step
can still finish on the camera. The center button remains a single centering
action; keyboard/assistive clicks retain single-step activation.

Held movement uses the existing `onestep=1` commands, with a 700 ms pause after
each completed request/cycle. Requests never overlap or accumulate. Diagonals
alternate the two axes with the existing 700 ms separation; releasing cancels
any unsent axis as well as future cycles. A short diagonal touch may therefore
move only its first axis. Continuous motor commands are not used.

Pointer capture keeps release events attached to the pressed button. Pointer
cancellation, lost capture, window blur, a hidden/frozen document, navigation,
signing out or an upload cancel the held gesture. Another pointer cannot take
over or release it. A command error ends the gesture without retrying it; a
long request or timer pause also ends repetition rather than resuming a stale
press after sleep. Touch scrolling and long-press menus are suppressed only on
the pad buttons.

Offline tests cover held repetition, short taps, diagonals, release while a
request is pending, cancellation, multiple pointers, slow requests and cleanup.
After uploading, verify tap/hold/release on the touchscreen and mouse, including
release outside the button and changing tabs while holding.

### Manual installation after artifact review

Use Ethernet and stable power, and stop other streams/PTZ activity. In the stock
interface's upgrade page, select the newly built `modern-2.4.10.13-2026.12.1.bin` under **Upgrade Embedded
Web UI** (wording may vary), never the system/device firmware field. Wait for the
write and reboot to finish, then reload and log in. Test video, PTZ, status and
mobile layout before editing settings. The stock CGI security limitations remain.

If only the page is broken and the CGI server still responds, restore the factory
Web UI using its upload endpoint:

```bash
python3 customui/webui_pack.py upload customui/factory-2.4.10.13.bin --host CAMERA_IP --user CAMERA_USER
```

The password is requested interactively. If the CGI server is down, this recovery
method will not work. After an upload timeout, allow the flash write/reboot to
finish and check camera status before retrying.

## Tools

| Path | Role |
| --- | --- |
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
python3 webui_pack.py upload hello.bin --host CAMERA_IP --user CAMERA_USER
# rollback:
python3 webui_pack.py upload factory-2.4.10.13.bin --host CAMERA_IP --user CAMERA_USER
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
- An invalid HTML/JS page is generally recoverable via factory Web UI upload while the CGI server works. Recovery after a failed flash write is not guaranteed.
- We have **no** `.bin` for the prior `2.0.10.15` revision; this is a one-way transition. The factory `2.4.10.13.bin` is now our floor.
- Don't upload during PTZ motion or stream consumption from other clients — the flash write blocks the daemon briefly.
