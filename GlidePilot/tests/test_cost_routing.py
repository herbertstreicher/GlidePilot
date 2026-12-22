"""Local Live transport and synthetic displays. No session, payment or input."""
import json
import threading
import time
import unittest
from unittest.mock import Mock, patch

import host
import test_action_sequence
from action_models import AUTO, ASTRA, TERRA, SOL
from intelligence import classify
from live_api import Call
from live_cost import Estimate, price
from live_desktop import config


def completion(model=TERRA, rid='one', **detail):
    return dict(type='response.completed', response=dict(model=model, id=rid,
        usage=dict(input_tokens=10000, output_tokens=100, input_tokens_details=detail)))


class Cost(unittest.TestCase):
    def test_standard_and_long_input_including_cache_and_output(self):
        usage = dict(input_tokens=272000, output_tokens=4, input_tokens_details=dict(
            cached_tokens=200000, cache_write_tokens=70000,
            cache_write_tokens_details=dict(ttl_30m_tokens=60000, ttl_12h_tokens=10000)))
        for model, factor in [(TERRA,1), (SOL,2), (ASTRA,8)]:
            self.assertEqual(price(model, usage)[0],factor*(20*2000+200000+25*60000+50*10000+400))
            longer = dict(usage,input_tokens=272001)
            self.assertEqual(price(model, longer)[0],factor*(2*(20*2001+200000+25*60000+50*10000)+600))

    def test_actual_snapshot_and_terminal_deduplication(self):
        log = Mock()
        meter = Estimate(log)
        self.assertEqual(meter.stats(60)['estimate'],'≈$0.07')
        event = completion(ASTRA+'-2026-11-15',cached_tokens=0)
        meter.observe(event)
        meter.observe(dict(event,type='response.done'))
        self.assertEqual(meter.stats(60),dict(estimate='≈$0.15',partial=False,alert=False))
        self.assertEqual(log.call_count,1)
        self.assertEqual(log.call_args.kwargs['target'],'astra')
        self.assertFalse(meter.stats(2000)['alert'])
        self.assertTrue(Estimate(log,True).stats(2000)['alert'])

    def test_missing_repaired_and_malformed_usage(self):
        meter = Estimate(Mock())
        meter.observe(dict(type='response.cancelled',response=dict(id='one')))
        self.assertTrue(meter.stats(0)['partial'])
        meter.observe(completion(cached_tokens=1000))
        self.assertFalse(meter.stats(0)['partial'])
        for bad in (-1,True,1.2,10001,None,[]):
            invalid = Estimate(Mock())
            invalid.observe(completion(cached_tokens=bad))
            self.assertTrue(invalid.stats(0)['partial'])
            self.assertEqual(invalid.units,0)
        meter.observe(completion('unsupported','two'))
        self.assertTrue(meter.stats(0)['partial'])
        self.assertTrue(price(SOL, completion(cache_write_tokens=5)['response']['usage'])[1]['partial'])

    def test_pending_until_report_received(self):
        meter = Estimate(Mock())
        meter.observe(dict(type='response.created',response=dict(id='one')))
        self.assertTrue(meter.stats(10)['partial'])
        meter.observe(completion(cached_tokens=400))
        self.assertFalse(meter.stats(10)['partial'])

    def test_bad_cache_breakdown(self):
        event = completion(cached_tokens=9000, cache_write_tokens=1000,
                           cache_write_tokens_details=dict(ttl_30m_tokens=2000,ttl_12h_tokens=0))
        with self.assertRaises(ValueError):
            price(TERRA,event['response']['usage'])


@unittest.skipIf(host.WINDOWS,'Mac Auto')
class Routing(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f = test_action_sequence.Sequence()
        self.f.setUp()
        self.c, self.s = self.f.c, self.f.s
        self.addCleanup(self.s.close)
        self.s.action_model = AUTO
        self.offer = Mock(return_value='answer')
        await self.c.negotiate(self.offer,'fake','offer')
        self.r = self.c.router

    def event(self, name, **fields):
        self.c.message(json.dumps(dict(type=name, **fields)))

    def acknowledge(self, model, key=None):
        self.event('session.updated',client_event_id=key or self.r.latest,
                   session=dict(delegation=dict(type='responses', responses=dict(model=model))))

    def sent(self):
        return [json.loads(call.args[0]) for call in self.c.channel.send.call_args_list]

    def test_levels(self):
        for text, model in [('open Safari',TERRA),('click the button',TERRA),
                ('type in the editor',TERRA),('open a file then review it',SOL),
                ('check the spreadsheet',SOL),('record the built-in display',SOL),
                ('debug the build',ASTRA),('find the root cause',ASTRA),
                ('review security permissions',ASTRA),('go ahead',None),('continue',None)]:
            self.assertEqual(classify(text),model)

    def test_live_unchanged_one_negotiation_no_action_no_replay(self):
        session = self.offer.call_args.args[1]
        self.assertEqual(session['model'],'gpt-live-1.2')
        self.assertEqual(session['delegation']['responses']['model'],TERRA)
        self.event('session.input_transcript.delta',delta='Investigate a crash')
        self.event('session.input_transcript.delta',delta=' and fix it')
        self.assertEqual(self.sent(),[dict(type='session.update',event_id=self.r.latest,
              session=dict(delegation=dict(type='responses',responses=dict(model=ASTRA))))])
        self.acknowledge(ASTRA,'other')
        self.assertEqual(self.r.current,TERRA)
        self.acknowledge(ASTRA)
        self.assertEqual(self.r.current,ASTRA)
        self.assertEqual(self.offer.call_count,1)
        self.f.d.execute.assert_not_called()
        self.assertFalse(self.c.stop.is_set())

    def test_coalesce_fragments_and_deescalate_on_new_request(self):
        self.r.heard(1,'review',1,False)
        self.r.heard(1,' and debug it',1.1,False)
        self.acknowledge(ASTRA)
        self.r.heard(2,'continue',2,False)
        self.r.poll(3)
        self.assertEqual(len(self.sent()),1)
        self.r.heard(3,'Open Safari',4,False)
        self.r.poll(4.2)
        self.acknowledge(TERRA)
        self.assertEqual(self.r.current,TERRA)
        self.assertEqual(len(self.sent()),2)

    def test_recovery_and_later_validation_failure_are_bounded(self):
        self.r.recovery(time.monotonic(),'timeout')
        self.acknowledge(SOL)
        key = self.r.latest
        self.event('error',error=dict(code='responses_validation_failed',client_event_id=key))
        self.assertEqual(self.sent()[-1]['session']['delegation']['responses'],dict(model=TERRA))
        self.acknowledge(TERRA)
        self.r.recovery(time.monotonic(),'timeout')
        self.assertTrue(self.r.frozen)
        self.assertEqual(len(self.sent()),2)
        self.assertFalse(self.c.stop.is_set())
        self.event('error',error=dict(code='responses_validation_failed',client_event_id=self.r.latest))
        self.assertTrue(self.c.stop.is_set())
        self.assertEqual(len(self.sent()),2)

    def test_superseded_error_cannot_revert_or_close_newer_route(self):
        self.r.recovery(1,'timeout')
        old = self.r.latest
        self.acknowledge(SOL)
        self.r.heard(2,'yes please go ahead',2,False)
        self.r.poll(3)
        self.assertEqual(len(self.sent()),1)
        self.r.heard(3,'open the document',4,False)
        self.r.poll(5)
        self.acknowledge(TERRA)
        self.event('error',error=dict(code='responses_validation_failed',client_event_id=old))
        self.assertEqual(self.r.current,TERRA)
        self.assertFalse(self.c.stop.is_set())
        self.assertFalse(self.r.frozen)

    def test_timeout_and_stop_do_not_replay(self):
        self.r.heard(1,'review the plan',0,False)
        self.r.heard(1,' stop',.1,True)
        self.r.poll(2)
        self.assertFalse(self.sent())
        self.r.heard(2,'review the plan',3,False)
        self.r.poll(3.2)
        self.r.poll(8)
        self.assertTrue(self.r.frozen)
        self.r.poll(9)
        self.assertEqual(len(self.sent()),1)
        self.assertFalse(self.c.stop.is_set())

    def test_mismatched_ack_and_unrelated_error(self):
        self.r.recovery(0,'timeout')
        self.acknowledge(ASTRA)
        self.assertTrue(self.r.frozen)
        self.event('error',error=dict(code='server_error',client_event_id='other'))
        self.assertTrue(self.c.stop.is_set())

    def test_stale_worker_charges_without_execution(self):
        self.c.delegation_id = 'new'
        self.event('response.event',delegation_id='old',event=completion(SOL,cached_tokens=0))
        self.assertEqual(self.c.estimate.stats(0)['estimate'],'≈$0.02')
        self.assertFalse(self.sent())

    async def test_saved_auto_resolved_at_session_creation(self):
        self.s.action_model = None
        with patch('live_desktop.action_model', return_value=AUTO):
            c = Call(self.s,threading.Event(),Mock())
            await c.negotiate(self.offer,'fake','offer')
        self.assertIsNotNone(c.router)
        self.assertEqual(self.offer.call_args.args[1]['delegation']['responses']['model'],TERRA)

    async def test_manual_pin_and_view_only(self):
        for model in (TERRA,SOL,ASTRA,AUTO):
            self.s.action_model = model
            self.s.actions = model != AUTO
            c = Call(self.s,threading.Event(),Mock())
            await c.negotiate(self.offer,'fake','offer')
            self.assertIsNone(c.router)
            self.assertIsNotNone(c.estimate)
            if self.s.actions:
                self.assertEqual(self.offer.call_args.args[1]['delegation']['responses']['model'],model)
            else:
                self.assertEqual(config(False,AUTO)['delegation'],{'type':'client'})

    async def test_fresh_capture_matching_action_can_omit_only_duplicate(self):
        await self.f.v.step('observe')
        await self.f.v.step('click',x=250,y=500)
        before = self.s.screen.get.call_count
        result = await self.f.run_plan(test_action_sequence.step('observe'))
        self.assertGreater(self.s.screen.get.call_count,before)
        self.assertIn('Fresh capture identical',result['image'])
        self.f.v.image.putpixel((20,30),(254,255,255))
        await self.f.v.step('observe')
