"""Offline only. No screenshots, user windows, microphone, or Live connection."""
import os,sys,time,tempfile,threading,unittest
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image
import av
import action_sequence
import window_recording as rec
from test_action_sequence import step
import test_action_sequence
from window_index import Window
from display_map import DesktopMap


@unittest.skipIf(sys.platform=='win32','Mac recorder')
class WindowRecording(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))/'clips'
        self.enterContext(patch.object(rec,'FOLDER',self.folder))
        self.pic=Image.new('RGB',(320,240),'teal')
        self.capture_original=rec.capture_window
        self.capture=self.enterContext(patch.object(rec,'capture_window',return_value=lambda:self.pic))
        self.layout=((1,True,(0,0,600,480)),(3,False,(-600,0,600,480)))
        self.w=w=Window('@2',104,650,'Example',(-580,20,320,240),self.layout[1])
        self.d=d=Mock(own_pid=42,platform='mac')
        d.displays.return_value=self.layout
        d.foreground.return_value=(w.pid,w.name)
        d.front_window.return_value=w.wid,w.box
        d.windows.return_value=[dict(kCGWindowOwnerPID=w.pid,kCGWindowNumber=w.wid,kCGWindowLayer=0,
                                     kCGWindowBounds=dict(zip(('X','Y','Width','Height'),w.box)))]
        self.s=s=Mock(driver=d,actions=True,did=DesktopMap(self.layout),generation=3,closed=False,stop=threading.Event(),
                      view=NS(keyboard=(w.pid,(w.wid,w.box)),rows=rec.stack(d),generation=3,captured=time.monotonic()))
        s.approve.return_value=True
        s.controls.windows.resolve.return_value=w
        self.r=rec.Recorder(s)
        self.addCleanup(self.r.finish)

    def start(self):
        return self.r.run(step('record_window','@2'),lambda:True)

    def record_display(self,app='Display 3'):
        return self.r.run(step('record_display',app),lambda:True)

    def test_selected_display_independent_of_window_and_stops_at_share_end(self):
        self.s.view.keyboard=None
        self.d.windows.return_value=[]
        target=rec.DisplayTarget(self.layout[1])
        image=Image.new('RGB',(600,480),'navy')
        with patch.object(rec,'capture_display',return_value=lambda:image) as capture:
            self.assertIn('Entire display 3',self.record_display())
            self.assertIn('Already recording',self.start())
            self.assertEqual(self.s.approve.call_args.args[:2],('record_display',target))
            capture.assert_called_once_with(target)
            self.d.foreground.return_value=(999,'Other')
            self.assertTrue(self.r.same_target())
            self.s.stop.set()
            self.r.thread.join(2)
        self.assertFalse(self.r.active())
        self.assertIn('Saved video only',self.r.status)
        self.capture.assert_not_called()
        self.s.screen.get.assert_not_called()
        self.s.controls.windows.resolve.assert_not_called()
        with av.open(str(next(self.folder.glob('*.mp4')))) as movie:
            self.assertEqual(len(movie.streams),1)
            self.assertEqual(next(movie.decode(video=0)).to_image().size,(600,480))

    def test_display_stops_on_disconnect_without_switching(self):
        with patch.object(rec,'capture_display',return_value=lambda:self.pic) as capture:
            self.assertIn('Verified recording',self.record_display())
            self.d.displays.return_value=self.layout[:1]
            self.r.thread.join(2)
            self.assertFalse(self.r.active())
            capture.assert_called_once()
        self.capture.assert_not_called()
        self.assertIn('Saved video only',self.r.status)

    def test_display_never_defaults_or_falls_back(self):
        with patch.object(rec,'capture_display',side_effect=RuntimeError) as capture:
            self.assertIn('Select one',self.record_display('Display 2'))
            self.s.view.captured-=20
            self.assertIn('No recent',self.record_display())
            self.s.approve.assert_not_called()
            self.s.view.captured=time.monotonic()
            self.s.approve.return_value=False
            self.assertIn('not approved',self.record_display())
            capture.assert_not_called()
            self.s.approve.return_value=True
            self.assertIn('Unable to verify',self.record_display())
            capture.assert_called_once()
        self.capture.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_display_disconnect_during_approval(self):
        def unplug(*_):
            self.d.displays.return_value=self.layout[:1]
            return True
        self.s.approve.side_effect=unplug
        with patch.object(rec,'capture_display') as capture:
            self.assertIn('Display changed',self.record_display())
            capture.assert_not_called()

    def test_entire_display_local_review_logs_and_does_not_activate_an_app(self):
        self.s.report.side_effect=lambda k,v:v.answer(True) if k=='local_review' else None
        target=rec.DisplayTarget(self.layout[1])
        self.assertIn('External display 3',target.label)
        self.assertTrue(rec.request(self.s,'record_display',target,lambda:True))
        self.s.log.assert_any_call('review.request',kind='record_display',display_id=3)
        self.s.log.assert_any_call('review.result',kind='record_display',state='accepted')
        self.d.activate.assert_not_called()

    def test_native_display_filter_is_by_id_and_full_frame(self):
        sc=Mock()
        other,selected=Mock(),Mock()
        other.displayID.return_value=1
        selected.displayID.return_value=3
        content=Mock()
        content.displays.return_value=[other,selected]
        lookup=sc.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_
        lookup.side_effect=lambda a,b,callback:callback(content,None)
        target=rec.DisplayTarget(self.layout[1])
        with patch.dict(sys.modules,{'ScreenCaptureKit':sc}):
            self.assertTrue(callable(rec.capture_display(target)))
            self.assertFalse(lookup.call_args.args[0])
            constructor=sc.SCContentFilter.alloc.return_value
            constructor.initWithDisplay_excludingWindows_.assert_called_once_with(selected,[])
            cfg=sc.SCStreamConfiguration.alloc.return_value.init.return_value
            cfg.setWidth_.assert_called_once_with(600)
            cfg.setHeight_.assert_called_once_with(480)
            for rows in ([other],[selected,selected]):
                content.displays.return_value=rows
                with self.assertRaises(RuntimeError):rec.capture_display(target)
            constructor.initWithDisplay_excludingWindows_.assert_called_once()
            constructor.initWithDesktopIndependentWindow_.assert_not_called()

    def test_display_schema_requires_one_explicit_id(self):
        good=step('record_display','Display 3')
        self.assertEqual(action_sequence.parse(dict(actions=[good])),good)
        for app in ['Frontmost','All displays','Screen','Display 0','Display 03','@1','Display 1,3']:
            with self.assertRaises(ValueError):action_sequence.parse(dict(actions=[dict(good,app=app)]))
        for bad in [[good,step('observe')],[dict(good,x=1)],[dict(good,text='3')]]:
            with self.assertRaises(ValueError):action_sequence.parse(dict(actions=bad))

    def test_local_movie_real_encode_with_synthetic_data(self):
        out=rec.encode(((i,self.pic) for i in range(12)),Mock())
        self.assertEqual(out.stat().st_mode & 0o777,0o600)
        with av.open(str(out)) as movie:
            self.assertEqual(len(movie.streams),1)
            self.assertEqual(len(list(movie.decode(video=0))),12)
            self.assertAlmostEqual(movie.duration/av.time_base,1,places=1)

    def test_target_only_and_stop(self):
        self.assertIn('Verified recording video only',self.start())
        self.assertIn('Already recording',self.start())
        self.capture.assert_called_once_with(self.w)
        self.assertIn('display 3',self.r.run(step('recording_status'),lambda:True))
        self.assertIn('Saved video only',self.r.run(step('stop_recording'),lambda:True))
        self.assertEqual(len(list(self.folder.iterdir())),1)
        self.assertFalse(self.r.active())

    def test_stops_on_window_change(self):
        self.start()
        self.d.windows.return_value[0]['kCGWindowNumber']+=1
        self.r.thread.join(2)
        self.assertFalse(self.r.active())
        self.capture.assert_called_once_with(self.w)
        self.assertIn('Saved video only',self.r.status)

    def test_stops_on_display_change(self):
        self.start()
        self.d.displays.return_value=self.layout[:1]
        self.r.thread.join(2)
        self.assertFalse(self.r.active())
        self.capture.assert_called_once_with(self.w)

    def test_stops_on_share_end(self):
        self.start()
        self.s.stop.set()
        self.r.thread.join(2)
        self.assertFalse(self.r.active())
        self.assertIn('Saved video only',self.r.status)

    def test_native_filter_pins_owner_and_window_id(self):
        sc=Mock()
        first=Mock()
        first.windowID.return_value=self.w.wid
        first.isOnScreen.return_value=True
        first.windowLayer.return_value=0
        first.owningApplication.return_value.processID.return_value=self.w.pid
        other=Mock()
        other.windowID.return_value=self.w.wid+1
        content=Mock()
        content.windows.return_value=[first,other]
        sc.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_.side_effect=lambda a,b,f:f(content,None)
        with patch.dict(sys.modules,{'ScreenCaptureKit':sc}):
            self.assertTrue(callable(self.capture_original(self.w)))
            constructor=sc.SCContentFilter.alloc.return_value
            constructor.initWithDesktopIndependentWindow_.assert_called_once_with(first)
            first.owningApplication.return_value.processID.return_value=999
            with self.assertRaises(RuntimeError):self.capture_original(self.w)
            constructor.initWithDesktopIndependentWindow_.assert_called_once()
            sc.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_.assert_not_called()

    def test_approval_required(self):
        self.s.approve.return_value=False
        self.assertIn('not approved',self.start())
        self.capture.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_stale_view_or_changed_front_window(self):
        self.s.view.captured-=30
        self.assertIn('No recent',self.start())
        self.s.view.captured=time.monotonic()
        self.d.foreground.return_value=(999,'Different')
        self.assertIn('Focus changed',self.start())
        self.s.approve.assert_not_called()
        self.capture.assert_not_called()

    def test_changed_during_review(self):
        def change(*_):
            self.d.front_window.return_value=(999,self.w.box)
            return True
        self.s.approve.side_effect=change
        self.assertIn('Focus changed',self.start())
        self.capture.assert_not_called()

    def test_no_display_fallback_on_failure(self):
        self.capture.side_effect=RuntimeError()
        self.assertIn('Unable to verify',self.start())
        self.assertFalse(self.folder.exists())
        self.s.screen.get.assert_not_called()

    def test_invalid_output_cleanup(self):
        with self.assertRaises(ValueError):rec.encode([],Mock())
        self.assertFalse(list(self.folder.iterdir()))

    def test_schema_only_single_scoped_call(self):
        start=step('record_window','@2')
        for bad in [[start,step('click')],[step('record_window','Screen')],[step('record_window','@2',x=1)],
                    [step('stop_recording','@1')],[step('recording_status',text='arbitrary')]]:
            with self.assertRaises(ValueError):action_sequence.parse(dict(actions=bad))
        self.assertEqual(action_sequence.parse(dict(actions=[start])),start)

    def test_review_interrupt_is_not_decline(self):
        self.s.report.side_effect=lambda kind,v:v.answer(False) if kind=='local_review' else None
        for valid,state in [(Mock(side_effect=[True,False]),'interrupted'),(lambda:True,'declined')]:
            self.assertFalse(rec.request(self.s,'draft',self.w,valid))
            self.s.log.assert_called_with('review.result',kind='draft',state=state)
        self.d.activate.assert_not_called()

    def test_expired_or_cancelled_approval(self):
        self.assertFalse(rec.request(self.s,'record',self.w,lambda:True,timeout=0))
        review=self.s.report.call_args_list[0].args[1]
        review.answer(True)
        self.assertFalse(review.accepted)
        self.assertFalse(rec.request(self.s,'record',self.w,lambda:False))
        self.d.activate.assert_not_called()

    def test_approval_restores_only_from_own_panel(self):
        self.s.report.side_effect=lambda kind,v:v.answer(True) if kind=='local_review' else None
        self.d.foreground.return_value=(999,'Other')
        self.assertFalse(rec.request(self.s,'draft',self.w,lambda:True))
        self.d.activate.assert_not_called()
        self.d.foreground.return_value=(42,'GlidePilot')
        def activate(pid):self.d.foreground.return_value=(pid,'Example')
        self.d.activate.side_effect=activate
        self.assertTrue(rec.request(self.s,'draft',self.w,lambda:True))
        self.d.activate.assert_called_once_with(104)


@unittest.skipIf(sys.platform=='win32','Mac recorder')
class LiveDispatch(unittest.IsolatedAsyncioTestCase):
    async def test_recording_standalone_without_real_capture(self):
        fixture=test_action_sequence.Sequence()
        fixture.setUp()
        s=fixture.s
        s.recording=Mock(thread=Mock(),status='Verified previous recording saved.')
        s.recording.active.return_value=False
        s.recording.run.return_value='Verified recording video only.'
        await fixture.v.step('observe')
        self.assertNotIn('previous recording',str(fixture.c.channel.send.call_args_list))
        result=await fixture.run_plan(step('record_window','@1'))
        self.assertEqual(result['status'],'verified',result)
        s.recording.run.assert_called_once()
        s.close()
        s.recording.finish.assert_called_once()
