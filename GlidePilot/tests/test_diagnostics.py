"""Synthetic reproductions. No real desktop access, service connection or user data."""
import asyncio, json, os, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import Mock,patch
import diagnostics as diag
from live_desktop import DesktopSource
from live_api import Call,LiveError

class Diagnostics(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir=Path(tmp.name)/'logs'
        self.log=diag.Journal('stream',self.dir,control=True)
        self.report=Mock(diagnostic=self.log)
        self.d=Mock(own_pid=999,separate_spaces=True)
        self.d.foreground.return_value=(500,'Calculator')
        self.d.front_window.return_value=(90,(0,0,500,500))
        self.d.displays.return_value=((1,True,(0,0,1000,800)),(3,False,(1000,0,1500,900)))
        self.s=DesktopSource(self.d,1,None,True,self.report,threading.Event())
        self.c=Mock(work=set(),deadline=time.monotonic()+60)
    def events(self,name):
        return [row for row in map(json.loads,self.log.path.read_text().splitlines()) if row['event']==name]
    def test_current_build_and_editor_metadata(self):
        import app_version
        self.log('chat.editor',state='placeholder',message='private suggestion')
        row=self.events('chat.editor')[0]
        self.assertEqual(row['build'],app_version.WINDOWS_BUILD if diag.WINDOWS else app_version.MAC_BUILD)
        self.assertEqual(row['state'],'placeholder')
        self.assertNotIn('private suggestion',str(row))

    def test_intelligence_names(self):
        for target in ('terra','sol','astra'):
            self.log('model.selected',target=target)
            self.assertEqual(self.events('model.selected')[-1]['target'],target)

    def test_review_and_new_draft_metadata(self):
        import window_recording as rec
        self.s.report=lambda event,review:review.answer(False) if event=='local_review' else None
        self.assertFalse(rec.request(self.s,'draft',Mock(display=(3,False,())),lambda:True))
        self.assertEqual(self.events('review.request')[0]['kind'],'draft')
        self.assertEqual(self.events('review.result')[0]['state'],'declined')
        self.assertEqual(self.log.counts['reviews'],1)
        self.log('chat.draft',state='distinct',message='private draft')
        self.assertEqual(self.events('chat.draft')[0]['state'],'distinct')
        self.assertNotIn('private draft',self.log.path.read_text())

    def test_recovery_and_review_events(self):
        self.log('panel.restore',reason='clip_end',display_id=3,ready=True)
        self.log('review.result',kind='draft',state='interrupted')
        self.log('chat.editor',state='content',caret_start=True,insert_only=True,hint_match=False,known_count=False)
        self.assertTrue(self.events('panel.restore')[0]['ready'])
        self.assertEqual(self.events('review.result')[0]['state'],'interrupted')
        self.assertTrue(self.events('chat.editor')[0]['insert_only'])

    def test_private_and_restricted(self):
        secret='sk-private_test'
        self.log('session.error',exc=LiveError('OpenAI HTTP 401 invalid_api_key '+secret),
                 key=secret,reason=secret,kind=secret,seq=secret)
        self.log(secret,exc=RuntimeError(secret))
        self.assertNotIn(secret,self.log.path.read_text())
        self.assertEqual(self.log.path.stat().st_mode&0o777,0o600)
        self.assertEqual(self.dir.stat().st_mode&0o777,0o700)
        self.assertEqual(self.events('session.error')[0]['status'],401)
        self.assertEqual(self.events('session.error')[0]['code'],'invalid_api_key')
    def test_directory_and_file_symlinks(self):
        link=self.dir.parent/'alias'
        link.symlink_to(self.dir)
        self.assertTrue(diag.Journal('stream',link).failed)
        other=self.dir/'other'
        other.write_text('safe')
        self.log.path.unlink()
        self.log.path.symlink_to(other)
        self.log('mic.stats',packets=8)
        self.assertTrue(self.log.failed)
        self.assertEqual(other.read_text(),'safe')
    def test_retention(self):
        old=self.log.path
        os.utime(old,(1,1))
        keep=self.dir/'other.jsonl'
        keep.write_text('safe')
        with patch.object(diag,'KEEP',3):
            for i in range(6): diag.Journal('app',self.dir)
        self.assertFalse(old.exists())
        self.assertTrue(keep.exists())
        self.assertEqual(len(list(self.dir.glob('gp-*.jsonl'))),3)
    def test_size_limit(self):
        with patch.object(diag,'LIMIT',1): self.log('session.ready')
        self.assertTrue(self.log.failed)
        self.assertFalse(self.events('session.ready'))
    def test_concurrent(self):
        threads=[threading.Thread(target=lambda:[self.log('mic.stats',packets=n) for n in range(15)]) for _ in range(4)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(len(self.events('mic.stats')),60)
    def item(self,which,kind='type',text='72*49'):
        args=dict(app='Calculator',kind=kind,text=text,reason='private reason',x=0,y=0,delta=0,risk='routine')
        return dict(type='response.output_item.done',item=dict(type='function_call',name='mac_control',
                    call_id=which,arguments=json.dumps(args)))
    async def issue(self,which,kind='type',text='72*49'):
        self.s.backend(self.c,self.item(which,kind,text))
        await asyncio.gather(*self.c.work)
    @patch('mac_actions.ax_context',return_value=('AXWindow','',''))
    def test_replay(self,ax):
        async def run():
            await self.issue('first','type','private text')
            await self.issue('first','type','private text')
            await self.issue('second','type','private text')
        asyncio.run(run())
        self.assertEqual(self.d.execute.call_count,2)
        self.assertEqual(len(self.events('tool.duplicate')),1)
        self.assertNotIn('private text',self.log.path.read_text())
    def test_wrong_display(self):
        self.s.did=3

        asyncio.run(self.issue('x'))
        self.d.execute.assert_not_called()
        self.assertEqual(self.events('target.rejected')[0]['reason'],'wrong_display')
    def test_hidden_window(self):

        self.d.guard_input.side_effect=RuntimeError('Another window covers the click. Bring the target to the front.')
        asyncio.run(self.issue('x'))
        self.d.execute.assert_not_called()
        event=self.events('action.exception')[0]
        self.assertEqual(event['reason'],'covered')
        self.assertEqual(event['module'],'mac_actions')
        self.assertGreater(event['line'],0)
    def test_api(self):
        call=Call(self.s,self.s.stop,self.report)
        def event(kind,**kw): call.message(json.dumps(dict(type=kind,**kw)))
        event('session.started')
        event('session.input_transcript.delta',delta='secret audio')
        event('session.output_transcript.delta',delta='secret reply')
        event('session.delegation.created')
        event('response.event',event=dict(type='response.failed'))
        event('error',error=dict(code='secret',message='credential'))
        self.assertTrue(self.s.stop.is_set())
        self.assertTrue(self.events('delegation.created'))
        self.assertEqual(self.events('backend.interrupted')[0]['reason'],'response_failed')
        self.assertEqual(self.events('api.error')[0]['code'],'unknown')
        self.assertNotIn('secret',self.log.path.read_text())
    def test_mic_and_stalled_audio(self):
        self.s.mic.open=Mock()
        self.s.mic.read()
        asyncio.run(self.s.mic.check())
        with self.assertRaises(LiveError): asyncio.run(self.s.mic.check())
        self.assertEqual(self.events('mic.stats')[0]['underflows'],1)
        self.assertEqual(len(self.events('mic.retry')),1)
        self.assertEqual(len(self.events('mic.stalled')),2)
