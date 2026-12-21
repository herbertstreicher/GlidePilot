"""Real Live event dispatch and a synthetic two-display Mac. No network or desktop input."""
import asyncio
import json
import time
import unittest
from unittest.mock import patch
import action_sequence
import test_keyboard_sequence
from live_desktop import config


def step(kind, app='Frontmost', text='', x=0, y=0):
    return dict(kind=kind,app=app,text=text,x=x,y=y,delta=0)


def click(x=250):
    return step('click','Screen',x=x,y=500)


def key(chord):
    return step('key',text=chord)


class Sequence(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.k=k=test_keyboard_sequence.Keyboard()
        k.setUp()
        self.s,self.c,self.d,self.v=k.s,k.c,k.d,k.v
        self.d.ax.AXUIElementCopyElementAtPosition.return_value=(0,'field')
        self.id=0

    def send(self,*steps):
        self.id+=1
        item=dict(type='function_call',name='mac_control',call_id='sequence'+str(self.id),
                  arguments=json.dumps(dict(actions=steps)))
        event=dict(type='response.output_item.done',item=item)
        self.c.message(json.dumps(dict(type='response.event',event=event)))

    async def run_plan(self,*steps):
        sends=self.c.channel.send
        before=sends.call_count
        self.send(*steps)
        await asyncio.gather(*list(self.c.work))
        self.assertIsNone(self.c.error)
        self.assertEqual(sends.call_count-before,2)
        self.assertEqual(json.loads(sends.call_args.args[0]),{'type':'response.create'})
        result=json.loads(sends.call_args_list[-2].args[0])['item']['output']
        return json.loads(result if isinstance(result,str) else result[0]['text'])

    def test_schema_for_all_action_models(self):
        from action_models import LABELS
        for model in LABELS:
            tool=config(True,model)['delegation']['responses']['tools'][0]
            self.assertTrue(tool['strict'])
            schema=tool['parameters']
            self.assertEqual(schema['required'],['actions'])
            step_schema=schema['properties']['actions']['items']
            self.assertFalse(step_schema['additionalProperties'])
            self.assertEqual(set(step_schema['required']),set(step_schema['properties']))

    async def test_cross_display_single_round_trip(self):
        await self.v.step('observe')
        result=await self.run_plan(click(250),click(750))
        self.assertEqual(result['status'],'delivered',result)
        self.assertEqual([p[1] for p in self.v.posts],[(-500,400)]*3+[(500,400)]*3)
        self.assertEqual(sum('image/jpeg' in x.args[0] for x in self.c.channel.send.call_args_list),2)

    async def test_click_select_type_submit(self):
        await self.v.step('observe')
        r=await self.run_plan(click(),key('cmd+a'),step('type',text='blue kite'),key('enter'))
        self.assertEqual(r['status'],'delivered',r)
        self.assertEqual(self.k.steps(),['cmd+a','type','enter'])
        self.assertEqual(len(self.v.posts),3)
        self.assertNotIn('blue kite',str(self.s.record.call_args_list))

    async def test_focus_then_keyboard_no_extra_observe(self):
        with patch.object(self.s.controls.windows,'perform',return_value='Verified focus window.'):
            r=await self.run_plan(step('focus_window','One pure canvas'),key('cmd+f'),
                                  key('cmd+a'),step('type',text='blue kite'),key('enter'))
        self.assertEqual(r['status'],'delivered',r)
        self.assertEqual(self.k.steps(),['cmd+f','cmd+a','type','enter'])
        self.assertEqual(self.s.screen.get.call_count,1)

    async def test_newly_launched_keyboard(self):
        with patch('mac_actions.open_app',return_value='Active app: One pure canvas'):
            r=await self.run_plan(step('open_app','One pure canvas'),key('cmd+n'))
        self.assertEqual(r['status'],'delivered',r)
        self.assertEqual(self.k.steps(),['cmd+n'])

    async def test_mismatch_after_launch(self):
        with patch('mac_actions.open_app',return_value='Active app: Unlabeled surface'):
            r=await self.run_plan(step('open_app','Unlabeled surface'),key('cmd+n'))
        self.assertEqual(r['status'],'blocked')
        self.assertFalse(self.k.steps())

    async def test_activation_click_does_not_redirect_keys(self):
        await self.v.step('observe')
        r=await self.run_plan(click(750),key('cmd+a'))
        self.assertEqual(r['status'],'blocked')
        self.assertFalse(self.k.steps())

    async def test_invalid_last_action_prevents_first_input(self):
        await self.v.step('observe')
        for bad in [key('bogus'),step('finish_task'),step('stop_task'),step('end_sharing'),
                    dict(click(),x=1001),dict(click(),x=True),dict(click(),extra=1),None]:
            r=await self.run_plan(click(),bad)
            self.assertEqual(r['status'],'blocked')
            self.assertFalse(self.v.posts)
            self.assertFalse(self.s.stop.is_set())

    async def test_windows_and_pixels_revalidated(self):
        await self.v.step('observe')
        old=self.d.q.CGEventPost.side_effect
        def post(where,event):
            old(where,event)
            if len(self.v.posts)==3:self.v.image.paste('black',(1400,300,1600,500))
        self.d.q.CGEventPost.side_effect=post
        result=await self.run_plan(click(),click(750))
        self.assertEqual(result['status'],'blocked',result)
        self.assertIn('1/2',result['result'])
        self.assertEqual(len(self.v.posts),3)

    async def test_no_hidden_retarget(self):
        await self.v.step('observe')
        old=self.d.q.CGEventPost.side_effect
        def post(where,event):
            old(where,event)
            if len(self.v.posts)==3:self.v.sim.apps[22]=self.d.own_pid
        self.d.q.CGEventPost.side_effect=post
        self.assertEqual((await self.run_plan(click(),click(750)))['status'],'blocked')
        self.assertEqual(len(self.v.posts),3)

    async def test_no_pointer_from_unseen_frame(self):
        self.assertEqual((await self.run_plan(click(),click(750)))['status'],'blocked')
        self.assertFalse(self.v.posts)

    async def test_queued_interruption(self):
        async with self.s.action_lock:
            self.send(click(),key('cmd+a'))
            self.s.input_activity(self.s.last_input+.01)
        await asyncio.gather(*list(self.c.work))
        self.assertFalse(self.v.posts)
        self.assertIn('cancelled',str(self.c.channel.send.call_args_list))

    async def test_interrupted_between_inputs(self):
        await self.v.step('observe')
        old=self.d.q.CGEventPost.side_effect
        def post(where,event):
            old(where,event)
            if len(self.v.posts)==2:self.s.cancel.set()
        self.d.q.CGEventPost.side_effect=post
        self.send(click(),click(750))
        await asyncio.gather(*list(self.c.work))
        self.assertEqual(len(self.v.posts),3)
        self.assertEqual(self.v.posts[-1][0],self.d.q.kCGEventLeftMouseUp)
        self.assertEqual(self.c.channel.send.call_count,2)

    async def test_deadline(self):
        await self.v.step('observe')
        self.c.deadline=time.monotonic()-1
        self.send(click(),click(750))
        await asyncio.gather(*list(self.c.work))
        self.assertFalse(self.v.posts)

    async def test_stop_singleton(self):
        self.send(step('end_sharing'))
        self.assertTrue(self.s.stop.is_set())

    async def test_activation_click_left_another_field_focused(self):
        await self.v.step('observe')
        self.d.ax.AXUIElementCopyElementAtPosition.return_value=(0,'different')
        with patch('action_sequence.rect',return_value=(-980,45,400,30)):
            r=await self.run_plan(click(),key('cmd+a'),step('type',text='blue kite'))
        self.assertEqual(r['status'],'blocked')
        self.assertFalse(self.k.steps())

    async def test_delayed_field_echo(self):
        await self.v.step('observe')
        checks=[]
        def delayed(el,key,out):
            if el=='field' and key=='AXValue':
                checks.append(1)
                if len(checks)<3:return 0,''
            return self.k.read(el,key,out)
        self.d.ax.AXUIElementCopyAttributeValue.side_effect=delayed
        r=await self.run_plan(click(),step('type',text='blue kite'),key('enter'))
        self.assertEqual(r['status'],'delivered',r)
        self.assertEqual(self.k.steps(),['type','enter'])

    async def test_secure_field_does_not_receive_text(self):
        await self.v.step('observe')
        self.k.field['AXSubrole']='AXSecureTextField'
        self.assertEqual((await self.run_plan(click(),step('type',text='private')))['status'],'blocked')
        self.assertFalse(self.k.steps())

    def test_bad_shapes(self):
        for actions in [[],None,[click()]*9,[step('observe'),click()],[key('cmd+tab'),click()],
                        [step('type',text='x'),key('cmd+enter')],[step('open_url',text='http://example.com')]]:
            with self.assertRaises(ValueError):
                action_sequence.parse({'actions':actions})

    def prime(self):
        # Simulate separate video ticks even on Windows with a coarse monotonic clock.
        from unittest.mock import patch
        import time
        now=time.monotonic()
        for stamp in (now-.20,now-.04):
            with patch('live_desktop.time.monotonic',return_value=stamp):
                self.s.picture()
        self.s.delegated()

    async def test_first_click_from_stable_screen(self):
        self.prime()
        r=await self.run_plan(click(),step('type',text='blue kite'))
        self.assertEqual(r['status'],'delivered',r)
        self.assertEqual(len(self.v.posts),3)
        self.assertEqual(self.k.steps(),['type'])
        self.assertGreaterEqual(self.s.screen.get.call_count,5)

    async def test_first_click_rejects_changed_target(self):
        self.prime()
        self.v.image.paste('black',(400,300,600,500))
        self.assertEqual((await self.run_plan(click()))['status'],'blocked')
        self.assertFalse(self.v.posts)

    async def test_first_click_rejects_unstable_video(self):
        self.s.picture()
        self.v.image.paste('black',(400,300,600,500))
        self.s.picture()
        self.s.delegated()
        self.assertEqual((await self.run_plan(click()))['status'],'blocked')
        self.assertFalse(self.v.posts)

    async def test_first_click_rejects_new_owner_even_if_pixels_identical(self):
        self.prime()
        self.v.sim.apps[21]=101
        self.d.foreground.return_value=(101,'Unlabeled surface')
        self.assertEqual((await self.run_plan(click()))['status'],'blocked')
        self.assertFalse(self.v.posts)

    async def test_first_click_rejects_panel(self):
        self.prime()
        self.v.sim.rows[1]=(-980,20,900,650)
        self.v.sim.apps[1]=self.d.own_pid
        self.v.sim.rows={1:self.v.sim.rows[1],**self.v.sim.rows}
        self.assertEqual((await self.run_plan(click()))['status'],'blocked')
        self.assertFalse(self.v.posts)

    async def test_first_click_rejects_stale_delegation(self):
        self.prime()
        self.s.delegated_at-=10
        self.assertEqual((await self.run_plan(click()))['status'],'blocked')
        self.assertFalse(self.v.posts)

    async def test_first_click_rejects_detail_and_unseen_target(self):
        self.prime()
        self.assertEqual((await self.run_plan(dict(click(),app='Detail')))['status'],'blocked')
        self.assertFalse(self.v.posts)

    async def test_first_frames_never_authorize_keyboard_alone(self):
        self.prime()
        self.assertEqual((await self.run_plan(key('cmd+a')))['status'],'blocked')
        self.assertFalse(self.k.steps())

    async def test_hidden_composer_becomes_accessible(self):
        self.prime()
        self.k.field['AXRole']='AXGroup'
        def expose(el,key,value):
            self.assertEqual((el,key,value),(('app',100),'AXManualAccessibility',True))
            self.k.field['AXRole']='AXTextArea'
            return 0
        self.d.ax.AXUIElementSetAttributeValue.side_effect=expose
        r=await self.run_plan(click(),step('type',text='practice draft'))
        self.assertEqual(r['status'],'delivered',r)
        self.assertEqual(self.k.steps(),['type'])
        self.assertEqual(len(self.v.posts),3)
        self.assertNotIn('practice draft',str(self.s.record.call_args_list))

    async def test_accessibility_request_cannot_redirect_message(self):
        self.prime()
        self.k.field['AXRole']='AXGroup'
        def expose(*args):
            self.k.field['AXRole']='AXTextArea'
            self.d.foreground.return_value=(101,'Unlabeled surface')
            return 0
        self.d.ax.AXUIElementSetAttributeValue.side_effect=expose
        r=await self.run_plan(click(),step('type',text='practice draft'))
        self.assertEqual(r['status'],'blocked',r)
        self.assertFalse(self.k.steps())

    async def test_unsupported_composer_blocks_submission(self):
        self.prime()
        self.k.field['AXRole']='AXGroup'
        self.d.ax.AXUIElementSetAttributeValue.return_value=-25205
        r=await self.run_plan(click(),step('type',text='practice draft'),key('enter'))
        self.assertEqual(r['status'],'blocked',r)
        self.assertFalse(self.k.steps())
