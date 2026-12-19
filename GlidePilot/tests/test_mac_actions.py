import asyncio,json,threading,time,unittest
from unittest.mock import Mock,patch
from PIL import Image
from live_desktop import DesktopSource,config
from live_probe import ActionProbe
from mac_actions import validate,resolve_app,snapshot

def args(kind='click',app='Calculator',text='Seven',x=300,y=500,delta=0):
    return dict(app=app,kind=kind,text=text,x=x,y=y,delta=delta,risk='routine',reason='Select seven')

class MacActions(unittest.TestCase):
    def setUp(self):
        self.d=Mock(own_pid=200,separate_spaces=True)
        self.d.foreground.return_value=(10,'Calculator')
        self.d.front_window.return_value=(42,(-950,250,720,480))
        self.d.displays.return_value=((4,True,(-1000,0,1000,800)),(5,False,(0,0,1500,900)))
        self.s=DesktopSource(self.d,4,None,True,self.report,threading.Event())
        self.s.screen=Mock()
        self.s.screen.get.return_value=Image.new('RGB',(900,640),'white')
        self.s.picture()
        self.reviews=[]
        self.ax=patch('mac_actions.ax_context',return_value=('AXButton','','Seven'))
        self.check=self.ax.start()
        self.addCleanup(self.ax.stop)
    def report(self,k,v):
        if k=='review':
            self.reviews.append(v.description)
            raise AssertionError('Unexpected review')
    def run_step(self,a,spoken='Click seven'):
        return self.s.controls.run(a,threading.Event(),time.monotonic()+5)
    def test_backend(self):
        r=config(True)['delegation']['responses']
        self.assertFalse(r.get('include_input_audio',False))
        self.assertEqual({t['name'] for t in r['tools']},{'mac_control','mac_drag','mac_files','mac_keyboard'})
        self.assertEqual(ActionProbe(Mock(),threading.Event()).session()['delegation']['responses']['tools'],r['tools'])
    def test_click_and_display(self):
        self.assertIn('Delivered',self.run_step(args()))
        self.d.execute.assert_called_once()
        action,frame,stop=self.d.execute.call_args.args
        self.assertEqual(frame.bounds,(-1000,0,1000,800))
        self.assertEqual(frame.window_id,42)
        self.assertFalse(self.reviews)
        self.assertIsNone(snapshot(self.d,5,'Calculator'))
    def test_different_app(self):
        self.run_step(args(app='Calendar'))
        self.d.execute.assert_not_called()
    def test_offscreen(self):
        self.run_step(args(x=980))
        self.d.front_window.return_value=(42,(-950,250,1100,480))
        self.run_step(args())
        self.d.execute.assert_not_called()
    def test_changed_frame(self):
        self.s.screen.get.return_value=Image.new('RGB',(900,640),'black')
        self.run_step(args())
        self.d.execute.assert_not_called()
    def test_obscured(self):
        self.d.guard_input.side_effect=RuntimeError('Covered')
        with self.assertRaises(RuntimeError): self.run_step(args())
        self.d.execute.assert_not_called()
    def test_pointer_uses_position(self):
        self.check.return_value=('AXButton','','Continue')
        self.run_step(args(text='Next'))
        self.d.execute.assert_called_once()
    def test_types_directly(self):
        self.check.return_value=('AXTextField','','')
        self.run_step(args('type',text='Hello',x=0,y=0),'Write hello')
        self.assertFalse(self.reviews)
        self.assertEqual(self.d.execute.call_args.args[0].text,'Hello')
    def test_changed_target(self):
        self.d.front_window.side_effect=[(42,(-950,250,720,480)),(46,(-800,300,540,400))]
        self.run_step(args('key',text='cmd+w',x=0,y=0),'Close window')
        self.d.execute.assert_not_called()
    def test_secure(self):
        self.check.return_value=('AXTextField','AXSecureTextField','')
        self.run_step(args('type',text='hello',x=0,y=0))
        self.d.execute.assert_not_called()
    def test_keyboard(self):
        self.run_step(args('key',text='cmd+n',x=0,y=0),'Open a new window')
        self.assertEqual(self.d.execute.call_args.args[0].key,'cmd+n')
        self.assertFalse(self.reviews)
    def test_invalid(self):
        for bad in [args(app='file:///tmp/foo'),args(app='../Bad'),args(app='GlidePilot'),args(x=-5),args(y=True),args(kind='script'),args('key',text='cmd+unknown',x=0,y=0),args('type',text='abc\n',x=0,y=0)]:
            with self.assertRaises(ValueError): validate(bad)
    def test_open_installed(self):
        import sys
        if sys.platform!='darwin': self.skipTest('Mac fixture')
        for name in ('Calculator','Preview','Calendar','Music'):
            path=resolve_app(self.d,name)
            self.assertEqual(path.stem,name)
    @patch('mac_actions.open_app',return_value='Active app: Calculator')
    def test_new_app_by_voice(self,op):
        self.run_step(args(kind='open_app',text='',x=0,y=0),'Open Calculator')
        op.assert_called_once()
        self.assertFalse(self.reviews)
    def test_cancel_before_send(self):
        self.d.guard_input.side_effect=lambda *args:self.s.stop.set()
        self.run_step(args('key',text='cmd+w',x=0,y=0),'Close a window')
        self.d.execute.assert_not_called()
