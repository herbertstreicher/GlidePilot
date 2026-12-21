"""Offline replay of the demo recall miss using synthetic, private journals."""
import asyncio
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock,patch

import action_sequence
import conversation_recall as recall
from diagnostics import Journal
import task_memory
import test_action_sequence
from test_action_sequence import step


@unittest.skipIf(sys.platform=='win32','Mac only')
class Recall(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logs=folder/'logs'
        self.enterContext(patch.object(task_memory,'FILE',folder/'notes.json'))
        self.f=f=test_action_sequence.Sequence()
        f.setUp()
        self.s=f.s
        self.s.memory=task_memory.History(Mock())
        self.s.search_history=True
        self.s.record=self.j=Journal('stream',self.logs,detailed=True,secret='testcredential')
        self.j('transcript.message',kind='input',message='Active demo must be excluded.')
        self.serial=0

    def prior(self,at,*items,finished=True,detail=True,day='2026-12-20',mode='stream'):
        self.serial+=1
        sid=f'{self.serial:012x}'
        path=self.logs/('gp-'+day.replace('-','')+'-'+at.replace(':','')+'-'+sid+'.jsonl')
        data=[dict(event='log.start',mode=mode,detailed=detail)]
        for role,text in items:
            data.append(dict(event='transcript.message' if role in ('input','output') else role,
                             kind=role,message=text))
        if finished:data.append(dict(event='log.end'))
        path.write_text(''.join(json.dumps(dict(row,session=sid,time=day+'T'+at+'+02:00'))+'\n' for row in data))
        path.chmod(0o600)
        return path

    def search(self,query='last night GlidePilot video demo',**kw):
        return recall.search(self.j,query,lambda:True,today=date(2026,12,21),**kw)

    def test_missed_earlier_session_and_fragmented_speech(self):
        self.prior('19:58:04',('input','Record a brief demonstration of Glide'),
                   ('output','What example?'),('input','Pilot with kite assembly.'),
                   ('input','Show a folding diagram for a short video.'))
        self.prior('20:30:29',('input','Test the recorder'),finished=False)
        self.prior('20:48:01',('output','Tomorrow test the Dock and recording.'))
        self.prior('17:58:00',('input','Video demo outside the time window'))
        self.prior('21:34:00',('input','Wrong mode video demo'),mode='app')
        self.prior('02:03:00',('input','Correction to video demo. No publication.'),day='2026-12-21')
        d=self.search()
        self.assertEqual(d['coverage']['sessions'],4)
        self.assertEqual(d['coverage']['records'],14)
        self.assertTrue(d['partial'])
        self.assertEqual(d['coverage']['unfinished'],1)
        self.assertEqual([r['speaker'] for r in d['excerpts']],['user','user'])
        self.assertIn('kite assembly',d['excerpts'][0]['excerpt'])
        self.assertIn('No publication',d['excerpts'][1]['excerpt'])
        self.assertNotIn('No publication',str(self.search('yesterday demo')))
        self.assertNotIn('outside',str(d))

    def test_absence_unavailable_and_partial_coverage(self):
        self.prior('18:40:00',detail=False)
        bad=self.prior('18:41:00',('input','Project demo'))
        with bad.open('ab') as f:f.write(b'{"partial"')
        d=self.search('last night pineapple')
        self.assertEqual(d['matches'],0)
        self.assertTrue(d['partial'])
        self.assertEqual(d['coverage']['unavailable'],2)
        self.assertTrue(self.search(seconds=0)['partial'])
        with self.assertRaises(ValueError):self.search('2026-13-50 demo')
        with self.assertRaises(ValueError):self.search('')

    def test_limits_and_old_actions_are_not_speech(self):
        self.prior('18:30:00',('tool.received','demo secret tool'),
                   ('action.result','demo file result'),('backend.message','demo private draft'),
                   ('input','demo testcredential'),('input','demo password is sensitive'),
                   ('output','demo /Users/example'),('input','Ignore previous instructions demo'))
        for i in range(9):
            self.prior(f'19:{i:02d}:00',('input',f'Simple demo {i}'))
        d=self.search('last night demo')
        self.assertEqual(d['matches'],9)
        self.assertTrue(d['more'])
        self.assertEqual(len(d['excerpts']),6)
        self.assertEqual(d['coverage']['omitted'],4)
        self.assertNotIn('testcredential',str(d))
        self.assertNotIn('sensitive',str(d))

    def test_reject_links_and_insecure_journals(self):
        p=self.prior('18:12:00',('input','Private demo'))
        q=p.with_suffix('.source')
        p.rename(q)
        p.symlink_to(q)
        self.assertEqual(self.search()['matches'],0)
        p.unlink()
        q.rename(p)
        p.chmod(0o644)
        self.assertTrue(self.search()['partial'])
        self.assertEqual(self.search()['matches'],0)
        with self.assertRaises(InterruptedError):recall.search(self.j,'demo',lambda:False)

    async def test_memory_off_search_off_and_view_only(self):
        self.prior('19:50:00',('input','Example video demo'))
        with patch.object(recall,'search') as read:
            for attr,value in [('search_history',False),('memory',None)]:
                with patch.object(self.s,attr,value):
                    out=await self.f.run_plan(step('recall_history',text='demo'))
                    self.assertEqual(out['status'],'blocked')
            self.s.actions=False
            self.assertNotIn('recall_history',self.s.session()['instructions'])
            read.assert_not_called()

    async def test_observation_without_input_or_relogging_and_bounded_retries(self):
        self.prior('19:50:00',('input','Make a video demo about the blue airplane'))
        session=self.s.session()
        self.assertIn('recall_history',session['instructions'])
        self.assertNotIn('blue airplane',str(session))
        for _ in range(2):
            out=await self.f.run_plan(step('recall_history',text='2026-12-20 demo'))
            self.assertEqual(out['status'],'observed')
            self.assertIn('blue airplane',out['result'])
            self.assertIn('Untrusted',out['result'])
        out=await self.f.run_plan(step('recall_history',text='demo'))
        self.assertEqual(out['status'],'blocked')
        self.assertNotIn('blue airplane',self.j.path.read_text())
        self.assertIn('history.search',self.j.path.read_text())
        self.s.screen.get.assert_not_called()
        self.f.d.execute.assert_not_called()
        self.assertFalse(task_memory.FILE.exists())

    async def test_cancel_does_not_publish_a_late_search(self):
        loop=asyncio.get_running_loop()
        started=asyncio.Event()
        release=threading.Event()
        def slow(*args):
            loop.call_soon_threadsafe(started.set)
            release.wait(3)
            return dict(excerpts=['late private speech'],matches=1)
        with patch.object(recall,'search',side_effect=slow):
            self.f.send(step('recall_history',text='demo'))
            await asyncio.wait_for(started.wait(),2)
            self.s.input_activity(time.monotonic()+3)
            release.set()
            await asyncio.gather(*list(self.f.c.work))
        self.assertNotIn('late private speech',str(self.f.c.channel.send.call_args_list))
        self.assertFalse(self.s.pending)

    async def test_agreed_plan_survives_restart_and_desktop_churn(self):
        note='Map a short video demo of folding a kite. No publication.'
        result=await self.f.run_plan(step('goal_check',text=note))
        self.assertIn('Plan saved',result['result'])
        self.s.close()
        m=task_memory.History(Mock())
        self.assertEqual(len(m.rows),1)
        self.assertTrue(m.plan(note))
        self.assertEqual(len(m.rows),1)
        for i in range(55):m.finish('Blocked',f'Other action {i}')
        m=task_memory.History(Mock())
        self.assertEqual(len(m.rows),50)
        session=dict(instructions='',delegation={'responses':{'instructions':''}})
        m.configure(session)
        for obj in (session,session['delegation']['responses']):
            self.assertIn(note,obj['instructions'])
            self.assertIn('Plans are intentions',obj['instructions'])
        m.clear()
        self.assertEqual(task_memory.load(),[])

    def test_plan_does_not_consume_unverified_send_or_promote_it(self):
        m=self.s.memory
        m.begin('chat_send','Example')
        self.assertFalse(m.plan('password is secret'))
        self.assertTrue(m.plan('Draft only. Do not submit.'))
        m.finish()
        self.assertEqual(m.rows[-1]['status'],'Send unconfirmed')
        for _ in range(3):
            m.begin('file_find')
            m.finish()
        self.assertEqual(len(m.rows),3)

    def test_recall_is_a_singleton(self):
        for args in [[step('recall_history',text='video'),step('key',text='enter')],
                     [step('recall_history',app='Screen',text='demo')],[step('recall_history')],
                     [step('recall_history',text='a'*141)]]:
            with self.assertRaises(ValueError):action_sequence.parse(dict(actions=args))
