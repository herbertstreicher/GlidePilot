"""Exercise the real Stream dispatcher against fake window server and Accessibility APIs."""
import asyncio,json,time,threading,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from live_desktop import DesktopSource
from mac_actions import matches,validate

class Goals(unittest.TestCase):
    def setUp(self):
        self.rows={21:(10,50,450,340),22:(510,50,450,340)}
        self.apps={21:100,22:100}
        self.owner={100:'Terminal',101:'Other'}
        self.operations=[]
        d=self.d=Mock(own_pid=42,separate_spaces=True)
        d.displays.return_value=((3,False,(0,0,1000,800)),(4,True,(-1000,0,1000,800)))
        d.foreground.return_value=(100,'Terminal')
        d.front_window.side_effect=lambda pid:next((i,b) for i,b in self.rows.items() if self.apps[i]==pid)
        d.running.runningApplicationWithProcessIdentifier_.side_effect=lambda pid:NS(localizedName=lambda:self.owner[pid])
        d.windows.side_effect=lambda:[dict(kCGWindowNumber=i,kCGWindowOwnerPID=self.apps[i],kCGWindowLayer=0,
            kCGWindowBounds=dict(zip(('X','Y','Width','Height'),box))) for i,box in self.rows.items()]
        self.ax=ax=d.ax
        ax.kAXErrorInvalidUIElement=-25202
        ax.AXUIElementCreateApplication.side_effect=lambda pid:('app',pid)
        ax.AXUIElementGetPid.side_effect=lambda el,out:(0,self.apps[el[1]])
        ax.AXUIElementCopyAttributeValue.side_effect=self.attr
        ax.AXValueGetValue.side_effect=lambda obj,t,v:(True,obj)
        ax.AXUIElementPerformAction.side_effect=self.press
        self.dialog=False
        self.s=DesktopSource(d,3,None,True,Mock(),threading.Event())
        self.c=Mock(work=set(),deadline=time.monotonic()+150)
        self.index=self.s.controls.windows
    def attr(self,el,key,out):
        tag,i=el
        if tag=='app': return (0,[('win',j) for j in self.rows if self.apps[j]==i])
        if i not in self.rows:return (-25202,None)
        x,y,w,h=self.rows[i]
        return 0,{'AXPosition':NS(x=x,y=y),'AXSize':NS(width=w,height=h),'AXCloseButton':('close',i),
                  'AXRole':'AXWindow','AXEnabled':True,'AXSheets':self.dialog}.get(key)
    def press(self,el,action):
        self.operations.append((el,action))
        if el[0]=='close':del self.rows[el[1]]
        return 0
    def args(self,kind,app='Frontmost',text=''):
        return dict(kind=kind,app=app,text=text,delta=0,x=0,y=0,risk='routine',reason='Operate the requested windows')
    def execute(self,a,text='Please tidy those up'):
        return self.s.controls.run(a,threading.Event(),time.monotonic()+5)
    async def call(self,a,rid='r1'):
        item=dict(type='function_call',name='mac_control',call_id=str(len(self.s.calls)),arguments=json.dumps(a))
        self.s.backend(self.c,dict(type='response.output_item.done',item=item,response_id=rid))
        await asyncio.gather(*list(self.c.work))
        results=[json.loads(c.args[0]['item']['output']) for c in self.c.send.call_args_list if 'item' in c.args[0] and c.args[0]['item']['output'].startswith('{')]
        return results[-1] if results else {}
    def test_batch(self):
        async def run():
            view=await self.call(self.args('observe'))
            self.assertIn('@1',view['result'])
            self.assertNotIn('current_speech',view)
            result=await self.call(self.args('close_window','@1,@2'))
            self.assertIn('Verified',result['result'])
            self.assertFalse(self.rows)
        asyncio.run(run())
    def test_any_app_and_ambiguous_names(self):
        self.owner[100]='Arbitrary New App'
        self.assertIn('Position',self.execute(self.args('close_window','Arbitrary New App')))
        self.assertFalse(self.operations)
        self.assertIn('Verified',self.execute(self.args('close_window','@2')))
        self.assertIn(21,self.rows)
    def test_terminal_key(self):
        with patch('mac_actions.ax_context',return_value=('AXWindow','','')):
            self.assertIn('Delivered',self.execute(self.args('key','Terminal','cmd+w'),'Put those away'))
            self.d.execute.assert_called_once()
    def test_same_chord_new_window(self):
        async def run():

            self.d.execute.side_effect=lambda a,f,cancel:self.rows.pop(f.window_id)
            with patch('mac_actions.ax_context',return_value=('AXWindow','','')):
                for _ in range(2): await self.call(self.args('key','Terminal','cmd+w'))
            self.assertFalse(self.rows)
        asyncio.run(run())
    def test_reused_id_not_retargeted(self):
        self.index.scan()
        self.rows.pop(21)
        self.index.scan()
        self.rows[21]=(10,50,450,340)
        self.assertIn('Position',self.execute(self.args('close_window','@1')))
        self.assertFalse(self.operations)
    def test_unseen_ref(self):
        self.assertIn('Position',self.execute(self.args('close_window','@1')))
        self.assertFalse(self.operations)
    def test_same_bounds_no_blind_close(self):
        self.rows[21]=self.rows[22]
        self.index.scan()
        self.assertIn('Focus changed',self.execute(self.args('close_window','@2')))
        self.assertFalse(self.operations)
    def test_modal(self):
        self.index.scan()
        self.dialog=True
        self.assertIn('decision',self.execute(self.args('close_window','@1,@2')))
        self.assertFalse(self.operations)
    def test_stop_mid_batch(self):
        self.index.scan()
        def interrupt(el,action):
            self.s.stop.set()
            return self.press(el,action)
        self.ax.AXUIElementPerformAction.side_effect=interrupt
        self.execute(self.args('close_window','@1,@2'))
        self.assertEqual(list(self.rows),[22])
    def test_wrong_display(self):
        self.rows[22]=(-800,80,400,400)
        self.assertEqual(len(self.index.scan()),1)
    def test_superseded_response(self):
        async def run():
            await self.call(self.args('observe'))
            self.s.backend(self.c,{'type':'response.created','response':{'id':'old'}})
            self.s.delegated()
            await self.call(self.args('close_window','@1,@2'),'old')
            self.assertFalse(self.operations)
            await self.call(self.args('close_window','@2'),'new')
            self.assertEqual(list(self.rows),[21])
        asyncio.run(run())
    def test_app_suffix(self):self.assertTrue(matches('Terminal','Terminal.app'))

    def test_sibling_reflows_during_close(self):
        self.index.scan()
        def reflow(el,action):
            result=self.press(el,action)
            if 22 in self.rows: self.rows[22]=(210,100,450,340)
            return result
        self.ax.AXUIElementPerformAction.side_effect=reflow
        self.assertIn('Verified',self.execute(self.args('close_window','@1,@2')))
        self.assertEqual(len(self.operations),2)
    def test_new_window_never_inherits_close(self):
        self.index.scan()
        def replace(el,action):
            result=self.press(el,action)
            self.apps[23]=100
            self.rows[23]=self.rows.pop(22)
            return result
        self.ax.AXUIElementPerformAction.side_effect=replace
        self.assertIn('Focus changed',self.execute(self.args('close_window','@1,@2')))
        self.assertEqual(len(self.operations),1)
