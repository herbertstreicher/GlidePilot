"""Offline replay of routing, tool results and late work on a synthetic Mac."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import host
import action_models as models
import intelligence
import task_memory
from diagnostics import Journal
from live_desktop import config
from live_cost import Estimate
from quick_decisions import Route, INPUT
import test_action_sequence
from test_action_sequence import step, click
from test_quick_decisions import choice
from test_cost_routing import completion
from visual_loop import MAX_MESSAGE


class Hints(unittest.TestCase):
    def test_two_independent_choices_or_matching_phrase(self):
        r=Route()
        r.heard('a',1,False,'Select a')
        self.assertIsNone(r.receive(choice('buttons','a',confidence=.64),1))
        self.assertIsNone(r.receive(choice('buttons','a',confidence=.64),1))
        r.heard('b',1,False,' control')
        self.assertEqual(r.receive(choice('buttons','b',confidence=.58),1),'buttons')
        self.assertEqual(r.method,'consensus')
        self.assertEqual(r.take(1),'buttons')
        self.assertIsNone(r.take(1))
        r.heard('c',2,False,'find the search ')
        r.heard('d',2,False,'box')
        self.assertEqual(r.receive(choice('fields','d',confidence=.42),2),'fields')
        self.assertEqual(r.method,'corroborated')
        self.assertEqual(r.score,420)
        self.assertEqual(r.take(2),'fields')
        self.assertFalse(r.tail)

    def test_low_or_invalid_confidence_and_sensitive_checks(self):
        for value,score in [('buttons',.22),('buttons',True),('fields',float('nan')),
                            ('buttons','high'),('permissions',.74),('local_logs',.81)]:
            r=Route()
            for name in ('a','b'):
                r.heard(name,1,False,'button')
                self.assertIsNone(r.receive(choice(value,name,confidence=score),1))
            self.assertEqual(r.take(1),'plan')

    def test_newer_uncertain_correction_prevents_old_choice(self):
        r=Route()
        for key in ['first','late','last']:r.heard(key,2,False,'test')
        self.assertEqual(r.receive(choice('fields','first',confidence=.97),2),'fields')
        self.assertIsNone(r.receive(choice('buttons','last',confidence=.52),2))
        self.assertIsNone(r.receive(choice('fields','late',confidence=.99),2))
        self.assertEqual(r.take(2),'plan')

    def test_no_agreement_across_halt_stale_or_turn(self):
        for halt,turn in [(False,2),(True,1)]:
            r=Route()
            r.heard('a',1,False)
            r.receive(choice('buttons','a',confidence=.6),1)
            if halt:r.heard('halt',1,True)
            r.heard('b',turn,False)
            self.assertIsNone(r.receive(choice('buttons','b',confidence=.6),turn))
        r=Route()
        r.heard('a',1,False,'button')
        r.recent['a']-=2
        self.assertIsNone(r.receive(choice('buttons','a',confidence=.99),1))

    def test_fixed_uncached_component_uses_reported_counts(self):
        log=Mock()
        meter=Estimate(log)
        for model,residual in [(models.SOL,8205),(models.TERRA,3),(models.ASTRA,108)]:
            meter.observe(completion(model,model,cached_tokens=1000,
                                     cache_write_tokens=9000-residual))
            self.assertEqual(log.call_args.kwargs['ordinary_tokens'],residual)


@unittest.skipIf(host.WINDOWS,'Mac Live')
class Live(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        f=self.f=test_action_sequence.Sequence()
        f.setUp()
        self.s,self.c=f.s,f.c
        self.s.action_model=models.AUTO
        self.s.use_quick=True
        self.addCleanup(self.s.close)
        await self.c.negotiate(Mock(return_value='fixture'),'fake','offer')

    def send(self,kind,**fields):
        self.c.message(json.dumps(dict(type=kind,**fields)))
        self.assertIsNone(self.c.error)

    def sent(self):
        return [json.loads(c.args[0]) for c in self.c.channel.send.call_args_list]

    def delegate(self,name):
        self.send('session.delegation.created',delegation=dict(id=name,target='responses',response_id=name+'-r'))

    async def finish(self):
        self.send(INPUT,event_id='one',delta='Open the file')
        self.delegate('original')
        self.f.send(step('finish_task',text='File is visible'))
        await asyncio.gather(*list(self.c.work))
        self.assertEqual([m['type'] for m in self.sent()],
                         ['response.item.create','response.create','session.thinking.append'])
        self.assertNotIn('File is visible',self.sent()[-1]['content'])

    async def test_terminal_duplicate_no_second_worker_and_fresh_input(self):
        await self.finish()
        gen=self.s.generation
        self.delegate('repeat')
        self.delegate('repeat')
        self.assertEqual(self.s.generation,gen)
        self.assertEqual(self.c.delegation_id,'original')
        self.send('response.event',delegation_id='repeat',event=completion(models.SOL,cached_tokens=9000))
        self.assertGreater(self.c.estimate.units,0)
        self.assertEqual(len(self.sent()),3)
        self.send(INPUT,event_id='two',delta='Open the file')
        self.delegate('fresh')
        self.assertEqual(self.s.generation,gen+1)
        self.assertFalse(self.s.cancel.is_set())
        self.assertEqual((await self.f.run_plan(step('observe')))['status'],'observed')

    async def test_duplicate_click_closed_once_never_performed(self):
        await self.finish()
        self.delegate('repeat')
        item=dict(type='function_call',name='mac_control',call_id='distinct',
                  arguments=json.dumps(dict(actions=[click()])))
        event=dict(type='response.output_item.done',item=item)
        for _ in range(2):self.send('response.event',delegation_id='repeat',event=event)
        self.assertFalse(self.f.v.posts)
        self.assertEqual(len(self.sent()),5)
        self.assertIn('cancelled',self.sent()[-2]['item']['output'])
        self.send(INPUT,event_id='new',delta='Another request')
        self.delegate('another')
        self.send('response.event',delegation_id='repeat',event=event)
        self.assertFalse(self.s.cancel.is_set())
        self.assertFalse(self.f.v.posts)

    async def test_late_duplicate_after_another_completed_turn(self):
        await self.finish()
        self.delegate('repeat')
        self.send(INPUT,event_id='two',delta='Open the folder')
        self.delegate('second')
        self.f.send(step('finish_task',text='Folder is visible'))
        await asyncio.gather(*list(self.c.work))
        before=self.sent()
        item=dict(type='function_call',name='mac_control',call_id='old',
                  arguments=json.dumps(dict(actions=[click()])))
        self.send('response.event',delegation_id='repeat',
                  event=dict(type='response.output_item.done',item=item))
        self.assertEqual(before,self.sent())
        self.assertFalse(self.f.v.posts)

    async def test_rejected_advisory_never_retries_or_breaks_session(self):
        await self.finish()
        self.send('error',error=dict(client_event_id=self.sent()[-1]['event_id'],code='invalid_value'))
        self.assertFalse(self.c.steer_finish)
        self.assertFalse(self.c.stop.is_set())
        self.assertEqual(len(self.sent()),3)

    async def test_incomplete_work_never_announced_as_finished(self):
        self.delegate('ongoing')
        await self.f.run_plan(step('task_blocked',text='No visible result'))
        self.assertFalse(self.c.finish_notices)
        self.assertIsNone(self.c.closed_turn)

    def test_no_sol_for_length_alone_preserves_complex_work(self):
        for t in ('And the blue one please','Can you read that back to me',
                  'Look at this and tell me what you see','Open my notes and bookmarks'):
            self.assertEqual(intelligence.classify(t),models.TERRA)
        for t in ('open the workbook then check totals','review the plan','find a file and open it'):
            self.assertEqual(intelligence.classify(t),models.SOL)
        self.assertEqual(intelligence.classify('diagnose the startup failure'),models.ASTRA)
        r=self.c.router
        for n,text in enumerate(['and the second one please','open the folder','go ahead']):
            r.heard(n,text,n,False)
            r.poll(n+.8)
        self.assertFalse(self.sent())

    def test_confidence_diagnostics_no_transcript(self):
        with tempfile.TemporaryDirectory() as folder:
            self.c.log=j=Journal('stream',Path(folder))
            self.send(INPUT,event_id='a',delta='sample text field')
            self.c.message(json.dumps(choice('fields','a',confidence=.65)))
            self.assertFalse(self.f.v.posts)
            self.assertFalse(self.sent())
            events=[json.loads(line) for line in j.path.read_text().splitlines()]
            hit=next(x for x in events if x['event']=='decisions.received')
            self.assertEqual((hit['stage'],hit['confidence_milli']),('corroborated',650))
            self.assertNotIn('sample text',str(events))

    async def test_one_capture_one_response_two_requested_views(self):
        await self.f.run_plan(step('observe'),step('magnify',x=250,y=500))
        self.assertEqual(self.s.screen.get.call_count,1)
        self.assertTrue(self.s.view.crop)
        self.assertEqual(len(self.sent()[-2]['item']['output']),4)
        self.assertLessEqual(len(json.dumps(self.sent()[-2])),MAX_MESSAGE)
        self.assertFalse(self.f.v.posts)

    async def test_click_overview_detail_one_decision(self):
        await self.f.v.step('observe')
        result=await self.f.run_plan(click(),step('observe'),step('magnify',x=250,y=500))
        self.assertEqual(result['status'],'delivered')
        self.assertEqual(len(self.f.v.posts),3)
        self.assertEqual(len(self.sent()[-2]['item']['output']),4)
        self.assertTrue(self.s.view.crop)

    async def test_bad_last_step_prevents_click(self):
        await self.f.v.step('observe')
        self.f.send(click(),step('observe'),step('magnify',x=-1,y=500))
        await asyncio.gather(*list(self.c.work))
        self.assertEqual([m['type'] for m in self.sent()[-2:]],['response.item.create','response.create'])
        self.assertFalse(any(m['type']=='session.update' for m in self.sent()))
        self.assertEqual(self.c.router.desired,models.TERRA)
        self.assertIn('blocked',str(self.sent()[-2]['item']['output']))
        self.assertFalse(self.f.v.posts)

    async def test_hover_wait_captures_delayed_result_without_repeating_pointer(self):
        await self.f.v.step('observe')
        def reveal():
            self.f.v.image.paste('black',(80,80,130,130))
        asyncio.get_running_loop().call_later(.22,reveal)
        result=await self.f.run_plan(step('point',app='Screen',x=250,y=500))
        self.assertEqual(result['status'],'delivered')
        self.assertEqual(len(self.f.v.posts),1)
        self.assertEqual(self.s.view.pixels.getpixel((90,90)),(0,0,0))

    def test_tool_protocol_static_and_history_preserved(self):
        session=config(True,models.SOL,'An individual preference')
        worker=session['delegation']['responses']
        self.assertNotIn('An individual preference',str(worker['tools']))
        self.assertIn('observe then magnify',str(worker['tools']))
        with patch('task_memory.load',return_value=[]):
            memory=task_memory.History(Mock())
        memory.rows=[dict(when='2026-11-01 10:03',status='Blocked',note='A'),
                     dict(when='2026-11-01 10:04',status='Blocked',note='B'),
                     dict(when='2026-11-02 11:05',status='Blocked',note='C')]
        memory.configure(session)
        for target in (session,worker):
            message=target['instructions']
            self.assertEqual(message.count('2026-11-01'),1)
            self.assertIn('2026-11-02',message)
            for row in memory.rows:self.assertIn(row['when'][-5:],message)
