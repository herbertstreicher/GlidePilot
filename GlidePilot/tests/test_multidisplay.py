"""Offline tests with the actual two-display layout from the Safari failure."""
import threading,unittest,time
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
from PIL import Image
import test_goals, test_workspace_control
from display_map import DesktopMap,pointer,stable
from display_capture import DesktopCapture

from live_api import LiveError
from mac_actions import snapshot
from workspace_control import foreground_frame
LAYOUT=((3,False,(0,0,3008,1692)),(1,True,(-1710,0,1710,1112)))
class Geometry(unittest.TestCase):
    def setUp(self):
        self.m=DesktopMap(LAYOUT)
    def test_orientation_and_seam(self):
        self.assertEqual(self.m.bounds,(-1710,0,4718,1692))
        self.assertEqual(self.m.tile(LAYOUT[1])[2],self.m.tile(LAYOUT[0])[0])
        self.assertTrue(stable(self.m,LAYOUT[::-1]))
        self.assertTrue(all(x%2==0 for x in self.m.size))
        for x,did in [(0,1),(362,1),(363,3),(1000,3)]:
            self.assertEqual(pointer(self.m,LAYOUT,NS(x=x,y=0))[0][0],did)
    def test_different_resolution_tiles_and_gap(self):
        im=self.m.compose({1:Image.new('RGB',(802,520),'blue'),3:Image.new('RGB',(1204,678),'red')})
        self.assertEqual(im.getpixel((100,100)),(0,0,255))
        self.assertEqual(im.getpixel((im.width-100,100)),(255,0,0))
        self.assertEqual(im.getpixel((100,im.height-50)),(22,25,32))
        self.assertIsNone(pointer(self.m,LAYOUT,NS(x=20,y=900))[0])
    def test_above_and_offset(self):
        layout=((8,True,(0,0,1000,800)),(7,False,(-250,-800,1500,800)))
        self.assertEqual(pointer(DesktopMap(layout),layout,NS(x=500,y=250))[1],(500,-400))
        self.assertIsNone(pointer(DesktopMap(layout),layout,NS(x=0,y=750))[0])
    def test_single(self):
        self.assertEqual(DesktopMap(LAYOUT[:1]).bounds,LAYOUT[0][2])
    def test_disconnect(self):
        cap=DesktopCapture.__new__(DesktopCapture)
        cap.driver=Mock()
        cap.scope=self.m
        cap.driver.displays.return_value=LAYOUT[:1]
        with self.assertRaises(LiveError): cap.validate()
        self.assertEqual(pointer(self.m,LAYOUT[:1],NS(x=800,y=500)),(None,None))
    def test_arrangement_changed(self):
        self.assertFalse(stable(self.m,(LAYOUT[0],(1,True,(-1710,50,1710,1112)))))
class Routing(unittest.TestCase):
    def setUp(self):
        self.case=c=test_goals.Goals()
        c.setUp()
        self.s,self.d=c.s,c.d
        self.d.displays.return_value=LAYOUT
        self.s.did=DesktopMap(LAYOUT)
        c.rows={21:(100,30,1400,850),22:(-1600,50,1200,800)}
        c.owner={100:'Safari',101:'TextEdit'}
        c.apps={21:101,22:100}
        self.d.foreground.return_value=(101,'TextEdit')
        self.d.activate.side_effect=lambda pid:setattr(self.d.foreground,'return_value',(pid,c.owner[pid]))
        self.s.screen=Mock()
        self.s.screen.get.return_value=Image.new('RGB',self.s.did.size,'white')
        self.s.picture()
        ctx=patch('mac_actions.ax_context',return_value=('AXWindow','',''))
        ctx.start()
        self.addCleanup(ctx.stop)
    def test_inventory(self):
        out=self.case.execute(self.case.args('observe'))
        self.assertIn('Safari',out)
        self.assertIn('TextEdit',out)
        self.assertIn('23, 30, 254, 473, 1',out)
        self.assertIn('384, 18, 297, 502, 3',out)
        self.assertIn('display 3',out)
    def test_automatic_focus_and_keys_both_ways(self):
        for app,pid in [('Safari',100),('TextEdit',101)]:
            result=self.case.execute(self.case.args('key',app,'cmd+f'),'Find in '+app)
            self.assertIn('Delivered',result)
            self.assertEqual(self.d.execute.call_args.args[1].target_pid,pid)
            self.assertEqual(foreground_frame(self.d,self.s.did).target_pid,pid)
    def test_click_reference_both_ways(self):
        for ref,w in reversed(list(self.case.index.scan().items())):
            x=160 if w.pid==100 else 530
            result=self.case.execute(dict(self.case.args('click',ref),x=x,y=200),'Click the button')
            self.assertIn('Delivered',result)
            frame=self.d.execute.call_args.args[1]
            self.assertEqual(frame.window_id,w.wid)
            self.assertEqual(frame.bounds,self.s.did.bounds)
            pos=self.d.guard_input.call_args.args[1]
            self.assertAlmostEqual(pos[0],-1710+4718*x/1000)
    def test_same_app_on_both(self):
        self.case.apps[22]=101
        def raise_it(el,action):
            self.case.rows=dict(reversed(list(self.case.rows.items())))
            return 0
        self.d.ax.AXUIElementPerformAction.side_effect=raise_it
        out=self.case.execute(dict(self.case.args('click','TextEdit'),x=130,y=240),'Click this button')
        self.assertIn('Delivered',out)
        self.assertEqual(self.d.execute.call_args.args[1].window_id,22)
    def test_close_across_both(self):
        refs=','.join(self.case.index.scan())
        self.assertIn('Verified',self.case.execute(self.case.args('close_window',refs),'Close both'))
        self.assertFalse(self.case.rows)
    def test_gap_is_no_input(self):
        self.case.execute(dict(self.case.args('click','Safari'),x=100,y=910),'Click this')
        self.d.activate.assert_not_called()
        self.d.execute.assert_not_called()
    def test_unplug_after_observe(self):
        r=next(iter(self.case.index.scan()))
        self.d.displays.return_value=LAYOUT[:1]
        self.case.execute(self.case.args('close_window',r),'Close this')
        self.assertFalse(self.case.operations)
        self.assertFalse(self.case.index.scan())
    def test_clipped_stays_guarded(self):
        self.case.rows[22]=(-300,0,1200,800)
        self.d.activate(100)
        self.assertIsNone(snapshot(self.d,self.s.did,'Safari'))
        self.assertEqual(len(self.case.index.scan()),1)
    def test_both_models_receive_map(self):
        conf=self.s.session()
        for instr in [conf['instructions'],conf['delegation']['responses']['instructions']]:
            self.assertIn(self.s.did.describe(),instr)
        self.s.actions=False
        self.assertIn(self.s.did.describe(),self.s.session()['instructions'])
    def test_dock_across_both(self):
        c=test_workspace_control.Workspace()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.s.did=DesktopMap(c.d.displays())
        for x,point in [(250,(-500.,772.)),(750,(500.,772.))]:
            self.assertIn('Delivered',c.run_step(dict(c.surface(),x=x),'Click Calendar in the dock'))
            self.assertEqual(c.d.q.CGEventCreateMouseEvent.call_args.args[2],point)
