import os
import unittest
from unittest.mock import Mock, patch
from service import Controller
import player

def setUpModule():
    if os.getenv('KALLSUP_HARDWARE_TEST')=='1':
        import service,json
        config=json.loads(service.CONFIG.read_text())
        os.environ['KALLSUP_ADDRESS']=config['address']
        os.environ['KALLSUP_NAME']=config['speaker']

class Tests(unittest.TestCase):
    def setUp(self):
        self.c=Controller(Mock())
        self.addCleanup(self.c.stop)

    def test_discovery(self):
        self.c.discover()
        self.assertEqual(self.c.client.publish.call_count,19)
        self.assertEqual(self.c.state['power'],'OFF')

    @patch('service.subprocess.run')
    def test_manual_reconnect(self, run):
        from service import reconnect
        audio,done=Mock(),Mock()
        done.wait.return_value=False
        audio.connected.side_effect=[True,False,True]
        reconnect('paired',audio,done)
        run.assert_not_called()
        reconnect('paired',audio,done)
        run.assert_called_once_with(['./reconnect','paired'],check=True,timeout=15)

    @patch('service.subprocess.check_output')
    def test_battery(self, read):
        from service import read_battery
        read.side_effect=[b'90', b'0', b'101', b'']
        self.assertEqual([read_battery('paired') for _ in range(4)], [90,None,None,None])
        self.c.update_connection(True)
        self.c.battery=90
        self.c.publish_battery()
        self.c.client.publish.assert_any_call('kallsup/speaker/battery/state','90',1,True)
        self.c.update_connection(False)
        self.c.publish_battery()
        self.assertIsNone(self.c.battery)
        self.c.client.publish.assert_called_with('kallsup/speaker/battery/availability','offline',1,True)

    @patch('service.subprocess.check_output')
    def test_signal(self, read):
        from service import read_rssi
        read.side_effect=[b'-88', b'127', b'0', b'-128', OSError()]
        self.assertEqual([read_rssi('paired') for _ in range(5)], [-88,None,None,None,None])
        self.c.update_connection(True)
        self.c.rssi=-88
        self.c.publish_rssi()
        self.c.client.publish.assert_any_call('kallsup/speaker/rssi/state','-88',1,True)
        self.c.update_connection(False)
        self.c.publish_rssi()
        self.c.client.publish.assert_called_with('kallsup/speaker/rssi/availability','offline',1,True)

    def test_rotation(self):
        import logging,tempfile
        from pathlib import Path
        from service import log_handler
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'kallsup.log'
            handler=log_handler(path, 120)
            logger=logging.Logger('test')
            logger.addHandler(handler)
            for i in range(80):
                logger.info('Test %d',i)
            handler.close()
            self.assertEqual(len(list(path.parent.iterdir())),6)
            self.assertIn('Test 79',path.read_text())

    def test_limits(self):
        for v in ['101','-1','nan','0.5','x']:
            self.c.command('volume',v)
        self.assertEqual(self.c.state['volume'],'15')
        self.c.command('volume','34.0')
        self.assertEqual(self.c.state['volume'],'34')
        self.c.command('sound','../anything')
        self.assertEqual(self.c.state['sound'],'White noise')

    def test_no_fallback(self):
        with patch.object(player.sd,'query_devices',return_value=[dict(name='Mac mini',max_output_channels=2)]):
            with self.assertRaises(RuntimeError):
                player.output(Mock(), Mock())

    def test_disconnect(self):
        self.c.command('power','ON')
        self.assertIsNone(self.c.proc)
        self.c.update_connection(True)
        self.c.proc=Mock()
        self.c.state['power']='ON'
        self.c.update_connection(False)
        self.assertIsNone(self.c.proc)
        self.assertEqual(self.c.state['power'],'ON')
        self.assertIsNotNone(self.c.pending)
        self.c.client.publish.assert_called_with('kallsup/speaker/bluetooth/state','OFF',1,True)

    @unittest.skipUnless(os.getenv('KALLSUP_HARDWARE_TEST')=='1', 'Hardware tests disabled')
    def test_silent_hardware(self):
        self.c.update_connection(True)
        self.c.command('volume','0')
        self.c.command('power','ON')
        self.assertEqual(self.c.state['power'],'ON')
        self.c.command('sound','Pink noise')
        self.assertEqual(self.c.state['sound'],'Pink noise')
        self.assertEqual(self.c.state['power'],'ON')
        self.c.command('sound','Brown noise')
        self.assertEqual(self.c.state['power'],'ON')
        self.c.command('power','OFF')
        self.assertIsNone(self.c.proc)

class ButtonTests(unittest.TestCase):
    def test_device_filter(self):
        import json
        from service import is_button
        address='00:11:22:33:44:55'
        for command, expected in [('Play',True),('Pause',True),('Next',False)]:
            line=json.dumps(dict(category='Server.Remote',eventMessage=
                f'Received AVRCP {command} command from device {address}'))
            self.assertEqual(is_button(line,address),expected)
            self.assertFalse(is_button(line,'00:11:22:33:44:56'))
        self.assertFalse(is_button('not an event',address))

    def test_toggle(self):
        c=Controller(Mock())
        def start():
            c.proc=Mock()
            c.state['power']='ON'
        c.start=start
        c.button()
        self.assertIsNone(c.proc)
        c.connected=True
        c.button()
        self.assertEqual(c.state,dict(power='ON',volume='20',sound='Pink noise'))
        c.button()
        self.assertEqual(c.state['power'],'OFF')

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.c = Controller(Mock())
        self.c.update_connection(True)
        self.c.proc = Mock()
        self.c.state.update(power='ON',sound='Pink noise',volume='10')
        self.addCleanup(self.c.stop)

    @patch('service.time.monotonic')
    def test_deadline(self, clock):
        clock.return_value=0
        self.c.update_connection(False)
        for t in (5,20,50,110,410,710):
            clock.return_value=t
            self.assertTrue(self.c.recover(True))
            self.assertFalse(self.c.recover(True))
        clock.return_value=900
        self.c.update_connection(True)
        self.c.recover(True)
        self.assertIsNone(self.c.proc)
        self.assertEqual(self.c.state['power'],'OFF')

    def test_manual_cancel(self):
        self.c.update_connection(False)
        self.c.command('power','OFF')
        self.c.update_connection(True)
        self.assertFalse(self.c.recover(True))
        self.assertIsNone(self.c.proc)
        self.assertIsNone(self.c.pending)

    def test_button_cancel(self):
        self.c.update_connection(False)
        self.c.update_connection(True)
        self.c.button()
        self.assertIsNone(self.c.pending)
        self.assertEqual(self.c.state['power'],'OFF')

    def test_player_exit_first(self):
        audio=Mock()
        audio.connected.side_effect=[True,False]
        self.c.check_process(audio)
        self.c.check_process(audio)
        self.assertIsNotNone(self.c.pending)

    def test_fade(self):
        self.assertEqual([player.fade_gain(20,n,240000) for n in (0,120000,240000,480000)],
                         [0,.1,.2,.2])

    @unittest.skipUnless(os.getenv('KALLSUP_HARDWARE_TEST')=='1', 'Hardware tests disabled')
    def test_recovery_and_mqtt_outage_silent(self):
        from service import OnlinePublisher
        broker=Mock()
        broker.is_connected.return_value=False
        self.c.client=OnlinePublisher(broker)
        self.c.update_connection(False)
        self.c.command('volume','0')
        self.c.update_connection(True)
        self.c.recover(True)
        proc=self.c.proc
        self.assertIsNone(proc.poll())
        self.assertEqual(proc.args[-3:],['pink','0','5'])
        broker.publish.assert_not_called()
        broker.is_connected.return_value=True
        self.c.discover()
        broker.publish.assert_any_call('kallsup/speaker/power/state','ON',1,True)
        self.assertIs(self.c.proc,proc)
        self.assertIsNone(proc.poll())

@patch.dict(os.environ, {'KALLSUP_NAME':'KALLSUP'})
class OutputTests(unittest.TestCase):
    def test_same_name(self):
        a,b = Mock(),Mock()
        remote = Mock()
        remote.speakerOutput.return_value=77
        devices = [dict(index=i,name='KALLSUP',max_output_channels=2) for i in [1,2]]
        with patch.object(player.sd,'query_devices',return_value=devices), \
             patch.object(player.sd,'OutputStream',side_effect=[a,b]), \
             patch.object(player,'stream_device',side_effect=[42,77]):
            self.assertEqual(player.output(remote,Mock()),(b,77))
            a.close.assert_called_once()
            a.start.assert_not_called()

    def test_wrong_device(self):
        remote = Mock()
        remote.speakerOutput.return_value=77
        with patch.object(player.sd,'query_devices',return_value=[
                dict(index=1,name='KALLSUP',max_output_channels=2)]), \
             patch.object(player.sd,'OutputStream') as stream, \
             patch.object(player,'stream_device',return_value=42):
            with self.assertRaises(RuntimeError):
                player.output(remote,Mock())
            stream.return_value.close.assert_called_once()
            stream.return_value.start.assert_not_called()

    def test_volume_pipe(self):
        import os
        r,w=os.pipe()
        try:
            os.write(w,bytes([60,5]))
            self.assertEqual(player.read_volume(r),(2,5))
            os.write(w,bytes([10,0]))
            self.assertEqual(player.read_volume(r),(2,0))
        finally:
            os.close(w)
            os.close(r)

    def test_missing_ack(self):
        c=Controller(Mock())
        c.proc=Mock()
        c.state['power']='ON'
        c.command('volume','5')
        self.assertNotIn('kallsup/speaker/volume/state',
                         [call.args[0] for call in c.client.publish.call_args_list])
        with patch('service.select.select',return_value=([],[],[])):
            c.volume_wait=1
            c.check_volume()
        self.assertIsNone(c.proc)
        self.assertEqual(c.state['power'],'OFF')

class BurstTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv('KALLSUP_HARDWARE_TEST')=='1', 'Hardware tests disabled')
    def test_silent_volume_burst(self):
        import time
        c=Controller(Mock())
        self.addCleanup(c.stop)
        c.update_connection(True)
        c.command('volume','0')
        c.command('power','ON')
        self.assertIsNotNone(c.proc)
        for _ in range(50):
            c.command('volume','0')
        until=time.monotonic()+1.5
        while c.volume_wait and time.monotonic()<until:
            time.sleep(.02)
            c.check_volume()
        self.assertIsNone(c.volume_wait)
        self.assertIsNone(c.proc.poll())

class SetupTests(unittest.TestCase):
    def test_setup(self):
        import service, tempfile, json
        from pathlib import Path
        for mode, port in [('yes',8883),('no',1883)]:
            answers = ['broker.example.org',mode,'','sample','Test Box',
                       '02-aa-bb-cc-dd-ee','test_box','100','12','3','17']
            with tempfile.TemporaryDirectory() as root, \
                 patch.object(service,'CONFIG',Path(root)/'private/config.json'), \
                 patch('builtins.input',side_effect=answers), \
                 patch('service.getpass.getpass',return_value='dummy'), \
                 patch('service.bluetooth_devices',return_value=[]) as run:
                service.setup()
                run.assert_called_once()
                cfg=json.loads(service.CONFIG.read_text())
                self.assertEqual(service.CONFIG.stat().st_mode & 0o777,0o600)
                self.assertEqual(service.CONFIG.parent.stat().st_mode & 0o777,0o700)
                self.assertEqual(cfg['address'],'02:AA:BB:CC:DD:EE')
                self.assertEqual(cfg['port'],port)
                self.assertEqual(cfg['tls'],mode=='yes')
                with patch.dict(os.environ), patch.multiple(service, SOUNDS=service.SOUNDS, DISCOVERY_ID='', CLIENT_ID='', DEVICE='', SPEAKER='', BASE='',
                         STATUS='', BUTTON_SOUND='', BUTTON_VOLUME='', START_VOLUME=''):
                    service.configure(cfg)
                    c=Controller(Mock())
                    c.discover()
                    topic,payload,*_=c.client.publish.call_args_list[0].args
                    self.assertIn('/kallsup_test_box/',topic)
                    self.assertEqual(json.loads(payload)['device']['name'],'Test Box')
                    self.assertEqual(json.loads(payload)['command_topic'],'kallsup/test_box/power/set')
                    self.assertEqual(c.state['volume'],'12')
                    self.assertEqual(service.BUTTON_SOUND,'Brown noise')
                    service.configure(dict(cfg, topic_base='existing/audio',
                                           discovery_id='existing_audio', client_id='existing-audio'))
                    c.client.reset_mock()
                    c.discover()
                    topic,payload,*_=c.client.publish.call_args_list[0].args
                    config=json.loads(payload)
                    self.assertEqual(topic,'homeassistant/switch/existing_audio/power/config')
                    self.assertEqual(config['device']['identifiers'],['existing_audio'])
                    self.assertEqual(config['unique_id'],'existing_audio_power')
                    self.assertEqual(config['command_topic'],'existing/audio/power/set')
                    self.assertEqual(service.CLIENT_ID,'existing-audio')
                    labels = ['Bright', 'Balanced', 'Deep']
                    service.configure(dict(cfg, sound_labels=labels, button_sound='Balanced'))
                    migrated = Controller(Mock())
                    migrated.discover()
                    msg = migrated.client.publish.call_args_list[1].args
                    self.assertEqual(json.loads(msg[1])['options'], labels + ['Rain','Airplane cabin','Ocean waves'])
                    self.assertEqual(migrated.state['sound'], 'Bright')
                    self.assertEqual(service.SOUNDS[service.BUTTON_SOUND], 'pink')
                    with self.assertRaises(ValueError):
                        service.sound_map({'sound_labels':['a','a','b']})
                for key,value in [('host','https://bad'),('port',0),('device','topic/#'),
                                  ('address','bad'),('button_volume',101),('topic_base','bad/#')]:
                    with self.assertRaises(ValueError):
                        service.validate({**cfg,key:value})
