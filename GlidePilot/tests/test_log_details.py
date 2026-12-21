"""All text and media in these diagnostics tests are synthetic."""
import asyncio
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import diagnostics
import log_details
from live_api import Call
from live_desktop import DesktopSource
from visual_loop import output_event


class Details(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.directory = Path(root.name)
        self.log = diagnostics.Journal('stream',self.directory,detailed=True,secret='fixture-credential')
        self.stop = threading.Event()
        self.report = Mock(diagnostic=self.log)
        self.source = DesktopSource(Mock(),1,None,True,self.report,self.stop)
        self.call = Call(self.source,self.stop,self.report)
        self.call.ready = True

    def read(self,event):
        self.assertFalse(self.log.failed)
        return [e for e in map(json.loads,self.log.path.read_text().splitlines()) if e['event']==event]

    def delta(self,role,text):
        self.call.message(json.dumps({'type':f'session.{role}_transcript.delta','delta':text}))

    def test_long_messages_and_shutdown(self):
        text = 'Can you check the Blender input? '*90
        self.delta('input',text)
        self.delta('output','The click worked. ')
        self.delta('output','I can’t verify an editable field.')
        self.log('session.ending')
        self.log('log.end')
        rows = self.read('transcript.message')
        self.assertEqual([(r['kind'],r['message']) for r in rows],
                         [('input',text),('output','The click worked. I can’t verify an editable field.')])
        self.assertEqual(self.log.secret,'')
        self.assertEqual(self.log.path.stat().st_mode & 0o777,0o600)

    def test_idle_flush_and_immediate_opt_out(self):
        self.delta('input','visible message')
        self.log.last_delta -= 3
        self.log.flush_words(idle=True)
        self.assertEqual(self.read('transcript.message')[0]['message'],'visible message')
        self.delta('output','test reply')
        self.log.set_detail(False)
        self.delta('input','private after disabling')
        self.log.panel('error','private after disabling')
        self.log('action.result',message='private after disabling')
        self.log.set_detail(True)
        self.delta('input','resumed')
        self.log('log.end')
        self.assertNotIn('private after disabling',self.log.path.read_text())
        self.assertEqual([x['message'] for x in self.read('transcript.message')],['visible message','test reply','resumed'])

    def test_real_dispatch_trace(self):
        message='Stopped. 1/2 steps completed. Step 2: Click did not focus a verified editable field at this point.'
        self.source.controls.run=Mock(return_value=message)
        args=dict(app='Blender',keys=[],text='Example value',submit=False)
        c=Mock(work=set(),deadline=time.monotonic()+30)
        async def run():
            self.source.backend(c,dict(type='response.output_item.done',item=dict(type='function_call',
                name='mac_keyboard',call_id='fixture',arguments=json.dumps(args))))
            await asyncio.gather(*c.work)
        asyncio.run(run())
        self.assertEqual(self.read('tool.received')[0]['arguments'],args)
        self.assertEqual(self.read('action.result')[0]['message'],message)
        self.assertEqual(self.read('tool.returned')[0]['output']['result'],message)
        self.assertEqual(self.read('tool.received')[0]['seq'],self.read('tool.returned')[0]['seq'])
        self.assertEqual(self.read('action.result')[0]['reason'],'unverified')

    def test_credentials_and_image_omission(self):
        self.delta('output','Keep sk-proj-')
        self.delta('output','secretvalue and fixture-credential out.')
        self.log.panel('error','Authorization: Bearer mytoken')
        self.log('tool.received',arguments=json.dumps({'password':'example-pass','text':'valid path /tmp/example',
                                                        'nested':[{'api_key':'secret_api_key'}]}))
        self.log('api.error',message='fixture-credential')
        event=output_event('id',json.dumps(dict(result='example result')),b'not a real image')
        self.source.return_tool(Mock(),'id',1,'ok','example',event)
        self.log('log.end')
        raw=self.log.path.read_text()
        for value in ['sk-proj','secretvalue','fixture-credential','mytoken','example-pass','secret_api_key','base64','input_image']:
            self.assertNotIn(value,raw)
        self.assertIn('valid path /tmp/example',raw)
        self.assertIn('example result',raw)
        self.assertIn('[redacted]',raw)

    def test_metadata_default_and_noninteractive_modes(self):
        for mode in ('app','stream','local','probe'):
            journal=diagnostics.Journal(mode,self.directory,detailed=mode in ('app','probe'))
            journal.panel('blocked','private content')
            journal.transcript('input','private content')
            journal('tool.received',arguments='private content')
            journal('tool.returned',output='private content')
            journal('log.end')
            self.assertNotIn('private content',journal.path.read_text())

    def test_local_caption_and_backend_message(self):
        self.log.panel('blocked','The change wasn’t verified.')
        self.assertEqual(self.read('panel.message')[0]['message'],'The change wasn’t verified.')
        self.source.backend(Mock(),{'type':'response.output_item.done','item':dict(type='message',
            role='assistant',content=[dict(type='output_text',text='Blocked by missing field.')])})
        self.assertEqual(self.read('backend.message')[0]['message'],'Blocked by missing field.')
        local=diagnostics.Journal('local',self.directory,detailed=True)
        local.panel('input','Page down')
        self.assertIn('Page down',local.path.read_text())

    def test_opt_in_preference(self):
        with patch.object(log_details,'PREFERENCE',self.directory/'choice'):
            self.assertFalse(log_details.enabled())
            log_details.save(True)
            self.assertTrue(log_details.enabled())
            log_details.save(False)
            self.assertFalse(log_details.enabled())
