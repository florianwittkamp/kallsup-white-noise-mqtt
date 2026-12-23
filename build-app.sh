#!/bin/bash
set -eu
cd "$(dirname "$0")"
app=${1:-"$HOME/Applications/KALLSUP-Bridge.app"}
mkdir -p "$app/Contents/MacOS"
.venv/bin/python - "$app" <<'PY'
from pathlib import Path
import plistlib,sys
info=dict(CFBundleName='KALLSUP',CFBundleDisplayName='KALLSUP',
          CFBundleExecutable='KALLSUP',CFBundleIdentifier='local.kallsup.bridge',
          CFBundlePackageType='APPL',CFBundleVersion='1',LSUIElement=True,
          NSBluetoothAlwaysUsageDescription="KALLSUP reads the battery level and reconnects your Bluetooth speaker when requested.",
          NSLocalNetworkUsageDescription='KALLSUP connects to your MQTT broker so Home Assistant can control the speaker.')
(Path(sys.argv[1])/'Contents/Info.plist').write_bytes(plistlib.dumps(info))
PY
base=$(.venv/bin/python -c 'import sys; print(sys.base_prefix)')
version=$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_python_version())')
clang -DPROJECT="\"$PWD\"" -I"$base/include/python$version" launcher.c "$base/Python" -o "$app/Contents/MacOS/KALLSUP"
codesign --force --sign - "$app"
codesign --verify --strict --verbose "$app"
