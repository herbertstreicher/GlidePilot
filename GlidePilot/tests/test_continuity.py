"""Local regression cases for the interrupted desktop session. No network, microphone or real apps."""
import asyncio
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from file_service import FileService, file_args
from live_api import Call
from live_desktop import DesktopSource
from test_files import args, parse
import test_goals


class Downloads(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.folder=self.home/'Downloads'
        self.folder.mkdir()
        self.final=self.folder/'Example-1.dmg'
        self.partial=self.folder/'Example-1.dmg.download'
        self.source=DesktopSource(Mock(),None,None,True,Mock(),threading.Event())
        self.fs=FileService(self.source,self.home)
        self.cancel=threading.Event()
        for k,v in [('POLL_SECONDS',.01),('WAIT_SECONDS',.45),('index_paths',lambda *a,**kw:([],False))]:
            p=patch('file_service.'+k,v)
            p.start()
            self.addCleanup(p.stop)

    def run_file(self,op='wait_download',name='example',src='Downloads'):
        return self.fs.run(file_args(args(op,src,name)),self.cancel,time.monotonic()+4)

    def complete(self):
        (self.partial/self.final.name).rename(self.final)
        self.partial.rmdir()

    def start(self):
        self.partial.mkdir()
        (self.partial/self.final.name).write_text('unfinished')

    def test_safari_package_to_file(self):
        self.start()
        self.source.report.side_effect=lambda *a:self.complete() if self.partial.exists() else None
        with patch('file_service.index_paths') as index,patch('file_service.subprocess.run') as launch:
            item=parse(self.run_file())['items'][0]
            self.assertEqual(item['path'],'~/Downloads/Example-1.dmg')
            self.assertEqual(self.fs.resolve(item['ref']).path,self.final)
            index.assert_not_called()
            launch.assert_not_called()

    def test_repeated_targeted_search_hides_nested_file_and_waits(self):
        self.start()
        hit=parse(self.run_file('find'))['items']
        self.assertEqual(len(hit),1)
        self.assertTrue(hit[0]['incomplete'])
        self.source.report.side_effect=lambda *a:self.complete() if self.partial.exists() else None
        self.assertEqual(parse(self.run_file('find'))['items'][0]['category'],'file')

    def test_wait_stops_on_new_speech(self):
        self.start()
        self.source.report.side_effect=lambda *a:self.cancel.set()
        self.assertIn('cancelled',self.run_file())
        self.assertFalse(self.fs.refs)

    def test_ignore_old_download(self):
        self.final.write_text('old')
        self.fs=FileService(self.source,self.home)
        with patch('file_service.START_SECONDS',0):
            self.assertIn('download_missing',self.run_file())

    def test_no_symlink_or_incomplete_result(self):
        self.final.symlink_to(self.home)
        with patch('file_service.START_SECONDS',0):
            self.assertIn('download_missing',self.run_file())
        self.start()
        with patch('file_service.WAIT_SECONDS',.05):
            self.assertIn('download_pending',self.run_file())

    def test_known_folder_open_needs_no_search_or_shell(self):
        with patch('file_service.subprocess.run',return_value=Mock(returncode=0)) as run:
            self.assertIn('Requested',self.run_file('open',''))
            self.assertEqual(run.call_args.args[0],['/usr/bin/open',str(self.folder)])
            self.assertIn('bad_ref',self.run_file('open','',str(self.folder)))
            run.assert_called_once()

    def test_chromium_and_firefox_markers(self):
        for suffix in ('.crdownload','.part'):
            marker=self.folder/('Example'+suffix)
            marker.write_text('partial')
            self.source.report.side_effect=lambda *a:marker.replace(self.folder/'Example') if marker.exists() else None
            self.assertEqual(parse(self.run_file())['items'][0]['path'],'~/Downloads/Example')
            (self.folder/'Example').unlink(missing_ok=True)
            self.final.unlink(missing_ok=True)

    def test_missing_name_invalid(self):
        with self.assertRaises(ValueError):file_args(args('wait_download','Downloads',''))


class Continuity(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.case=c=test_goals.Goals()
        c.setUp()
        self.s=c.s
        self.s.input_activity(0)
        self.s.delegated()
        self.s.controls.run=Mock(return_value='Visible label not matched')

    async def call(self,kind,text=''):
        return await self.case.call(self.case.args(kind,text=text),rid=str(len(self.s.calls)))

    async def test_worker_can_choose_recovery(self):
        self.assertEqual((await self.call('search_field','example'))['status'],'blocked')
        self.assertFalse(self.s.cancel.is_set())
        self.s.controls.run.return_value='Active app: Example'
        self.assertEqual((await self.call('open_app'))['status'],'app_active')
        self.assertEqual((await self.call('finish_task','App is open'))['status'],'completed')
        self.assertTrue(self.s.cancel.is_set())
        self.assertEqual(self.s.generation,1)

    async def test_no_forced_retry_when_model_finishes(self):
        await self.call('search_field','example')
        self.assertEqual((await self.call('finish_task','Visible already'))['status'],'completed')
        self.assertTrue(self.s.cancel.is_set())
        self.s.controls.run.assert_called_once()

    async def test_stop_bypasses_recovery(self):
        await self.call('search_field','example')
        self.assertEqual((await self.call('stop_task'))['status'],'cancelled')
        self.assertTrue(self.s.cancel.is_set())
        self.assertFalse(self.s.stop.is_set())

    async def test_specific_blocker(self):
        answer=await self.call('task_blocked','A system dialog requires Touch ID')
        self.assertEqual(answer['status'],'blocked')
        self.assertIn('Touch ID',answer['result'])
        self.assertTrue(self.s.cancel.is_set())

    def test_caption_boundaries(self):
        report=Mock()
        c=Call(self.s,self.s.stop,report)
        c.message(json.dumps(dict(type='session.started')))
        for who,word in [('input','First'),('output','Done'),('input','Next'),('input',' task')]:
            c.message(json.dumps(dict(type='session.'+who+'_transcript.delta',delta=word)))
        self.assertEqual(report.call_args.args,('input','Next task'))
        self.assertEqual(report.call_args_list[-3].args,('output',''))
