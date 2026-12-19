import asyncio,json,threading,time,unittest
from unittest.mock import Mock,MagicMock,patch
from direct_actions import expression,block_reason
from core import Action
from live_desktop import DesktopSource
from mac_actions import snapshot
from calculator_input import calculate
from providers import Cancelled

class Direct(unittest.TestCase):
    def setUp(self):
        self.events=[]
        def report(kind,v):
            self.events.append(kind)
            if kind=='review': raise AssertionError
        self.d=d=MagicMock(own_pid=300,separate_spaces=True)
        d.displays.return_value=((3,False,(0,0,2000,1500)),)
        d.foreground.return_value=(123,'Calculator')
        d.front_window.return_value=(314,(10,50,320,480))
        app=d.running.runningApplicationWithProcessIdentifier_.return_value
        app.bundleIdentifier.return_value='com.apple.calculator'
        app.bundleURL.return_value.path.return_value='/System/Applications/Calculator.app'
        self.s=DesktopSource(d,3,None,True,report,threading.Event())
        self.ctx=patch('mac_actions.ax_context',return_value=('AXWindow','',''))
        self.ax=self.ctx.start()
        self.addCleanup(self.ctx.stop)
    def args(self,kind,text,app='Calculator'):
        return dict(kind=kind,app=app,text=text,x=0,y=0,delta=0,risk='routine',reason='Use the requested app')
    def run_step(self,kind,text,spoken,app='Calculator'):
        return self.s.controls.run(self.args(kind,text,app),threading.Event(),time.monotonic()+10)
    def test_expression(self):
        self.assertEqual(expression('72 × 49 ='),'72*49')
        self.assertEqual(expression('2.5 ÷ 0.5'),'2.5/0.5')
        for value in ['7','1;42','open -a app','7+2=9','3**4','1e40/5','9'*65+'+1','1 + cmd+w','1/']:
            self.assertFalse(expression(value))
    def test_model_controls_each_input(self):
        self.run_step('type','72*49','irrelevant')
        self.run_step('key','enter','irrelevant')
        self.assertEqual(self.d.execute.call_args_list[0].args[0].text,'72*49')
        self.assertEqual(self.d.execute.call_args_list[1].args[0].key,'enter')
    def test_mid_expression_stop(self):
        frame=snapshot(self.d,3,'Calculator')
        with self.assertRaises(Cancelled):
            calculate(self.d,frame,'7+2',lambda:self.d.q.CGEventPostToPid.call_count<2)
        self.assertEqual(self.d.q.CGEventPostToPid.call_count,2)
    def test_explicit_dictation(self):
        self.d.foreground.return_value=(123,'TextEdit')
        self.ax.return_value=('AXTextArea','','')
        self.assertIn('Delivered',self.run_step('type','green apple','Write green apple','TextEdit'))
        self.assertIn('Delivered',self.run_step('key','cmd+s','Save this document','TextEdit'))
        self.assertNotIn('review',self.events)
    def test_search(self):
        self.d.foreground.return_value=(123,'Safari')
        self.ax.return_value=('AXTextField','AXSearchField','Search')
        self.assertIn('Delivered',self.run_step('type','movie review','Search for movie review','Safari'))
        self.assertIn('Delivered',self.run_step('key','enter','Search for movie review','Safari'))
        self.assertNotIn('review',self.events)
    def test_secure_or_unrelated(self):
        self.assertTrue(block_reason(Action('click','Submit payment','confirm',x=4,y=4),'read the total','Safari',('AXButton','','Pay')))
        self.assertTrue(block_reason(Action('type','type','routine',text='ab'),'Write ab','Safari',('AXTextField','AXSecureTextField','')))
        self.assertTrue(block_reason(Action('key','Send','routine',key='enter'),'Draft a note','Messages',('AXTextField','','Send')))
        self.assertTrue(block_reason(Action('key','open','routine',key='cmd+v'),'Read this','Safari',('AXTextField','','')))
    def test_no_control(self):
        self.s.actions=False
        self.run_step('type','72*49','Use Calculator')
        self.d.execute.assert_not_called()
        self.d.q.CGEventPostToPid.assert_not_called()

    def test_spoken_expressions(self):
        from calculator_math import spoken_expression,integer_answer
        for phrase in ('64 times, 24.', 'Sixty-four times twenty-four', '64 x 24','64×24=',
                       'How about sixty four by 24?', 'now do 64 times twenty four', 'multiply sixty-four by twenty-four'):
            self.assertEqual(spoken_expression(phrase),'64*24')
        for phrase in ('show 64 times 24 in a note','sixty four','open Mail','64 * 24 then buy','4 x 5 x 6','1,2 x 3','stop','not 64 times 24'):
            self.assertEqual(spoken_expression(phrase),'')
        self.assertEqual(integer_answer('64*24'),'1536')
        self.assertIsNone(integer_answer('1/0'))
        self.assertIsNone(integer_answer('1/3'))
    def test_cancelled_no_input(self):
        self.s.stop.set()
        self.run_step('type','64','irrelevant')
        self.d.execute.assert_not_called()
