"""Simulate Live audio and the output callback with no devices or network."""
import asyncio
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from av import AudioFrame
import numpy as np
import reply_audio
from live_desktop import DesktopSource


def frame(value=1400, channels=2, samples=960):
    data = np.full((1, samples*channels), value, dtype=np.int16)
    audio = AudioFrame.from_ndarray(data, format='s16', layout='stereo' if channels==2 else 'mono')
    audio.sample_rate = 48000
    return audio


class Playback(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.report = Mock()
        self.source = DesktopSource(Mock(), 1, None, False, self.report, self.stop)
        self.addCleanup(self.source.close)
        self.speaker = self.source.speaker
        self.source.mic.last = time.monotonic()
        self.sd = Mock()
        self.sd.query_devices.return_value = dict(default_samplerate=48000,max_output_channels=2)
        self.enterContext(patch.dict('sys.modules', sounddevice=self.sd))

    def render(self, count, channels=2):
        samples = np.full((count,channels), -1, dtype=np.int16)
        self.sd.OutputStream.call_args.kwargs['callback'](samples,count,None,False)
        return samples

    async def test_off_by_default_and_immediate_stop(self):
        self.source.output(frame())
        await self.source.tick(None)
        self.sd.OutputStream.assert_not_called()
        self.speaker.enable(True)
        await self.source.tick(None)
        self.source.output(frame())
        first = self.render(333)
        self.assertTrue((first>0).all())
        self.assertTrue((first[:,0]==first[:,1]).all())
        self.speaker.enable(False)
        self.assertFalse(self.render(80).any())
        self.speaker.enable(True)
        self.assertFalse(self.render(80).any())
        await self.source.tick(None)
        self.assertFalse(self.render(80).any())
        self.source.output(frame())
        self.stop.set()
        self.assertFalse(self.render(80).any())
        self.source.close()
        self.assertEqual(self.sd.OutputStream.return_value.close.call_count,2)
        self.sd.InputStream.assert_not_called()

    async def test_headset_rate_and_silence_on_underrun(self):
        self.sd.query_devices.return_value = dict(default_samplerate=16000,max_output_channels=1)
        self.speaker.enable(True)
        await self.source.tick(None)
        self.source.output(frame())
        self.source.output(frame())
        data = self.render(800,1)
        self.assertTrue(np.all(data[:600]>0))
        self.assertFalse(np.any(data[640:]))
        self.assertFalse(self.stop.is_set())

    async def test_bounded_queue_and_mic_independent(self):
        self.speaker.enable(True)
        await self.source.tick(None)
        self.source.mic.frames.append(np.full(960,0.5,dtype=np.float32))
        for value in range(1,21):
            self.source.output(frame(value,1))
        self.assertTrue((self.render(960)==11).all())
        self.speaker.enable(False)
        await self.source.tick(None)
        self.assertTrue(np.frombuffer(self.source.pcm(),dtype='<i2').min()>15000)
        self.assertFalse(self.stop.is_set())
        self.assertFalse(self.source.cancel.is_set())
        self.assertFalse(self.source.actions)

    async def test_temporary_mute_keeps_output_video_and_clock(self):
        from live_api import Call,Track
        from PIL import Image
        self.speaker.enable(True)
        await self.source.tick(None)
        self.source.screen=Mock()
        self.source.screen.get.return_value=Image.new('RGB',(64,32))
        call=Call(self.source,self.stop,self.report)
        call.start_timer(time.monotonic())
        deadline=call.deadline
        speech=Track(call,'audio')
        self.source.mic.set_muted(True)
        self.source.output(frame())
        self.assertTrue((self.render(960)>0).all())
        for expected in (0,960):
            packet=await speech.recv()
            self.assertEqual(packet.pts,expected)
            self.assertFalse(packet.to_ndarray().any())
        self.assertEqual((await Track(call,'video').recv()).width,64)
        self.source.mic.set_muted(False)
        self.source.mic.frames.append(np.ones(960)*.5)
        self.assertTrue((await speech.recv()).to_ndarray().any())
        self.assertEqual(deadline,call.deadline)
        self.assertFalse(self.stop.is_set() or self.source.cancel.is_set())

    async def test_failure_stays_local_and_allows_retry(self):
        self.sd.OutputStream.return_value.start.side_effect = RuntimeError('test')
        self.speaker.enable(True)
        await self.source.tick(None)
        self.report.assert_called_with('speaker_error',None)
        self.sd.OutputStream.return_value.close.assert_called_once()
        self.assertFalse(self.stop.is_set())
        self.sd.OutputStream.return_value.start.side_effect = None
        self.speaker.enable(True)
        await self.source.tick(None)
        self.source.output(frame())
        self.assertTrue(self.render(200).any())
        self.source.output(object())
        self.assertFalse(self.render(200).any())
        await self.source.tick(None)
        self.assertIsNone(self.speaker.stream)
        self.assertFalse(self.stop.is_set())

    async def test_reconnect_releases_output_before_refresh(self):
        self.speaker.enable(True)
        await self.source.tick(None)
        self.source.mic.last = 0
        self.source.mic.open = Mock(side_effect=lambda: self.assertIsNone(self.speaker.stream))
        await self.source.tick(None)
        self.source.mic.open.assert_called_once()
        self.assertEqual(self.sd.OutputStream.call_count,2)
        self.source.output(frame())
        self.assertTrue(self.render(200).any())

    async def test_local_preference_off_unless_explicitly_enabled(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(reply_audio,'PREFERENCE',Path(tmp)/'choice'):
            self.assertFalse(reply_audio.enabled())
            reply_audio.save(True)
            self.assertTrue(reply_audio.enabled())
            reply_audio.save(False)
            self.assertFalse(reply_audio.enabled())
            reply_audio.PREFERENCE.write_text('unexpected')
            self.assertFalse(reply_audio.enabled())
