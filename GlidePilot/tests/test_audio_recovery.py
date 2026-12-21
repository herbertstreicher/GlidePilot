"""Exercise Bluetooth reconnection and format changes with synthetic input."""
import threading
import unittest
from unittest.mock import Mock, patch
import numpy as np
import sounddevice as sd
from live_desktop import Mic
from live_api import LiveError


def device(name,rate=16000):
    return dict(name=name,max_input_channels=1,default_samplerate=rate)


class Recovery(unittest.TestCase):
    def setUp(self):
        self.report=Mock()
        self.stop=threading.Event()
        self.mic=Mic((0,'Headset'),self.report,self.stop)
        self.backend=Mock(PortAudioError=sd.PortAudioError,_initialized=1)
        self.backend._terminate.side_effect=lambda:setattr(self.backend,'_initialized',0)
        self.backend._initialize.side_effect=lambda:setattr(self.backend,'_initialized',1)
        self.backend.query_devices.return_value=[device('Headset')]
        swap=patch.dict('sys.modules',sounddevice=self.backend)
        swap.start()
        self.addCleanup(swap.stop)
        self.addCleanup(self.mic.close)

    def test_stale_device_then_new_index_rate_and_native_packets(self):
        self.backend.query_devices.side_effect=[
            [device('Headset',48000)],[device('Laptop'),device('Headset')]]
        stream=Mock()
        self.backend.InputStream.side_effect=[sd.PortAudioError('unavailable',-9985),stream]
        self.mic.open()
        self.backend._initialize.assert_called_once()
        stream.start.assert_called_once()
        args=self.backend.InputStream.call_args.kwargs
        self.assertEqual((args['device'],args['samplerate'],args['blocksize']),(1,16000,0))
        for n in (100,200,340):
            args['callback'](np.ones((n,1),dtype='float32')*.5,n,None,False)
        self.assertEqual(len(self.mic.frames),2)
        self.assertEqual(len(self.mic.read()),1920)
        self.assertTrue(self.mic.level>.4)
        self.assertEqual(self.report.diagnostic.call_args_list[0].kwargs['audio_code'],-9985)

    def test_mute_flushes_whole_and_partial_packets_across_reconnect(self):
        mic=self.mic
        self.assertFalse(mic.muted)
        mic.open()
        old=self.backend.InputStream.call_args.kwargs['callback']
        old(np.full((480,1),.5),480,None,False)
        self.assertEqual((len(mic.frames),mic.tail.size),(1,160))
        mic.set_muted(True)
        old(np.ones((480,1)),480,None,False)
        self.assertEqual((len(mic.frames),mic.tail.size,mic.level),(0,0,0))
        self.assertEqual(mic.read(),bytes(1920))
        self.assertEqual(mic.underflows,0)
        mic.close()
        mic.open()
        new=self.backend.InputStream.call_args.kwargs['callback']
        new(np.ones((320,1)),320,None,False)
        self.assertTrue(mic.muted)
        self.assertFalse(mic.frames)
        mic.set_muted(False)
        old(np.ones((320,1)),320,None,False)
        new(np.ones((320,1)),320,None,False)  # crosses the unmute boundary
        self.assertFalse(mic.frames)
        new(np.full((320,1),-.5),320,None,False)
        self.assertTrue((np.frombuffer(mic.read(),dtype='<i2')<0).all())
        self.assertFalse(self.stop.is_set())

    def test_rapid_toggle_drops_straddling_bluetooth_buffer(self):
        self.mic.open()
        callback=self.backend.InputStream.call_args.kwargs['callback']
        for _ in range(25):
            callback(np.ones((200,1)),200,None,False)
            self.mic.set_muted(True)
            self.mic.set_muted(False)
            callback(np.ones((200,1)),200,None,False)
            self.assertFalse(self.mic.frames)
            self.assertEqual(self.mic.tail.size,0)
        self.assertEqual(self.backend.InputStream.call_count,1)

    def test_never_substitute_another_microphone(self):
        for devices in ([device('Laptop')],[device('Headset')]*2):
            self.backend.query_devices.return_value=devices
            with patch.object(self.stop,'wait',return_value=False),self.assertRaises(LiveError):
                self.mic.open()
        self.backend.InputStream.assert_not_called()

    def test_stop_while_reconnecting(self):
        def fail(**kwargs):
            self.stop.set()
            raise sd.PortAudioError('disconnected',-9985)
        self.backend.InputStream.side_effect=fail
        self.mic.open()
        self.backend.InputStream.assert_called_once()
        self.backend._terminate.assert_not_called()

    def test_failed_start_closes_each_stream_and_reports_help(self):
        self.backend.InputStream.return_value.start.side_effect=sd.PortAudioError('busy',-9985)
        with patch.object(self.stop,'wait',return_value=False),self.assertRaisesRegex(LiveError,'Reconnect'):
            self.mic.open()
        self.assertEqual(self.backend.InputStream.return_value.close.call_count,3)
        self.assertIsNone(self.mic.stream)
