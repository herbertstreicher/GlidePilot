import unittest,asyncio,time,threading,json
from unittest.mock import Mock,patch
from drag_control import drag_args,route,trajectory,send_drag,placement
from desktop import contains,MacDesktop
from display_map import DesktopMap
from live_desktop import DesktopSource
import test_goals
from PIL import Image

RIGHT=(3,False,(0,0,3008,1692))
LEFT=(1,True,(-1710,0,1710,1112))
ARGS=dict(source='@1',destination='@2',x=695,y=200,end_x=195,end_y=200)
class Routing(unittest.TestCase):
    def check(self,a,b,start,end):
        for i,j,x,y in [(a,b,start,end),(b,a,end,start)]:
            steps=list(trajectory(route(i,j,x,y)))
            self.assertTrue(all(contains(i[2],p) or contains(j[2],p) for p in steps))
            self.assertEqual(steps[-1],y)
    def test_negative_origin_and_gap(self):self.check(LEFT,RIGHT,(-300,880),(150,1500))
    def test_vertical(self):self.check((2,True,(-1000,-850,1200,850)),RIGHT,(-940,-800),(2530,1500))
    def test_one_display(self):self.check(LEFT,LEFT,(-300,400),(-1200,700))
    def test_no_seam(self):self.assertFalse(route(LEFT,(2,True,(900,0,320,400)),(-100,200),(940,250)))
    def test_position(self):
        self.assertEqual(placement(LEFT,(200,400,800,400),(-20,900)),(-800,700))
        self.assertIsNone(placement(LEFT,(0,0,2400,1300),(-800,500)))
    def test_parameters(self):
        self.assertEqual(drag_args(ARGS)['kind'],'drag')
        for change in [dict(x=-1),dict(end_x=True),dict(y=1001),dict(destination='@7,@8'),dict(source='Dock'),dict(destination='Finder'),dict(kind='drag'),dict(source=None)]:
            with self.assertRaises(ValueError):drag_args(dict(ARGS,**change))

class Gesture(unittest.TestCase):
    def setUp(self):
        q=self.q=Mock()
        q.CGEventSourceButtonState.return_value=False
        q.CGEventCreateKeyboardEvent.side_effect=lambda src,k,down:('esc',down)
        q.CGEventCreateMouseEvent.side_effect=lambda src,k,p,b:(k,p)
        self.events=[]
        q.CGEventPost.side_effect=lambda tap,e:self.events.append(e)
        self.pts=[(-70,30),(500,80)]
        p=patch('drag_control.time.sleep')
        p.start();self.addCleanup(p.stop)
    def gesture(self,valid=lambda:True,ready=lambda:True,drop=lambda:True):
        return send_drag(self.q,self.pts,valid,ready,drop)
    def test_complete(self):
        self.assertIn('Delivered',self.gesture())
        self.assertEqual(self.events[1],(self.q.kCGEventLeftMouseDown,self.pts[0]))
        self.assertTrue(all(e[0]==self.q.kCGEventLeftMouseDragged for e in self.events[2:-1]))
        self.assertEqual(self.events[-1],(self.q.kCGEventLeftMouseUp,self.pts[-1]))
    def test_stop_before_down(self):
        self.gesture(ready=lambda:False)
        self.assertEqual(len(self.events),1)
    def test_button_in_use(self):
        self.q.CGEventSourceButtonState.return_value=True
        self.gesture()
        self.assertFalse(self.events)
    def test_stop_mid_drag(self):
        self.assertIn('Cancelled',self.gesture(valid=lambda:len(self.events)<5))
        self.assertEqual(self.events[-3:-1],[('esc',True),('esc',False)])
        self.assertEqual(self.events[-1][0],self.q.kCGEventLeftMouseUp)
    def test_changed_destination(self):
        self.assertIn('Covered',self.gesture(drop=lambda:False))
        self.assertEqual(self.events[-1][0],self.q.kCGEventLeftMouseUp)
    def test_exception_release(self):
        def fault():raise RuntimeError()
        with self.assertRaises(RuntimeError):self.gesture(drop=fault)
        self.assertEqual(self.events[-1][0],self.q.kCGEventLeftMouseUp)

class FocusAndDispatch(unittest.TestCase):
    def setUp(self):
        c=self.case=test_goals.Goals()
        c.setUp()
        s=self.s=c.s
        d=self.d=c.d
        d.target_only=False
        d.input_allowed.return_value=True
        s.did=DesktopMap(d.displays())
        c.rows[22]=(-900,50,440,340)
        c.index.scan()
        s.screen=Mock()
        s.screen.get.return_value=Image.new('RGB',s.did.size,'white')
        s.picture()
    def drag(self,**kw):return self.case.execute(drag_args(dict(ARGS,**kw)))
    def test_missing_reference(self):self.assertIn('Position',self.drag(source='@7'))
    def test_scope(self):
        self.d.target_only=True
        self.assertIn('No action',self.drag())
    def test_stale(self):
        self.s.latest=(time.monotonic()-8,self.s.latest[1])
        self.assertIn('No recent',self.drag())
    def test_changed_pixels(self):
        self.s.screen.get.return_value=Image.new('RGB',self.s.did.size,'black')
        self.assertIn('visible',self.drag())
    def test_covered(self):
        self.case.rows[23]=self.case.rows[22]
        self.case.apps[23]=100
        self.case.rows=dict(reversed(list(self.case.rows.items())))
        self.d._dock_layer.return_value=False
        self.d.front_window.side_effect=lambda pid:(21,self.case.rows[21])
        self.assertIn('Covered',self.drag())
    def test_display_lost(self):
        self.d.displays.return_value=self.d.displays()[:1]
        self.assertIn('Cancelled',self.drag())
    def test_native_focus_retry(self):
        self.d.foreground.return_value=(101,'Other')
        def activate(pid):
            if self.d.activate.call_count>=2:self.d.foreground.return_value=(100,'Terminal')
        self.d.activate.side_effect=activate
        with patch('window_index.time.sleep'):
            self.assertIn('Verified',self.case.execute(self.case.args('focus_window','@1')))
    def test_stale_workspace(self):
        d=self.d
        d.ax.AXIsProcessTrusted.return_value=True
        d.ax.AXUIElementCopyAttributeValue.side_effect=lambda *a:(0,('win',21))
        self.assertEqual(MacDesktop.foreground(d),(100,'Terminal'))
        d.workspace.frontmostApplication.assert_not_called()
    def test_live_drag_tool(self):
        async def run():
            item=dict(type='function_call',name='mac_drag',call_id='g',arguments=json.dumps(ARGS))
            self.s.backend(self.case.c,dict(type='response.output_item.done',item=item,response_id='r'))
            await asyncio.gather(*list(self.case.c.work))
        self.s.screen=None
        with patch.object(self.s.controls,'run',return_value='Delivered drag') as action:
            asyncio.run(run())
            self.assertEqual(action.call_args.args[0],dict(ARGS,kind='drag'))
    def test_drag_endpoints(self):
        with patch('drag_control.send_drag',return_value='Delivered drag') as gesture:
            self.assertIn('Delivered',self.drag())
            pts=gesture.call_args.args[1]
            self.assertEqual(pts[0],(390,160))
            self.assertEqual(pts[-1],(-610,160))
