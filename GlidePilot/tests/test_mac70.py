"""Offline Mac replay. All fields, pointer events and transport are simulated."""
import json
import unittest
from unittest.mock import Mock, patch

import host
import intelligence
import test_action_sequence
import test_chat_route
from action_models import ASTRA, SOL, TERRA, AUTO
from test_action_sequence import click, key, step


class Routing(unittest.TestCase):
    def setUp(self):
        self.call=Mock()
        self.call.stop.is_set.return_value=False
        self.r=intelligence.Router(self.call)

    def ack(self,model,t):
        self.assertEqual(self.r.pending[0],model)
        self.r.event(dict(type='session.updated',client_event_id=self.r.latest,
            session=dict(delegation=dict(responses=dict(model=model)))),t)

    def test_scoped_removal_and_high_impact(self):
        for verb in ('delete','remove'):
            for tail,expected in [(' the selected word',TERRA),(' the demo VM',SOL),
                    (' it and its resources',SOL),(' the shared database',ASTRA),
                    (' all backups',ASTRA),(' the production VM',ASTRA),
                    (' the test VM and audit the logs',ASTRA)]:
                self.assertEqual(intelligence.classify(verb+tail),expected,tail)

    def test_one_update_across_synonyms_and_status(self):
        r=self.r
        r.heard(1,'Remove it and its resources.',1,False)
        r.poll(1.3)
        self.ack(SOL,1.4)
        for n,text in enumerate(('No','Hmm. No, no, yeah','. No, no, yeah','Why not? No, no','Now continue, delete it, remove that test machine',
                                 "Okay, so it's all done",'Is it done yet?'),2):
            r.heard(n,text,n,False)
            r.poll(n+.8)
        self.assertEqual(r.current,SOL)
        self.assertEqual(self.call.send.call_count,1)
        r.heard(12,'Open Safari',12,False)
        r.poll(12.3)
        self.ack(TERRA,12.4)

    def test_high_impact_fragment_and_followup(self):
        r=self.r
        r.heard(1,'Remove',1,False)
        r.heard(1,' the production database',1.05,False)
        self.ack(ASTRA,1.1)
        r.heard(2,'delete it',2,False)
        r.poll(3)
        self.assertEqual(self.call.send.call_count,1)
        self.assertEqual(r.current,ASTRA)

    def test_first_stale_view_on_sol_and_bounded_escalation(self):
        self.r.heard(1,'remove the demo VM',1,False)
        self.r.poll(1.2)
        self.ack(SOL,1.3)
        self.r.recovery(2,'changed_pixels')
        self.call.send.assert_called_once()
        self.r.recovery(3,'timeout')
        self.ack(ASTRA,3.1)
        self.r.resolved(4)
        self.ack(SOL,4.1)

    def test_cancel_pending_update(self):
        self.r.heard(1,'delete',1,False)
        self.r.heard(1,' stop',1.1,True)
        self.r.poll(2)
        self.call.send.assert_not_called()


@unittest.skipIf(host.WINDOWS,'Mac control')
class Replay(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f=f=test_action_sequence.Sequence()
        f.setUp()
        self.s,self.c=f.s,f.c
        self.addCleanup(self.s.close)
        self.s.action_model=AUTO
        await self.c.negotiate(Mock(return_value='fixture'),'fake','offer')
        self.c.log=Mock()
        self.s.record=Mock()
        self.event('session.delegation.created',delegation=dict(id='work',target='responses'))
        self.s.first_input=True

    def event(self,kind,**args):
        self.c.message(json.dumps(dict(type=kind,**args)))
        self.assertIsNone(self.c.error)

    def pending(self):
        self.event('response.event',delegation_id='work',event=dict(type='response.output_item.done',
            item=dict(type='message',role='assistant',content=[dict(type='output_text',
                text='The operation is in progress. Completion is unconfirmed.')])))
        self.assertTrue(self.c.needs_check())

    async def test_one_advisory_no_input_no_false_finish(self):
        self.pending()
        self.pending()
        self.c.channel.send.assert_called_once()
        sent=json.loads(self.c.channel.send.call_args.args[0])
        self.assertEqual(sent['type'],'session.thinking.append')
        self.assertNotIn('The operation is in progress',sent['content'])
        r=await self.f.run_plan(step('finish_task',text='All done'))
        self.assertEqual(r['status'],'blocked')
        self.assertIsNone(self.c.closed_turn)
        self.assertFalse(self.f.v.posts)

    async def test_voiced_pending_after_interruption(self):
        self.event('session.output_transcript.delta',delta='The operation is still in ')
        self.event('session.output_transcript.delta',delta='progress.')
        self.event('session.input_transcript.delta',delta="Okay, so it's all done?")
        self.event('session.output_transcript.delta',delta='Yes, all done.')
        self.assertTrue(self.c.needs_check())
        self.assertIn('outcome.unconfirmed',[c.args[0] for c in self.c.log.call_args_list])
        self.c.channel.send.assert_called_once()
        self.event('session.input_transcript.delta',delta='Open Safari')
        self.assertFalse(self.c.needs_check())

    async def test_same_speaker_reports_success_after_quiet(self):
        self.event('session.output_transcript.delta',delta='The task is in progress.')
        self.c.last_spoken-=30
        self.event('session.output_transcript.delta',delta='The deletion succeeded.')
        self.assertTrue(self.c.needs_check())
        self.assertIn('outcome.unconfirmed',[c.args[0] for c in self.c.log.call_args_list])
        self.c.channel.send.assert_called_once()

    async def test_recheck_returns_fresh_image_even_when_unchanged(self):
        await self.f.run_plan(step('observe'))
        self.pending()
        r=await self.f.run_plan(step('observe'))
        self.assertEqual(r['status'],'observed')
        self.assertIn('input_image',self.c.channel.send.call_args_list[-2].args[0])
        self.assertFalse(self.c.needs_check())
        self.assertIsNone(self.c.closed_turn)
        self.assertIn('outcome.rechecked',[c.args[0] for c in self.c.log.call_args_list])
        self.assertFalse(self.f.v.posts)

    async def test_failed_capture_cannot_supply_evidence(self):
        self.pending()
        self.s.screen.get.side_effect=RuntimeError()
        await self.f.run_plan(step('observe'))
        self.assertTrue(self.c.needs_check())

    async def test_status_does_not_dispatch_actions_or_replay(self):
        self.s.first_input=False
        self.event('session.output_transcript.delta',delta='A job is in progress.')
        self.c.channel.send.assert_not_called()
        self.assertFalse(self.c.needs_check())
        self.assertFalse(self.f.v.posts)

    async def test_distinguishes_stream_delay_from_tool_assembly(self):
        for part in ('{','}'):
            self.event('response.event',delegation_id='work',
                       event=dict(type='response.function_call_arguments.delta',delta=part))
        await self.f.run_plan(step('observe'))
        events=[v.args[0]for v in self.s.record.call_args_list]
        self.assertEqual(events.count('navigation.first_delta'),1)
        self.assertEqual(events.count('navigation.tool_ready'),1)

    async def test_final_zoom_does_not_pay_keyboard_settling_delay(self):
        await self.f.v.step('observe')
        with patch.object(self.s.cancel,'wait',wraps=self.s.cancel.wait) as wait:
            r=await self.f.run_plan(click(),step('magnify',x=250,y=500))
            self.assertEqual(r['status'],'delivered')
            self.assertTrue(self.s.view.crop)
            self.assertNotIn((.065,),[x.args for x in wait.call_args_list])
            await self.f.run_plan(click(),key('cmd+a'))
            self.assertIn((.065,),[x.args for x in wait.call_args_list])


@unittest.skipIf(host.WINDOWS,'Mac control')
class CodexFocus(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=f=test_chat_route.ChatTest()
        f.enterContext=self.enterContext
        f.setUp()
        self.addCleanup(f.s.close)
        f.map['app',100]['AXFocusedUIElement']=None
        f.map['win']['AXFocusedUIElement']='composer'
        f.map['composer']['AXFocused']=True

    async def test_window_focus_exact_draft_then_separate_send(self):
        f=self.f
        f.s.model_chat=True
        await f.v.step('observe')
        r=await f.run_plan(f.check,f.draft)
        self.assertEqual(r['status'],'verified',r)
        self.assertEqual(f.map['composer']['AXValue'],f.text)
        f.ax.AXUIElementPerformAction.assert_not_called()
        r=await f.run_plan(f.send)
        self.assertEqual(r['status'],'verified',r)
        self.assertEqual(f.map['echo']['AXValue'],f.text)
        f.ax.AXUIElementPerformAction.assert_called_once()

    async def test_changed_thread_never_submits(self):
        f=self.f
        await f.prepare()
        f.map['win']['AXDocument']='thread:2'
        self.assertEqual((await f.run_plan(f.send))['status'],'blocked')
        f.ax.AXUIElementPerformAction.assert_not_called()

    async def test_needs_independent_local_focus(self):
        f=self.f
        f.map['composer']['AXFocused']=False
        await f.v.step('observe')
        with patch('accessible_controls.expose_controls',return_value=False):
            self.assertEqual((await f.run_plan(f.check,f.draft))['status'],'blocked')
        f.ax.AXUIElementSetAttributeValue.assert_not_called()
