import ipaddress
import ctypes
import struct
import logging
from logging.handlers import RotatingFileHandler
import re
import pty
import time
import getpass
import json
import os
from pathlib import Path
import queue
import select
import signal
import subprocess
import sys
import tempfile
import threading
import paho.mqtt.client as mqtt

CONFIG = Path.home()/'.config/kallsup-bridge/config.json'
DEVICE = 'speaker'
DISCOVERY_ID = 'kallsup_' + DEVICE
CLIENT_ID = 'kallsup-' + DEVICE
SPEAKER = 'KALLSUP'
BASE = 'kallsup/' + DEVICE
BUTTON_VOLUME = '20'
BUTTON_SOUND = 'Pink noise'
START_VOLUME = '15'
MAX_VOLUME = 100
PLAYBACK_STATES = ('idle', 'playing', 'disconnected', 'reconnecting', 'recovering', 'error')
STATUS = BASE+'/availability'
SOUNDS = {'White noise':'white','Pink noise':'pink','Brown noise':'brown',
          'Rain':'rain','Airplane cabin':'cabin','Ocean waves':'waves'}
FIELDS = {
    'power': ('switch','Playback', {}),
    'sound': ('select','Noise', {}),
    'volume': ('number','Volume',dict(min=0,max=100,step=1,mode='slider',unit_of_measurement='%')),
    'max_volume': ('number','Maximum volume',dict(min=1,max=100,step=1,mode='box',
                        entity_category='config',unit_of_measurement='%'))
}

def is_button(line, address):
    try:
        record = json.loads(line)
    except ValueError:
        return False
    return (isinstance(record, dict) and record.get('category') == 'Server.Remote'
            and record.get('eventMessage') in {
                f'Received AVRCP {cmd} command from device {address}'
                for cmd in ('Play','Pause','PlayPause')})

# macOS reports A2DP transport counters per connection, not per app.
RADIO_FIELDS = (
    ('rssi', 'Bluetooth signal strength', 'dBm'),
    ('a2dp_retx', 'Mac A2DP retransmissions', '%'),
    ('a2dp_flush', 'Mac A2DP TxFlush packets', 'packets'),
)
LINK = re.compile(
    r'A2DP LinkQualityReport: Handle =\s*(\d+) ReTx =\s*[\d.]+%\s*'
    r'\(\s*(\d+)\s*/\s*(\d+)\).*?RSSI =\s*(-?\d+),.*?'
    r'\bTxFlush pkts =\s*(\d+),')


class RadioWindow:
    def __init__(self):
        self.samples = []

    def add(self, line, now):
        try:
            record = json.loads(line)
        except ValueError:
            return
        if not isinstance(record, dict) or record.get('category') != 'Server.Audio':
            return
        match = LINK.match(str(record.get('eventMessage')))
        if match:
            handle, retries, total, signal_dbm, flushed = map(int, match.groups())
            if 0 <= retries <= total and total and -127 <= signal_dbm < 0:
                self.samples.append((now, handle, retries, total, signal_dbm, flushed))
        self.samples = [row for row in self.samples if now-row[0] < 10]

    def values(self):
        if len(self.samples) < 3 or len({row[1] for row in self.samples}) != 1:
            return None
        _, _, retries, total, levels, flushed = zip(*self.samples)
        return (round(sum(levels)/len(levels), 1),
                round(100*sum(retries)/sum(total), 1), sum(flushed))


def listen(events, done, address):
    if not re.fullmatch(r'(?:[A-F0-9]{2}:){5}[A-F0-9]{2}',address):
        print('Invalid speaker address. Button monitoring disabled.')
        return
    predicate = ('process == "bluetoothd" AND category == "Server.Remote" AND '
                 'eventMessage BEGINSWITH "Received AVRCP " AND '
                 f'eventMessage ENDSWITH "{address}"')
    predicate = (f'({predicate}) OR (process == "bluetoothd" AND category == "Server.Audio" '
                 'AND eventMessage BEGINSWITH "A2DP LinkQualityReport:")')
    last = -10
    while not done.is_set():
        # Terminal output keeps log stream line-buffered. Never replay history.
        master, slave = pty.openpty()
        try:
            with subprocess.Popen(['/usr/bin/log','stream','--style','ndjson',
                                   '--predicate',predicate], stdout=slave) as proc:
                os.close(slave)
                slave = -1
                try:
                    radio = RadioWindow()
                    next_report = time.monotonic()+10
                    pending = b''
                    while not done.is_set() and proc.poll() is None:
                        if not select.select([master],[],[],.5)[0]:
                            continue
                        chunk = os.read(master,65536)
                        if not chunk:
                            break
                        lines = (pending+chunk).split(b'\n')
                        pending = lines.pop()
                        for line in lines:
                            now = time.monotonic()
                            if b'A2DP LinkQualityReport:' in line:
                                radio.add(line, now)
                                if now >= next_report:
                                    next_report = now+10
                                    try:
                                        events.put_nowait(('radio', (now, radio.values())))
                                    except queue.Full:
                                        pass
                                continue
                            if is_button(line,address) and now-last > .45:
                                last = now
                                events.put(('button',now),timeout=.5)
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
        except (OSError, queue.Full) as exc:
            print('KALLSUP button monitor:',exc)
        finally:
            os.close(master)
            if slave >= 0:
                os.close(slave)
        if not done.is_set():
            print('Restarting the KALLSUP button monitor')
            done.wait(5)

DEFAULT_LABELS = tuple(SOUNDS)
SOUND_FILES = tuple(SOUNDS.values())

def sound_map(cfg):
    labels = cfg.get('sound_labels', DEFAULT_LABELS)
    if isinstance(labels, (list, tuple)) and len(labels) == 3:
        labels = tuple(labels) + DEFAULT_LABELS[3:]
    if (not isinstance(labels, (list, tuple)) or len(labels) != len(DEFAULT_LABELS) or
            not all(isinstance(x, str) and x.strip() and len(x.encode()) <= 64 for x in labels)
            or len(set(labels)) != len(DEFAULT_LABELS)):
        raise ValueError('Provide distinct MQTT sound labels of up to 64 bytes each')
    return dict(zip(labels, SOUND_FILES))

def validate(cfg):
    host = cfg['host']
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.rstrip('.').split('.')
        if (len(host) > 253 or re.fullmatch(r'[0-9.]+', host) or
                not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                        for label in labels)):
            raise ValueError('Enter an IP address or DNS name without a scheme or port')
    if type(cfg['port']) is not int or not 1 <= cfg['port'] <= 65535 or type(cfg['tls']) is not bool:
        raise ValueError('Invalid port or TLS mode')
    if not cfg['user'] or not cfg['password'] or not cfg['speaker']:
        raise ValueError('Username, password and speaker name are required')
    if not re.fullmatch(r'(?:[A-F0-9]{2}:){5}[A-F0-9]{2}',cfg['address']):
        raise ValueError('Enter a Bluetooth address with six hexadecimal pairs')
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,39}',cfg['device']):
        raise ValueError('Use 1 to 40 lowercase letters, digits, hyphens or underscores. Start with a letter or digit.')
    limit = cfg.get('max_volume', 100)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Maximum volume must be an integer from 1 to 100')
    if cfg['button_sound'] not in sound_map(cfg) or not all(
            type(cfg[key]) is int and 0 <= cfg[key] <= 100 for key in ('button_volume','start_volume')):
        raise ValueError('Invalid noise type or volume')
    for key, pattern in [('topic_base',r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*'),
                         ('discovery_id',r'[a-zA-Z0-9_-]+'), ('client_id',r'[a-zA-Z0-9_-]+')]:
        if key in cfg and not re.fullmatch(pattern, cfg[key]):
            raise ValueError(f'Invalid MQTT setting: {key}')
    return cfg

def configure(cfg):
    global SOUNDS, MAX_VOLUME
    global DISCOVERY_ID, CLIENT_ID, DEVICE, SPEAKER, BASE, STATUS, BUTTON_SOUND, BUTTON_VOLUME, START_VOLUME
    validate(cfg)
    SOUNDS = sound_map(cfg)
    DEVICE, SPEAKER = cfg['device'], cfg['speaker']
    BASE = cfg.get('topic_base', 'kallsup/' + DEVICE)
    DISCOVERY_ID = cfg.get('discovery_id', 'kallsup_' + DEVICE)
    CLIENT_ID = cfg.get('client_id', 'kallsup-' + DEVICE)
    STATUS = BASE + '/availability'
    BUTTON_SOUND = cfg['button_sound']
    MAX_VOLUME = cfg.get('max_volume', 100)
    BUTTON_VOLUME = str(cfg['button_volume'])
    START_VOLUME = str(min(MAX_VOLUME, cfg['start_volume']))
    os.environ['KALLSUP_ADDRESS'] = cfg['address']
    os.environ['KALLSUP_NAME'] = SPEAKER

def bluetooth_devices():
    try:
        result = subprocess.run(['/usr/sbin/system_profiler', 'SPBluetoothDataType', '-json'],
                                capture_output=True, check=True, timeout=15)
        groups = json.loads(result.stdout)['SPBluetoothDataType']
        devices = {}
        for key in ('device_connected', 'device_not_connected'):
            for group in groups:
                for record in group.get(key, []):
                    for name, info in record.items():
                        address = info.get('device_address', '').upper().replace('-', ':')
                        if name.strip() and re.fullmatch(r'(?:[A-F0-9]{2}:){5}[A-F0-9]{2}', address):
                            devices.setdefault(address, (name, address, key == 'device_connected'))
        return list(devices.values())
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return []


def choose_speaker(ask):
    devices = bluetooth_devices()
    if devices:
        print('Select your speaker from known Bluetooth devices (not all support audio).')
        for index, (name, address, connected) in enumerate(devices, 1):
            status = 'connected' if connected else 'disconnected'
            print(f'{index}. {name!r} ({address[-5:]}, {status})')
        choice = int(ask('Device number, or 0 for manual entry', '0'))
        if not 0 <= choice <= len(devices):
            raise ValueError('Invalid device number')
        if choice:
            return devices[choice-1][:2]
    else:
        print('Bluetooth inventory unavailable. Enter the speaker manually.')
    return (ask('Bluetooth name as shown in macOS', 'KALLSUP'),
            ask('Bluetooth address (AA:BB:CC:DD:EE:FF)').upper().replace('-', ':'))


def setup():
    def ask(prompt, default=''):
        suffix = f' [{default}]' if default else ''
        return input(prompt+suffix+': ').strip() or default

    if CONFIG.exists() and ask('Replace existing settings? (yes/no)','no') != 'yes':
        return
    try:
        host = ask('MQTT broker (IP address or hostname)')
        mode = ask('Use TLS? (yes/no)','yes').lower()
        if mode not in ('yes','no'):
            raise ValueError('Enter yes or no')
        tls = mode == 'yes'
        if not tls:
            print('Warning: credentials and commands will travel over an unencrypted connection.')
        port = int(ask('MQTT port','8883' if tls else '1883'))
        user = ask('MQTT username')
        password = getpass.getpass('MQTT password: ')
        speaker, address = choose_speaker(ask)
        device = ask('Stable MQTT device ID','speaker')
        previous = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
        limit = int(ask('Maximum software volume (%)', str(previous.get('max_volume', 100))))
        start_volume = int(ask('Startup volume (%)', str(min(15, limit))))
        options = DEFAULT_LABELS
        choice = ask('Button sound: 1 white, 2 pink, 3 brown, 4 rain, 5 airplane cabin, 6 ocean waves','2')
        if choice not in ('1','2','3','4','5','6'):
            raise ValueError('Choose 1 through 6')
        button_volume = int(ask('Button volume (%)', str(min(20, limit))))
        config = validate(dict(host=host,port=port,tls=tls,user=user,password=password,
                               speaker=speaker,address=address,device=device,
                               start_volume=start_volume,button_sound=options[int(choice)-1],
                               button_volume=button_volume, max_volume=limit))
    except ValueError as exc:
        sys.exit(f'Settings unchanged: {exc}')
    if CONFIG.exists():
        if previous.get('device') == device:
            for field in ('topic_base','discovery_id','client_id'):
                if field in previous:
                    config[field] = previous[field]
            if 'sound_labels' in previous:
                config['sound_labels'] = previous['sound_labels']
                config['button_sound'] = list(sound_map(config))[int(choice)-1]
            validate(config)
    CONFIG.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    save_settings(config)
    print('Settings saved. Run ./install.sh to activate them.')


def save_settings(config):
    with tempfile.NamedTemporaryFile('w', dir=CONFIG.parent, delete=False) as f:
        try:
            json.dump(validate(config), f)
            f.close()
            os.replace(f.name, CONFIG)
        finally:
            Path(f.name).unlink(missing_ok=True)


def reconnect(address, audio, done):
    try:
        if audio.connected():
            print('KALLSUP: already connected')
            return
        subprocess.run(['./reconnect', address], check=True, timeout=15)
        for _ in range(10):
            if done.wait(1):
                return
            if audio.connected():
                print('KALLSUP: audio output reconnected')
                return
        print('KALLSUP: Bluetooth audio output still unavailable')
    except (OSError, subprocess.SubprocessError) as exc:
        print('KALLSUP: connection attempt failed:', type(exc).__name__)

def log_handler(path, limit=1024*1024):
    handler = RotatingFileHandler(path, maxBytes=limit, backupCount=5, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
    return handler

def start_logging():
    # Capture both service streams and inherited errors from child processes.
    handler = log_handler(Path.home()/'Library/Logs/kallsup-bridge.log')
    logger = logging.Logger('kallsup')
    logger.addHandler(handler)
    logging.raiseExceptions = False
    reader, writer = os.pipe()
    def drain():
        with os.fdopen(reader, encoding='utf-8', errors='replace') as source:
            for line in iter(lambda: source.readline(16384), ''):
                logger.info('%s', line.rstrip())
    threading.Thread(target=drain, daemon=True).start()
    os.dup2(writer, 1)
    os.dup2(writer, 2)
    os.close(writer)
    print('KALLSUP service started',flush=True)

def read_battery(address):
    try:
        level = int(subprocess.check_output(['./reconnect', address, '--battery'], timeout=5))
        return level if 1 <= level <= 100 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None

class OnlinePublisher:
    """Never queue stale retained states during a broker outage."""
    def __init__(self, client):
        self.client = client

    def publish(self, *args):
        if self.client.is_connected():
            self.client.publish(*args)

class Controller:
    def __init__(self, client):
        self.client = client
        self.proc = None
        self.pending = None
        self.volume_wait = None
        self.volume_seq = 0
        self.exit_seen = None
        self.connected = False
        self.failed = False
        self.reconnecting = False
        self.last_status = None
        self.playing_since = None
        self.battery = None
        self.limit = MAX_VOLUME
        self.state = dict(power='OFF',sound=next(iter(SOUNDS)),volume=START_VOLUME)

    def playback_status(self):
        if self.pending:
            return 'recovering'
        if not self.connected:
            return 'reconnecting' if self.reconnecting else 'disconnected'
        if self.failed or self.exit_seen is not None:
            return 'error'
        return 'playing' if self.proc else 'idle'

    def publish_status(self, force=False):
        status = self.playback_status()
        if status != self.last_status:
            self.playing_since = time.monotonic() if status == 'playing' else None
        if force or status != self.last_status:
            self.client.publish(BASE+'/playback_status/state', status, 1, True)
            self.last_status = status

    def publish(self):
        self.publish_status()
        for key,value in self.state.items():
            if key == 'volume' and self.volume_wait:
                continue
            self.client.publish(f'{BASE}/{key}/state',value,1,True)

    def update_connection(self, connected, force=False):
        if not force and connected == self.connected:
            return
        if not connected:
            self.battery = None
        self.connected = connected
        if not connected and self.proc:
            self.interrupted()
        self.publish_status()
        self.client.publish(BASE+'/bluetooth/state','ON' if connected else 'OFF',1,True)

    def publish_radio(self, timestamp, values):
        if (self.playing_since is None or timestamp-self.playing_since < 10
                or time.monotonic()-timestamp > 3 or not values):
            return
        for (key, _, _), value in zip(RADIO_FIELDS, values):
            topic = 'a2dp_rssi' if key == 'rssi' else key
            self.client.publish(f'{BASE}/{topic}/state', str(value), 0, False)

    def publish_battery(self):
        if self.connected and self.battery is not None:
            self.client.publish(BASE+'/battery/state',str(self.battery),1,True)
        available = self.connected and self.battery is not None
        self.client.publish(BASE+'/battery/availability','online' if available else 'offline',1,True)

    def discover_control(self, key):
        domain, name, extra = FIELDS[key]
        if key == 'volume':
            extra = dict(extra, max=self.limit)
        if key == 'sound':
            extra = {'options':list(SOUNDS)}
        cfg = dict(name=name,unique_id=f'{DISCOVERY_ID}_'+key,
                   device=dict(identifiers=[DISCOVERY_ID],name=SPEAKER),
                   availability_topic=STATUS,command_topic=f'{BASE}/{key}/set',
                   state_topic=f'{BASE}/{key}/state',**extra)
        self.client.publish(f'homeassistant/{domain}/{DISCOVERY_ID}/{key}/config',json.dumps(cfg),1,True)

    def publish_limit(self):
        self.client.publish(BASE+'/max_volume/state', str(self.limit), 1, True)

    def discover(self):
        for key in FIELDS:
            self.discover_control(key)
        self.publish_limit()
        cfg = dict(device=dict(identifiers=[DISCOVERY_ID], name=SPEAKER))
        playback = dict(name='Playback status', unique_id=f'{DISCOVERY_ID}_playback_status',
                        device=cfg['device'], device_class='enum', options=PLAYBACK_STATES,
                        availability_topic=STATUS, state_topic=BASE+'/playback_status/state')
        self.client.publish(f'homeassistant/sensor/{DISCOVERY_ID}/playback_status/config',
                            json.dumps(playback), 1, True)
        self.publish_status(force=True)
        sensor = dict(name='Bluetooth',unique_id=f'{DISCOVERY_ID}_bluetooth',
                      device=cfg['device'],device_class='connectivity',
                      availability_topic=STATUS,state_topic=BASE+'/bluetooth/state')
        self.client.publish(f'homeassistant/binary_sensor/{DISCOVERY_ID}/bluetooth/config',
                            json.dumps(sensor),1,True)
        battery = dict(name='Battery level', unique_id=f'{DISCOVERY_ID}_battery',
                       device=cfg['device'], device_class='battery', state_class='measurement',
                       unit_of_measurement='%', state_topic=BASE+'/battery/state',
                       availability_mode='all', availability=[dict(topic=STATUS),
                           dict(topic=BASE+'/battery/availability')])
        self.client.publish(f'homeassistant/sensor/{DISCOVERY_ID}/battery/config',
                            json.dumps(battery),1,True)
        self.publish_battery()
        # Retire the duplicate Discovery entry. Keep the original RSSI entity ID.
        self.client.publish(f'homeassistant/sensor/{DISCOVERY_ID}/a2dp_rssi/config','',1,True)
        for key, name, unit in RADIO_FIELDS:
            radio = dict(name=name, unique_id=f'{DISCOVERY_ID}_{key}', device=cfg['device'],
                         entity_category='diagnostic', state_class='measurement',
                         unit_of_measurement=unit, enabled_by_default=(key == 'rssi'),
                         state_topic=f"{BASE}/{'a2dp_rssi' if key == 'rssi' else key}/state",
                         expire_after=25, availability_mode='all',
                         availability=[dict(topic=STATUS), dict(topic=BASE+'/playback_status/state',
                             payload_available='playing', payload_not_available='offline',
                             value_template="{{ 'playing' if value == 'playing' else 'offline' }}")])
            if key == 'rssi':
                radio['device_class'] = 'signal_strength'
            self.client.publish(f'homeassistant/sensor/{DISCOVERY_ID}/{key}/config',
                                json.dumps(radio), 1, True)
        button = dict(name='Reconnect', unique_id=f'{DISCOVERY_ID}_reconnect',
                      device=cfg['device'], icon='mdi:bluetooth-connect',
                      availability_topic=STATUS, command_topic=BASE+'/reconnect/set',
                      payload_press='PRESS', retain=False)
        self.client.publish(f'homeassistant/button/{DISCOVERY_ID}/reconnect/config',
                            json.dumps(button),1,True)
        self.update_connection(self.connected, force=True)
        self.publish()
        self.client.publish(STATUS,'online',1,True)

    def interrupted(self):
        now = time.monotonic()
        self.stop()
        self.pending = (now + 900, time.time() + 900)
        self.next_retry = now + 5
        self.retry_delays = iter((15, 30, 60))
        self.next_start = now
        # Keep the switch cancellable on both dashboards during recovery.
        self.state['power'] = 'ON'
        self.publish()
        print('Bluetooth disconnected. Waiting up to 15 minutes to resume playback.')

    def recover(self, worker_idle):
        if not self.pending:
            return False
        now = time.monotonic()
        if now >= self.pending[0] or time.time() >= self.pending[1]:
            self.stop()
            self.publish()
            print('Playback recovery window expired')
        elif self.connected and now >= self.next_start:
            deadline = self.pending
            self.start(fade=True)
            if not self.proc:
                self.pending = deadline
                self.state['power'] = 'ON'
                self.next_start = now + 5
            else:
                print('KALLSUP: playback resumed')
            self.publish()
        elif not self.connected and worker_idle and now >= self.next_retry:
            self.next_retry = now + next(self.retry_delays, 300)
            return True
        return False

    def check_volume(self):
        if not self.proc or not self.volume_wait:
            return
        if select.select([self.proc.stdout],[],[],0)[0]:
            data = os.read(self.proc.stdout.fileno(),9*256)
            if data.endswith(struct.pack('!QB', self.volume_seq, int(self.state['volume']))):
                self.volume_wait = None
                self.publish()
                return
        if time.monotonic() >= self.volume_wait:
            print('No volume acknowledgement. Playback stopped.')
            self.stop(failed=True)
            self.publish()

    def check_process(self, audio):
        if self.proc and self.proc.poll() is not None:
            # CoreAudio can remove the output just after the player exits.
            if not audio.connected():
                self.update_connection(False)
            elif self.exit_seen is None:
                self.exit_seen = time.monotonic()
            elif time.monotonic() - self.exit_seen >= 4:
                self.stop(failed=True)
                self.publish()

    def stop(self, failed=False):
        self.failed = failed
        self.pending = None
        self.volume_wait = None
        self.volume_seq = 0
        self.exit_seen = None
        if self.proc:
            try:
                self.proc.stdin.close()
            except BrokenPipeError:
                pass
            try:
                self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdout.close()
            self.proc = None
        self.state['power']='OFF'

    def start(self, fade=False):
        self.stop()
        p = self.proc = subprocess.Popen([sys.executable,'player.py',SOUNDS[self.state['sound']],
                                          self.state['volume'], '5' if fade else '0'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
        if select.select([p.stdout],[],[],5)[0] and p.stdout.read(9)==struct.pack('!QB',0,int(self.state['volume'])):
            self.state['power']='ON'
        else:
            self.stop(failed=True)

    def button(self):
        if self.proc or self.pending:
            self.stop()
        elif self.connected:
            self.state.update(sound=BUTTON_SOUND, volume=str(min(int(BUTTON_VOLUME), self.limit)))
            self.start()
        self.publish()
        print('KALLSUP button:', self.state['power'])

    def command(self,key,value):
        if key=='power' and value=='OFF':
            self.stop()
        elif key=='power' and value=='ON' and self.connected and not self.proc and not self.pending:
            self.start()
        elif key=='sound' and value in SOUNDS and value!=self.state[key]:
            self.state[key]=value
            if self.proc:
                self.start()
        elif key == 'max_volume':
            try:
                requested = float(value)
                if not (1 <= requested <= 100 and requested.is_integer()):
                    return
                limit = int(requested)
                if limit != self.limit:
                    settings = json.loads(CONFIG.read_text())
                    settings['max_volume'] = limit
                    save_settings(settings)
                    self.limit = limit
                    if int(self.state['volume']) > limit:
                        self.command('volume', str(limit))
                    self.discover_control('volume')
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                print('Cannot update maximum volume. Check settings and permissions.')
            finally:
                self.publish_limit()
            return
        elif key=='volume':
            try:
                level=float(value)
            except ValueError:
                return
            if not (0<=level<=100 and level.is_integer()):
                return
            level = min(int(level), self.limit)
            self.state[key]=str(level)
            if self.proc:
                try:
                    self.volume_seq += 1
                    self.proc.stdin.write(bytes([int(level)]))
                    self.volume_wait = time.monotonic() + 2
                except BrokenPipeError:
                    self.volume_wait = time.monotonic() + 2
        self.publish()

def run():
    done = threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:done.set())
    while not CONFIG.exists():
        if done.wait(5):
            return
    config=json.loads(CONFIG.read_text())
    configure(config)
    c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id=CLIENT_ID)
    c.username_pw_set(config['user'],config['password'])
    c.will_set(STATUS,'offline',1,True)
    c.max_queued_messages_set(50)
    events=queue.Queue(100)
    player=Controller(OnlinePublisher(c))

    def connect(client,userdata,flags,reason,properties):
        if reason.is_failure:
            print('MQTT:',reason,flush=True)
            return
        client.subscribe([(BASE+'/+/set',0),('homeassistant/status',0)])
        events.put(('discover',None))

    def message(client,userdata,msg):
        if msg.retain or len(msg.payload)>64 or events.full():
            return
        if msg.topic=='homeassistant/status':
            if msg.payload==b'online':
                events.put(('discover',None))
        elif msg.topic == BASE+'/reconnect/set' and msg.payload == b'PRESS':
            events.put(('reconnect',time.monotonic()))
        elif msg.topic.split('/')[-2] in FIELDS:
            events.put((msg.topic.split('/')[-2],msg.payload.decode(errors='replace')))

    def failed(*_):
        import sys
        print("MQTT connection failed:", sys.exc_info()[1], flush=True)
    c.on_connect_fail=failed
    c.on_connect=connect
    c.on_message=message
    c.on_disconnect=lambda *_: print('MQTT disconnected. Local playback continues.')
    if config['tls']:
        c.tls_set()
    c.connect_async(config['host'],config['port'],20)
    audio = ctypes.CDLL('./audio.dylib')
    worker = None
    next_check = 0
    next_sample = 0
    sample_task = None
    address = config['address']
    monitor = threading.Thread(target=listen,args=(events,done,address),daemon=True)
    monitor.start()
    c.loop_start()
    try:
        while not done.is_set():
            if time.monotonic() >= next_check:
                player.update_connection(bool(audio.connected()))
                next_check = time.monotonic()+2
                if not player.connected:
                    if next_sample:
                        player.publish_battery()
                    next_sample = 0
                elif time.monotonic() >= next_sample:
                    if not sample_task or not sample_task.is_alive():
                        next_sample = time.monotonic()+60
                        sample_task = threading.Thread(target=lambda: events.put(
                            ('sample',read_battery(address))),daemon=True)
                        sample_task.start()
            player.reconnecting = bool(worker and worker.is_alive())
            player.check_process(audio)
            player.publish_status()
            player.check_volume()
            if player.recover(not worker or not worker.is_alive()):
                worker = threading.Thread(target=reconnect, args=(address,audio,done),daemon=True)
                worker.start()
            try:
                key,value=events.get(timeout=.02 if player.volume_wait else .25)
            except queue.Empty:
                continue
            if key=='sample':
                if player.connected:
                    player.battery = value
                    player.publish_battery()
            elif key=='radio':
                player.publish_radio(*value)
            elif key=='button':
                if time.monotonic()-value < 3:
                    player.update_connection(bool(audio.connected()))
                    player.button()
            elif key=='reconnect':
                if time.monotonic()-value < 5 and not (worker and worker.is_alive()):
                    worker = threading.Thread(target=reconnect, args=(address,audio,done),daemon=True)
                    worker.start()
            elif key=='discover':
                player.discover()
            else:
                player.command(key,value)
    finally:
        done.set()
        player.stop()
        monitor.join(timeout=3)
        if c.is_connected():
            player.publish()
            c.publish(STATUS,'offline',1,True).wait_for_publish(2)
        c.disconnect()
        c.loop_stop()

if __name__=='__main__':
    if sys.argv[1:]==['setup']:
        setup()
    else:
        start_logging()
        try:
            run()
        except Exception:
            import traceback
            traceback.print_exc()
            time.sleep(.2)
            sys.exit(1)
