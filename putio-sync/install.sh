#!/bin/sh
# Installs the put.io watcher as a background service that starts at login and restarts if it crashes.
set -e
cd "$(dirname "$0")"
D="$HOME/.lantern-putio"; mkdir -p "$D"
cp putio_sync.py "$D/putio_sync.py"; cp ../start-python.sh "$D/start-python.sh"
if [ ! -f "$D/config.json" ]; then
  cat > "$D/config.json" <<JSON
{
  "webdav": "https://webdav.put.io",
  "username": "YOUR_PUTIO_USERNAME",
  "password": "YOUR_PUTIO_PASSWORD",
  "source": "Incoming",
  "dest": "Converted",
  "oauth_token": "YOUR_PUTIO_OAUTH_TOKEN",
  "interval": 300,
  "work_dir": "~/Lantern-Convert",
  "convert_all": false,
  "max_attempts": 3
}
JSON
  chmod 600 "$D/config.json"
  echo "Created $D/config.json - edit it (username/password), then run this script again."; exit 0
fi
if grep -q "YOUR_PUTIO_USERNAME\|YOUR_PUTIO_PASSWORD" "$D/config.json"; then echo "Edit $D/config.json first."; exit 1; fi
P="$HOME/Library/LaunchAgents/io.github.craigjduffy.lantern.putio.plist"; mkdir -p "$HOME/Library/LaunchAgents"
cat > "$P" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
 <key>Label</key><string>io.github.craigjduffy.lantern.putio</string>
 <key>ProgramArguments</key><array><string>/bin/sh</string><string>$D/start-python.sh</string><string>$D/putio_sync.py</string></array>
 <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
 <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
 <key>StandardOutPath</key><string>$D/sync.log</string><key>StandardErrorPath</key><string>$D/sync.log</string>
</dict></plist>
PL
launchctl unload "$P" 2>/dev/null || true
launchctl load "$P"
echo "Running. Watch it with:  tail -f $D/sync.log"
echo "Stop it with:            launchctl unload $P"
