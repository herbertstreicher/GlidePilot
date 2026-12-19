"""Replay a pause mid-search with the actual Live message handler. No network or desktop."""
import asyncio
import json
import threading
import time
import unittest
from unittest.mock import Mock

from live_api import Call
from live_desktop import DesktopSource


class Recovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.source = s = DesktopSource(Mock(), None, None, True, Mock(), threading.Event())
        self.call = c = Call(s, s.stop, Mock())
        c.channel = Mock(readyState='open')
        c.deadline = time.monotonic() + 60
        self.event('session.started')
        self.event('session.input_transcript.delta', delta='Find that file')
        self.delegate('a')
        s.controls.run = Mock(return_value='Observed new request')

    def event(self, kind, **fields):
        self.call.message(json.dumps(dict(type=kind, **fields)))
        self.assertIsNone(self.call.error)

    def delegate(self, name):
        self.event('session.delegation.created', delegation=dict(id=name, target='responses'))

    def tool(self, identity, owner='a', find=False):
        args = (dict(operation='find', source='', name='Example', destination='', category='any', page=0)
                if find else dict(kind='open_app', app='Example', text='', x=0, y=0, delta=0))
        item = dict(type='function_call', name='mac_files' if find else 'mac_control',
                    call_id=identity, arguments=json.dumps(args))
        self.event('response.event', delegation_id=owner,
                   event=dict(type='response.output_item.done', item=item, response_id='r'+identity))

    def speech(self, delta=' and open it'):
        self.source.last_input = time.monotonic() - 2
        self.event('session.input_transcript.delta', delta=delta)

    def results(self):
        messages = [json.loads(c.args[0]) for c in self.call.channel.send.call_args_list]
        self.assertEqual([m['type'] for m in messages],
                         ['response.item.create','response.create'] * (len(messages)//2))
        return [(m['item']['call_id'], json.loads(m['item']['output'])['status'])
                for m in messages[::2]]

    async def flush(self):
        await asyncio.gather(*list(self.call.work))
        self.assertIsNone(self.call.error)

    async def test_pause_mid_search_then_fresh_delegation(self):
        started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()
        def native(args, token, deadline):
            if args['kind']=='file_find':
                loop.call_soon_threadsafe(started.set)
                release.wait(3)
                return 'Observed stale private metadata'
            return 'Observed new request'
        self.source.controls.run.side_effect = native
        self.tool('find', find=True)
        await asyncio.wait_for(started.wait(), 2)
        try:
            self.speech()
            self.assertEqual(self.results(), [('find','cancelled')])
            self.assertTrue(self.source.cancel.is_set())
            self.delegate('b')
            self.tool('next','b')
        finally:
            release.set()
        await self.flush()
        self.assertEqual(self.results(), [('find','cancelled'),('next','observed')])
        self.assertNotIn('private',str(self.call.channel.send.call_args_list))
        self.assertEqual(self.source.controls.run.call_count,2)
        self.assertFalse(self.source.pending)

    async def test_stop_prevents_queued_and_late_actions(self):
        self.tool('one')
        self.speech('stop')
        self.tool('two')
        self.tool('two')
        await self.flush()
        self.assertEqual(self.results(), [('one','cancelled'),('two','cancelled')])
        self.source.controls.run.assert_not_called()

    async def test_late_first_event_from_replaced_worker(self):
        self.delegate('b')
        self.delegate('a')
        self.tool('old','a')
        self.tool('new','b')
        await self.flush()
        self.assertEqual(self.results(), [('new','observed')])
        self.source.controls.run.assert_called_once()

    async def test_remote_cancellation_needs_no_continuation(self):
        self.tool('one')
        self.event('response.event',delegation_id='a',
                   event=dict(type='response.cancelled',response_id='rone'))
        self.speech()
        await self.flush()
        self.assertFalse(self.results())
        self.source.controls.run.assert_not_called()

    async def test_disconnect_prevents_returning_pending_results(self):
        self.tool('one')
        self.source.stop.set()
        self.source.input_activity(time.monotonic()+3)
        await self.flush()
        self.assertFalse(self.results())
        self.source.controls.run.assert_not_called()

    def finish(self, identity, owner):
        item = dict(type='function_call', name='mac_control', call_id=identity,
                    arguments=json.dumps(dict(kind='finish_task', app='Frontmost',
                                              text='', x=0, y=0, delta=0)))
        self.event('response.event', delegation_id=owner,
                   event=dict(type='response.output_item.done', item=item, response_id='r'+identity))

    async def test_duplicate_after_downloads_gets_result_before_next_request(self):
        self.finish('finished', 'a')
        await self.flush()
        self.delegate('b')
        self.tool('duplicate', 'b')
        self.tool('duplicate', 'b')
        await self.flush()
        self.source.controls.run.assert_not_called()
        self.assertEqual(self.results(), [('finished','completed'), ('duplicate','cancelled')])
        self.assertIn('already ended', str(self.call.channel.send.call_args_list))
        self.speech('Open Calculator')
        self.tool('late', 'b')
        await self.flush()
        self.source.controls.run.assert_not_called()
        self.delegate('c')
        self.tool('fresh', 'c')
        await self.flush()
        self.assertEqual(self.results()[-2:], [('late','cancelled'),('fresh','observed')])
        self.source.controls.run.assert_called_once()
        self.assertFalse(self.source.pending)

    async def test_post_finish_queue_receives_one_terminal_result_each(self):
        self.finish('finished', 'a')
        self.tool('queued', 'a')
        await self.flush()
        self.tool('after', 'a')
        await self.flush()
        self.assertEqual(self.results(), [('finished','completed'), ('queued','cancelled'),
                                          ('after','cancelled')])
        self.source.controls.run.assert_not_called()
        self.assertFalse(self.source.pending)
