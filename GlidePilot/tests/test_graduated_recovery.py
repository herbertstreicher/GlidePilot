"""Synthetic Mac, fake clock and transport. No network, user files or native input."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import host
import task_memory
import test_action_sequence
from test_action_sequence import step, click
from action_models import AUTO, TERRA, SOL, ASTRA
from diagnostics import Journal
from live_desktop import config


@unittest.skipIf(host.WINDOWS,'Mac Live')
class Recovery(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f=f=test_action_sequence.Sequence()
        f.setUp()
        self.s,self.c=f.s,f.c
        self.addCleanup(self.s.close)
        self.s.action_model=AUTO
        self.s.record=Mock()
        self.s.report=Mock()
        await self.c.negotiate(Mock(return_value='answer'),'fake','offer')
        self.r=self.c.router
        self.r.heard(self.s.input_turn,'open notes',0,False)

    def wire(self):
        return [json.loads(x.args[0]) for x in self.c.channel.send.call_args_list]

    def ack(self,model):
        self.c.message(json.dumps(dict(type='session.updated',client_event_id=self.r.latest,
            session=dict(delegation=dict(type='responses',responses=dict(model=model))))))
        self.assertIsNone(self.c.error)
        self.assertEqual(self.r.current,model)

    async def test_invalid_action_then_correction_preserves_terra(self):
        out=await self.f.run_plan(click(),step('magnify',x=-1))
        self.assertEqual(out['status'],'blocked')
        self.assertIn('No step ran',out['result'])
        self.assertEqual(self.r.failures,1)
        await self.f.run_plan(step('observe'))
        self.assertFalse(self.f.v.posts)
        self.assertFalse(self.r.pending)
        self.assertEqual(self.r.current,TERRA)

    async def test_changed_screen_refreshes_without_click_or_model_switch(self):
        await self.f.run_plan(step('observe'))
        self.f.v.image.paste('black',(0,0,*self.f.v.image.size))
        out=await self.f.run_plan(click())
        self.assertEqual(out['status'],'blocked')
        self.assertEqual(self.s.view.pixels.getpixel((50,50)),(0,0,0))
        self.assertEqual(self.r.failures,1)
        self.assertFalse(self.f.v.posts)
        self.assertFalse(self.r.pending)
        self.assertFalse(any(e['type']=='session.update' for e in self.wire()))

    def test_bounded_ladder_and_new_turn(self):
        self.r.recovery(1,'invalid_action')
        self.r.recovery(2,'changed_pixels')
        self.r.recovery(2.05,'invalid_action')
        self.assertEqual(len(self.wire()),1)
        self.ack(SOL)
        self.r.recovery(3,'invalid_action')
        self.ack(ASTRA)
        self.r.recovery(4,'timeout')
        self.assertEqual(len(self.wire()),2)
        self.r.heard(22,'open notes',5,False)
        self.r.poll(6)
        self.ack(TERRA)
        self.r.recovery(7,'stale_frame')
        self.assertEqual(len(self.wire()),3)
        self.assertTrue(all(e['type']=='session.update' for e in self.wire()))

    def test_complex_request_never_downgraded_on_recovery(self):
        self.r.heard(23,'debug the crash',1,False)
        self.r.recovery(1.01,'invalid_action')
        self.ack(ASTRA)
        self.r.recovery(2,'changed_pixels')
        self.assertEqual(len(self.wire()),1)

    def test_auto_first_stall_one_early_nudge_only(self):
        t=self.s.delegated_at
        self.s.watch_delegation(self.c,t+7.9)
        self.assertFalse(self.wire())
        self.s.watch_delegation(self.c,t+8)
        self.ack(SOL)
        self.s.watch_delegation(self.c,t+15)
        self.assertEqual([e['type'] for e in self.wire()],['session.update','session.thinking.append'])
        self.assertFalse(self.s.calls)

    async def test_post_tool_pause_no_parallel_work_or_replay(self):
        await self.f.run_plan(step('observe'))
        t=self.s.last_return
        for elapsed in [7,8,10,16.341]:
            self.s.watch_delegation(self.c,t+elapsed)
        self.assertEqual(sum(x.args[0]=='navigation.wait' for x in self.s.record.call_args_list),1)
        self.assertEqual(len(self.wire()),2)
        self.assertFalse(self.s.cancel.is_set())
        await self.f.run_plan(step('finish_task',text='Observed'))
        self.s.watch_delegation(self.c,t+35)
        self.assertIsNone(self.s.timed_out_turn)

    async def test_gap_timeout_rejects_late_click_and_new_speech_can_resume(self):
        await self.f.run_plan(step('observe'))
        t=self.s.last_return
        self.s.watch_delegation(self.c,t+28)
        self.assertTrue(self.s.cancel.is_set())
        self.f.send(click())
        await asyncio.gather(*list(self.c.work))
        self.assertFalse(self.f.v.posts)
        self.assertEqual(len(self.wire()),2)
        self.assertEqual(self.s.last_return,t)
        self.s.input_activity(t+30,new_turn=True)
        self.s.delegated()
        self.assertFalse(self.s.cancel.is_set())
        self.assertIsNone(self.s.gap_since)

    async def test_streaming_and_assistant_message_defer_then_clear_gap(self):
        await self.f.run_plan(step('observe'))
        t=self.s.last_return
        with patch('live_desktop.time.monotonic',return_value=t+24):
            self.s.backend(self.c,dict(type='response.output_text.delta',delta='still working'))
        self.s.watch_delegation(self.c,t+29)
        self.assertFalse(self.s.cancel.is_set())
        self.s.backend(self.c,dict(type='response.output_item.done',item=dict(
            type='message',role='assistant',content=[dict(type='output_text',text='Done')])))
        self.s.watch_delegation(self.c,t+60)
        self.assertFalse(self.s.cancel.is_set())
        self.assertIsNone(self.s.gap_since)

    def test_context_budget_stable_schema_preserves_private_history(self):
        with tempfile.TemporaryDirectory() as folder, patch('task_memory.load',return_value=[]):
            self.s.record=j=Journal('stream',Path(folder))
            self.s.memory=task_memory.History(Mock())
            self.s.memory.rows=[dict(when='2026-12-21 12:%02d'%i,status='Reported complete',
                                     note='Example note %02d'%i) for i in range(50)]
            self.s.custom_instructions='Unique sample preference'
            worker=self.s.session()['delegation']['responses']
            for i in range(50):
                self.assertIn('Example note %02d'%i,worker['instructions'])
            self.assertIn('Unique sample preference',worker['instructions'])
            self.assertEqual(worker['tools'],config(True,ASTRA)['delegation']['responses']['tools'])
            self.assertLess(len(config(True,TERRA,model_chat=True)['delegation']['responses']['instructions']),5500)
            journal=j.path.read_text()
            self.assertNotIn('Example note',journal)
            self.assertNotIn('Unique sample',journal)
            record=next(json.loads(line) for line in journal.splitlines() if 'cost.context' in line)
            self.assertEqual(record['instruction_chars'],len(worker['instructions']))
            self.assertGreater(record['history_chars'],0)
            self.assertGreater(record['tool_chars'],0)
            self.assertEqual(record['project_chars'],0)
