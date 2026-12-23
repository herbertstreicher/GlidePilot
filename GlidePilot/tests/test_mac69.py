"""Offline replay of Mac control plans, synthetic displays and Live handoffs."""
import json
import time
import unittest
from unittest.mock import Mock, patch

import action_models
import action_sequence
import host
import task_memory
import test_action_sequence
from test_action_sequence import click, key, step
from test_cost_routing import completion


def zoom():
    return step('magnify',x=250,y=500)


class Mac69(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=f=test_action_sequence.Sequence()
        f.setUp()
        self.s,self.c=f.s,f.c
        self.addCleanup(self.s.close)
        self.plan=[click(),key('cmd+a'),step('type',text='green'),key('tab')]

    def output(self):
        return json.loads(self.c.channel.send.call_args_list[-2].args[0])['item']['output']

    def new_turn(self):
        self.s.input_activity(time.monotonic()+2)
        self.s.delegated()

    async def test_click_replace_tab_single_result(self):
        await self.f.v.step('observe')
        r=await self.f.run_plan(*self.plan)
        self.assertEqual(r['status'],'delivered',r)
        self.assertEqual(self.f.k.steps(),['cmd+a','type','tab'])
        self.assertEqual(len(self.f.v.posts),3)
        self.assertEqual(len(self.output()),2)

    async def test_unverified_text_never_advances(self):
        await self.f.v.step('observe')
        self.f.d.execute.side_effect=None
        r=await self.f.run_plan(*self.plan)
        self.assertIn('Tab withheld',r['result'])
        self.assertEqual(self.f.k.steps(),['cmd+a','type'])

    async def test_focus_changed_before_tab(self):
        await self.f.v.step('observe')
        def focus(a,*args):
            self.f.k.press(a)
            if a.kind=='type':self.f.d.foreground.return_value=(101,'Other')
        self.f.d.execute.side_effect=focus
        r=await self.f.run_plan(*self.plan)
        self.assertEqual(r['status'],'blocked')
        self.assertEqual(self.f.k.steps(),['cmd+a','type'])

    async def test_secure_field(self):
        await self.f.v.step('observe')
        self.f.k.field['AXSubrole']='AXSecureTextField'
        r=await self.f.run_plan(*self.plan)
        self.assertEqual(r['status'],'blocked')
        self.assertNotIn('type',self.f.k.steps())
        self.assertNotIn('tab',self.f.k.steps())

    async def test_invalid_tail_never_starts(self):
        await self.f.v.step('observe')
        r=await self.f.run_plan(*self.plan,key('enter'))
        self.assertIn('No step ran',r['result'])
        self.assertFalse(self.f.v.posts)
        self.assertFalse(self.f.k.steps())
        r=await self.f.run_plan(*self.plan)
        self.assertEqual(r['status'],'delivered')
        self.assertFalse(self.s.invalid_plans)

    def test_windows_schema_unchanged(self):
        with patch.object(host,'WINDOWS',True):
            for actions in [self.plan,[step('activate_control',text='Search'),zoom()]]:
                with self.assertRaises(ValueError):action_sequence.parse(dict(actions=actions))

    async def test_same_invalid_plan_across_observations(self):
        bad=[step('observe'),click()]
        r=await self.f.run_plan(*bad)
        self.assertIn('No step ran',r['result'])
        self.assertEqual(len(self.output()),2)
        await self.f.run_plan(step('observe'))
        r=await self.f.run_plan(*bad)
        self.assertIn('retry limit',r['result'])
        self.assertFalse(self.f.v.posts)
        self.assertTrue(self.s.cancel.is_set())
        self.new_turn()
        self.assertIn('Change the sequence',(await self.f.run_plan(*bad))['result'])
        self.assertFalse(self.s.cancel.is_set())

    async def test_control_and_detail_in_one_call(self):
        with patch('accessible_controls.operate',return_value='Verified Search focused.') as operate:
            r=await self.f.run_plan(step('activate_control',text='Search'),zoom())
            self.assertEqual(r['status'],'verified',r)
            self.assertIn('Search focused',r['result'])
            self.assertTrue(self.s.view.crop)
            self.assertEqual(self.s.screen.get.call_count,1)
            operate.assert_called_once()
            r=await self.f.run_plan(step('activate_control',text='Search'),click())
            self.assertEqual(r['status'],'blocked')
            operate.assert_called_once()
            self.assertFalse(self.f.v.posts)

    async def test_inspect_returns_new_controls_with_identical_pixels(self):
        await self.f.v.step('observe')
        with patch('accessible_controls.operate',return_value='Observed Search field.'):
            r=await self.f.run_plan(step('inspect_controls'))
        self.assertIn('Search field',r['result'])
        self.assertIsInstance(self.output(),str)

    async def test_zoom_keeps_detail_and_detects_one_pixel(self):
        await self.f.v.step('observe')
        await self.f.run_plan(step('observe'),zoom())
        self.assertEqual(len(self.output()),2)
        self.assertTrue(self.s.view.crop)
        await self.f.v.step('observe')
        self.f.v.image.putpixel((5,5),(254,255,255))
        await self.f.run_plan(step('observe'),zoom())
        self.assertEqual(len(self.output()),4)
        self.new_turn()
        await self.f.run_plan(step('observe'),zoom())
        self.assertEqual(len(self.output()),4)

    async def test_fresh_window_scan_and_worker_boundary(self):
        window_list='Sample inventory '+('x'*180)
        with patch.object(self.s.controls.windows,'summary',return_value=window_list) as scan:
            await self.f.v.step('observe')
            await self.f.run_plan(click())
            self.assertIn('Window list unchanged',(await self.f.run_plan(click()))['result'])
            self.f.v.sim.rows[22]=(25,20,920,650)
            self.assertIn(window_list,(await self.f.run_plan(click()))['result'])
            self.assertGreaterEqual(scan.call_count,3)
            self.new_turn()
            r=await self.f.run_plan(step('observe'))
            self.assertIn(window_list,r['result'])

    def test_cacheable_protocol_before_preferences_and_history(self):
        s=self.s
        s.use_quick=True
        s.search_history=True
        with patch('task_memory.load',return_value=[]):
            s.memory=task_memory.History(Mock())
        s.memory.rows=[dict(when='2026-12-20 12:00',status='Blocked',note='Test note')]
        s.custom_instructions='Use blue'
        s.action_model=action_models.AUTO
        a=s.session()['delegation']['responses']
        s.custom_instructions='Use gold'
        s.action_model=action_models.TERRA
        b=s.session()['delegation']['responses']
        self.assertEqual(a['tools'],b['tools'])
        x,y=a['instructions'],b['instructions']
        self.assertEqual(x[:x.index('Use blue')],y[:y.index('Use gold')])
        self.assertLess(x.index('recall_history'),x.index('Use blue'))
        self.assertLess(x.index('Use blue'),x.index('Test note'))

    async def test_blocker_never_adopts_redundant_worker_or_claims_success(self):
        self.s.action_model=action_models.AUTO
        await self.c.negotiate(Mock(return_value='fixture'),'fake','offer')
        def delegate(name):
            self.c.message(json.dumps(dict(type='session.delegation.created',
                delegation=dict(id=name,target='responses',response_id=name+'-r'))))
        delegate('first')
        await self.f.run_plan(step('task_blocked',text='Missing target'))
        gen=self.s.generation
        delegate('extra')
        self.assertEqual(gen,self.s.generation)
        self.assertEqual(self.c.delegation_id,'first')
        self.assertIsNone(self.c.closed_turn)
        self.assertFalse(self.c.finish_notices)
        self.c.estimate.log=log=Mock()
        for name,n in [('extra',2),('first',1),('unknown',0)]:
            self.c.message(json.dumps(dict(type='response.event',delegation_id=name,
                event=completion(rid=name,cached_tokens=9000))))
            self.assertEqual(log.call_args.kwargs['worker'],n)
        self.s.input_activity(time.monotonic()+2)
        delegate('fresh')
        self.assertEqual(gen+1,self.s.generation)
        self.assertFalse(self.s.cancel.is_set())
