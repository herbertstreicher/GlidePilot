"""No API, real inputs, speech or windows. Exercise production dispatch."""
import asyncio
import json
import os
import threading
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np
from live_api import Call, LiveError
from live_desktop import config, DEFAULT_ACTION_MODEL, Mic
from local_navigation import LocalNavigation, command
from mac_actions import validate
import navigation
import test_visual_loop


class Parsing(unittest.TestCase):
    def test_only_complete_requests(self):
        self.assertEqual(command('please page down.')['text'],'page down')
        self.assertEqual(command('switch to outlook')['app'],'Microsoft Outlook')
        self.assertEqual(command('keep scrolling up')['delta'],4)
        for phrase in ('page down?', 'stop then page down','stop','mute','write go back',
                       "don't scroll down",'open Terminal','open notes then send','go back and erase'):
            self.assertIsNone(command(phrase))
        self.assertIsNone(navigation.proposal('next tab','Terminal'))
        self.assertEqual(navigation.proposal('next tab','Safari').key,'ctrl+tab')

    def test_reject_unsafe_batch_before_execution(self):
        for text in ('', 'page down,', 'scroll down,cmd+w', 'click', 'scroll down,'*4+'page up'):
            with self.assertRaises(ValueError):
                validate(dict(kind='navigate',app='Frontmost',text=text,x=0,y=0,delta=0))
        for change in (dict(delta=7),dict(delta=0),dict(delta=True),dict(x=-1),
                       dict(text='forever'),dict(app='Frontmost')):
            args=dict(kind='scroll_run',app='Screen',x=50,y=50,delta=4,text='normal')
            with self.assertRaises(ValueError):validate(dict(args,**change))

    def test_audio_latency_fallback(self):
        import sounddevice as sd
        mic=Mic((0,'Headset'),Mock())
        backend=Mock(PortAudioError=sd.PortAudioError,_initialized=1)
        backend.query_devices.return_value=[dict(name='Headset',default_samplerate=16000,max_input_channels=1)]
        backend.InputStream.side_effect=[sd.PortAudioError('busy',-9986),Mock()]
        with patch.dict('sys.modules',sounddevice=backend),patch.object(mic.stop,'wait',return_value=False):
            mic.open()
            mic.close()
        self.assertEqual([c.kwargs['latency'] for c in backend.InputStream.call_args_list],['low','high'])

    def test_quiet_diagnostic_never_gates_audio(self):
        report=Mock()
        mic=Mic(None,report)
        mic.frames.extend((np.ones(960),np.zeros(960)))
        with patch('live_desktop.time.monotonic',side_effect=[1,1.3,1.3]):
            self.assertEqual(len(mic.read()),1920)
            self.assertEqual(len(mic.read()),1920)
        report.diagnostic.assert_called_once_with('audio.quiet',delay_ms=300)


class Navigation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.v=v=test_visual_loop.Visual()
        v.setUp()
        self.s=v.s
        self.d=v.d
        self.c=v.c
        self.d.input_allowed.return_value=True
        self.local=LocalNavigation(self.s,60)
        self.local.deadline=time.monotonic()+60

    async def flush(self):
        await asyncio.gather(*list(self.c.work))
        self.assertIsNone(self.c.error)

    async def test_batch_without_extra_observe_or_model_round_trips(self):
        status=await self.v.step('navigate','Frontmost',text='page down,page down,page up')
        self.assertEqual(status,'delivered')
        self.assertEqual([c.args[0].key for c in self.d.execute.call_args_list],['pagedown','pagedown','pageup'])
        self.assertEqual(self.c.channel.send.call_count,2)
        self.assertGreaterEqual(self.s.screen.get.call_count,4)
        self.assertTrue(any(c.args[0]=='navigation.first_input' for c in self.s.record.call_args_list))

    async def test_no_partial_invalid_batch(self):
        result=self.s.controls.run(dict(kind='navigate',app='Frontmost',text='page up,next tab',
                                        x=0,y=0,delta=0),self.s.cancel,self.c.deadline)
        self.assertIn('Invalid',result)
        self.d.execute.assert_not_called()

    async def test_batch_loses_focus(self):
        self.d.execute.side_effect=lambda *a:setattr(self.d.foreground,'return_value',(101,'Other'))
        status=await self.v.step('navigate','Frontmost',text='page up,page down')
        self.assertEqual(status,'blocked')
        self.d.execute.assert_called_once()

    async def test_guarded_scroll_bounded(self):
        await self.v.step('observe')
        with patch.dict(navigation.SPEEDS,normal=0):
            status=await self.v.step('scroll_run','Screen',x=250,y=500,text='normal',delta=-4)
        self.assertEqual(status,'delivered')
        self.assertEqual(self.d.q.CGEventCreateScrollWheelEvent.call_count,12)
        self.assertEqual(self.c.channel.send.call_count,4)

    async def test_wrong_window_and_secure_field(self):
        await self.v.step('observe')
        self.assertEqual(await self.v.step('scroll_run','Screen',x=750,y=500,text='slow',delta=4),'blocked')
        with patch('mac_actions.ax_context',return_value=('','AXSecureTextField','')):
            self.assertEqual(await self.v.step('navigate','Frontmost',text='page down'),'blocked')
        self.assertFalse(self.v.posts)
        self.d.execute.assert_not_called()

    async def test_target_only_and_denial(self):
        self.d.target_only=True
        self.assertEqual(await self.v.step('navigate','Frontmost',text='page up'),'blocked')
        self.d.target_only=False
        self.d.input_allowed.return_value=False
        self.assertEqual(await self.v.step('navigate','Frontmost',text='page up'),'blocked')
        self.d.execute.assert_not_called()

    async def test_new_voice_preempts_even_inside_pause_threshold(self):
        self.s.last_input=time.monotonic()
        async with self.s.action_lock:
            self.v.enqueue('navigate','Frontmost',text='scroll down,page down')
            self.c.message(json.dumps(dict(type='session.input_transcript.delta',delta='actually')))
        await self.flush()
        self.assertTrue(self.s.cancel.is_set())
        self.assertFalse(self.v.posts)
        self.d.execute.assert_not_called()

    async def test_structured_stop_preempts_running_scroll(self):
        await self.v.step('observe')
        started=threading.Event()
        self.d.q.CGEventCreateScrollWheelEvent.side_effect=lambda *a:started.set() or 'scroll'
        self.v.enqueue('scroll_run','Screen',x=250,y=500,text='slow',delta=-2)
        self.assertTrue(await asyncio.to_thread(started.wait,2))
        self.v.enqueue('stop_task','Frontmost')
        self.assertTrue(self.s.cancel.is_set())
        await self.flush()
        self.d.q.CGEventCreateScrollWheelEvent.assert_called_once()
        self.assertFalse(self.s.stop.is_set())
        self.assertFalse(self.s.pending)

    async def test_end_sharing_preempts_lock(self):
        async with self.s.action_lock:
            self.v.enqueue('navigate','Frontmost',text='page up')
            self.v.enqueue('end_sharing','Frontmost')
            self.assertTrue(self.s.stop.is_set())
        await self.flush()
        self.d.execute.assert_not_called()

    async def test_continuation_carries_only_hint(self):
        await self.v.step('magnify',x=250,y=500)
        old=self.s.cancel
        self.c.message(json.dumps(dict(type='session.input_transcript.delta',delta=' and continue')))
        self.assertTrue(old.is_set())
        self.s.delegated()
        self.assertIsNone(self.s.view)
        await self.v.step('observe')
        self.assertIn('Before the speech pause',str(self.c.channel.send.call_args_list[-2]))
        self.assertIsNone(self.s.resume_crop)

    async def test_repeat_observation_recaptures_without_resending_identical_jpeg(self):
        await self.v.step('observe')
        self.v.enqueue('observe')
        await self.flush()
        output=self.c.channel.send.call_args_list[-2].args[0]
        self.assertIn('identical',output)
        self.assertNotIn('image/jpeg',output)
        self.assertEqual(self.s.screen.get.call_count,2)
        self.v.image.putpixel((4,4),(254,255,255))
        await self.v.step('observe')  # Even a subthreshold change sends an image.

    async def test_focus_returns_detail(self):
        await self.v.step('observe')
        self.d.ax.AXUIElementCopyAttributeValue.side_effect=self.v.sim.attr
        self.assertEqual(await self.v.step('focus_window','@1'),'verified')
        self.assertIsNotNone(self.s.view.crop)

    async def test_local_no_cloud_and_final_only(self):
        self.local.receive(('partial','…'))
        self.d.execute.assert_not_called()
        self.local.receive(('final','page down'))
        await self.local.task
        self.d.execute.assert_called_once()
        self.c.channel.send.assert_not_called()

    async def test_local_stop_before_dispatch(self):
        self.local.receive(('partial','…'))
        self.local.receive(('final','page down'))
        self.local.receive(('final','stop'))
        await self.local.task
        self.d.execute.assert_not_called()
        self.assertFalse(self.s.stop.is_set())
        self.local.receive(('final','mute'))
        self.assertTrue(self.s.stop.is_set())

    async def test_local_focus_changed_during_speech(self):
        self.local.receive(('partial','…'))
        self.d.foreground.return_value=(101,'Other')
        self.local.receive(('final','page down'))
        await self.local.task
        self.d.execute.assert_not_called()

    async def test_local_view_only(self):
        self.s.actions=False
        with self.assertRaises(LiveError):await self.local.run(Mock())
        self.local.receive(('final','open safari'))
        self.assertIsNone(self.local.task)

    async def test_custom_model_rejected_once(self):
        calls=[]
        def offer(key,session,sdp):
            calls.append(session['delegation']['responses']['model'])
            if len(calls)==1:raise LiveError('OpenAI HTTP 404 model_not_found')
            return 'ok'
        with patch.dict(os.environ,GLIDEPILOT_ACTION_MODEL='gpt-alternate'):
            self.assertEqual(await self.c.negotiate(offer,'test','sdp'),'ok')
        self.assertEqual(calls,['gpt-alternate','gpt-6-luna'])

    async def test_model_timeout_never_retried(self):
        with patch.dict(os.environ,GLIDEPILOT_ACTION_MODEL='gpt-alternate'):
            offer=Mock(side_effect=LiveError('timeout'))
            with self.assertRaises(LiveError):await self.c.negotiate(offer,'test','sdp')
            offer.assert_called_once()
        with patch.dict(os.environ,GLIDEPILOT_ACTION_MODEL='invalid choice'), patch('action_models.PREFERENCE') as pref:
            pref.is_file.return_value=False
            self.assertEqual(config(True)['delegation']['responses']['model'],DEFAULT_ACTION_MODEL)

    async def test_stop_fragment_after_speech_interrupts_before_wait(self):
        self.s.last_input=time.monotonic()
        async with self.s.action_lock:
            self.v.enqueue('key','Frontmost',text='enter')
            for delta in ('wait and st','op'):
                self.c.message(json.dumps(dict(type='session.input_transcript.delta',delta=delta)))
            self.assertTrue(self.s.cancel.is_set())
        await self.flush()
        self.d.execute.assert_not_called()

    async def test_local_speed_change_stays_on_target(self):
        event=threading.Event()
        self.d.q.CGEventCreateScrollWheelEvent.side_effect=lambda *a:event.set() or 'scroll'
        self.local.receive(('partial','…'))
        self.local.receive(('final','keep scrolling'))
        self.assertTrue(await asyncio.to_thread(event.wait,2))
        self.local.receive(('partial','…'))
        await self.local.task
        self.local.receive(('final','slower'))
        self.assertEqual(self.local.scrolling[0]['text'],'slow')
        self.local.receive(('partial','…'))
        await self.local.task
        self.assertEqual(self.d.q.CGEventCreateScrollWheelEvent.call_count,1)

    async def test_low_level_audio_gap_discards_command(self):
        decoder=Mock()
        mic=self.s.mic
        mic.last=time.monotonic()
        mic.rate=16000
        def feed(*unused):
            mic.dropped+=1
            return 'final','open safari'
        decoder.feed.side_effect=feed
        def reset():
            self.s.stop.set()
        decoder.reset.side_effect=reset
        with patch.object(self.s,'connected'),patch('mac_actions.open_app') as launch:
            mic.frames.append(np.zeros(320))
            await asyncio.wait_for(self.local.run(decoder),2)
            decoder.reset.assert_called_once()
            launch.assert_not_called()

    async def test_mute_discards_inflight_local_command_even_after_quick_unmute(self):
        decoder=Mock()
        mic=self.s.mic
        mic.rate=16000
        mic.last=time.monotonic()
        def feed(*unused):
            mic.set_muted(True)
            mic.set_muted(False)
            return 'final','open safari'
        decoder.feed.side_effect=feed
        decoder.reset.side_effect=self.s.stop.set
        with patch.object(self.s,'connected'),patch('mac_actions.open_app') as launch:
            mic.frames.append(np.zeros(320))
            await asyncio.wait_for(self.local.run(decoder),2)
            decoder.reset.assert_called_once()
            launch.assert_not_called()

    async def test_expired_local_request_no_input(self):
        self.local.deadline=0
        self.local.receive(('partial','…'))
        self.local.receive(('final','page up'))
        self.assertIsNone(self.local.task)

    async def test_local_permission_revoked_after_onset(self):
        with patch('mac_actions.open_app') as launch:
            self.local.receive(('partial','…'))
            self.d.input_allowed.return_value=False
            self.local.receive(('final','open safari'))
            await self.local.task
            launch.assert_not_called()

    async def test_no_double_wait_after_keyboard_delivery(self):
        with patch('live_desktop.asyncio.sleep') as wait:
            await self.s.settle('key','delivered',lambda:True)
            await self.s.settle('focus_window','verified',lambda:True)
            wait.assert_not_called()
            await self.s.settle('click','delivered',lambda:True)
            self.assertEqual(wait.await_count,7)


class Timings(unittest.TestCase):
    def test_no_cross_delegation_gaps_or_payloads(self):
        from navigation_timings import summarize
        rows=[dict(event=event,ms=ms,generation=g,seq=g,text='private') for event,ms,g in (
            ('delegation.created',0,1),('tool.received',50,1),('tool.returned',150,1),
            ('tool.received',300,1),('tool.returned',400,1),
            ('delegation.created',2000,2),('tool.received',2300,2))]
        counts,times=summarize(rows)
        self.assertEqual(times['between tools'],{'n':1,'median_ms':150})
        self.assertEqual(counts['calls'],3)
        self.assertNotIn('private',str((counts,times)))


class LegacyPlanner(unittest.TestCase):
    def setUp(self):
        from app import Pilot
        from providers import CHATGPT_ROUTE
        from desktop import Frame
        import queue
        self.poll=Pilot.poll
        self.p=p=Mock(active=True,run_id=4,goal='next tab',step=0,total=0,correction='',
                      events=queue.SimpleQueue(),history=[],continuous=False)
        p.route.get.return_value=CHATGPT_ROUTE
        p.speech.live.on=False
        p.events.put((4,'frame',Frame(b'',(10,10),(0,0,10,10),42,'Safari')))

    def test_legacy_shortcut_keeps_review(self):
        self.poll(self.p)
        self.p.worker.assert_not_called()
        self.p.speech.review.assert_called_once()
        self.p.execute.assert_not_called()
        self.assertEqual(self.p.local_step.key,'ctrl+tab')

    def test_complex_request_keeps_planner(self):
        self.p.goal='next tab and describe the page'
        self.poll(self.p)
        self.p.worker.assert_called_once()
        self.assertEqual(self.p.worker.call_args.args[0],'proposal')
        self.p.execute.assert_not_called()
