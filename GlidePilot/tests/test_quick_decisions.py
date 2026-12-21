"""Offline replay of GPT-Live Decisions triggers alongside real synthetic tool dispatch."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import patch,Mock

from accessible_controls import Item
from diagnostics import Journal
from live_api import TriggerRejected,LiveError,exchange
from quick_decisions import INPUT,Route,NAME
import test_action_sequence
from test_action_sequence import step


def choice(value,source='new',**extra):
    answer=dict(type='choice',name=NAME,choice=value,**extra)
    return dict(type='decision.event',source_event_id=source,source_event_type=INPUT,
                trigger_id='trigger',delegation_id=None,
                event=dict(type='decision.completed',decision=dict(answers=[answer])))


@unittest.skipIf(sys.platform=='win32','Mac only')
class Decisions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=f=test_action_sequence.Sequence()
        f.setUp()
        self.s,self.c,self.d=f.s,f.c,f.d
        self.s.use_quick=True
        self.s.action_model='gpt-6.3-astra'
        self.settings=self.s.session()

    def say(self,route):
        self.c.message(json.dumps(dict(type=INPUT,delta='Check again',event_id='new')))
        self.c.message(json.dumps(choice(route)))
        self.c.message(json.dumps(dict(type='session.delegation.created',delegation=dict(id='delegation'))))

    def test_switching_intelligence_preserves_voice_and_decisions(self):
        from action_models import INTELLIGENCE
        for model in INTELLIGENCE:
            self.s.action_model=model
            session=self.s.session()
            self.assertEqual(session['model'],'gpt-live-1.2')
            self.assertEqual(session['triggers'],self.settings['triggers'])
            self.assertEqual(session['delegation']['responses']['model'],model)

    def test_live_trigger_runs_alongside_astra(self):
        self.assertEqual(self.settings['delegation']['type'],'responses')
        self.assertEqual(self.settings['delegation']['responses']['model'],'gpt-6.3-astra')
        trigger,=self.settings['triggers']
        self.assertEqual((trigger['type'],trigger['event_type']),('decisions',INPUT))
        self.assertEqual(set(trigger['decisions']),{'questions'})
        question,=trigger['decisions']['questions']
        self.assertEqual(question['type'],'choice')
        self.assertEqual({c['value'] for c in question['choices']},
                         {'fields','buttons','refresh','plan','latest_reply','local_logs',
                          'composer','permissions','window_list','wait_change','continuity'})
        self.s.actions=False
        self.assertNotIn('triggers',self.s.session())
        self.assertIsNone(self.s.quick)
        self.s.actions=True
        self.s.use_quick=False
        self.assertNotIn('triggers',self.s.session())

    def test_newest_only_once_and_no_halt_or_late_choice(self):
        r=Route()
        r.heard('prior',4,False)
        r.heard('new',4,False)
        r.receive(choice('fields','prior'),4)
        r.receive(choice('buttons'),4)
        r.receive(choice('fields'),4)
        self.assertEqual(r.take(4),'buttons')
        self.assertIsNone(r.take(4))
        for halt,turn in ((True,4),(False,5)):
            r.heard('new',4,halt)
            r.receive(choice('fields'),4)
            self.assertEqual(r.take(turn),'plan')
        r.heard('new',4,False)
        r.receive(choice('local_logs'),4)
        r.started-=20
        self.assertEqual(r.take(4),'plan')

    def test_same_burst_delayed_decision_without_stale_override(self):
        r=Route()
        r.heard('first',1,False)
        r.heard('next',1,False)
        self.assertEqual(r.receive(choice('composer','first'),1),'composer')
        self.assertEqual(r.take(1),'composer')
        self.assertIsNone(r.receive(choice('buttons','next'),1))
        r.heard('first',2,False)
        r.heard('next',2,False)
        r.receive(choice('buttons','next'),2)
        self.assertIsNone(r.receive(choice('fields','first'),2))
        self.assertEqual(r.take(2),'buttons')
        r.heard('first',3,False)
        r.heard('halt',3,True)
        self.assertIsNone(r.receive(choice('composer','first'),3))
        self.assertEqual(r.take(3),'plan')

    def test_bad_events_do_not_end_call_or_run_actions(self):
        for msg in [choice('type'),choice(['buttons']),choice('local_logs',confidence=.45),
                    choice('local_logs',confidence=True),choice('buttons')|dict(delegation_id='other'),
                    choice('fields')|dict(source_event_type='session.output_transcript.delta'),
                    choice('buttons')|dict(event=dict(type='decision.failed')),
                    choice('buttons')|dict(event='bad'),choice('fields')|dict(trigger_id=None)]:
            self.c.message(json.dumps(dict(type=INPUT,delta='sample',event_id='new')))
            self.c.message(json.dumps(msg))
            self.assertEqual(self.s.quick.take(self.s.input_turn),'plan')
        self.assertFalse(self.c.stop.is_set())
        self.c.channel.send.assert_not_called()
        self.d.execute.assert_not_called()
        self.s.screen.get.assert_not_called()

    async def test_current_log_summary_added_once_without_raw_log(self):
        with tempfile.TemporaryDirectory() as folder:
            self.s.record=j=Journal('stream',Path(folder),detailed=True)
            j('transcript.message',kind='input',message='not for the tool')
            self.c.log=j
            self.say('local_logs')
            self.d.execute.assert_not_called()
            self.s.screen.get.assert_not_called()
            out=await self.f.run_plan(step('observe'))
            self.assertIn(str(j.path),out['result'])
            self.assertNotIn('not for the tool',str(out))
            next_out=await self.f.run_plan(step('observe'))
            self.assertNotIn(str(j.path),next_out['result'])
            self.d.execute.assert_not_called()
            events=[json.loads(line) for line in j.path.read_text().splitlines()]
            from app_version import MAC_BUILD
            self.assertTrue(all(row['build']==MAC_BUILD for row in events))
            self.assertEqual([(row['event'],row['kind']) for row in events if row['event'].startswith('decisions.')],
                             [('decisions.received','local_logs'),('decisions.route','local_logs')])

    async def test_no_choice_does_not_wait_or_reuse_late_result(self):
        self.c.message(json.dumps(dict(type=INPUT,delta='now',event_id='new')))
        self.c.message(json.dumps(dict(type='session.delegation.created',delegation=dict(id='new'))))
        await self.f.run_plan(step('observe'))
        self.c.message(json.dumps(choice('buttons')))
        self.assertIsNone(self.s.quick.take(self.s.input_turn))

    async def test_refresh_does_not_reuse_identical_frame(self):
        await self.f.run_plan(step('observe'))
        self.s.quick.heard('new',self.s.input_turn,False)
        self.c.message(json.dumps(choice('refresh')))
        result=await self.f.run_plan(step('observe'))
        self.assertIn('Fresh full desktop',result['result'])
        self.assertIn('input_image',self.c.channel.send.call_args_list[-2].args[0])

    async def test_candidate_selection_without_input(self):
        self.say('buttons')
        controls=[Item('field','AXTextField','Search',(1,2,3,4),''),
                  Item('btn','AXButton','Export',(10,20,50,60),'')]
        with patch('window_index.native_window',return_value='w'),patch('window_index.pending_sheet',return_value=False), \
                patch('accessible_controls.visible',return_value=(controls,True)) as scan:
            out=await self.f.run_plan(step('observe'))
        self.assertIn('Export',out['result'])
        self.assertNotIn('Search',out['result'])
        self.assertLessEqual(scan.call_args.kwargs['budget'],.12)
        self.d.execute.assert_not_called()
        self.d.ax.AXUIElementPerformAction.assert_not_called()
        self.d.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_decisions_applies_on_automatic_post_action_image(self):
        self.say('window_list')
        await self.f.run_plan(step('magnify',x=230,y=690))
        self.assertIn('Active window @1',self.c.channel.send.call_args_list[-2].args[0])
        self.assertIsNone(self.s.quick.choice)
        self.d.execute.assert_not_called()

    async def test_composer_hint_never_types(self):
        self.say('composer')
        with patch('quick_decisions.candidates',return_value='') as scan:
            out=await self.f.run_plan(step('observe'))
        self.assertEqual(scan.call_args.args[2],'fields')
        self.assertIn('chat_check',out['result'])
        self.d.execute.assert_not_called()
        self.d.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_permission_signal_and_combined_diagnostic(self):
        self.say('permissions')
        self.d.permissions.return_value=(True,True)
        out=await self.f.run_plan(step('observe'))
        self.assertIn('Full Mac control granted',out['result'])
        with tempfile.TemporaryDirectory() as folder:
            self.s.record=Journal('stream',Path(folder))
            result=await self.f.run_plan(step('session_log'),step('observe'))
            self.assertIn('Full Mac control granted',result['result'])
            self.assertIn('local session log',result['result'])
            self.assertIn('input_image',self.c.channel.send.call_args_list[-2].args[0])
        self.d.execute.assert_not_called()

    async def test_no_self_inspection_or_false_permission_claim(self):
        out=await self.f.run_plan(step('inspect_controls','GlidePilot','update'))
        self.assertIn('cannot control itself',out['result'])
        self.assertIn('session_log',out['result'])
        self.d.execute.assert_not_called()

    async def test_per_target_denial_is_not_global_denial(self):
        await self.f.run_plan(step('observe'))
        self.d.input_allowed.side_effect=lambda pid=None:pid is None
        out=await self.f.run_plan(step('click','Screen',x=230,y=690))
        self.assertEqual(out['status'],'blocked')
        self.assertIn('specific target',out['result'])
        self.assertFalse(self.f.v.posts)

    async def test_wait_change_polls_locally_until_new_pixels(self):
        self.say('wait_change')
        look=step('magnify',x=230,y=690)
        await self.f.run_plan(look)
        white=self.f.v.image.copy()
        black=white.copy()
        black.paste('black',(0,0,*black.size))
        self.s.screen.get.side_effect=[white,black]
        out=await self.f.run_plan(look)
        self.assertEqual(out['status'],'observed',out)
        self.assertEqual(self.s.screen.get.call_count,3)
        self.assertIsNone(self.s.wait_turn)
        self.assertEqual(self.s.repeat_views,0)
        self.d.execute.assert_not_called()

    async def test_three_identical_closeups_stop_task_not_sharing(self):
        look=step('magnify',x=230,y=690)
        for _ in range(2):self.assertEqual((await self.f.run_plan(look))['status'],'observed')
        out=await self.f.run_plan(look)
        self.assertEqual(out['status'],'blocked')
        self.assertIn('Stop polling',out['result'])
        self.assertTrue(self.s.cancel.is_set())
        self.assertFalse(self.s.stop.is_set())
        self.d.execute.assert_not_called()

    async def test_scan_failure_preserves_normal_observation(self):
        self.say('fields')
        with patch('quick_decisions.candidates',side_effect=RuntimeError):
            out=await self.f.run_plan(step('observe'))
        self.assertEqual(out['status'],'observed')
        self.assertIn('input_image',self.c.channel.send.call_args_list[-2].args[0])

    async def test_explicit_rejection_keeps_astra_and_retries_only_once(self):
        offer=Mock(side_effect=[TriggerRejected('no decisions'),'sdp'])
        self.assertEqual(await self.c.negotiate(offer,'fake','offer'),'sdp')
        self.assertIsNone(self.s.quick)
        first,second=[x.args[1] for x in offer.call_args_list]
        self.assertIn('triggers',first)
        self.assertEqual(second,{k:v for k,v in first.items() if k!='triggers'})
        self.assertEqual(second['delegation']['responses']['model'],'gpt-6.3-astra')

    async def test_no_ambiguous_session_retry(self):
        offer=Mock(side_effect=LiveError('Could not establish a Live session.'))
        with self.assertRaises(LiveError):await self.c.negotiate(offer,'fake','offer')
        offer.assert_called_once()

    def test_transport_rejection_is_scoped_and_redacted(self):
        for code,param,message,exc in [(400,'session.triggers[0]','fake-secret',TriggerRejected),
                (403,None,'Missing api.decisions.write fake-secret',TriggerRejected),
                (401,None,'fake-secret',LiveError),(400,'session.model','fake-secret',LiveError)]:
            data=json.dumps(dict(error=dict(message=message,param=param))).encode()
            error=urllib.error.HTTPError('url',code,'test',{},io.BytesIO(data))
            with patch('urllib.request.build_opener') as op:
                op.return_value.open.side_effect=error
                with self.assertRaises(exc) as caught:exchange('fake-secret',self.settings,'offer')
                self.assertIs(type(caught.exception),exc)
                self.assertNotIn('fake-secret',str(caught.exception))
