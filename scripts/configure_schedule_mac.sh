#!/bin/bash
# Install, inspect or remove the macOS schedule (LaunchAgents of the signed-in user).
# Usage: configure_schedule_mac.sh install|status|uninstall
#   startup: at login and daily 09:00     evening: daily 21:00  (the Mac's local time)
# A time missed while asleep runs on wake; one missed while off runs at next login.
set -eu
root="$(cd "$(dirname "$0")/.." && pwd)"
agents="$HOME/Library/LaunchAgents"
domain="gui/$(id -u)"

write_plist() { # trigger hour run-at-load
    cat > "$agents/com.chuyenhay.tonghoptin.$1.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.chuyenhay.tonghoptin.$1</string>
  <key>ProgramArguments</key><array>
    <string>/bin/bash</string><string>$root/scripts/run_scheduled_mac.sh</string><string>$1</string>
  </array>
  <key>WorkingDirectory</key><string>$root</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>$2</integer><key>Minute</key><integer>0</integer></dict>
  <key>RunAtLoad</key><$3/>
  <key>ProcessType</key><string>Standard</string>
</dict></plist>
PLIST
    plutil -lint -s "$agents/com.chuyenhay.tonghoptin.$1.plist"
}

case "${1:-status}" in
install)
    mkdir -p "$agents"
    write_plist startup 9 true
    write_plist evening 21 false
    for t in startup evening; do
        launchctl bootout "$domain/com.chuyenhay.tonghoptin.$t" 2>/dev/null || true
        launchctl bootstrap "$domain" "$agents/com.chuyenhay.tonghoptin.$t.plist"
    done ;;
uninstall)
    for t in startup evening; do
        launchctl bootout "$domain/com.chuyenhay.tonghoptin.$t" 2>/dev/null || true
        rm -f "$agents/com.chuyenhay.tonghoptin.$t.plist"
    done ;;
status) ;;
*) echo "usage: $0 install|status|uninstall"; exit 2 ;;
esac
for t in startup evening; do
    echo "com.chuyenhay.tonghoptin.$t"
    launchctl print "$domain/com.chuyenhay.tonghoptin.$t" 2>/dev/null \
        | grep -E '^\s+(state|runs|last exit code|"Hour"|"Minute")' || echo "  not installed"
done
