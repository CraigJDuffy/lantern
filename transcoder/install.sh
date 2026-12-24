#!/bin/sh
# Installs the Lantern helper as a background service: starts at login, restarts if it crashes. Run it again after changing server.py or faces.swift.
set -e
cd "$(dirname "$0")"
D="$HOME/.lantern-helper"; mkdir -p "$D"
cp server.py "$D/server.py"; cp ../start-python.sh "$D/start-python.sh"
# finds faces, for the names of the actors in a scene; needs Apple's command line tools once (xcode-select --install)
if xcode-select -p >/dev/null 2>&1 && swiftc -O faces.swift -o "$D/lantern-faces.new" 2>/dev/null; then mv "$D/lantern-faces.new" "$D/lantern-faces"
else echo "Note: Lantern can't name the actors in a scene, because Apple's command line tools are missing or this macOS is too old."; fi
command -v ffmpeg >/dev/null || [ -x /opt/homebrew/bin/ffmpeg ] || [ -x /usr/local/bin/ffmpeg ] || { echo "ffmpeg is missing: brew install ffmpeg"; exit 1; }
command -v fpcalc >/dev/null || echo "Note: install chromaprint (brew install chromaprint) to enable automatic Skip intro detection."
P="$HOME/Library/LaunchAgents/io.github.craigjduffy.lantern.helper.plist"; mkdir -p "$HOME/Library/LaunchAgents"
cat > "$P" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
 <key>Label</key><string>io.github.craigjduffy.lantern.helper</string>
 <key>ProgramArguments</key><array><string>/bin/sh</string><string>$D/start-python.sh</string><string>$D/server.py</string><string>8765</string></array>
 <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
 <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
 <key>StandardOutPath</key><string>$D/helper.log</string><key>StandardErrorPath</key><string>$D/helper.log</string>
</dict></plist>
PL
launchctl unload "$P" 2>/dev/null || true
launchctl load "$P"
i=0; while [ $i -lt 20 ]; do curl -s -m 2 http://127.0.0.1:8765/ >/dev/null && break; i=$((i+1)); sleep 0.5; done
if [ $i -lt 20 ]; then echo "Helper running on port 8765: $(tail -1 "$D/helper.log")"; else echo "The helper does not answer. See $D/helper.log"; exit 1; fi
echo "Log: $D/helper.log   Stop: launchctl unload $P"
