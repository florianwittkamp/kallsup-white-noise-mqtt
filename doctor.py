"""Read-only checks. Never open an audio stream or publish an MQTT command."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import uuid


def broker_check(service, cfg):
    mqtt = service.mqtt
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id='diag-' + uuid.uuid4().hex[:16])
    client.username_pw_set(cfg['user'], cfg['password'])
    client.connect_timeout = 5
    if cfg['tls']:
        client.tls_set()
    done = threading.Event()
    passed = False

    def connected(client, userdata, flags, reason, properties):
        if reason.is_failure or client.subscribe(
                [(service.BASE+'/+/set', 0), ('homeassistant/status', 0)])[0]:
            done.set()

    def subscribed(client, userdata, mid, reasons, properties):
        nonlocal passed
        passed = len(reasons) == 2 and not any(r.is_failure for r in reasons)
        done.set()

    client.on_connect = connected
    client.on_subscribe = subscribed
    client.connect(cfg['host'], cfg['port'], 10)
    client.loop_start()
    try:
        return done.wait(8) and passed
    finally:
        client.disconnect()
        client.loop_stop()


def command(*args):
    return subprocess.run(args, capture_output=True, timeout=15).returncode == 0


def main():
    if sys.argv[1:] not in ([], ['--offline']):
        sys.exit('Usage: ./doctor.sh [--offline]')
    failures = []

    def check(label, test, hint):
        try:
            ok = bool(test())
        except Exception:
            ok = False
        print(('OK    ' if ok else 'FAIL  ') + label)
        if not ok:
            failures.append(label)
            print('      ' + hint)
        return ok

    check('Python framework and headers',
          lambda: (Path(sys.base_prefix)/'Python').is_file() and
          (Path(sys.base_prefix)/'include'/('python%d.%d' % sys.version_info[:2])/'Python.h').is_file(),
          'Use a framework build of Python with development headers.')
    check('Command Line Tools', lambda: command('xcrun', '--find', 'clang'),
          'Install the Xcode Command Line Tools.')
    check('Dependencies', lambda: command(sys.executable, '-m', 'pip', 'check'),
          'Install requirements.txt in .venv.')
    try:
        import service
        import player  # Verify the runtime imports without opening a stream.
    except Exception:
        sys.exit('FAIL  Cannot import runtime dependencies. Check .venv and PortAudio.')

    def settings():
        nonlocal cfg
        cfg = json.loads(service.CONFIG.read_text())
        service.configure(cfg)
        return True

    cfg = None
    valid = check('Settings', settings, 'Check config.json or run ./setup.sh.')
    if valid:
        check('Private configuration', lambda: service.CONFIG.stat().st_mode & 0o077 == 0,
              'Restrict config.json permissions to the current user.')
        check('Configured Bluetooth audio output',
              lambda: ctypes.CDLL('./audio.dylib').connected(),
              'Check the native build, pairing, connection and configured Bluetooth address.')
        if '--offline' not in sys.argv:
            check('MQTT authentication and subscription acknowledgements',
                  lambda: broker_check(service, cfg),
                  'Check broker access, TLS, credentials and read permissions for a diagnostic client.')
    app = Path.home()/'Applications/KALLSUP-Bridge.app'
    check('Application signature', lambda: command('codesign', '--verify', '--strict', app),
          'Rebuild with ./install.sh.')
    check('Reconnect helper', lambda: os.access('./reconnect', os.X_OK), 'Run ./install.sh.')
    check('LaunchAgent running from this checkout',
          lambda: agent_running(), 'Check the installed checkout and the LaunchAgent log.')
    return int(bool(failures))


def agent_running():
    result = subprocess.run(['launchctl', 'print', f'gui/{os.getuid()}/local.kallsup.bridge'],
                            capture_output=True, text=True, timeout=5)
    fields = [line.strip() for line in result.stdout.splitlines()]
    return (result.returncode == 0 and 'state = running' in fields and
            f'working directory = {Path.cwd()}' in fields)


if __name__ == '__main__':
    sys.exit(main())
