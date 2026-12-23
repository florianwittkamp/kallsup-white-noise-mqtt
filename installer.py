"""Build and validate first. Replace only generated installation artifacts."""
import fcntl
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time

import service

ROOT = Path.cwd()
HOME = Path.home()
LABEL = 'local.kallsup.bridge'
DOMAIN = f'gui/{os.getuid()}'
JOB = DOMAIN + '/' + LABEL
APP = HOME/'Applications/KALLSUP-Bridge.app'
PLIST = HOME/'Library/LaunchAgents'/(LABEL+'.plist')
LOG = HOME/'Library/Logs/kallsup-bridge.log'


def build(stage):
    app = stage/APP.name
    subprocess.run(['./build-app.sh', app], check=True)
    subprocess.run(['./build-audio.sh', stage/'audio.dylib'], check=True)
    subprocess.run(['clang', '-fobjc-arc', '-framework', 'Foundation', '-framework',
                    'IOBluetooth', '-Wl,-sectcreate,__TEXT,__info_plist,reconnect.plist',
                    'reconnect.m', '-o', stage/'reconnect'], check=True)
    plist = stage/PLIST.name
    plist.write_bytes(plistlib.dumps(dict(
        Label=LABEL, WorkingDirectory=str(ROOT), AssociatedBundleIdentifiers=[LABEL],
        ProgramArguments=[str(APP/'Contents/MacOS/KALLSUP')],
        RunAtLoad=True, KeepAlive=True, ThrottleInterval=15,
        StandardOutPath=str(LOG), StandardErrorPath=str(LOG))))
    subprocess.run(['plutil', '-lint', plist], check=True)
    return [(stage/name, ROOT/name) for name in ('audio.dylib','reconnect')] + [
        (app, APP), (plist, PLIST)]


def job_state():
    result = subprocess.run(['launchctl','print',JOB], capture_output=True, text=True, timeout=5)
    if result.returncode:
        return None
    return 'state = running' in result.stdout


def wait_for(running):
    for _ in range(60):
        if job_state() is running:
            return
        time.sleep(.25)
    raise RuntimeError('Timed out waiting for the LaunchAgent')


def unload():
    subprocess.run(['launchctl','bootout',JOB], check=True, timeout=30)
    wait_for(None)


def load():
    subprocess.run(['launchctl','bootstrap',DOMAIN,PLIST], check=True, timeout=30)
    wait_for(True)
    time.sleep(2)
    if not job_state():
        raise RuntimeError('LaunchAgent exited during startup')


def activate(files, stage):
    loaded = job_state() is not None
    if loaded and not PLIST.is_file():
        raise RuntimeError('Cannot restore an existing job without its plist')
    if loaded:
        unload()
    replaced = []
    try:
        for new, target in files:
            backup = stage/('old-'+target.name)
            if target.exists():
                shutil.move(target, backup)
            replaced.append((target, backup))
            shutil.move(new, target)
        load()
    except BaseException:
        print('Activation failed. Restoring previous artifacts.', file=sys.stderr)
        if job_state() is not None:
            unload()
        for target, backup in reversed(replaced):
            if target.exists():
                shutil.move(target, stage/('failed-'+target.name))
            if backup.exists():
                shutil.move(backup, target)
        if loaded:
            load()
        raise


def main():
    if sys.argv[1:] not in ([], ['--build-only']):
        sys.exit('Usage: ./install.sh [--build-only]')
    os.umask(0o077)
    if not (Path(sys.base_prefix)/'Python').is_file():
        sys.exit('A Python framework build is required. See README.md.')
    subprocess.run([sys.executable,'-m','pip','check'], check=True)
    subprocess.run([sys.executable,'-c','import player, service'], check=True)
    if '--build-only' in sys.argv:
        with tempfile.TemporaryDirectory() as tmp:
            build(Path(tmp))
        return
    if not service.CONFIG.is_file():
        sys.exit('Run ./setup.sh first.')
    try:
        service.validate(json.loads(service.CONFIG.read_text()))
    except (ValueError, KeyError, TypeError, AttributeError):
        sys.exit('Invalid configuration. Check your settings before installation.')
    for directory in (APP.parent, PLIST.parent, LOG.parent):
        directory.mkdir(parents=True, exist_ok=True)
    with (service.CONFIG.parent/'install.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stage = Path(tempfile.mkdtemp(prefix='.kallsup-', dir=APP.parent))
        try:
            activate(build(stage), stage)
        except BaseException:
            if any(stage.glob('old-*')):
                print(f'Backup retained for manual recovery in {stage}', file=sys.stderr)
            else:
                shutil.rmtree(stage)
            raise
        shutil.rmtree(stage)
        print('Installed. Run ./doctor.sh to check connectivity.')


if __name__ == '__main__':
    main()
