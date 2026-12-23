"""Build 71. Local model scheduling, fake transport and two synthetic displays."""
import asyncio
import json
import unittest
from unittest.mock import Mock, patch

import host
from action_models import AUTO, ASTRA, SOL, TERRA
from intelligence import Router, classify
from live_cost import Estimate
import test_action_sequence
from test_action_sequence import click, step
from test_cost_routing import completion


def costly(rid):
    event=completion(ASTRA,rid,cached_tokens=2000)
    event['response']['usage']['input_tokens']=70000
    return event


class Routing(unittest.TestCase):
    def setUp(self):
        self.c=Mock()
        self.c.stop.is_set.return_value=False
        self.r=Router(self.c)

    def ack(self,model,t):
        self.assertEqual(self.r.pending[0],model)
        self.r.event(dict(type='session.updated',client_event_id=self.r.latest,
            session=dict(delegation=dict(responses=dict(model=model)))),t)
        self.assertEqual(self.r.current,model)

    def test_routine_long_and_high_impact(self):
        self.assertEqual(classify('Open Calendar'),TERRA)
        self.assertEqual(classify('Draft an agenda then open Calendar'),SOL)
        self.assertEqual(classify('Write a paragraph about '+('gardening '*47)),SOL)
        for text in ('Change a password','Investigate a crash','Delete the production database'):
            self.assertEqual(classify(text),ASTRA)
        for text in ("Okay, password’s in","My passcode is entered","I typed my password"):
            self.assertEqual(classify(text),TERRA)
        self.assertEqual(classify('My password is in the wrong account, fix it'),ASTRA)

    def test_fragment_is_a_report_not_a_switch(self):
        self.r.heard(1,'Okay, password',1,False)
        self.r.heard(1,"'s in",1.12,False)
        self.r.poll(2)
        self.c.send.assert_not_called()
        self.r.heard(2,'Investigate a crash',3,False)
        self.ack(ASTRA,3.1)
        self.r.heard(3,'The password is entered',4,False)
        self.r.poll(4.6)
        self.ack(TERRA,5)
        self.r.heard(4,'Okay',6,False)
        self.r.poll(7)
        self.assertEqual(self.c.send.call_count,2)

    def test_password_report_inherits_preexisting_protection(self):
        for goal in ('Delete the production database.', 'Change my password'):
            with self.subTest(goal=goal):
                self.r=Router(self.c)
                self.r.heard(1,goal,1,False)
                self.ack(ASTRA,1.1)
                self.r.heard(2,'Okay, password',2,False)
                self.r.heard(2,"'s in.",2.1,False)
                self.r.poll(3)
                self.assertIsNone(self.r.pending)
                self.r.heard(3,'Continue.',4,False)
                self.assertTrue(self.r.protected)
                self.assertEqual(self.r.desired,ASTRA)

    def test_password_report_while_astra_update_is_in_flight(self):
        self.r.heard(1,'Delete the production database.',1,False)
        self.r.heard(2,"Okay, password's in.",1.2,False)
        self.ack(ASTRA,1.3)
        self.r.poll(2)
        self.assertTrue(self.r.protected)
        self.assertIsNone(self.r.pending)
        self.c.send.assert_called_once()

    def test_recovery_returns_to_sol_then_releases_after_routine_progress(self):
        r=self.r
        r.heard(1,'Open Notes then switch to Calendar.',1,False)
        r.poll(1.5)
        self.ack(SOL,1.6)
        r.recovery(2,'unverified')
        self.ack(ASTRA,2.1)
        for t in (3,4):r.progress(t,click(),'delivered',True)
        self.ack(SOL,4.1)
        self.assertFalse(r.boosted)
        r.progress(5,click(),'delivered',True)
        self.assertIsNone(r.pending)
        r.progress(6,click(),'delivered',True)
        self.ack(TERRA,6.1)
        self.assertEqual(self.c.send.call_count,4)

    def test_navigation_releases_planner_without_replaying(self):
        self.r.heard(1,'Compare the two plans',1,False)
        self.ack(ASTRA,1.2)
        for t in (2,3):
            self.r.progress(t,click(),'delivered',True)
            self.r.progress(t+.2,step('magnify'),'observed',True)
            self.assertIsNone(self.r.pending)
        self.r.progress(4,click(),'delivered',True)
        self.ack(TERRA,4.1)
        self.assertEqual(self.c.send.call_count,2)
        self.assertTrue(all(x.args[0]['type']=='session.update' for x in self.c.send.call_args_list))

    def test_multistep_releases_after_progress_only(self):
        self.r.heard(1,'Open Notes then switch to Calendar',1,False)
        self.r.poll(1.6)
        self.ack(SOL,1.7)
        for t in (2,3,4):
            self.r.progress(t,click(),'delivered',False)
        self.assertIsNone(self.r.pending)
        self.r.progress(5,step('open_app'),'app_active',False)
        self.r.progress(6,step('focus_window'),'verified',False)
        self.ack(TERRA,6.2)

    def test_risky_work_and_followup_stay_on_astra_until_terminal(self):
        self.r.heard(1,'Remove shared production resources',1,False)
        self.ack(ASTRA,1.1)
        self.r.heard(2,'continue',2,False)
        for t in range(3,10):self.r.progress(t,click(),'delivered',True)
        self.assertIsNone(self.r.pending)
        self.r.task_ended(11)
        self.ack(TERRA,12)
        self.r.heard(3,'Yes',13,False)
        self.r.poll(14)
        self.assertEqual(self.c.send.call_count,2)

    def test_termination_before_ack_and_frozen_transport(self):
        self.r.heard(1,'Check security permissions',1,False)
        self.r.task_ended(1.1)
        self.ack(ASTRA,1.2)
        self.ack(TERRA,1.3)
        self.r.freeze('timeout')
        self.r.task_ended(3)
        self.r.heard(2,'diagnose',4,False)
        self.assertEqual(self.c.send.call_count,2)

    def test_stale_after_progress_stays_local_consecutive_misses_stop_at_sol(self):
        r=self.r
        r.recovery(1,'changed_pixels')
        r.progress(2,click(),'delivered',True)
        r.recovery(3,'changed_pixels')
        self.c.send.assert_not_called()
        r.progress(4,step('observe'),'observed',True)
        r.recovery(5,'stale_frame')
        self.ack(SOL,5.1)
        r.recovery(6,'changed_pixels')
        self.assertIsNone(r.pending)
        r.progress(7,click(),'delivered',True)
        r.progress(8,click(),'delivered',True)
        self.ack(TERRA,8.2)
        self.assertEqual(r.failures,0)
        r.recovery(9,'changed_pixels')
        self.assertIsNone(r.pending)

    def test_expensive_start_once_per_worker_and_model(self):
        log=Mock()
        meter=Estimate(log)
        self.assertTrue(meter.observe(costly('a'),worker=1))
        before=meter.units
        meter.observe(costly('a'),worker=1)
        self.assertEqual(meter.units,before)
        self.assertFalse(meter.observe(costly('b'),worker=1))
        self.assertTrue(meter.observe(costly('c'),worker=2))
        self.assertEqual(meter.units,3*before)
        self.assertEqual([x.args[0]for x in log.call_args_list].count('cost.restart'),2)


@unittest.skipIf(host.WINDOWS,'Mac Live')
class Replay(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=f=test_action_sequence.Sequence()
        f.setUp()
        self.s,self.c=f.s,f.c
        self.s.record=Mock()
        self.addCleanup(self.s.close)

    async def connect(self,model=AUTO):
        self.s.action_model=model
        await self.c.negotiate(Mock(return_value='fixture'),'fake','offer')

    def wire(self):
        return [json.loads(c.args[0]) for c in self.c.channel.send.call_args_list]

    def delegate(self,name):
        self.event('session.delegation.created',delegation=dict(id=name,target='responses'))

    def event(self,name,**fields):
        self.c.message(json.dumps(dict(type=name,**fields)))
        self.assertIsNone(self.c.error)

    def zoom(self,x=250):
        return step('magnify',x=x,y=500)

    async def protected_task(self):
        await self.connect()
        self.event('session.input_transcript.delta',delta='Delete the production database.')
        self.event('session.updated',client_event_id=self.c.router.latest,
                   session=dict(delegation=dict(responses=dict(model=ASTRA))))
        self.assertEqual(self.c.router.current,ASTRA)
        self.assertTrue(self.c.router.protected)
        self.delegate('work')

    def check_blocked_route(self):
        self.assertTrue(self.s.cancel.is_set())
        self.assertTrue(self.s.goal.blocked)
        self.event('session.input_transcript.delta',delta='Yes, go ahead.')
        r=self.c.router
        self.assertEqual((r.current,r.desired,r.protected,r.pending),(ASTRA,ASTRA,True,None))
        self.assertEqual(sum(m['type']=='session.update' for m in self.wire()),1)
        self.assertFalse(self.f.v.posts)

    async def test_task_blocked_preserves_route_for_confirmation(self):
        await self.protected_task()
        self.f.send(step('task_blocked',text='Awaiting confirmation'))
        await asyncio.gather(*self.c.work)
        self.check_blocked_route()

    async def test_unconfirmed_finish_is_still_a_blocker(self):
        await self.protected_task()
        self.c.pending_turn=self.s.input_turn
        self.f.send(step('finish_task',text='Done'))
        await asyncio.gather(*self.c.work)
        self.check_blocked_route()

    async def test_delegation_timeout_does_not_discard_recovery(self):
        await self.connect()
        self.event('session.input_transcript.delta',delta='Open Notes')
        self.delegate('slow')
        start=self.s.delegated_at
        self.s.watch_delegation(self.c,start+9)
        self.event('session.updated',client_event_id=self.c.router.latest,
                   session=dict(delegation=dict(responses=dict(model=SOL))))
        self.s.watch_delegation(self.c,start+26)
        self.assertTrue(self.s.cancel.is_set())
        self.assertEqual(self.c.router.desired,SOL)
        self.assertIsNone(self.c.router.pending)
        self.assertFalse(self.f.v.posts)

    async def test_unchanged_screen_retry_limit_preserves_route(self):
        await self.protected_task()
        for _ in range(3):
            self.f.send(self.zoom())
            await asyncio.gather(*self.c.work)
        self.assertIn('Stop polling',str(self.wire()[-2]))
        self.check_blocked_route()

    async def test_explicit_stop_releases_protected_task(self):
        await self.protected_task()
        self.f.send(step('stop_task'))
        await asyncio.gather(*self.c.work)
        self.assertFalse(self.c.router.protected)
        self.assertEqual(self.c.router.pending[0],TERRA)
        self.assertFalse(self.f.v.posts)

    async def test_completed_task_releases_protected_route(self):
        await self.protected_task()
        self.f.send(step('finish_task',text='Confirmed complete'))
        await asyncio.gather(*self.c.work)
        self.assertFalse(self.c.router.protected)
        self.assertEqual(self.c.router.pending[0],TERRA)
        self.assertFalse(self.f.v.posts)

    async def test_partial_miss_keeps_receipt_and_no_replay(self):
        await self.connect()
        await self.f.v.step('observe')
        old=self.f.d.q.CGEventPost.side_effect
        def post(where,event):
            old(where,event)
            if len(self.f.v.posts)==3:self.f.v.image.paste('black',(1400,300,1600,500))
        self.f.d.q.CGEventPost.side_effect=post
        r=await self.f.run_plan(click(),click(750))
        self.assertEqual(r['status'],'blocked')
        self.assertIn('1/2',r['result'])
        self.assertEqual(len(self.f.v.posts),3)
        self.assertEqual(self.c.router.failures,1)
        self.assertIsNone(self.c.router.pending)
        self.assertIn('changed_pixels',[x.kwargs.get('reason') for x in self.s.record.call_args_list])

    async def test_pending_recheck_at_poll_limit_is_bounded(self):
        for _ in range(2):
            await self.f.run_plan(step('observe'))
        self.c.pending_turn=self.s.input_turn
        self.c.pending_after=0
        result=await self.f.run_plan(step('observe'))
        self.assertEqual(result['status'],'observed')
        self.assertIn('input_image',self.c.channel.send.call_args_list[-2].args[0])
        self.assertFalse(self.c.needs_check())
        self.c.pending_turn=self.s.input_turn
        result=await self.f.run_plan(step('observe'))
        self.assertEqual(result['status'],'blocked')
        self.assertFalse(self.f.v.posts)

    async def test_background_change_and_tiny_detail_change(self):
        await self.f.run_plan(self.zoom())
        self.f.v.image.putpixel((1,1),(3,0,0))
        result=await self.f.run_plan(self.zoom())
        self.assertIn('wider screen changed',result['image'])
        self.assertIsInstance(self.wire()[-2]['item']['output'],str)
        w,h=self.f.v.image.size
        self.f.v.image.putpixel((w//4,h//2),(254,255,255))
        await self.f.run_plan(self.zoom())
        self.assertEqual(len(self.wire()[-2]['item']['output']),2)

    async def test_overlapping_zoom_and_fresh_action_keep_pixels(self):
        await self.f.run_plan(self.zoom())
        r=await self.f.run_plan(self.zoom(251))
        self.assertIn('Overlapping zoom',r['image'])
        self.assertEqual(len(self.wire()[-2]['item']['output']),2)
        await self.f.run_plan(click(),self.zoom(251))
        self.assertEqual(len(self.wire()[-2]['item']['output']),2)

    async def test_shortened_front_context_requires_exact_match(self):
        with patch('live_desktop.view_context',side_effect=['front A','front A','front B']),self.window_summary():
            await self.f.run_plan(self.zoom())
            r=await self.f.run_plan(self.zoom(315))
            self.assertIn('Window list unchanged',r['result'])
            self.assertNotIn('front A',r['result'])
            r=await self.f.run_plan(self.zoom(400))
            self.assertIn('front B',r['result'])

    def window_summary(self):
        return patch.object(self.s.controls.windows,'summary',return_value='x'*250)

    async def test_costly_redispatch_hint_once_per_turn_never_issues_input(self):
        await self.connect()
        self.delegate('one')
        await self.f.run_plan(step('observe'))
        self.event('response.event',delegation_id='one',event=costly('a'))
        self.delegate('two')
        self.assertEqual(self.c.delegation_id,'two')
        self.event('response.event',delegation_id='two',event=costly('b'))
        await self.f.run_plan(step('observe'))
        self.delegate('three')
        self.assertEqual(self.c.delegation_id,'three')
        hints=[m for m in self.wire()if m['type']=='session.thinking.append']
        self.assertEqual(len(hints),1)
        self.assertFalse(self.f.v.posts)
        self.assertEqual(sum(m['type']=='response.create'for m in self.wire()),2)

    async def test_no_hint_after_fresh_speech_or_late_usage(self):
        await self.connect()
        self.delegate('one')
        await self.f.run_plan(step('observe'))
        self.event('session.input_transcript.delta',delta='Open Notes')
        self.delegate('two')
        self.event('response.event',delegation_id='one',event=costly('late'))
        self.assertGreater(self.c.estimate.units,0)
        await self.f.run_plan(step('observe'))
        self.delegate('three')
        self.assertFalse(any(m['type']=='session.thinking.append' for m in self.wire()))

    async def test_manual_astra_unchanged(self):
        await self.connect(ASTRA)
        self.assertIsNone(self.c.router)
        self.delegate('one')
        await self.f.run_plan(step('observe'))
        self.event('response.event',delegation_id='one',event=costly('a'))
        self.delegate('two')
        self.assertFalse(any(m['type']=='session.update' or m['type']=='session.thinking.append' for m in self.wire()))
