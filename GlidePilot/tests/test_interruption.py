import asyncio,time,unittest
from unittest.mock import Mock
import test_goals

class Interrupt(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.case=c=test_goals.Goals()
        c.setUp()
        self.s=c.s
        self.s.input_activity(0)
        self.s.delegated()
    async def test_exact_sequence_from_headset(self):
        c=self.case
        self.s.input_activity(.28)
        self.assertFalse(self.s.cancel.is_set())
        await c.call(c.args('finish_task'),rid='first')
        self.s.delegated()
        self.assertTrue(self.s.cancel.is_set())
        await c.call(c.args('open_app','Example'),rid='auto')
        c.d.activate.assert_not_called()
        self.s.input_activity(90)
        await c.call(c.args('open_app','Example'),rid='late')
        c.d.activate.assert_not_called()
        self.s.delegated()
        self.assertFalse(self.s.cancel.is_set())
        self.assertIn('Observed',(await c.call(c.args('observe'),rid='fresh'))['result'])
    async def test_new_speech_cancels_queued_input(self):
        c=self.case
        self.s.controls.run=Mock(return_value='Delivered')
        async with self.s.action_lock:
            task=asyncio.create_task(c.call(c.args('key','Terminal','cmd+w')))
            await asyncio.sleep(0)
            self.s.input_activity(22)
        await task
        self.s.controls.run.assert_not_called()
    async def test_new_speech_cancels_active_call(self):
        token=self.s.cancel
        self.s.input_activity(7)
        self.assertTrue(token.is_set())
        self.s.delegated()
        self.assertIsNot(self.s.cancel,token)
        self.assertFalse(self.s.cancel.is_set())
    async def test_fragment_is_not_a_new_turn(self):
        self.s.input_activity(.6)
        self.s.input_activity(1.1)
        self.assertFalse(self.s.cancel.is_set())
