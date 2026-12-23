#!/bin/bash
set -eu
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python || ! -f "$HOME/.config/kallsup-bridge/config.json" ]]; then
    echo "Bitte zuerst ./setup.sh ausführen." >&2
    exit 1
fi
app="$HOME/Applications/KALLSUP-Bridge.app"
./build-app.sh
codesign --verify --strict "$app"
./build-audio.sh
clang -fobjc-arc -framework Foundation -framework IOBluetooth -Wl,-sectcreate,__TEXT,__info_plist,reconnect.plist reconnect.m -o reconnect
label=local.kallsup.bridge
domain="gui/$(id -u)"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
file="$HOME/Library/LaunchAgents/$label.plist"
.venv/bin/python - "$file" "$label" <<'PY'
import plistlib,sys
from pathlib import Path
root=Path.cwd()
log=str(Path.home()/'Library/Logs/kallsup-bridge.log')
Path(sys.argv[1]).write_bytes(plistlib.dumps(dict(
    Label=sys.argv[2],WorkingDirectory=str(root),
    AssociatedBundleIdentifiers=[sys.argv[2]],
    ProgramArguments=[str(Path.home()/'Applications/KALLSUP-Bridge.app/Contents/MacOS/KALLSUP')],
    RunAtLoad=True,KeepAlive=True,ThrottleInterval=15,
    StandardOutPath=log,StandardErrorPath=log)))
PY
plutil -lint "$file"
if launchctl print "$domain/$label" >/dev/null 2>&1; then
    launchctl bootout "$domain/$label"
    sleep 2
fi
launchctl bootstrap "$domain" "$file"
