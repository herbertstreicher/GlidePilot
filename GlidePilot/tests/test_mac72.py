"""Local-only MCP tests with a fake desktop and an isolated home."""
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import mcp_tools
import mcp_stdio
import mcp_wire
import test_action_sequence
if sys.platform == 'darwin':
    import mcp_bridge
    import mcp_desktop

INIT = dict(protocolVersion='2025-11-25',clientInfo=dict(name='Test agent',version='1'),capabilities={})


class Protocol(unittest.TestCase):
    def setUp(self):
        self.replies = []
        self.adapter = mcp_stdio.Adapter(self.replies.append)
        self.addCleanup(self.adapter.close)

    def send(self, method, **params):
        self.adapter.handle(dict(jsonrpc='2.0',id=1,method=method,params=params))
        return self.replies[-1]

    def test_initialize_discovery_no_access(self):
        with patch('mcp_stdio.socket.socket',side_effect=AssertionError):
            self.assertIn('error',self.send('tools/list'))
            self.assertEqual(self.send('initialize',**INIT)['result']['protocolVersion'],INIT['protocolVersion'])
            self.adapter.handle(dict(jsonrpc='2.0',method='notifications/initialized'))
            self.assertEqual(len(self.replies),2)
            self.assertEqual(self.send('ping')['result'],{})
            tools = self.send('tools/list')['result']['tools']
            self.assertEqual(len(tools),17)
            self.assertTrue(all(not t['inputSchema']['additionalProperties'] for t in tools))

    def test_no_private_or_arbitrary_dispatch(self):
        self.send('initialize',**INIT)
        for name in ('session_log','file_read','project_lookup','end_sharing','exec','approve'):
            self.assertEqual(self.send('tools/call',name=name)['error']['code'],-32602)

    def test_validate_complete_request(self):
        for name, args in [('desktop_observe',dict(x=0)),('desktop_click',dict(x=True,y=5,view=1)),
                          ('record_display',dict(display=False)),('desktop_scroll',dict(x=0,y=0,delta=9,view=1)),
                          ('desktop_sequence',dict(actions=[dict(kind='key',text='tab'),dict(kind='click',x=30)],view=1)),
                          ('desktop_sequence',dict(actions=[dict(kind='key',text='tab')]*9,view=1)),
                          ('desktop_type',dict(text='x',window='Frontmost')),('desktop_connect',dict(approved=True))]:
            with self.assertRaises(ValueError):
                mcp_tools.check(name,args)


@unittest.skipUnless(sys.platform=='darwin','Mac desktop')
class Desktop(unittest.TestCase):
    def setUp(self):
        self.f = f = test_action_sequence.Sequence()
        f.setUp()
        f.d.permissions.return_value = True,True
        self.api = mcp_desktop.Desktop(f.s)
        self.addCleanup(self.api.close)

    def test_readonly_inventory_and_magnification(self):
        out = self.api.call('window_list',{})
        self.assertEqual(len(out['content']),1)
        self.assertIn('@1=21',out['content'][0]['text'])
        for view, args in enumerate(({},dict(x=250,y=500)),1):
            text, photo = self.api.call('desktop_observe',args)['content']
            self.assertIn(f'View {view}.',text['text'])
            self.assertEqual(photo['mimeType'],'image/jpeg')
            Image.open(BytesIO(base64.b64decode(photo['data']))).verify()
        self.assertFalse(self.f.v.posts)

    def test_consumed_view_and_old_frame(self):
        self.api.call('desktop_observe',{})
        point = dict(x=250,y=500,view=1)
        self.assertFalse(self.api.call('desktop_click',point)['isError'])
        self.assertTrue(self.api.call('desktop_click',point)['isError'])
        self.api.call('desktop_observe',{})
        with patch('mcp_desktop.time.monotonic',return_value=time.monotonic()+31):
            self.assertTrue(self.api.call('desktop_click',dict(point,view=2))['isError'])
        self.assertEqual(len(self.f.v.posts),3)

    def test_sequence_both_displays(self):
        self.api.call('desktop_observe',{})
        acts=[dict(kind='click',x=x,y=500) for x in (250,750)]
        self.assertFalse(self.api.call('desktop_sequence',dict(view=1,actions=acts))['isError'])
        self.assertEqual(len(self.f.v.posts),6)

    def test_invalid_final_step_never_posts_first(self):
        self.api.call('desktop_observe',{})
        with self.assertRaises(ValueError):
            self.api.call('desktop_sequence',dict(view=1,actions=[dict(kind='click',x=250,y=500),
                dict(kind='key',text='not-a-real-key')]))
        self.assertFalse(self.f.v.posts)

    def test_keeps_existing_field_and_exact_readback(self):
        self.api.call('window_list',{})
        params = dict(text='longer than twenty characters',window='@1')
        self.f.k.field['AXValue']='draft'
        self.assertTrue(self.api.call('desktop_type',dict(params,expected=''))['isError'])
        self.f.d.execute.assert_not_called()
        self.f.k.field['AXValue']=''
        self.assertFalse(self.api.call('desktop_type',dict(params,expected=''))['isError'])
        self.assertFalse(self.api.call('desktop_verify_text',params)['isError'])
        mismatch=self.api.call('desktop_verify_text',dict(params,text='other'))
        self.assertTrue(mismatch['isError'])
        self.assertNotIn(params['text'],str(mismatch))
        self.assertEqual(self.f.k.steps(),['type'])

    def test_stale_focus_and_secure_editor(self):
        self.api.call('window_list',{})
        self.assertTrue(self.api.call('desktop_keyboard',dict(window='@2',keys=['cmd+f']))['isError'])
        self.f.k.field['AXSubrole']='AXSecureTextField'
        self.assertTrue(self.api.call('desktop_type',dict(window='@1',text='no'))['isError'])
        self.f.d.execute.assert_not_called()

    def test_no_input_after_revocation_or_permission_loss(self):
        self.api.call('desktop_observe',{})
        self.f.d.permissions.return_value=True,False
        self.assertTrue(self.api.call('desktop_click',dict(x=250,y=500,view=1))['isError'])
        self.f.d.permissions.return_value=True,True
        self.f.s.stop.set()
        self.assertTrue(self.api.call('window_list',{})['isError'])
        self.assertFalse(self.f.v.posts)

    def test_separate_recording_review(self):
        import window_recording
        s=self.f.s
        s.recording=window_recording.Recorder(s)
        s.approve=Mock(return_value=False)
        self.api.call('window_list',{})
        with patch.object(s.recording,'start_verified') as start:
            self.assertTrue(self.api.call('record_display',dict(display=4))['isError'])
            s.approve.assert_called_once()
            self.assertTrue(self.api.call('record_window',dict(window='@1'))['isError'])
            self.assertEqual(s.approve.call_count,2)
            start.assert_not_called()


@unittest.skipUnless(sys.platform=='darwin','Mac Unix socket')
class Transport(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory(dir='/tmp'))
        self.enterContext(patch('mcp_wire.Path.home',return_value=Path(home)))
        self.env = dict(os.environ, HOME=home)
        self.desktop = Mock()
        self.desktop.call.return_value=mcp_tools.result('synthetic')
        self.factory = Mock(return_value=self.desktop)
        self.bridge=mcp_bridge.Bridge(self.factory)
        self.bridge.start()
        self.addCleanup(self.cleanup)
        self.i=0
        self.client=self.launch()

    def cleanup(self):
        self.bridge.cancel()
        self.bridge.thread.join(3)
        self.assertFalse(self.bridge.thread.is_alive())
        self.assertFalse(Path(self.bridge.path).exists())

    def launch(self):
        client=subprocess.Popen([sys.executable,'-I','-B',mcp_stdio.__file__],stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=self.env)
        self.addCleanup(self.finish,client)
        self.request(client,'initialize',INIT)
        return client

    def finish(self,client):
        client.stdin.close()
        client.wait(timeout=3)
        client.stdout.close()
        self.assertEqual(client.stderr.read(),b'')
        client.stderr.close()

    def send(self,client,method,params):
        self.i+=1
        client.stdin.write(mcp_wire.frame(dict(jsonrpc='2.0',id=self.i,method=method,params=params)))
        client.stdin.flush()

    def request(self,client,method,params):
        self.send(client,method,params)
        return json.loads(client.stdout.readline())['result']

    def call(self,name,client=None):
        return self.request(client or self.client,'tools/call',dict(name=name,arguments={}))

    def connect(self):
        pending=self.call('desktop_connect')
        self.assertIn(self.bridge.code,pending['content'][0]['text'])
        self.assertEqual(len(self.bridge.code),6)

    def test_discovery_unpaired_busy_and_disconnect(self):
        self.connect()
        self.assertEqual(os.stat(self.bridge.path).st_mode & 0o777,0o600)
        self.bridge.approve('wrong')
        self.assertTrue(self.call('window_list')['isError'])
        self.factory.assert_not_called()
        self.bridge.approve(self.bridge.code)
        self.assertIn('Connected',self.call('desktop_status')['content'][0]['text'])
        self.assertTrue(self.call('desktop_connect',self.launch())['isError'])
        self.assertFalse(self.call('window_list')['isError'])
        self.desktop.call.assert_called_once_with('window_list',{})
        self.call('desktop_disconnect')
        self.bridge.thread.join(2)
        self.desktop.close.assert_called_once()

    def test_cancel_in_flight(self):
        self.connect()
        self.bridge.approve(self.bridge.code)
        started=threading.Event()
        def wait(*args):
            started.set()
            self.bridge.stop.wait(3)
            return mcp_tools.result('cancelled',True)
        self.desktop.call.side_effect=wait
        self.send(self.client,'tools/call',dict(name='window_list'))
        self.assertTrue(started.wait(2))
        self.client.stdin.write(mcp_wire.frame(dict(jsonrpc='2.0',method='notifications/cancelled',params=dict(requestId=self.i))))
        self.client.stdin.flush()
        self.assertTrue(self.bridge.stop.wait(2))
        self.bridge.thread.join(2)
        self.desktop.close.assert_called_once()

    def test_eof_disconnect(self):
        self.connect()
        self.client.stdin.close()
        self.assertTrue(self.bridge.stop.wait(2))

    def test_exclusive_listener_and_expiry(self):
        with self.assertRaises(OSError):
            mcp_bridge.Bridge(self.factory).start()
        with patch('mcp_bridge.PAIR_SECONDS',.1):
            self.connect()
            self.assertTrue(self.bridge.stop.wait(1))
        self.factory.assert_not_called()
