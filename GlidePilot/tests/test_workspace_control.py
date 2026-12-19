"""Offline keyboard, routing, system hit tests and recovery. Never post real input."""
import asyncio,json,threading,time,unittest
from unittest.mock import Mock,MagicMock,patch
from PIL import Image
from desktop import MacDesktop
from live_desktop import DesktopSource
from mac_actions import validate,resolve_app
from workspace_control import system_hit

class Workspace(unittest.TestCase):
    def setUp(self):
        self.d=d=MagicMock(own_pid=99,separate_spaces=True)
        d.foreground.return_value=(50,'Finder')
        d.front_window.return_value=(201,(-900,10,800,700))
        d.displays.return_value=((2,False,(-1000,0,1000,800)),(1,True,(0,0,1000,800)))
        self.s=s=DesktopSource(d,2,None,True,Mock(),threading.Event())
        self.c=Mock(work=set(),deadline=time.monotonic()+70)
        self.ctx=patch('mac_actions.ax_context',return_value=('AXWindow','',''))
        self.ax=self.ctx.start()
        self.addCleanup(self.ctx.stop)
    def plan(self,kind,app='Frontmost',text='',x=0,y=0):
        return dict(kind=kind,app=app,text=text,x=x,y=y,delta=0,risk='routine',reason='Use the Mac')
    def run_step(self,a,spoken):
        return self.s.controls.run(a,threading.Event(),self.c.deadline)
    def test_observe(self):
        out=self.run_step(self.plan('observe'),'Find that app')
        self.assertIn('Finder',out)
        self.assertIn('100, 12, 800, 875',out)
        self.d.execute.assert_not_called()
    def test_mac_chords(self):
        for phrase,key in [('Take a screenshot','cmd+shift+3'),('Put the selected app in my start bar','ctrl+shift+cmd+t'),
                           ('Go to Utilities','cmd+shift+u'),('Show applications','cmd+shift+a')]:
            self.assertIn('Delivered',self.run_step(self.plan('key',text=key),phrase))
            self.assertEqual(self.d.execute.call_args.args[0].key,key)
    def test_real_event_builder_mock_quartz(self):
        q=self.d.q
        q.kCGEventFlagMaskCommand=1
        q.kCGEventFlagMaskControl=2
        q.kCGEventFlagMaskShift=4
        self.d.target_only=False
        self.d.execute.side_effect=lambda *args:MacDesktop.execute(self.d,*args)
        for word,key,code,mask in [('Take a screenshot','cmd+shift+3',20,5),('Put this in the Dock','ctrl+shift+cmd+t',17,7)]:
            self.assertIn('Delivered',self.run_step(self.plan('key',text=key),word))
            self.assertEqual([c.args[1:] for c in q.CGEventCreateKeyboardEvent.call_args_list[-2:]],[(code,True),(code,False)])
            self.assertEqual(q.CGEventSetFlags.call_args.args[1],mask)
        self.assertEqual(q.CGEventPost.call_count,4)
    def test_windowless_front(self):
        self.d.front_window.side_effect=RuntimeError('No visible target window. Bring it forward and try again.')
        self.assertIn('Delivered',self.run_step(self.plan('key',text='cmd+shift+a'),'Show Applications'))
        self.assertIsNone(self.d.execute.call_args.args[1].window_id)
    def test_actual_installed_paths_mock_selection(self):
        import sys
        if sys.platform!='darwin': self.skipTest('Mac app inventory')
        for name in ('Screenshot','Calculator','Calendar','Music'):
            result=self.run_step(self.plan('reveal_app',name),'Find that application and put it on my start bar')
            self.assertIn('Requested Finder selection',result)
            path=self.d.workspace.selectFile_inFileViewerRootedAtPath_.call_args.args[0]
            self.assertTrue(path.endswith('/'+name+'.app'))
            self.assertTrue(path.startswith('/System/Applications/'))
    @patch('subprocess.run')
    def test_background_utility(self,launch):
        import sys
        if sys.platform!='darwin':self.skipTest('Mac app inventory')
        self.assertIn('background utility',self.run_step(self.plan('open_app','Screenshot'),'Open the screenshot app'))
        launch.assert_called_once()
        self.d.execute.assert_not_called()
    def test_no_input_in_view_only_mode(self):
        self.s.actions=False
        self.run_step(self.plan('key',text='cmd+shift+3'),'Take a screenshot')
        self.d.execute.assert_not_called()
    def test_no_action_on_wrong_display(self):
        self.s.did=1
        self.run_step(self.plan('key',text='cmd+shift+3'),'Take a screenshot')
        self.d.execute.assert_not_called()
    def test_no_action_on_changed_focus(self):
        self.d.foreground.side_effect=[(50,'Finder'),(77,'Mail')]
        self.run_step(self.plan('key',text='cmd+shift+3'),'Take a screenshot')
        self.d.execute.assert_not_called()
    def test_no_action_on_secure_field(self):
        self.ax.return_value=('AXTextField','AXSecureTextField','Secure')
        self.run_step(self.plan('key',text='cmd+shift+3'),'Take a screenshot')
        self.d.execute.assert_not_called()
    def test_generic_search(self):
        self.ax.return_value=('AXTextField','AXSearchField','Search')
        self.assertIn('Delivered',self.run_step(self.plan('type','Finder','Screenshot'),'Put the screenshot application in my start bar'))
    def surface(self):
        self.s.screen=Mock()
        self.s.screen.get.return_value=Image.new('RGB',(900,720),'white')
        self.s.picture()
        ax=self.d.ax
        ax.AXUIElementCopyElementAtPosition.return_value=(0,Mock())
        ax.AXUIElementGetPid.return_value=(0,25)
        self.values={'AXRole':'AXDockItem','AXTitle':'Calendar'}
        ax.AXUIElementCopyAttributeValue.side_effect=lambda el,key,out:(0,self.values.get(key))
        app=self.d.running.runningApplicationWithProcessIdentifier_.return_value
        app.bundleIdentifier.return_value='com.apple.dock'
        app.localizedName.return_value='Dock'
        return self.plan('click','Dock','Calendar',500,965)
    def test_dock_verified(self):
        a=self.surface()
        self.assertIn('Delivered',self.run_step(a,'Click Calendar in the dock'))
        self.assertEqual(self.d.q.CGEventPost.call_count,3)
        self.assertEqual(self.d.q.CGEventCreateMouseEvent.call_args.args[2],(-500.,772.))
    def test_dock_moved(self):
        a=self.surface()
        self.d.q.CGEventPost.side_effect=lambda *args:self.values.update(AXTitle='Different item')
        self.assertIn('Focus changed',self.run_step(a,'Click Calendar in the dock'))
        self.assertEqual(self.d.q.CGEventPost.call_count,1)
    def test_dock_wrong_owner(self):
        a=self.surface()
        self.d.running.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value='someone.else'
        self.run_step(a,'Click Calendar')
        self.d.q.CGEventPost.assert_not_called()
    async def sequence(self,proposals):
        for i,p in enumerate(proposals):
            item=dict(type='function_call',name='mac_control',arguments=json.dumps(p),call_id=str(i))
            self.s.backend(self.c,dict(type='response.output_item.done',item=item))
            await asyncio.gather(*list(self.c.work))
    def test_replan_after_missed_click(self):

        asyncio.run(self.sequence([self.plan('click','Music','File',500,100),self.plan('observe'),
                                  self.plan('key','Finder','ctrl+shift+cmd+t')]))
        self.assertEqual(len(self.c.send.call_args_list),6)
        self.d.execute.assert_called_once()
        self.assertEqual(self.d.execute.call_args.args[0].key,'ctrl+shift+cmd+t')
    def test_recovery_uses_model_input(self):
        asyncio.run(self.sequence([self.plan('click','Music','Next',x,200) for x in range(100,107)]
                                  +[self.plan('key','Finder','cmd+n')]))
        self.d.execute.assert_called_once()
    def test_raise_window_no_mouse_events(self):
        self.surface()
        d=self.d
        win={'kCGWindowBounds':dict(X=-900,Y=10,Width=800,Height=700),'kCGWindowNumber':201,
             'kCGWindowOwnerPID':50,'kCGWindowLayer':0}
        d.windows.return_value=[win]
        d.running.runningApplicationWithProcessIdentifier_.return_value.localizedName.return_value='Finder'
        d.ax.AXUIElementGetPid.return_value=(0,50)
        self.values['AXWindow']=Mock()
        self.assertIn('Window verified',self.run_step(self.plan('raise_window','Finder','',200,300),'Switch to that window'))
        d.ax.AXUIElementPerformAction.assert_called_once()
        d.q.CGEventPost.assert_not_called()
    def test_refuse_hidden_window(self):
        self.surface()
        self.d.windows.return_value=[{'kCGWindowBounds':dict(X=-900,Y=10,Width=800,Height=700),
             'kCGWindowNumber':99,'kCGWindowOwnerPID':99,'kCGWindowLayer':0}]
        self.run_step(self.plan('raise_window','Finder','',200,300),'Switch to that window')
        self.d.activate.assert_not_called()
    def test_distinct_calls_are_not_deduplicated(self):

        asyncio.run(self.sequence([self.plan('key',text='cmd+shift+3'),self.plan('key','Finder','shift+cmd+3')]))
        self.assertEqual(self.d.execute.call_count,2)
    def test_observation_after_input(self):
        self.s.screen=Mock()
        self.s.screen.get.return_value=Image.new('RGB',(900,720),'white')
        self.s.picture()

        async def run():
            async def frames():
                for i in range(11):
                    await asyncio.sleep(.07)
                    self.s.picture()
            await asyncio.gather(frames(),self.sequence([self.plan('key',text='cmd+shift+a')]))
        asyncio.run(run())
        response=json.loads(self.c.send.call_args_list[0].args[0]['item']['output'])
        self.assertIn('Front window on selected display: Finder',response['result'])
        self.assertNotIn('No fresh video',response['result'])
    def test_panel_frontmost_system_key_only(self):
        self.d.foreground.return_value=(99,'GlidePilot')
        self.assertIn('Delivered',self.run_step(self.plan('key',text='cmd+shift+3'),'Take a screenshot'))
        self.run_step(self.plan('key',text='cmd+shift+t'),'Reopen the tab')
        self.d.execute.assert_called_once()
