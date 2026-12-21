"""Demo overlay and local rehearsal with synthetic displays and video."""
import sys
import threading
import tempfile
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

import av
from PIL import Image
import demo_panel as demo
from display_map import DesktopMap
import visual_loop
import window_recording as rec


class Geometry(unittest.TestCase):
    def test_offset_screen_full_screen_and_menu(self):
        frame=(-1710,580,1710,1112)
        visible=(-1710,580,1710,1074)
        for corner in demo.CORNERS:
            x,y=demo.position(frame,visible,corner)
            self.assertTrue(-1710<=x<=-demo.WIDTH)
            self.assertTrue(580<=y<=1654-demo.HEIGHT)
            self.assertEqual((x,y),demo.position(frame,frame,corner))
        self.assertEqual(len({demo.position(frame,visible,c) for c in demo.CORNERS}),4)

    def test_invalid_corner_and_size(self):
        for c in ('Bad','Top left'):
            with self.assertRaises(ValueError):demo.position((0,0,90,90),(0,0,90,90),c)

    def test_passive_panel_only(self):
        d=Mock(platform='mac',own_pid=42)
        def row(pid,wid):
            return dict(kCGWindowOwnerPID=pid,kCGWindowNumber=wid,kCGWindowLayer=4,
                        kCGWindowBounds=dict(X=0,Y=0,Width=100,Height=100))
        d.windows.return_value=[row(42,7),row(42,9),row(51,7)]
        with patch.object(visual_loop,'passive_panel',7):
            rows=visual_loop.stack(d)
            self.assertEqual([(r[0],r[1]) for r in rows],[(42,9),(51,7)])
            self.assertIsNone(visual_loop.hit(rows,(10,10),(1,True,(0,0,100,100)),d))
            self.assertEqual(visual_loop.hit(rows[1:],(10,10),(1,True,(0,0,100,100)),d)[0],51)

    def test_short_caption(self):
        self.assertEqual(demo.short('old text   then a correction',14),'… a correction')
        self.assertEqual(demo.short('A\nB',20),'A B')


@unittest.skipIf(sys.platform=='win32','Mac only')
class Rehearsal(unittest.TestCase):
    def setUp(self):
        self.output=Path(self.enterContext(tempfile.TemporaryDirectory()))/'video'
        self.enterContext(patch.object(rec,'FOLDER',self.output))
        self.layout=((3,False,(0,0,600,480)),(1,True,(-400,0,400,300)))
        self.s=SimpleNamespace(driver=Mock(),did=DesktopMap(self.layout),approve=Mock(return_value=True),
                               report=Mock(),log=Mock(),closed=False,stop=threading.Event())
        self.s.driver.displays.return_value=self.layout
        self.rec=rec.Recorder(self.s)
        self.addCleanup(self.rec.finish)
        self.grab=self.enterContext(patch.object(rec,'capture_display',
                       return_value=lambda:Image.new('RGB',(400,300),'navy')))

    def test_builtin_only_and_video_only(self):
        self.assertIn('Verified recording',self.rec.rehearsal(1,lambda:True))
        self.assertIn('Saved video only',self.rec.finish())
        self.grab.assert_called_once_with(rec.DisplayTarget(self.layout[1]))
        self.s.driver.activate.assert_not_called()
        with av.open(str(next(self.output.glob('*.mp4')))) as movie:
            self.assertEqual([s.type for s in movie.streams],['video'])
            self.assertEqual(next(movie.decode(video=0)).to_image().size,(400,300))

    def test_decline_or_wrong_target(self):
        for did in (3,100):
            self.assertIn('Stopped',self.rec.rehearsal(did,lambda:True))
        self.s.approve.assert_not_called()
        self.s.approve.return_value=False
        self.assertIn('cancelled',self.rec.rehearsal(1,lambda:True))
        self.grab.assert_not_called()

    def test_changed_after_approval(self):
        self.s.driver.displays.side_effect=[self.layout,self.layout[:1]]
        self.assertIn('changed',self.rec.rehearsal(1,lambda:True))
        self.grab.assert_not_called()

    def test_active_clip_never_retargeted(self):
        self.rec.rehearsal(1,lambda:True)
        self.assertIn('Stopped',self.rec.rehearsal(1,lambda:True))
        self.assertEqual(self.s.approve.call_count,1)
        self.s.stop.set()
        self.rec.thread.join(3)
        self.assertFalse(self.rec.active())

    def test_demo_hint_only_when_enabled(self):
        import test_action_sequence
        f=test_action_sequence.Sequence()
        f.setUp()
        self.assertNotIn('passive GlidePilot',f.s.session()['instructions'])
        f.s.demo_display=1
        config=f.s.session()
        for item in (config,config['delegation']['responses']):
            self.assertIn('built-in display 1',item['instructions'])
            self.assertIn('Never record without a request',item['instructions'])


class Video(unittest.TestCase):
    def test_stays_fixed_through_transition_and_moves_or_disables(self):
        layer=demo.VideoLayer(1,42)
        tile=Image.new('RGBA',(332,154),'red')
        layer.snapshot=(tile,1360,60,1710,1112)
        for x in (1360,910,310,-200,1360):
            frame=Image.new('RGB',(855,556),'white')
            frame.paste('blue',(x//2,0,x//2+50,50))
            self.assertEqual(layer.composite(frame).getpixel((681,31)),(255,0,0))
            self.assertEqual(frame.getpixel((679,31)),(255,255,255))
        layer.snapshot=(tile,18,60,1710,1112)
        self.assertEqual(layer.composite(Image.new('RGB',(1710,1112))).getpixel((19,61)),(255,0,0))
        layer.snapshot=None
        self.assertEqual(layer.composite(Image.new('RGB',(1710,1112))).getpixel((19,61)),(0,0,0))

    def test_only_exclude_this_process_and_panel_on_builtin(self):
        target=rec.DisplayTarget((1,True,(-1710,0,1710,1112)))
        layer=demo.VideoLayer(1,42)
        layer.snapshot=(Image.new('RGBA',(332,154),'red'),18,60,1710,1112)
        sc,content,d,own,other=Mock(),Mock(),Mock(),Mock(),Mock()
        content.displays.return_value=[d]
        d.displayID.return_value=1
        own.windowID.return_value=other.windowID.return_value=42
        own.owningApplication.return_value.processID.return_value=rec.os.getpid()
        other.owningApplication.return_value.processID.return_value=rec.os.getpid()+1
        content.windows.return_value=[other,own]
        with patch.dict(sys.modules,{'ScreenCaptureKit':sc}),patch.object(rec,'shareable',return_value=content), \
                patch.object(rec,'frame_reader',return_value=lambda:Image.new('RGB',(1710,1112))):
            self.assertEqual(rec.capture_display(target,layer)().getpixel((19,61)),(255,0,0))
            sc.SCContentFilter.alloc.return_value.initWithDisplay_excludingWindows_.assert_called_once_with(d,[own])
            content.windows.return_value=[other]
            with self.assertRaises(RuntimeError):rec.capture_display(target,layer)
            with self.assertRaises(RuntimeError):rec.capture_display(rec.DisplayTarget((1,False,(0,0,1710,1112))),layer)
