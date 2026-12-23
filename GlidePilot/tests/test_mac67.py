"""Replay model updates, focus races and slow metadata without Live or native input."""
import asyncio
import json
import threading
import time
import unittest
from unittest.mock import Mock,patch

import file_service as files
import host
import task_memory
import test_action_sequence
import test_files
import test_window_keyboard
from intelligence import Router,TERRA,SOL,ASTRA
from quick_decisions import Route
from test_quick_decisions import choice


class Routing(unittest.TestCase):
    def setUp(self):
        self.c=Mock()
        self.c.stop.is_set.return_value=False
        self.r=Router(self.c)

    def ack(self,model,t):
        self.assertTrue(self.r.event(dict(type='session.updated',client_event_id=self.r.latest,
            session=dict(delegation=dict(responses=dict(model=model)))),t))
        self.assertEqual(self.r.current,model)
        self.assertFalse(self.r.frozen)

    def test_first_recovery_then_terminal_release(self):
        r=self.r
        r.heard(1,'open notes',1,False)
        r.recovery(2,'activation_unverified')
        self.ack(SOL,2.2)
        r.recovery(3,'invalid_action')
        self.assertIsNone(r.pending)
        r.resolved(4,terminal=True)
        r.heard(2,'okay',4.1,False)
        self.ack(TERRA,4.2)
        self.assertEqual(self.c.send.call_count,2)

    def test_changed_window_never_promotes_sol_or_spends_recovery(self):
        r=self.r
        r.heard(1,'review the file',1,False)
        r.poll(1.3)
        self.ack(SOL,1.5)
        for t in range(2,5):r.recovery(t,'changed_window')
        self.assertEqual(self.c.send.call_count,1)
        self.assertEqual(r.failures,0)
        r.recovery(5,'timeout')
        self.ack(ASTRA,5.1)
        r.resolved(6)
        self.ack(SOL,6.1)
        r.resolved(7,terminal=True)
        self.ack(TERRA,7.1)

    def test_completion_before_ack_complex_and_frozen(self):
        r=self.r
        r.recovery(1,'timeout')
        r.resolved(1.1)
        self.ack(SOL,1.3)
        self.ack(TERRA,1.5)
        r.heard(2,'diagnose the error',2,False)
        self.ack(ASTRA,2.2)
        r.resolved(3,terminal=True)
        self.assertEqual(self.c.send.call_count,3)
        r.freeze('timeout')
        r.recovery(4,'unverified')
        r.resolved(5,terminal=True)
        self.assertEqual(self.c.send.call_count,3)

    def test_fragment_churn_does_not_request_sol_then_terra(self):
        r=self.r
        r.heard(1,'open notes then',1,False)
        r.poll(1.7)
        r.heard(1,' click',1.8,False)
        r.heard(1,' and debug the error',1.9,False)
        self.assertEqual(self.c.send.call_count,1)
        self.ack(ASTRA,2)

    def test_weak_multistep_settles_or_cancels(self):
        self.r.heard(1,'open notes and click',1,False)
        self.r.poll(1.3)
        self.c.send.assert_not_called()
        self.r.heard(1,' stop',1.35,True)
        self.r.poll(2)
        self.c.send.assert_not_called()
        self.r.heard(2,'open notes and click the tab',3,False)
        self.r.poll(3.5)
        self.ack(SOL,3.6)


@unittest.skipIf(host.WINDOWS,'Mac Live only')
class Dispatch(unittest.IsolatedAsyncioTestCase):
    async def test_verified_finish_releases_sol_without_extra_action(self):
        f=test_action_sequence.Sequence()
        f.setUp()
        self.addCleanup(f.s.close)
        c=f.c
        c.router=r=Router(c)
        r.heard(f.s.input_turn,'open file',1,False)
        r.recovery(2,'activation_unverified')
        r.event(dict(type='session.updated',client_event_id=r.latest,
                     session=dict(delegation=dict(responses=dict(model=SOL)))),2.2)
        f.send(test_action_sequence.step('finish_task',text='File visible'))
        await asyncio.gather(*list(c.work))
        self.assertEqual(r.desired,TERRA)
        types=[json.loads(x.args[0])['type'] for x in c.channel.send.call_args_list]
        self.assertEqual(types.count('response.create'),1)
        self.assertEqual(types.count('session.update'),2)
        self.assertFalse(f.v.posts)


class Hints(unittest.TestCase):
    def test_match_and_single_use(self):
        for words,value in [('open notes','window_list'),('click the tab','buttons'),('search box','fields')]:
            r=Route()
            r.heard('new',1,False,words)
            self.assertEqual(r.receive(choice(value,confidence=.27),1),value)
            self.assertEqual(r.for_view(1,'observe'),value)
            self.assertIsNone(r.for_view(1,'observe'))

    def test_local_hint_requires_matching_operation(self):
        r=Route()
        r.heard('new',1,False,'close this')
        self.assertIsNone(r.receive(choice('window_list',confidence=.18),1))
        self.assertIsNone(r.for_view(1,'key'))
        self.assertEqual(r.for_view(1,'close_window'),'window_list')
        self.assertEqual(r.method,'local')
        self.assertIsNone(r.for_view(1,'close_window'))

    def test_newer_correction_and_sensitive_checks(self):
        r=Route()
        r.heard('new',1,False,'open notes')
        r.receive(choice('plan',confidence=.25),1)
        r.heard('other',1,False,' actually wait')
        self.assertIsNone(r.for_view(1,'open_app'))
        for name in ['permissions','local_logs','composer','latest_reply']:
            r=Route()
            r.heard('new',1,False,'open notes')
            self.assertIsNone(r.receive(choice(name,confidence=.27),1))
            self.assertIsNone(r.for_view(1,'open_app'))


@unittest.skipIf(host.WINDOWS,'Mac only')
class Window(unittest.TestCase):
    def test_same_focused_element_after_move(self):
        f=test_window_keyboard.Focus()
        f.setUp()
        d=f.c.d
        windows=d.windows.side_effect
        first=windows()
        first[1]['kCGWindowBounds']['X']+=90
        d.windows.side_effect=[first,windows()]
        with patch('desktop.time.sleep'):
            self.assertEqual(d.front_window(100)[0],22)
        self.assertFalse(f.c.operations)

    def test_focus_change_during_refresh_rejected(self):
        f=test_window_keyboard.Focus()
        f.setUp()
        f.c.rows[22]=f.c.rows[21]
        def swap(_):
            f.focus=21
            f.c.rows[22]=(510,50,450,340)
        with patch('desktop.time.sleep',side_effect=swap):
            with self.assertRaises(RuntimeError):f.c.d.front_window(100)
        self.assertFalse(f.c.operations)


@unittest.skipIf(host.WINDOWS,'Mac only')
class Lookup(unittest.TestCase):
    def test_timeout_keeps_hits_without_late_mutation(self):
        release=threading.Event()
        finished=threading.Event()
        def slow(found,nearby,active):
            found['first']=1
            release.wait(2)
            found['late']=2
            finished.set()
            return False
        with patch.object(files,'SEARCH_SECONDS',.06):
            start=time.monotonic()
            try:found,_,partial=files.bounded_search(slow,lambda:True)
            finally:release.set()
        self.assertTrue(finished.wait(1))
        self.assertLess(time.monotonic()-start,1)
        self.assertEqual(found,{'first':1})
        self.assertTrue(partial)

    def test_cancellation_and_saturated_workers(self):
        with patch.object(files,'SEARCH_SLOTS',threading.BoundedSemaphore(0)):
            self.assertEqual(files.bounded_search(None,lambda:True),({},set(),True))
        with self.assertRaises(files.Issue):
            files.bounded_search(lambda a,b,c:False,lambda:False)

    def test_complete_metadata_and_revalidation(self):
        f=test_files.Files()
        f.setUp()
        self.addCleanup(f.doCleanups)
        result=test_files.parse(f.act('find','Downloads','budget'))
        self.assertFalse(result['partial'])
        ref=result['items'][0]['ref']
        f.doc.unlink()
        self.assertIn('stale',f.act('open',ref))


class Context(unittest.TestCase):
    def test_lossless_status_legend(self):
        with patch('task_memory.load',return_value=[]):
            m=task_memory.History(Mock())
        m.rows=[dict(when='2026-10-02 11:%02d'%i,status=task_memory.STATES[i%3],
                     note='Step %02d'%i) for i in range(50)]
        s=dict(instructions='',delegation=dict(responses=dict(instructions='')))
        m.configure(s)
        for target in (s,s['delegation']['responses']):
            data=target['instructions'].split('Outcome codes ')[1]
            codes,n=json.JSONDecoder().raw_decode(data)
            days,_=json.JSONDecoder().raw_decode(data[n+2:])
            rows=[dict(when=day+' '+minute,status=codes[str(k)],note=note)
                  for day,entries in days for minute,k,note in entries]
            self.assertEqual(rows,m.rows)
