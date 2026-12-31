# Installs "Babylon Calendar" on a Mac: every 10 seconds it tells Babylon what your meetings are called, and writes your projects.
# Babylon puts ADDRESS, KEY and CALENDAR above this and the app's source in it (`services/laptop.py`).
# Uses what macOS has itself, and writes only in your own home folder.
set -u
umask 077

ID=com.babylon.calendar
APP="$HOME/Applications/Babylon Calendar.app"
FILES="$HOME/Library/Application Support/Babylon Calendar"
AGENT="$HOME/Library/LaunchAgents/$ID.plist"
JOB="gui/$(id -u)"

stop() {
  echo "Not installed: $1" >&2
  exit 1
}

main() {
  [ "$(uname)" = Darwin ] || stop "this is not a Mac."
  [ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ] || stop "it needs macOS 14 or newer."
  mkdir -p "$HOME/Applications" "$HOME/Library/LaunchAgents" "$FILES" || stop "a folder can't be made."
  launchctl bootout "$JOB/$ID" 2>/dev/null

  printf '%s' "$CALENDAR" > "$FILES/calendar"
  cat > "$FILES/curl.conf" <<CONF
url = "$ADDRESS"
header = "Authorization: Bearer $KEY"
header = "Content-Type: application/json"
silent
show-error
max-time = 30
CONF

  cat > "$FILES/sync.js" <<'BABYLON_SYNC'
@@SYNC@@
BABYLON_SYNC
  rm -rf "$APP"
  osacompile -l JavaScript -o "$APP" "$FILES/sync.js" 2>/dev/null || stop "the app can't be built."
  local info="$APP/Contents/Info.plist"
  plutil -replace CFBundleIdentifier -string "$ID" "$info"
  plutil -replace LSUIElement -bool true "$info"
  plutil -replace NSCalendarsFullAccessUsageDescription -string \
    "It sends the titles, times and locations of your work meetings to Babylon, and puts your projects in the calendar." "$info"
  plutil -replace NSAppleEventsUsageDescription -string \
    "It presses Refresh Calendars in Apple Calendar, so that it gets changes from Google." "$info"
  codesign --force --sign - "$APP" 2>/dev/null || stop "the app can't be signed."
  for access in Calendar Accessibility AppleEvents; do # what was allowed was for the app as it was
    tccutil reset "$access" "$ID" > /dev/null 2>&1
  done
  echo yes > "$FILES/ask-to-press"
  rm -f "$FILES/refresh.txt"

  cat > "$AGENT" <<XML
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$ID</string>
<key>ProgramArguments</key><array><string>$APP/Contents/MacOS/applet</string></array>
<key>RunAtLoad</key><true/>
<key>StartInterval</key><integer>10</integer>
<key>ThrottleInterval</key><integer>5</integer>
</dict></plist>
XML

  cat > "$FILES/remove.sh" <<'REMOVE'
#!/bin/bash
# Takes Babylon Calendar off this Mac.
ID=com.babylon.calendar
launchctl bootout "gui/$(id -u)/$ID" 2>/dev/null
for access in Calendar Accessibility AppleEvents; do
  tccutil reset "$access" "$ID" > /dev/null 2>&1
done
rm -rf "$HOME/Applications/Babylon Calendar.app" "$HOME/Library/LaunchAgents/$ID.plist"
rm -rf "$HOME/Library/Application Support/Babylon Calendar"
echo "Babylon Calendar is gone from this Mac. Disconnect it in Babylon's settings too."
REMOVE

  rm -f "$FILES/last-run.txt"
  launchctl bootstrap "$JOB" "$AGENT" || stop "macOS refused to run it in the background."
  echo "Installed. Click Allow when macOS asks for access to your calendars..."
  for _ in $(seq 1 330); do
    [ -f "$FILES/last-run.txt" ] && break
    sleep 1
  done
  tail -n +2 "$FILES/last-run.txt" 2>/dev/null || echo "It hasn't run yet: see Babylon's settings in a few minutes."
  echo "macOS now asks for two more things, to press Refresh in Apple Calendar: control of System Events (Allow), and"
  echo "Accessibility (Open System Settings, turn on Babylon Calendar). Without them, press Cmd+R in Apple Calendar yourself."
}

main # (last, so that half a script does nothing)
