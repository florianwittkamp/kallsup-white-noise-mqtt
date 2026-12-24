import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import doctor
import installer
import service as s


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.c = s.Controller(Mock())
        self.addCleanup(self.c.stop)

    def test_status_transitions(self):
        c = self.c
        c.discover()
        configs = {a.args[0]: json.loads(a.args[1]) for a in c.client.publish.call_args_list
                   if a.args[0].endswith('/config') and a.args[1]}
        status = configs['homeassistant/sensor/kallsup_speaker/playback_status/config']
        self.assertEqual(len(configs), 11)
        self.assertEqual(status['options'], list(s.PLAYBACK_STATES))
        self.assertEqual(status['availability_topic'], s.STATUS)
        self.assertEqual(status['unique_id'], 'kallsup_speaker_playback_status')
        self.assertEqual(c.playback_status(), 'disconnected')
        c.reconnecting = True
        c.publish_status()
        c.client.publish.assert_called_with(status['state_topic'], 'reconnecting', 1, True)
        c.update_connection(True)
        self.assertEqual(c.playback_status(), 'idle')
        c.proc = Mock()
        self.assertEqual(c.playback_status(), 'playing')
        c.update_connection(False)
        self.assertEqual(c.playback_status(), 'recovering')
        c.update_connection(True)
        c.command('power','OFF')
        self.assertEqual(c.playback_status(), 'idle')

    def test_failed_start(self):
        self.c.update_connection(True)
        with patch('service.subprocess.Popen'), patch('service.select.select',return_value=([],[],[])):
            self.c.command('power','ON')
        self.assertEqual(self.c.playback_status(), 'error')
        self.c.command('power','OFF')
        self.assertEqual(self.c.playback_status(), 'idle')

    def test_rediscovery(self):
        self.c.update_connection(True)
        self.c.client.reset_mock()
        self.c.discover()
        self.c.client.publish.assert_any_call(s.BASE+'/playback_status/state', 'idle', 1, True)

    def test_cap_all_controls(self):
        limit = 9
        cfg = dict(host='broker.example.org',port=8883,user='test',password='dummy',tls=True,
                   device='speaker',speaker='KALLSUP',address='02:00:00:00:00:01',
                   start_volume=15,button_volume=20,button_sound='Pink noise')
        keys = 'MAX_VOLUME START_VOLUME BUTTON_VOLUME SOUNDS DEVICE SPEAKER BASE STATUS BUTTON_SOUND CLIENT_ID DISCOVERY_ID'
        with patch.dict(os.environ), patch.multiple(s, **{k:getattr(s,k) for k in keys.split()}):
            s.configure(dict(cfg,max_volume=limit))
            c = s.Controller(Mock())
            self.addCleanup(c.stop)
            c.discover()
            self.assertEqual(json.loads(c.client.publish.call_args_list[2].args[1])['max'],limit)
            self.assertEqual(c.state['volume'],'9')
            c.update_connection(True)
            with patch.object(c,'start'):
                c.button()
                self.assertEqual(c.state['volume'],'9')
            c.proc = Mock()
            c.command('volume','99')
            c.proc.stdin.write.assert_called_once_with(bytes([limit]))
            c.update_connection(False)
            c.update_connection(True)
            with patch.object(c,'start') as start:
                c.recover(True)
                start.assert_called_once_with(fade=True)
                self.assertEqual(c.state['volume'],'9')
            for invalid in [0,101,-1,True,'10',1.5]:
                with self.assertRaises(ValueError):
                    s.validate(dict(cfg,max_volume=invalid))
            s.configure(cfg)
            self.assertEqual(s.MAX_VOLUME,100)

    @patch('service.subprocess.run')
    def test_picker(self, run):
        def device(suffix):
            return {'Speaker':{'device_address':'02-00-00-00-00-'+suffix}}
        run.return_value.stdout = json.dumps({'SPBluetoothDataType':[
            {'device_not_connected':[device('02'),device('01'),device('xx')]},
            {'device_connected':[device('01')]}]})
        self.assertEqual(len(s.bluetooth_devices()),2)
        self.assertEqual(s.choose_speaker(Mock(return_value='2')), ('Speaker','02:00:00:00:00:02'))
        with self.assertRaises(ValueError):
            s.choose_speaker(Mock(return_value='-1'))

    @patch('service.subprocess.run',side_effect=subprocess.TimeoutExpired('scan',15))
    def test_manual_fallback(self, run):
        self.assertEqual(s.choose_speaker(Mock(side_effect=['Manual','02-aa-bb-cc-dd-ee'])),
                         ('Manual','02:AA:BB:CC:DD:EE'))

    @patch('service.mqtt.Client')
    def test_diagnostics(self, constructor):
        client = constructor.return_value
        client.subscribe.return_value = (0,1)
        cfg = dict(host='broker.example.org',port=8883,user='sample',password='dummy',tls=True)
        for denied in (True,False):
            def respond():
                client.on_connect(client,None,None,Mock(is_failure=False),None)
                client.on_subscribe(client,None,1,[Mock(is_failure=False),Mock(is_failure=denied)],None)
            client.loop_start.side_effect = respond
            self.assertEqual(doctor.broker_check(s,cfg),not denied)
            self.assertNotEqual(constructor.call_args.kwargs['client_id'],s.CLIENT_ID)
            client.publish.assert_not_called()
        self.assertEqual(client.disconnect.call_count,2)

    @patch('installer.job_state',side_effect=[True,None])
    @patch('installer.unload')
    @patch('installer.load',side_effect=[RuntimeError('test'),None])
    def test_rollback(self, load, unload, state):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root/'stage'
            stage.mkdir()
            new, old = stage/'job', root/'job'
            old.write_text('previous')
            new.write_text('new')
            with patch.object(installer,'PLIST',old), self.assertRaises(RuntimeError):
                installer.activate([(new,old)],stage)
            self.assertEqual(old.read_text(),'previous')
            self.assertEqual(load.call_count,2)
            unload.assert_called_once()


class RadioTests(unittest.TestCase):
    def report(self, handle=1, retry=1, total=10, signal=-70):
        message = (f'A2DP LinkQualityReport: Handle = {handle} ReTx = 10.0% ({retry} / {total}), '
                   f'NAK = 0, RSSI =  {signal}, Noise = 0, TxFlush pkts =  2, Tx2Flush pkts = 0')
        return json.dumps(dict(category='Server.Audio', eventMessage=message))

    def test_weighted_retries_and_multiple_links(self):
        radio = s.RadioWindow()
        radio.add(self.report(), 0)
        radio.add(self.report(), 1)
        radio.add(self.report(retry=10, total=20, signal=-76), 2)
        self.assertEqual(radio.values(), (-72, 30, 6))
        radio.add(self.report(handle=2), 3)
        self.assertIsNone(radio.values())
        radio.add(self.report(), 14)
        self.assertIsNone(radio.values())

    def test_no_bad_reports(self):
        radio = s.RadioWindow()
        for line in ['bad', '{}', self.report(total=0), self.report(retry=11), self.report(signal=127)]:
            radio.add(line, 1)
        self.assertFalse(radio.samples)

    @patch('service.time.monotonic',return_value=25)
    def test_only_live_measurements(self, clock):
        c = s.Controller(Mock())
        values = (-80, 60, 2)
        c.publish_radio(25, values)
        c.playing_since = 1
        c.publish_radio(21, values)
        c.publish_radio(25, None)
        c.client.publish.assert_not_called()
        c.publish_radio(25, values)
        c.client.publish.assert_any_call(s.BASE+'/a2dp_retx/state','60',0,False)
        self.assertEqual(c.client.publish.call_count,3)


class SoundTests(unittest.TestCase):
    def test_six_loops_and_labels(self):
        import wave
        labels = ['One', 'Two', 'Three', 'Four', 'Five', 'Six']
        self.assertEqual(list(s.sound_map({'sound_labels': labels}).values()),
                         ['white', 'pink', 'brown', 'rain', 'cabin', 'waves'])
        for name in s.sound_map({}).values():
            with wave.open('loops/'+name+'.wav') as f:
                self.assertEqual(f.getparams()[:3], (1, 2, 48000))
                self.assertGreater(f.getnframes(), 48000)
                self.assertEqual(len(f.readframes(f.getnframes())), f.getnframes()*2)
        with self.assertRaises(ValueError):
            s.sound_map({'sound_labels':['Rain', 'Two', 'Three']})


class SettingsTests(unittest.TestCase):
    def test_limit_live_and_persisted(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(s,'CONFIG',Path(tmp)/'config.json'):
            cfg = dict(host='broker.example.org',port=8883,user='test',password='dummy',tls=True,
                       device='speaker',speaker='KALLSUP',address='02:00:00:00:00:01',
                       start_volume=15,button_volume=20,button_sound='Pink noise')
            s.save_settings(cfg)
            c = s.Controller(Mock())
            c.proc = Mock()
            self.addCleanup(c.stop)
            c.command('max_volume','8.0')
            c.proc.stdin.write.assert_called_once_with(bytes([8]))
            self.assertEqual(c.state['volume'],'8')
            self.assertEqual(json.loads(s.CONFIG.read_text()),dict(cfg,max_volume=8))
            self.assertEqual(s.CONFIG.stat().st_mode & 0o777, 0o600)
            c.command('volume','45')
            self.assertEqual(c.state['volume'],'8')
            for invalid in ['nan','100.1','-2','0','oops']:
                c.command('max_volume',invalid)
                self.assertEqual(c.limit,8)
            with patch('service.os.replace',side_effect=OSError()):
                c.command('max_volume','99')
                self.assertEqual(c.limit,8)
            c.command('max_volume','25')
            self.assertEqual(c.limit,25)
            self.assertEqual(c.state['volume'],'8')

    def test_radio_discovery(self):
        c = s.Controller(Mock())
        c.discover()
        configs = {a.args[0].split('/')[-2]:json.loads(a.args[1])
                   for a in c.client.publish.call_args_list if a.args[0].endswith('/config') and a.args[1]}
        self.assertEqual(configs['rssi']['unique_id'],s.DISCOVERY_ID+'_rssi')
        self.assertEqual(configs['rssi']['state_topic'],s.BASE+'/a2dp_rssi/state')
        self.assertTrue(configs['rssi']['enabled_by_default'])
        self.assertNotIn('a2dp_rssi',configs)
        for key in ('a2dp_retx','a2dp_flush'):
            self.assertFalse(configs[key]['enabled_by_default'])
        self.assertEqual(configs['max_volume']['command_topic'],s.BASE+'/max_volume/set')
