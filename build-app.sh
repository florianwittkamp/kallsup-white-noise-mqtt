#!/bin/bash
set -eu
cd "$(dirname "$0")"
app="$HOME/Applications/KALLSUP-Bridge.app"
mkdir -p "$app/Contents/MacOS"
.venv/bin/python - "$app" <<'PY'
from pathlib import Path
import plistlib,sys
info=dict(CFBundleName='KALLSUP',CFBundleDisplayName='KALLSUP',
          CFBundleExecutable='KALLSUP',CFBundleIdentifier='local.kallsup.bridge',
          CFBundlePackageType='APPL',CFBundleVersion='1',LSUIElement=True,
          NSBluetoothAlwaysUsageDescription="KALLSUP liest den Akkustand des Lautsprechers und stellt auf Wunsch die Bluetooth-Verbindung wieder her.",
          NSLocalNetworkUsageDescription='KALLSUP verbindet sich mit dem MQTT-Broker von Home Assistant für die Steuerung des Lautsprechers.')
(Path(sys.argv[1])/'Contents/Info.plist').write_bytes(plistlib.dumps(info))
PY
base=$(.venv/bin/python -c 'import sys; print(sys.base_prefix)')
version=$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_python_version())')
clang -DPROJECT="\"$PWD\"" -I"$base/include/python$version" launcher.c "$base/Python" -o "$app/Contents/MacOS/KALLSUP"
codesign --force --sign - "$app"
codesign --verify --strict --verbose "$app"
