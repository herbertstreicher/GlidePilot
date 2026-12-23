"""Offline full dispatcher tests for cross-display Codex and Calculator use."""
from dataclasses import replace
import time
import unittest
from unittest.mock import Mock, patch

import action_sequence
import chat_route
import host
import test_chat_route
import test_keyboard_sequence
from intelligence import Router,SOL
from live_desktop import outcome_for
from test_action_sequence import step


@unittest.skipIf(host.WINDOWS,'Mac desktop')
class Chat(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=f=test_chat_route.ChatTest()
        # Register the shared fixture's patches with the running test case.
        f.enterContext=self.enterContext
        f.setUp()
        self.addCleanup(f.s.close)
        self.title='Notebook · Spring review'
        self.native=self.title
        self.check=step('chat_check','@1',self.title)
        self.focus=step('focus_window','@1')
        f.map['win'].update(AXTitle='ChatGPT')
        f.map['app',100]['AXWindows']=['win']
        rows=f.d.windows.side_effect
        def inventory():
            items=rows()
            items[0]['kCGWindowName']=self.native
            items[1]['kCGWindowName']=self.title
            return items
        f.d.windows.side_effect=inventory

    async def test_goal_and_observe_one_response_no_input(self):
        f=self.f
        result=await f.run_plan(step('goal_check',text='Review the sample'),step('observe'))
        self.assertEqual(result['status'],'observed',result)
        self.assertIn('Review the sample',result['result'])
        self.assertIn('@1',result['result'])
        self.assertIsNotNone(f.s.view)
        f.d.execute.assert_not_called()
        f.ax.AXUIElementSetAttributeValue.assert_not_called()
        self.assertEqual(f.s.screen.get.call_count,1)
        self.assertFalse(f.v.posts)

    async def test_failed_capture_preserves_goal(self):
        f=self.f
        f.s.screen.get.side_effect=RuntimeError('capture failed')
        result=await f.run_plan(step('goal_check',text='Review the sample'),step('observe'))
        self.assertIn('Review the sample',result['result'])
        self.assertIn('No fresh image',result['result'])
        self.assertIsNone(f.s.view)
        f.d.execute.assert_not_called()

    def test_no_checkpoint_grouped_with_input(self):
        with self.assertRaises(ValueError):
            action_sequence.parse(dict(actions=[step('goal_check'),step('observe'),self.focus]))

    async def test_single_call_focus_check_draft_then_separate_send(self):
        f=self.f
        await f.v.step('observe')
        before=f.v.c.channel.send.call_count
        result=await f.run_plan(self.focus,self.check,f.draft)
        self.assertEqual(result['status'],'verified',result)
        self.assertEqual(f.v.c.channel.send.call_count-before,2)
        self.assertNotIn(self.title,str(result))
        self.assertEqual(f.map['composer']['AXValue'],f.text)
        f.ax.AXUIElementPerformAction.assert_not_called()
        self.assertEqual((await f.run_plan(f.send))['status'],'verified')
        f.ax.AXUIElementPerformAction.assert_called_once()

    async def test_other_display_to_codex_in_one_call(self):
        f=self.f
        f.d.foreground.return_value=(101,'Other')
        await f.v.step('observe')
        self.assertEqual(f.s.view.keyboard[0],101)
        def raise_window(node,action):
            self.assertEqual((node,action),('win','AXRaise'))
            f.d.foreground.return_value=(100,'ChatGPT')
            return 0
        f.ax.AXUIElementPerformAction.side_effect=raise_window
        result=await f.run_plan(self.focus,self.check,f.draft)
        self.assertEqual(result['status'],'verified',result)
        self.assertEqual(f.s.view.keyboard[0],100)
        f.ax.AXUIElementPerformAction.assert_called_once_with('win','AXRaise')
        self.assertEqual(f.map['composer']['AXValue'],f.text)

    async def test_normalized_title_without_ax_label(self):
        f=self.f
        f.map['win']['AXTitle']=None
        self.native='Cafe\u0301 · Demo'
        await f.v.step('observe')
        result=await f.run_plan(dict(self.check,text='Café · Demo'),f.draft)
        self.assertEqual(result['status'],'verified',result)

    async def test_local_refresh_after_quiet_time(self):
        f=self.f
        await f.v.step('observe')
        f.s.view=replace(f.s.view,captured=time.monotonic()-168)
        result=await f.run_plan(self.check,f.draft)
        self.assertEqual(result['status'],'verified',result)
        f.ax.AXUIElementSetAttributeValue.assert_called_once()

    async def test_old_coordinates_never_refreshed_into_input(self):
        f=self.f
        await f.v.step('observe')
        f.s.view=replace(f.s.view,captured=time.monotonic()-168)
        result=await f.run_plan(dict(self.check,x=200,y=500),f.draft)
        self.assertEqual(result['status'],'blocked')
        f.ax.AXUIElementSetAttributeValue.assert_not_called()

    def test_invalid_group_stops_before_focus(self):
        f=self.f
        for steps in ((self.focus,self.check,f.send),(self.focus,self.check,f.draft,f.send),
                      (dict(self.focus,app='@2'),self.check,f.draft),
                      (self.focus,dict(self.check,x=120,y=100),f.draft),
                      (self.focus,self.check,dict(f.draft,app='@2')),
                      (self.focus,self.check,dict(f.draft,text=''))):
            with self.assertRaises(ValueError):action_sequence.parse(dict(actions=list(steps)))

    async def test_nonchat_target_never_focused(self):
        f=self.f
        await f.v.step('observe')
        f.d.running.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value='example.app'
        f.d.running.runningApplicationWithProcessIdentifier_.return_value.localizedName.return_value='Example'
        self.assertEqual((await f.run_plan(self.focus,self.check,f.draft))['status'],'blocked')
        f.d.activate.assert_not_called()
        f.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_wrong_window_not_rescued_by_neighbor_or_punctuation(self):
        f=self.f
        await f.v.step('observe')
        for self.native,code in [('Another','thread_mismatch'),('Notebook - Spring review','thread_separator')]:
            result=await f.run_plan(self.check,f.draft)
            self.assertEqual(outcome_for(result['result']),('blocked',code))
        f.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_missing_and_conflicting_titles_report_separately(self):
        f=self.f
        await f.v.step('observe')
        self.native=''
        result=await f.run_plan(self.check,f.draft)
        self.assertEqual(outcome_for(result['result']),('blocked','thread_missing'))
        f.map['win']['AXTitle']='Another'
        self.native=self.title
        result=await f.run_plan(self.check,f.draft)
        self.assertEqual(outcome_for(result['result']),('blocked','thread_conflict'))
        f.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_change_during_preparation(self):
        f=self.f
        await f.v.step('observe')
        run=f.s.controls.chat.run
        def switch(controls,args,*a,**kw):
            if args['kind']=='chat_draft':self.native='Another'
            return run(controls,args,*a,**kw)
        with patch.object(f.s.controls.chat,'run',side_effect=switch):
            self.assertEqual((await f.run_plan(self.check,f.draft))['status'],'blocked')
        f.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_change_before_send(self):
        f=self.f
        await f.v.step('observe')
        self.assertEqual((await f.run_plan(self.check,f.draft))['status'],'verified')
        b=f.s.controls.chat.bound
        self.native='Other'
        self.assertFalse(chat_route.still_selected(f.d,b.win,b.thread))
        self.assertEqual((await f.run_plan(f.send))['status'],'blocked')
        f.ax.AXUIElementPerformAction.assert_not_called()

    def test_title_recovery_does_not_spend_model_switch(self):
        c=Mock()
        c.stop.is_set.return_value=False
        r=Router(c)
        for code in ('thread_missing','thread_separator','thread_conflict','thread_mismatch'):
            r.recovery(1,code)
        self.assertEqual(r.failures,0)
        c.send.assert_not_called()
        r.recovery(2,'timeout')
        self.assertEqual(r.desired,SOL)


@unittest.skipIf(host.WINDOWS,'Mac Calculator')
class Calculator(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.k=k=test_keyboard_sequence.Keyboard()
        k.setUp()
        self.addCleanup(k.s.close)
        app=Mock()
        app.localizedName.return_value='Calculator'
        app.bundleIdentifier.return_value='com.apple.calculator'
        app.bundleURL.return_value.path.return_value='/System/Applications/Calculator.app'
        k.d.running.runningApplicationWithProcessIdentifier_.side_effect=lambda pid:app if pid==100 else None
        k.d.foreground.return_value=(100,'Calculator')
        k.field.clear()
        k.d.q.CGEventCreateKeyboardEvent.side_effect=lambda _,key,down:(key,down)
        self.args=dict(app='Calculator',keys=['escape'],text='12*34',submit=True)

    async def test_explicit_calculation_one_call(self):
        k=self.k
        result=await k.run_call(**self.args)
        self.assertEqual(result['status'],'delivered',result)
        k.d.execute.assert_not_called()
        events=k.d.q.CGEventPostToPid.call_args_list
        self.assertEqual([c.args for c in events],[(100,(code,down)) for code in
                         (53,83,84,67,85,86,81) for down in (True,False)])

    async def test_no_unrequested_clear_or_evaluation(self):
        for changes in (dict(keys=[]),dict(submit=False),dict(text='12*34=9')):
            await self.k.run_call(**(self.args|changes))
        self.k.d.q.CGEventPostToPid.assert_not_called()

    async def test_interruption_during_keypad(self):
        k=self.k
        def interrupt(pid,event):
            if not event[1]:k.d.foreground.return_value=(101,'Other')
        k.d.q.CGEventPostToPid.side_effect=interrupt
        result=await k.run_call(**self.args)
        self.assertEqual(result['status'],'blocked',result)
        self.assertEqual(k.d.q.CGEventPostToPid.call_count,2)
