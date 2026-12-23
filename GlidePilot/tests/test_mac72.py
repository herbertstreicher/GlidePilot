"""Local-only MCP tests with a fake desktop and an isolated home."""
import base64
from dataclasses import replace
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
            self.assertEqual(len(tools),18)
            self.assertIn('desktop_visual_type', {tool['name'] for tool in tools})
            self.assertTrue(all(not t['inputSchema']['additionalProperties'] for t in tools))

    def test_scroll_signs_documented_for_both_tools(self):
        for name in ('desktop_scroll','desktop_sequence'):
            doc = mcp_tools.TOOLS[name]['description'].lower()
            self.assertIn('negative delta scrolls down', doc)
            self.assertIn('positive delta scrolls up', doc)
        for delta in (0, True, -7, 7):
            point = dict(x=250, y=500, delta=delta)
            with self.assertRaises(ValueError):
                mcp_tools.check('desktop_scroll', dict(view=1, **point))
            with self.assertRaises(ValueError):
                mcp_tools.check('desktop_sequence', dict(view=1, actions=[dict(kind='scroll', **point)]))

    def test_line_breaks_only_in_comparisons(self):
        for sep in ('\r','\n','\r\n'):
            text = 'first'+sep+'second'
            mcp_tools.check('desktop_verify_text', dict(window='@1', text=text))
            mcp_tools.check('desktop_type', dict(window='@1', text='safe', expected=text))
            for name, args in [('desktop_type',dict(window='@1',text=text)),
                               ('desktop_visual_type',dict(view=1,x=10,y=10,text=text)),
                               ('desktop_sequence',dict(view=1,actions=[dict(kind='type',text=text)])),
                               ('desktop_keyboard',dict(window='@1',keys=[text]))]:
                with self.assertRaises(ValueError):
                    mcp_tools.check(name,args)
        for invalid in ('\x00','\t','\x1b','x'*4097):
            with self.assertRaises(ValueError):
                mcp_tools.check('desktop_verify_text',dict(window='@1',text=invalid))
            with self.assertRaises(ValueError):
                mcp_tools.check('desktop_type',dict(window='@1',text='ok',expected=invalid))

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

    def test_multiline_exact_match_and_precondition(self):
        self.api.call('window_list',{})
        value = 'alpha\r\nbeta\n'
        self.f.k.field['AXValue'] = value
        self.assertFalse(self.api.call('desktop_verify_text',dict(window='@1',text=value))['isError'])
        different = value.replace('\r','')
        self.assertTrue(self.api.call('desktop_verify_text',dict(window='@1',text=different))['isError'])
        self.assertTrue(self.api.call('desktop_type',dict(window='@1',text='x',expected=different))['isError'])
        self.f.d.execute.assert_not_called()
        self.assertFalse(self.api.call('desktop_type',dict(window='@1',text='x',expected=value))['isError'])
        self.assertEqual(self.f.k.steps(),['type'])

    def test_verification_mismatch_unreadable_focus_and_privacy(self):
        self.api.call('window_list',{})
        def verify(reason):
            out = self.api.call('desktop_verify_text',dict(window='@1',text='private expectation'))
            self.assertTrue(out['isError'])
            self.assertIn(reason,out['content'][0]['text'].lower())
            self.assertNotIn('private',str(out))
        self.f.k.field['AXValue']='private contents'
        verify('mismatch')
        with patch('keyboard_sequence.field_value',side_effect=RuntimeError('private data')):
            verify('unreadable')
        with patch('keyboard_sequence.editable',side_effect=['field','other']):
            verify('focus changed')
        self.f.k.field['AXValue']=None
        verify('unreadable')
        self.f.k.field['AXSubrole']='AXSecureTextField'
        with patch('keyboard_sequence.field_value') as read:
            verify('unavailable')
            read.assert_not_called()
        self.f.d.foreground.return_value=(101,'Other')
        verify('focus changed')
        self.f.d.execute.assert_not_called()

    def test_scroll_sign_and_unchanged_hint(self):
        q = self.f.d.q
        point = dict(x=250,y=500)
        self.api.call('desktop_observe',{})
        out = self.api.call('desktop_scroll',dict(view=1,delta=-4,**point))
        self.assertFalse(out['isError'])
        self.assertIn('No visible change',out['content'][0]['text'])
        self.assertEqual(len(out['content']),1)
        self.api.call('desktop_observe',point)
        out = self.api.call('desktop_sequence',dict(view=2,actions=[
            dict(kind='scroll',x=500,y=500,delta=3)]))
        self.assertIn('No visible change',out['content'][0]['text'])
        self.assertEqual([c.args[-1] for c in q.CGEventCreateScrollWheelEvent.call_args_list],[-4,3])

    def test_scroll_blinking_caret_is_feedback_only(self):
        from visual_loop import same_region
        for view, visible in enumerate((True, False), 1):
            self.api.call('desktop_observe',{})
            before = self.f.s.view
            def wheel(*args):
                self.f.v.image.paste('black' if visible else 'white', (240,120,243,134))
                return 'wheel'
            self.f.d.q.CGEventCreateScrollWheelEvent.side_effect = wheel
            out = self.api.call('desktop_scroll',dict(view=view,x=250,y=500,delta=-1))
            self.assertIn('No visible change',out['content'][0]['text'])
            self.assertFalse(same_region(before,replace(before,pixels=self.f.v.image)))

    def test_scroll_textedit_caret_fade_with_faint_edges(self):
        self.api.call('desktop_observe',{})
        before = self.f.s.view
        for contrast in (53,103,156,209):
            after = replace(before, pixels=before.pixels.copy())
            after.pixels.paste('#fdfdfd',(58,400,67,418))
            after.pixels.paste((255-contrast,)*3,(62,402,64,416))
            self.assertTrue(mcp_desktop.scroll_unchanged(before,after))
            self.assertTrue(mcp_desktop.scroll_unchanged(after,before))
            after.pixels.paste('#fdfdfd',(200,403,202,405))
            self.assertFalse(mcp_desktop.scroll_unchanged(before,after))

    def test_scroll_moved_pointer_in_overview_and_detail(self):
        from display_capture import DesktopCapture
        screen = self.f.s.screen = Mock(spec=DesktopCapture)
        canvas = self.f.v.image
        def capture(crop, show_cursor=True):
            image = canvas.copy()
            if show_cursor:
                x,y = position
                image.paste('black',(x,y,x+12,y+20))
            if crop:
                return image,image.crop((200,240,800,560))
            return image
        screen.get.side_effect = lambda **kw: capture(None, **kw)
        screen.get_detail.side_effect = capture
        def wheel(*args):
            position[:] = [500,400]
            if view == 2:
                canvas.paste('black',(354,311,357,325))
            return 'wheel'
        self.f.d.q.CGEventCreateScrollWheelEvent.side_effect = wheel
        for view, args in enumerate(({}, dict(x=250,y=500)),1):
            position = [323,312]
            self.api.call('desktop_observe',args)
            self.assertEqual(self.f.s.view.pixels.getpixel((323,312)), (0,0,0))
            act = dict(kind='scroll',x=500 if args else 250,y=500,delta=-1)
            out = self.api.call('desktop_sequence',dict(view=view,actions=[act]))
            self.assertIn('No visible change',out['content'][0]['text'])
            self.assertEqual(position,[500,400])
        self.assertEqual(self.f.d.q.CGEventCreateScrollWheelEvent.call_count,2)

    def test_scroll_one_tiny_glyph_moves_one_line(self):
        # Just 12 changed pixels, fewer than the blinking caret.
        canvas = self.f.v.image
        canvas.paste('black',(504,411,506,414))
        self.api.call('desktop_observe',dict(x=250,y=500))
        def wheel(*args):
            canvas.paste('white',(504,411,506,414))
            canvas.paste('black',(504,397,506,400))
            return 'wheel'
        self.f.d.q.CGEventCreateScrollWheelEvent.side_effect = wheel
        out = self.api.call('desktop_scroll',dict(view=1,x=500,y=500,delta=-1))
        self.assertEqual(out['content'][0]['text'], 'Delivered scroll.')

    def test_scroll_adjacent_old_and_new_strokes_and_context_changes(self):
        self.api.call('desktop_observe',{})
        before = self.f.s.view
        after = replace(before, pixels=before.pixels.copy())
        before.pixels.paste('black',(240,121,242,132))
        after.pixels.paste('black',(240,110,242,121))
        self.assertFalse(mcp_desktop.scroll_unchanged(before,after))
        for change in (dict(rows=()), dict(keyboard=None), dict(generation=-1),
                       dict(crop=(0,0,50,50)), dict(pixels=Image.new('RGB',(64,64)))):
            self.assertFalse(mcp_desktop.scroll_unchanged(before,replace(before,**change)))

    def test_scroll_failed_post_capture_still_delivered_once(self):
        self.api.call('desktop_observe',{})
        before = self.f.s.view
        with patch('visual_loop.snapshot',side_effect=[before,RuntimeError('private data')]):
            out = self.api.call('desktop_scroll',dict(view=1,x=250,y=500,delta=-1))
        self.assertFalse(out['isError'])
        self.assertIn('Delivered scroll. Could not check',out['content'][0]['text'])
        self.assertNotIn('private',str(out))
        self.f.d.q.CGEventCreateScrollWheelEvent.assert_called_once()

    def test_scroll_changed_or_capture_failed_never_retried(self):
        q = self.f.d.q
        point = dict(view=1,x=250,y=500,delta=-3)
        self.api.call('desktop_observe',{})
        def wheel(*args):
            self.f.v.image.paste('black',(200,200,500,500))
            return 'wheel'
        q.CGEventCreateScrollWheelEvent.side_effect=wheel
        out = self.api.call('desktop_scroll',point)
        self.assertFalse(out['isError'])
        self.assertNotIn('No visible change',str(out))
        self.api.call('desktop_observe',{})
        with patch('visual_loop.snapshot',side_effect=RuntimeError('private data')):
            out = self.api.call('desktop_scroll',dict(point,view=2))
        self.assertFalse(out['isError'])
        self.assertIn('Could not check',str(out))
        self.assertNotIn('private',str(out))
        self.assertEqual(q.CGEventCreateScrollWheelEvent.call_count,2)

    def opaque_codex(self):
        self.f.v.sim.owner[100] = 'Codex'
        self.f.d.foreground.return_value = (100,'Codex')
        self.f.k.field['AXRole'] = 'AXGroup'
        self.f.s.model_chat = True
        self.f.d.q.CGEventCreateKeyboardEvent.side_effect = lambda _,code,down:(code,down)
        return self.enterContext(patch('visual_entry.secure_input',return_value=False))

    def test_visual_type_max_length_at_observed_speed(self):
        self.opaque_codex()
        self.api.call('desktop_observe',{})
        start=self.f.s.view.captured
        clock=Mock()
        clock.monotonic.side_effect=lambda: start+len(self.f.v.posts)/2/140
        with patch('mcp_desktop.time',clock), patch('mac_actions.time',clock), patch('visual_entry.time',clock):
            out=self.api.call('desktop_visual_type',dict(view=1,x=250,y=500,text='x'*4096))
        self.assertFalse(out['isError'],str(out))
        self.assertIn('4096 characters without Return',str(out))
        self.assertEqual(len(self.f.v.posts),8192)

    def test_visual_type_reports_partial_count_without_retry(self):
        self.opaque_codex()
        self.api.call('desktop_observe',{})
        def post(_,event):
            self.f.v.posts.append(event)
            if len(self.f.v.posts)==2*17:self.f.s.cancel.set()
        self.f.d.q.CGEventPost.side_effect=post
        args=dict(view=1,x=250,y=500,text='x'*1809)
        with patch('visual_entry.time.sleep'):
            out=self.api.call('desktop_visual_type',args)
        self.assertTrue(out['isError'])
        self.assertIn('17 characters dispatched',str(out))
        self.assertTrue(self.api.call('desktop_visual_type',args)['isError'])
        self.assertEqual(len(self.f.v.posts),34)

    def test_typing_budget_scales_only_with_input_and_is_bounded(self):
        budget=mcp_desktop.action_seconds
        self.assertEqual(budget('desktop_type',dict(text='a',expected='z'*4096)),12)
        self.assertEqual(budget('desktop_click',{}),12)
        self.assertEqual(budget('record_display',{}),39)
        for name in ('desktop_type','desktop_visual_type'):
            medium=budget(name,dict(text='x'*1809))
            self.assertGreater(medium,1809/140)
            self.assertLess(medium,budget(name,dict(text='x'*4096)))
        actions=[dict(kind='type',text='x'*4096)]*8
        self.assertLessEqual(budget('desktop_sequence',dict(actions=actions)),mcp_wire.RESPONSE_TIMEOUT-6)

    def test_native_and_sequence_long_typing_deadlines(self):
        self.api.call('window_list',{})
        controls=self.f.s.controls
        with patch.object(controls,'run',wraps=controls.run) as run:
            text='A'*4096
            start=time.monotonic()
            out=self.api.call('desktop_type',dict(window='@1',text=text,expected=''))
            self.assertFalse(out['isError'],str(out))
            self.assertEqual(self.f.k.field['AXValue'],text)
            self.assertGreater(run.call_args.args[2]-start,len(text)/140)
            self.assertLess(run.call_args.args[2]-start,46)
            self.api.call('desktop_observe',{})
            start=time.monotonic()
            out=self.api.call('desktop_sequence',dict(view=1,actions=[dict(kind='type',text=text)]))
            self.assertFalse(out['isError'],str(out))
            self.assertGreater(run.call_args.args[2]-start,len(text)/140)
            self.assertLess(run.call_args.args[2]-start,46)

    def test_explicit_visual_typing_in_codex_requires_new_view(self):
        from mac_keys import CODES
        self.opaque_codex()
        self.api.call('window_list',{})
        self.api.call('desktop_observe',{})
        self.api.call('desktop_click',dict(view=1,x=250,y=500))
        self.f.v.posts.clear()
        out = self.api.call('desktop_type',dict(window='@1',text='abc'))
        self.assertTrue(out['isError'])
        self.assertIn('desktop_visual_type',str(out))
        args = dict(view=1,x=500,y=500,text='abc')
        self.assertTrue(self.api.call('desktop_visual_type',args)['isError'])
        self.assertFalse(self.f.v.posts)
        self.api.call('desktop_observe',dict(x=250,y=500))
        out = self.api.call('desktop_visual_type',dict(args,view=2))
        self.assertFalse(out['isError'],str(out))
        self.assertIn('without Return',str(out))
        self.assertTrue(self.api.call('desktop_visual_type',dict(args,view=2))['isError'])
        self.assertEqual(self.f.v.posts,[(CODES[c],down) for c in 'abc' for down in (True,False)])

    def test_visual_typing_chat_switch_secure_field_and_changed_focus(self):
        secure = self.opaque_codex()
        def blocked(view):
            out = self.api.call('desktop_visual_type',dict(view=view,x=250,y=500,text='abc'))
            self.assertTrue(out['isError'],str(out))
            self.assertFalse(self.f.v.posts)
            return out['content'][0]['text']
        self.f.s.model_chat=False
        self.api.call('desktop_observe',{})
        self.assertIn('Direct chat editing is disabled',blocked(1))
        self.f.s.model_chat=True
        secure.return_value=True
        self.api.call('desktop_observe',{})
        blocked(2)
        secure.return_value=False
        self.f.k.field['AXSubrole']='AXSecureTextField'
        self.api.call('desktop_observe',{})
        blocked(3)
        self.f.k.field['AXSubrole']=''
        self.api.call('desktop_observe',{})
        self.f.d.foreground.return_value=(101,'Other')
        blocked(4)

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

    def test_auto_approval_requires_local_opt_in_and_remains_exclusive(self):
        self.cleanup()
        self.bridge=mcp_bridge.Bridge(self.factory,auto_approve=True)
        self.bridge.start()
        self.assertFalse(self.bridge.approved.is_set())
        self.assertFalse(self.call('desktop_status')['isError'])
        self.assertFalse(self.bridge.approved.is_set())
        self.assertIn('Connected.',self.call('desktop_connect')['content'][0]['text'])
        self.assertEqual(self.bridge.code,'')
        self.assertFalse(self.call('window_list')['isError'])
        self.assertTrue(self.call('desktop_connect',self.launch())['isError'])
        self.call('desktop_disconnect')
        self.bridge.thread.join(2)
        self.desktop.close.assert_called_once()

    def test_auto_approval_still_checks_peer(self):
        self.cleanup()
        self.bridge=mcp_bridge.Bridge(self.factory,auto_approve=True)
        with patch('mcp_bridge.check_peer',side_effect=PermissionError):
            self.bridge.start()
            self.assertTrue(self.call('desktop_connect')['isError'])
            self.assertTrue(self.bridge.stop.wait(2))
        self.assertFalse(self.bridge.approved.is_set())
        self.factory.assert_not_called()

    def test_client_cannot_request_auto_approval(self):
        with self.assertRaises(ValueError):
            mcp_tools.check('desktop_connect',dict(auto_approve=True))
        self.connect()
        self.assertTrue(self.call('window_list')['isError'])
        self.factory.assert_not_called()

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
