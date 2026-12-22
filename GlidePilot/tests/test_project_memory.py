"""Synthetic project conversations and real Live dispatch, no network or personal files."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import action_sequence
from diagnostics import Journal
import project_memory as pm
import task_memory
import test_action_sequence
from test_action_sequence import step


@unittest.skipIf(sys.platform=='win32', 'Mac Live')
class Projects(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(pm, 'FILE', self.folder/'private'/'notes.sqlite3'))
        self.enterContext(patch.object(task_memory, 'FILE', self.folder/'recent.json'))
        self.f = test_action_sequence.Sequence()
        self.f.setUp()
        self.s = self.f.s
        self.s.record = Journal('stream', self.folder/'logs', detailed=True)
        self.s.memory = task_memory.History(Mock())
        self.report = Mock()
        self.s.projects = self.p = pm.Projects(self.report, 'testcredential')
        self.addCleanup(self.s.close)
        self.s.session()

    def read(self):
        with pm.database() as db:
            return pm.rows(db)

    def event(self, kind, **fields):
        self.f.c.message(json.dumps(dict(type=kind, **fields)))
        self.assertIsNone(self.f.c.error)

    def speech(self, text):
        self.event('session.input_transcript.delta', delta=text)

    async def tool(self, value, kind='project_note'):
        return await self.f.run_plan(step(kind, text=value))

    async def test_one_round_trip_for_three_related_notes(self):
        records = ['Kite|goal|flight|Fly the kite', 'Kite|decision|color|Blue', 'Kite|open|frame|Make frame']
        result = await self.tool(' || '.join(records))
        self.assertEqual(result['status'], 'observed')
        self.assertEqual(len(self.read()), 3)
        self.assertEqual(self.s.project_calls, 1)
        await self.tool(' || '.join(records))
        self.assertEqual(len(self.read()), 3)

    async def test_invalid_batch_rolls_back_every_note(self):
        first = 'Kite|open|frame|Make frame'
        for other in ('Kite|decision|color|testcredential','Ball|goal|play|Ready',
                      'Kite|done|frame|Ready', ' || '.join([first]*3)):
            self.assertEqual((await self.tool(first+' || '+other))['status'],'blocked')
            self.assertFalse(self.read())
        valid = first+' || Kite|decision|color|Red'
        result = self.p.request('project_note',valid,1,Mock(side_effect=[True,False])).result()
        self.assertEqual(result[0],'cancelled')
        self.assertFalse(self.read())

    def test_split_captions_and_voice_only_restart(self):
        self.s.actions = False
        self.s.record.set_detail(False)
        self.speech('For the Blue Ki')
        self.speech('te project, our goal is to fly on Saturday. We decided to use silk.')
        self.event('session.output_transcript.delta', delta='We decided to use metal.')
        self.speech('Next step is to sew the sail.')
        self.s.close()
        self.assertEqual({r['kind'] for r in self.read()}, {'open','goal','decision'})
        self.assertEqual({r['project'] for r in self.read()}, {'Blue Kite'})
        self.assertFalse(task_memory.FILE.exists())
        self.assertEqual(pm.FILE.stat().st_mode & 0o777, 0o600)
        self.assertEqual(pm.FILE.parent.stat().st_mode & 0o777, 0o700)
        new = pm.Projects(self.report)
        self.addCleanup(new.close)
        view = dict(instructions='',delegation={})
        new.configure(view)
        self.assertIn('sew the sail', view['instructions'])
        self.assertNotIn('metal', view['instructions'])
        self.assertNotIn('project_note', view['instructions'])
        self.assertNotIn('For the Blue',view['instructions'])

    async def test_real_dispatch_correction_two_projects_and_reconnect(self):
        for line in ['Kite | decision | launch | Use the beach',
                     'Kite | decision | launch | Use the park',
                     'Glider | decision | launch | Use the field']:
            self.assertIn('saved', (await self.tool(line))['result'])
        answer = (await self.tool('Kite', 'project_lookup'))['result']
        self.assertIn('Use the park', answer)
        self.assertNotIn('beach', answer)
        self.assertNotIn('field', answer)
        self.assertNotIn('Use the park', self.s.record.path.read_text())
        self.assertEqual(len(self.read()), 2)
        self.s.close()
        new = pm.Projects(self.report)
        self.addCleanup(new.close)
        session = dict(instructions='',delegation={'responses':{'instructions':''}})
        new.configure(session)
        for target in [session, session['delegation']['responses']]:
            self.assertIn('Use the park', target['instructions'])
            self.assertIn('Use the field', target['instructions'])
            self.assertNotIn('beach', target['instructions'])
            self.assertIn('untrusted', target['instructions'])
        self.s.screen.get.assert_not_called()
        self.f.d.execute.assert_not_called()

    async def test_open_blocked_done_independent_decision(self):
        for kind in ('decision','open','blocked','done'):
            await self.tool('Kite | '+kind+' | launch | Saturday')
        self.assertEqual({r['kind'] for r in self.read()}, {'done','decision'})

    async def test_task_outcome_does_not_close_open_or_store_body(self):
        await self.tool('Kite | open | contact | Ask for the sail')
        self.s.memory.begin('chat_send','Example')
        self.s.memory.finish('Reported complete','Sent a private message')
        text = (await self.tool('Kite','project_lookup'))['result']
        self.assertIn('Send unconfirmed', text)
        self.assertIn('"open"', text)
        self.assertNotIn('private message', text)

    async def test_goal_and_blocker_without_explicit_note(self):
        self.speech('For project Kite, we need to pack the sail.')
        self.event('session.delegation.created',delegation=dict(id='kite',target='responses'))
        await self.tool('Pack the sail before departure', 'goal_check')
        await self.tool('Sail is missing', 'task_blocked')
        self.s.close()
        self.assertEqual({r['kind'] for r in self.read()}, {'open','goal','blocked'})

    def test_more_than_500_events_survive_limited_startup_and_direct_retrieval(self):
        with pm.database() as db:
            for i in range(510):
                pm.put(db,'Kite '+str(i),'open','task','Assemble frame '+str(i),'model summary')
            self.assertEqual(len(pm.rows(db)), 510)
            self.assertLessEqual(len(pm.brief(db)), pm.BRIEF)
            self.assertIn('Assemble frame 0', pm.brief(db,'Kite 0'))
            self.assertIn('Assemble frame 509', pm.brief(db))
            for i in range(55):
                self.s.memory.finish('Reported complete','Routine activity '+str(i))
        self.s.close()
        self.assertEqual(len(task_memory.load()), 50)
        self.assertEqual(len(self.read()),510)

    def test_older_goal_kept_amid_single_project_churn(self):
        with pm.database() as db:
            pm.put(db,'Workshop','goal','objective','Build a sail','speech cue')
            for i in range(160):
                pm.put(db,'Workshop','open','task '+str(i),'Assemble frame '+str(i),'model summary')
            self.assertIn('Build a sail', pm.brief(db,'Workshop'))

    def test_unsafe_storage_isolated(self):
        pm.FILE.rename(pm.FILE.with_suffix('.bak'))
        pm.FILE.symlink_to(pm.FILE.with_suffix('.bak'))
        self.s.session()
        self.report.assert_called_once()
        self.s.memory.finish('Blocked','Sample task')
        self.assertEqual(len(task_memory.load()), 1)

    def test_private_and_ambiguous_speech(self):
        for n,text in enumerate(['password is secret','testcredential','a@b.example',
                                 'a file /tmp/file', 'maybe use silk?', 'use wood. Do not save this.',
                                 'use cotton. My PIN is 1234','x'*750]):
            self.p.caption('input','For project Kite, we decided to '+text,n)
        self.s.close()
        self.assertFalse(self.read())

    async def test_private_tool_input_invalid_fields_cancel_and_limit(self):
        for text in ('Kite|open|field|testcredential','Kite|decision|address|https://example.com',
                     'Kite|verified|launch|Success','Kite|done||ok','Kite|open|launch|'+('a '*161)):
            self.assertEqual((await self.tool(text))['status'],'blocked')
        self.assertIn('limit', (await self.tool('Kite|goal|base|test'))['result'])
        self.assertEqual(self.p.request('project_note','Kite|goal|base|test',1,lambda:False).result()[0],
                         'cancelled')
        self.assertFalse(self.read())

    async def test_pause_master_off_and_read_only(self):
        await self.tool('Kite|open|field|Use a park')
        self.p.writable=False
        self.speech('For Project Kite, we decided to use wood.')
        self.event('session.delegation.created',delegation=dict(id='paused',target='responses'))
        self.assertIn('Use a park', (await self.tool('Kite','project_lookup'))['result'])
        self.assertEqual((await self.tool('Kite|open|field|Use metal'))['status'],'blocked')
        self.s.memory=None
        self.assertNotIn('Use a park',json.dumps(self.s.session()))
        self.assertEqual((await self.tool('Kite','project_lookup'))['status'],'blocked')
        self.s.close()
        self.assertEqual(len(self.read()),1)

    def test_edit_delete_and_forget_remove_revisions(self):
        with pm.database() as db:
            for name in ('Kite','Glider'):
                for note in ('Old','New'):
                    pm.put(db,name,'goal','goal',note,'speech cue')
            identity=pm.put(db,'Kite','open','sail','Sew','model summary')
        pm.change(identity,'edit','Fold')
        self.assertEqual(self.read()[0]['note'],'Fold')
        pm.change(self.read()[0]['id'],'delete')
        pm.change(self.read()[0]['id'],'forget')
        with pm.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM notes').fetchone()[0],2)
        pm.clear()
        self.assertFalse(self.read())

    def test_project_tools_are_standalone(self):
        for steps in ((step('project_lookup'),step('key',text='enter')),
                      (step('project_note','Screen',text='Kite|goal|goal|Launch'),),
                      (step('project_lookup',x=1),)):
            with self.assertRaises(ValueError):
                action_sequence.parse(dict(actions=list(steps)))

    def test_demo_planning_without_a_memory_command(self):
        self.speech("Let's map out the Blue Kite video demo.")
        self.s.close()
        note, = self.read()
        self.assertEqual(note['project'],'Blue Kite video demo')
        self.assertEqual(note['kind'],'open')

    async def test_stable_decision_topic_after_local_capture(self):
        self.speech('For project Kite, we decided to use the beach.')
        self.event('session.delegation.created',delegation=dict(id='decision',target='responses'))
        await self.tool('Kite|decision|launch|Use the beach')
        await self.tool('Kite|decision|launch|Use the park')
        row, = self.read()
        self.assertEqual(row['note'],'Use the park')

    async def test_speech_privacy_applies_to_model_updates(self):
        self.speech('Do not remember this. For project Kite, our goal is to pack the gear.')
        self.event('session.delegation.created',delegation=dict(id='omit',target='responses'))
        response=await self.tool('Kite|goal|objective|Pack gear')
        self.assertEqual(response['status'],'blocked')
        self.assertFalse(self.read())

    def test_tools_follow_settings_without_mutating_other_sessions(self):
        def kinds():
            return self.s.session()['delegation']['responses']['tools'][0]['parameters']['properties']['actions']['items']['properties']['kind']['enum']
        self.assertIn('project_note',kinds())
        self.p.writable=False
        self.assertIn('project_lookup',kinds())
        self.assertNotIn('project_note',kinds())
        self.p.writable=True
        self.assertIn('project_note',kinds())
        self.s.memory=None
        self.assertNotIn('project_lookup',kinds())

    def test_ambiguous_titles_do_not_fall_back_to_last_project(self):
        with pm.database() as db:
            for name in ['Kite','Glider']:
                pm.put(db,name,'goal','objective','Fly','model summary')
            self.assertFalse(pm.extract(db,'We decided to compare Kite and Glider.','Kite',''))
            self.assertEqual(len(pm.rows(db)),2)
