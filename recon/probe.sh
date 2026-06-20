#!/usr/bin/env bash
# probe.sh — Map the FI8910W CGI surface.
#
# Usage:  CAM=192.168.1.88 USER=admin PASS=secret ./probe.sh > ../docs/cgi-responses.txt
#
# FI8910W uses *query-string auth* (?user=X&pwd=Y), NOT HTTP Basic.

set -u
CAM="${CAM:-192.168.1.88}"
USER="${USER:-admin}"
PASS="${PASS:?set PASS=... in env}"

A="user=$USER&pwd=$PASS"

probe() {
  local label="$1"; shift
  echo "===== $label ====="
  local url="$1"; shift
  if [[ "$url" == *\?* ]]; then url="$url&$A"; else url="$url?$A"; fi
  echo "+ GET $url" | sed "s/pwd=[^&]*/pwd=REDACTED/"
  curl -sS --max-time 5 "$url" "$@" 2>&1 || echo "[curl exit $?]"
  echo
}

# --- basic info ---
probe "get_status"             "http://$CAM/get_status.cgi"
probe "get_params"             "http://$CAM/get_params.cgi"
probe "get_camera_params"      "http://$CAM/get_camera_params.cgi"
probe "get_misc"               "http://$CAM/get_misc.cgi"
probe "get_factory_param"      "http://$CAM/get_factory_param.cgi"
probe "get_ptz_idle_state"     "http://$CAM/get_ptz_idle_state.cgi"

# --- users (caution: echoes credentials) ---
probe "check_user"             "http://$CAM/check_user.cgi"
# Intentionally NOT probing /get_users.cgi by default; uncomment if needed
# probe "get_users (all pw!)"  "http://$CAM/get_users.cgi"

# --- network / wifi (read-only; do NOT trigger a scan that disrupts the link) ---
probe "get_wifi_scan_result"   "http://$CAM/get_wifi_scan_result.cgi"

# --- log ---
probe "get_log"                "http://$CAM/get_log.cgi"

# --- snapshot / stream (HEAD only — peek at content-type/length) ---
probe "snapshot HEAD"          "http://$CAM/snapshot.cgi" -I
probe "videostream HEAD"       "http://$CAM/videostream.cgi" -I
probe "videostream.asf HEAD"   "http://$CAM/videostream.asf" -I

# --- DDNS / UPnP / Mail / FTP / alarm ---
probe "get_ddns_settings"      "http://$CAM/get_ddns_settings.cgi"
probe "get_upnp_settings"      "http://$CAM/get_upnp_settings.cgi"
probe "get_mail_settings"      "http://$CAM/get_mail_settings.cgi"
probe "get_ftp_config"         "http://$CAM/get_ftp_config.cgi"
probe "get_alarm_config"       "http://$CAM/get_alarm_config.cgi"
probe "get_record_path"        "http://$CAM/get_record_path.cgi"

echo "===== DONE ====="
