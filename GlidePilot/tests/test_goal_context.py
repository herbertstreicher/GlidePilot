"""Replay Mac Live events locally. The worker replies and tools here are fixtures."""
import asyncio
import json
import sys
import time
import unittest
from unittest.mock import Mock

import action_sequence
from goal_context import cue
from live_desktop import config
from test_action_sequence import step
import test_action_sequence
from test_quick_decisions import choice


class Speech(unittest.TestCase):
    def test_100_reaffirmations_and_100_stops(self):
        keep = ('Make it so', 'I meant what I said', 'I didn’t stop you', "Don't stop",
                'Do not stop', 'Keep going', 'Go ahead', 'Carry on', 'Continue', 'Proceed')
        stop = ('Stop', 'Cancel', 'Pause', 'Hold on', 'Stop now', 'Stop that', 'Wait',
                'Do not continue', 'Never mind', 'Forget it')
        for prefix in ('', 'Please ', 'Okay, ', 'Now ', 'Just '):
            for ending in ('', ' please!'):
                for phrases, expected in ((keep, 'reaffirm'), (stop, 'stop')):
                    for phrase in phrases:
                        with self.subTest(text=prefix+phrase+ending):
                            self.assertEqual(cue(prefix+phrase+ending), expected)

    def test_other_intents_do_not_grant_a_continuation(self):
        for text,signal in [('Why not?', 'question'), ('Why did you stop?', 'question'),
                            ("I didn't say stop", 'reaffirm'), ('No', 'clarify'), ('Mute', 'mute'),
                            ('End and mute', 'mute'), ('Stop sharing', 'mute'),
                            ('Stop recording', 'clip_end'), ('Please stop the recording', 'clip_end')]:
            self.assertEqual(cue(text), signal)
        for text in ('Do not proceed', 'He said “make it so”', 'I said stop',
                     'Don’t stop, actually cancel', 'Continue? No, stop', 'Never send it'):
            self.assertNotEqual(cue(text),'reaffirm')


@unittest.skipIf(sys.platform=='win32','Mac Live only')
class Ownership(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=f=test_action_sequence.Sequence()
        f.setUp()
        self.s,self.c,self.d=f.s,f.c,f.d
        self.serial=0

    def event(self,kind,**fields):
        self.c.message(json.dumps(dict(type=kind,**fields)))
        self.assertIsNone(self.c.error)

    def delegate(self):
        self.serial+=1
        self.event('session.delegation.created',delegation={'id':str(self.serial)})

    def speech(self,*chunks):
        self.s.last_input=time.monotonic()-2
        for chunk in chunks:
            self.event('session.input_transcript.delta',delta=chunk,event_id='new')

    def reply(self,text,owner=None):
        item=dict(type='message',role='assistant',content=[dict(type='output_text',text=text)])
        self.event('response.event',delegation_id=owner or str(self.serial),
                   event=dict(type='response.output_item.done',item=item))

    async def check(self,note=''):
        out=await self.f.run_plan(step('goal_check',text=note))
        self.assertEqual(out['status'],'observed')
        return out['result']

    async def test_build58_repeated_false_stops_no_tool_calls(self):
        # Synthetic task with the original event order, including a second delegation with no intervening
        # user speech after "Why not?". No new tool calls invented in the replay.
        self.speech('Start preparing the workshop handout')
        self.delegate()
        for words,answer,signal in [
            (('Sure ,but you can still do it',), 'I won’t make any changes now.', 'reaffirm'),
            (('Please include the materials list in the handout',), 'What would that look like?', 'unknown'),
            (('Make it',' so'), 'Okay, I won’t proceed.', 'reaffirm'),
            (('Why not',), 'You had asked me to proceed.', 'question'),
            ((), 'Okay. I won’t proceed.', 'question'),
            (('Include the steps for folding the kite',), '', 'unknown'),
            (('I meant what',' I said'), 'Okay. I’ll stop. Sorry for the confusion.', 'reaffirm'),
            (("I didn't",' stop',' you'), '', 'reaffirm')]:
            token=self.s.cancel
            if words:self.speech(*words)
            self.delegate()
            self.assertTrue(token.is_set())
            if answer:self.reply(answer)
            self.assertEqual(self.s.goal.signal,signal)
            self.assertFalse(self.s.cancel.is_set())
            self.assertIsNone(self.s.finished_turn)
            self.assertFalse(self.s.stop.is_set())
            if 'proceed.' in answer or 'I’ll stop' in answer:self.assertTrue(self.s.goal.conflict)
        self.c.channel.send.assert_not_called()
        self.assertFalse(self.c.work)
        self.assertFalse(self.s.calls)
        self.assertEqual([e.kwargs['kind'] for e in self.s.record.call_args_list if e.args[0]=='goal.conflict'],
                         ['reaffirm','question','reaffirm'])
        # The next fresh read gets actionable context even with Decisions off.
        view=await self.f.run_plan(step('observe'))
        self.assertIn('reaffirmation',view['image'])
        self.assertIn('assistant stop reply',view['image'])
        self.assertFalse(self.s.goal.conflict)
        self.d.execute.assert_not_called()

    async def test_checkpoint_and_model_reassessment_without_replaying_input(self):
        self.speech('Propose a change')
        self.delegate()
        note='Outline the kite workshop. Plan only. No publication.'
        self.assertIn(note,await self.check(note))
        self.s.screen.get.assert_not_called()
        self.speech('Make it so')
        self.delegate()
        self.reply('Okay, I won’t proceed.')
        self.reply('Okay, I won’t proceed.')
        self.assertEqual(sum(e.args[0]=='goal.conflict' for e in self.s.record.call_args_list),1)
        self.delegate()
        result=await self.check()
        self.assertIn(note,result)
        self.assertIn('Recheck user intent',result)
        self.delegate()
        self.assertIn('Do not poll',await self.check())
        self.speech('Actually change the goal')
        self.delegate()
        self.assertNotIn(note,await self.check('Check the selected display'))
        self.assertFalse(self.s.goal.conflict)
        self.assertNotIn(note,str(self.s.record.call_args_list))
        self.d.execute.assert_not_called()
        await self.f.run_plan(step('finish_task',text='Answered the question'))
        self.assertFalse(self.s.goal.note)
        self.assertTrue(self.s.cancel.is_set())

    async def test_early_delegation_in_negation_and_stale_reply(self):
        for start,end in [("Don’t",' stop'),('I did not',' stop you'),("I didn't st",'op you')]:
            self.speech(start)
            self.delegate()
            turn=self.s.input_turn
            self.event('session.input_transcript.delta',delta=end)
            self.assertEqual(self.s.goal.signal,'reaffirm')
            self.assertFalse(self.s.cancel.is_set())
            self.assertEqual(self.s.input_turn,turn)
            self.reply("Okay, I won't proceed.",owner=str(self.serial-1))
            self.assertFalse(self.s.goal.conflict)
        self.c.channel.send.assert_not_called()

    async def test_clip_only_then_explicit_stop_and_disconnect(self):
        self.speech('Do a task')
        self.delegate()
        await self.check('Demo of the editor')
        self.s.recording=Mock()
        self.s.recording.active.return_value=False
        self.speech('Stop',' recording')
        self.delegate()
        self.assertEqual(self.s.goal.signal,'clip_end')
        self.s.controls.run=Mock(return_value='Verified saved clip')
        await self.f.run_plan(step('stop_recording'))
        self.s.recording.stop_now.assert_called_once()
        await self.f.run_plan(step('finish_task',text='Saved the recording'))
        self.assertTrue(self.s.goal.note)
        self.assertFalse(self.s.stop.is_set())
        self.speech('Stop')
        self.delegate()
        self.reply('Okay. I’ll stop.')
        self.assertFalse(self.s.goal.conflict)
        await self.f.run_plan(step('stop_task'))
        self.assertFalse(self.s.goal.note)
        self.assertTrue(self.s.cancel.is_set())
        self.speech('End and mute')
        self.delegate()
        self.f.send(step('end_sharing'))
        self.assertTrue(self.s.stop.is_set())

    async def test_quick_correction_after_output_reopens_a_blocked_goal(self):
        self.speech('Improve the app')
        self.delegate()
        await self.check('Plan only. No installation.')
        await self.f.run_plan(step('task_blocked',text='Missing a target'))
        self.event('session.output_transcript.delta',delta='Which target?')
        turn=self.s.input_turn
        self.event('session.input_transcript.delta',delta='I meant GlidePilot')
        self.assertGreater(self.s.input_turn,turn)
        self.delegate()
        result=await self.check()
        self.assertIn('No installation',result)
        self.assertIn('Work was blocked',result)
        self.d.execute.assert_not_called()

    async def test_interrupted_write_stays_unconfirmed(self):
        self.speech('Type into the editor')
        self.delegate()
        await self.check('Edit the document')
        self.s.visual=False
        def run(*args):
            self.speech('I meant what I said')
            return 'Delivered stale private result'
        self.s.controls.run=Mock(side_effect=run)
        self.f.send(step('type',text='sample'))
        await asyncio.gather(*list(self.c.work))
        self.delegate()
        result=await self.check()
        self.assertIn('type unconfirmed',result)
        self.assertIn('Never repeat',result)
        self.assertNotIn('private result',str(self.c.channel.send.call_args_list))
        self.s.controls.run.assert_called_once()
        self.s.close()
        self.assertIsNone(self.s.goal)

    async def test_goal_tool_scope_and_view_only(self):
        for args in [[step('goal_check',app='Screen')],[step('goal_check',x=1)],
                     [step('goal_check',text='x'*513)], [step('goal_check'),step('key',text='enter')]]:
            with self.assertRaises(ValueError):action_sequence.parse({'actions':args})
        self.assertIn('omitted',await self.check('password is secret'))
        self.assertFalse(self.s.goal.note)
        self.assertNotIn('goal_check',str(config(False)))
        for direct in (True,False):
            session=config(True,model_chat=direct)
            for prompt in (session['instructions'],session['delegation']['responses']['instructions']):
                self.assertIn('Make it so',prompt)
                self.assertIn('goal_check',prompt)
                self.assertIn('underlying model',prompt)

    async def test_decisions_context_only_on_a_fresh_observation(self):
        self.s.use_quick=True
        self.s.session()
        self.speech('Continue')
        self.delegate()
        await self.check('Improve continuity')
        self.speech('What about that change')
        self.event('decision.event',**{k:v for k,v in choice('continuity').items() if k!='type'})
        self.delegate()
        view=await self.f.run_plan(step('observe'))
        self.assertIn('Improve continuity',view['image'])
        self.assertIn('No authority granted',view['image'])
        self.d.execute.assert_not_called()
