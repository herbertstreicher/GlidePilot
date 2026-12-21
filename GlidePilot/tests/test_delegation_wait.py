"""No paid session, native input or access to actual task notes."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch, AsyncMock

import task_memory as memory
import test_action_sequence
from test_action_sequence import step


@unittest.skipIf(sys.platform=='win32','Mac Live only')
class DesktopWait(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(memory,'FILE',folder/'notes.json'))
        self.f=f=test_action_sequence.Sequence()
        f.setUp()
        self.s,self.c=f.s,f.c
        self.s.report=Mock()
        self.s.record=Mock()
        self.s.memory=memory.History(Mock())
        self.send=self.c.channel.send
        self.event('session.input_transcript.delta',delta='Can you map this out using spaces?')
        self.delegate('first')
        self.backend('first','response.output_item.done',item=dict(type='message',role='assistant',
                     content=[dict(type='output_text',text='Which Space?')]))
        self.event('session.output_transcript.delta',delta='Which Space?')
        self.event('session.input_transcript.delta',delta='In Codex')
        self.delegate('codex')
        self.event('session.output_transcript.delta',delta='I’ll lay it out in Codex.')
        self.start=self.s.delegated_at

    def event(self,kind,**fields):
        self.c.message(json.dumps(dict(type=kind,**fields)))
        self.assertIsNone(self.c.error)

    def delegate(self,name,target='responses'):
        self.event('session.delegation.created',delegation=dict(id=name,target=target,response_id='r'+name))

    def backend(self,owner,kind,**fields):
        self.event('response.event',delegation_id=owner,event=dict(type=kind,**fields))

    def tick(self,seconds):
        self.s.watch_delegation(self.c,self.start+seconds)

    async def test_codex_ack_without_any_tool_then_fresh_worker(self):
        self.tick(11)
        self.send.assert_not_called()
        self.s.mic.check=AsyncMock()
        self.s.speaker.sync=AsyncMock()
        with patch('live_desktop.time.monotonic',return_value=self.start+12):
            await self.s.tick(self.c)
        self.tick(16)
        self.send.assert_called_once()
        hint=json.loads(self.send.call_args.args[0])
        self.assertEqual(hint['type'],'session.thinking.append')
        self.assertIsNone(hint['delegation_id'])
        self.assertNotIn('Codex',hint['content'])
        self.assertFalse(self.s.calls)
        self.delegate('replacement')
        self.tick(18)
        self.send.assert_called_once()
        self.backend('codex','response.output_item.done',item=dict(type='function_call',
                     call_id='late',name='mac_control',arguments=json.dumps(step('key',text='enter'))))
        self.backend(None,'response.cancelled',response_id='rcodex')
        self.assertFalse(self.s.cancel.is_set())
        self.assertFalse(self.s.calls)
        result=await self.f.run_plan(step('observe'))
        self.assertEqual(result['status'],'observed')
        self.assertTrue(any(i.args[0]=='delegation.resumed' for i in self.s.record.call_args_list))
        self.tick(45)
        self.assertEqual(self.send.call_count,3)
        self.f.d.execute.assert_not_called()

    async def test_silent_backend_expires_and_late_input_cannot_run(self):
        self.tick(12)
        self.tick(27)
        self.assertFalse(self.s.cancel.is_set())
        self.tick(28)
        self.tick(45)
        self.assertTrue(self.s.cancel.is_set())
        self.assertEqual(self.s.report.call_args.args[0],'blocked')
        self.delegate('too_late')
        self.f.send(step('open_app','Codex'))
        await asyncio.gather(*list(self.c.work))
        self.send.assert_called_once()
        self.f.d.execute.assert_not_called()
        self.assertTrue(self.s.cancel.is_set())
        self.event('session.input_transcript.delta',delta='Check the screen again')
        self.delegate('fresh')
        self.assertFalse(self.s.cancel.is_set())
        self.assertEqual((await self.f.run_plan(step('observe')))['status'],'observed')

    async def test_decision_event_never_steals_response_owner(self):
        gen=self.s.generation
        self.delegate('advice','decisions')
        self.assertEqual(self.c.delegation_id,'codex')
        self.assertEqual(self.s.generation,gen)
        self.backend('codex','response.output_item.done',item=dict(type='message',role='assistant',
                     content=[dict(type='output_text',text='Which thread?')]))
        self.tick(19)
        self.send.assert_not_called()

    async def test_in_flight_and_completed_tool_never_retried(self):
        self.f.send(step('observe'))
        self.tick(14)
        self.send.assert_not_called()
        await asyncio.gather(*list(self.c.work))
        self.tick(35)
        self.delegate('same_turn')
        self.tick(46)
        self.assertEqual(self.send.call_count,2)

    async def test_new_input_stop_failure_limit_or_disconnect_never_retried(self):
        for obj,attr,v in [(self.c,'closed',True),(self.c,'ready',False),
                           (self.c,'deadline',self.start+16),(self.c.channel,'readyState','closing'),
                           (self.s,'actions',False),(self.s,'closed',True),
                           (self.s.goal,'signal','mute'),(self.s.goal,'signal','stop')]:
            with patch.object(obj,attr,v):self.tick(15)
        self.backend('codex','response.failed',response_id='rcodex')
        self.tick(20)
        self.event('session.input_transcript.delta',delta='stop')
        self.delegate('stopping')
        self.tick(35)
        self.send.assert_not_called()

    async def test_recovery_race_cannot_replace_worker_after_progress(self):
        self.tick(12)
        self.f.send(step('observe'))
        self.delegate('late_recovery')
        self.assertEqual(self.c.delegation_id,'codex')
        self.assertFalse(self.s.cancel.is_set())
        await asyncio.gather(*list(self.c.work))
        self.assertEqual(self.send.call_count,3)

    async def test_streaming_arguments_defer_check(self):
        with patch('live_desktop.time.monotonic',return_value=self.start+11):
            self.backend('codex','response.function_call_arguments.delta',delta='partial')
        self.tick(20)
        self.send.assert_not_called()
        self.tick(24)
        self.send.assert_called_once()

    async def test_corrected_request_cancels_old_timer(self):
        self.event('session.input_transcript.delta',delta='Actually just give me the outline.')
        self.tick(18)
        self.send.assert_not_called()

    async def test_199_character_plan_persists_on_first_attempt(self):
        text=('Plan a short paper kite lesson highlighting an open-source template for people '
              'without access to printers; show paper and string options, protect privacy, '
              'and plan a maiden flight with an instructor.')
        self.assertEqual(len(text),199)
        out=await self.f.run_plan(step('goal_check',text=text))
        self.assertIn('Plan saved',out['result'])
        self.assertIn('shortened',out['result'])
        self.assertEqual(self.s.goal.note,text)
        row,=memory.History(Mock()).rows
        self.assertLessEqual(len(row['note']),140)
        for part in ('paper kite','open-source','printers','string','options','protect privacy'):
            self.assertIn(part,row['note'])
        self.assertNotIn('printers',str(self.s.record.call_args_list))
        self.f.d.execute.assert_not_called()

    async def test_private_tail_is_checked_before_shortening(self):
        text='Outline the task. '*10+'password is private'
        out=await self.f.run_plan(step('goal_check',text=text))
        self.assertIn('omitted',out['result'])
        self.assertFalse(memory.load())
        self.assertFalse(self.s.goal.note)

    def test_long_limit_and_legacy_format(self):
        text='Review the demo '+'carefully '*18+'Do not send.'
        self.assertTrue(self.s.memory.plan(text))
        row,=memory.load()
        self.assertIn('Do not send.',row['note'])
        self.assertLessEqual(len(row['note']),140)
        self.assertFalse(self.s.memory.plan('check '*90))
