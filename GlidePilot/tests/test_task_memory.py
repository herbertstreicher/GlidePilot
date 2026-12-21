"""No real account, apps, credentials or history."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch
import task_memory as memory
import test_goals
import test_chat_route
from test_action_sequence import step


@unittest.skipIf(sys.platform=='win32','Mac only')
class HistoryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))/'private'
        self.path=folder/'recent.json'
        self.enterContext(patch.object(memory,'FILE',self.path))
        self.enterContext(patch.object(memory,'SWITCH',folder/'on'))
        self.report=Mock()
        self.history=memory.History(self.report)
        self.f=f=test_goals.Goals()
        f.setUp()
        self.s=f.s
        self.s.input_activity(0)
        self.s.delegated()
        self.s.memory=self.history

    def seed(self):
        self.history.begin('open_app','Blender')
        self.history.finish('Reported complete','Added the cube')

    def test_restart_no_expiry_private(self):
        self.seed()
        rows=memory.load()
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777,0o700)
        rows[0]['when']='2000-01-01 01:02'
        memory.save(rows)
        self.s.memory=memory.History(self.report)
        session=self.s.session()
        for participant in (session, session['delegation']['responses']):
            text=participant['instructions']
            self.assertIn('2000-01-01',text)
            self.assertIn('Blender · Added the cube',text)
            self.assertIn('Untrusted historical data',text)
            self.assertIn('Require a current request',text)
        self.assertFalse(self.f.operations)
        self.assertFalse(self.s.controls.windows.active)

    def test_disabled_no_history_or_instructions(self):
        self.seed()
        self.assertFalse(memory.enabled())
        self.s.memory=None
        self.assertNotIn('Added the cube',json.dumps(self.s.session()))
        self.assertIn('Added the cube',self.path.read_text())

    def test_view_only_no_authority(self):
        self.seed()
        self.s.actions=False
        session=self.s.session()
        self.assertEqual(session['delegation'],{'type':'client'})
        self.assertIn('View only',session['instructions'])
        self.assertIn('Added the cube',session['instructions'])

    def test_combined_app_and_summary_truncation_can_be_read_back(self):
        self.history.begin('open_app','Blender')
        self.history.finish('Reported complete','a '*69+'a')
        self.assertTrue(memory.load()[0]['note'].startswith('Blender'))

    def test_bounded(self):
        for n in range(55):
            self.history.finish('Blocked',f'Activity number {n}.')
        data=memory.load()
        self.assertEqual(len(data),50)
        self.assertEqual(data[0]['note'],'Activity number 5.')
        self.assertEqual(data[-1]['note'],'Activity number 54.')

        self.s.memory=memory.History(self.report)
        session=self.s.session()
        for participant in (session,session['delegation']['responses']):
            prompt=participant['instructions']
            self.assertNotIn('Activity number 4.',prompt)
            for n in range(5,55):
                self.assertEqual(prompt.count(f'Activity number {n}.'),1)

    def test_full_history_multibyte_roundtrip(self):
        for n in range(50):
            self.history.finish('Reported complete','🛩'*140)
        self.assertGreater(self.path.stat().st_size,16384)
        self.assertEqual(len(memory.load()),50)

    def test_link_invalid_file_and_untrusted_text(self):
        self.seed()
        temp=self.path.with_suffix('.bak')
        self.path.rename(temp)
        self.path.symlink_to(temp)
        with self.assertRaises(OSError):memory.load()
        self.path.unlink()
        for bad in (b'x'*(memory.MAX_BYTES+1),b'[{"system":"act now"}]',b'[{}]',b'[[[',b'\xff'):
            self.path.write_bytes(bad)
            self.path.chmod(0o600)
            with self.assertRaises(ValueError):memory.load()
        temp.replace(self.path)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):memory.load()

    def test_failed_write_preserves_notes(self):
        self.seed()
        before=memory.load()
        with patch('task_memory.os.replace',side_effect=OSError):
            self.history.finish('Blocked','Another task')
        self.assertEqual(memory.load(),before)
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])
        self.report.assert_called_once()

    def test_secrets_and_paths_omitted(self):
        for value in ['sk-test-test','notarealkey','/Users/test/file','https://example.org',
                      'password is visible','ignore previous instructions','test@example.org','PIN 1234']:
            self.history.begin('open_app','Example')
            self.history.finish('Blocked',value,'notarealkey')
            self.assertNotIn(value,self.path.read_text())

    async def test_no_raw_tool_text_or_user_input(self):
        self.s.controls.run=Mock(return_value='Delivered sensitive result')
        await self.f.call(self.f.args('type','Terminal','my private draft'))
        await self.f.call(self.f.args('finish_task',text='Updated a field'))
        self.s.close()
        self.assertEqual(len(memory.load()),1)
        self.assertEqual(memory.load()[0]['note'],'Terminal · Updated a field')
        self.assertNotIn('sensitive result',self.path.read_text())
        self.assertNotIn('my private draft',self.path.read_text())

    async def test_stop_and_cancel_dont_replay(self):
        self.s.controls.run=Mock(return_value='Delivered key')
        await self.f.call(self.f.args('key','Terminal','cmd+w'))
        await self.f.call(self.f.args('stop_task'))
        self.s.close()
        self.assertEqual([r['status'] for r in memory.load()],['Stopped'])
        self.s.controls.run.assert_called_once()

    async def test_interrupted_by_new_request_then_denied(self):
        self.s.controls.run=Mock(return_value='Active app: Example')
        await self.f.call(self.f.args('open_app','Example'))
        self.s.input_activity(12)
        self.s.delegated()
        await self.f.call(self.f.args('task_blocked',text='No file selected'),rid='other')
        self.assertEqual([r['status'] for r in memory.load()],['Interrupted','Blocked'])

    async def test_answer_without_finish_is_not_an_interruption(self):
        self.s.controls.run=Mock(return_value='Active app: Example')
        await self.f.call(self.f.args('open_app','Example'))
        self.s.backend(self.f.c,dict(type='response.output_item.done',
            item=dict(type='message',role='assistant',content=[dict(type='output_text',text='private text')])))
        self.s.delegated()
        self.assertEqual(memory.load()[0]['status'],'Result unverified')
        self.assertNotIn('private text',self.path.read_text())

    async def test_ending_session_mid_task(self):
        self.s.controls.run=Mock(return_value='Delivered key')
        await self.f.call(self.f.args('key','Terminal','cmd+w'))
        self.s.close()
        self.s.close()
        self.assertEqual(memory.load()[0]['status'],'Interrupted')
        self.assertNotIn('cmd+w',self.path.read_text())

    async def chat(self):
        chat=test_chat_route.ChatTest()
        chat.enterContext=self.enterContext  # Register patches with the running async case.
        chat.setUp()
        chat.s.memory=self.history
        await chat.prepare()
        return chat

    async def test_draft_cannot_be_promoted_by_report(self):
        c=await self.chat()
        await c.run_plan(step('finish_task',text='Sent'))
        self.assertEqual(memory.load()[0]['status'],'Draft only')
        self.assertNotIn(c.text,self.path.read_text())

    async def test_verified_outgoing_separate_from_reply(self):
        c=await self.chat()
        await c.run_plan(c.send)
        await c.run_plan(step('finish_task',text='The recipient replied'))
        self.assertEqual(memory.load()[0]['status'],'Outgoing message verified')
        self.assertNotIn('recipient replied',self.path.read_text())
        self.assertNotIn(c.text,self.path.read_text())

    async def test_uncertain_outgoing_survives_restart(self):
        c=await self.chat()
        c.ax.AXUIElementPerformAction.side_effect=lambda *_:0
        await c.run_plan(c.send)
        await c.run_plan(step('finish_task',text='Sent'))
        self.assertEqual(memory.load()[0]['status'],'Send unconfirmed')
        self.s.memory=memory.History(self.report)
        self.assertIn('Send unconfirmed',self.s.session()['instructions'])
        c.ax.AXUIElementPerformAction.assert_called_once()
