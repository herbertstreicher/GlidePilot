"""Exercise the actual Live dispatcher with synthetic windows, events and fields."""
import asyncio
import json
import unittest

from keyboard_sequence import keyboard_args
from live_desktop import config, DEFAULT_ACTION_MODEL, VISUAL_ACTION_MODEL
import test_visual_loop
import test_search_actions


class Keyboard(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.v=v=test_visual_loop.Visual()
        v.setUp()
        self.s,self.c,self.d=v.s,v.c,v.d
        self.d.input_allowed.return_value=True
        self.raw=dict(app='One pure canvas',keys=['cmd+f','cmd+a'],text='blue kite',submit=True)
        self.field={'AXRole':'AXTextField','AXValue':''}
        ax=self.d.ax
        ax.AXUIElementGetPid.side_effect=lambda obj,out:(0,100)
        ax.AXUIElementCopyAttributeValue.side_effect=self.read
        self.d.execute.side_effect=self.press

    def read(self,el,key,out):
        if key=='AXFocusedUIElement':return 0,'field'
        if el=='field':return 0,self.field.get(key)
        return 1,None

    def press(self,a,*_):
        if a.kind=='type':self.field['AXValue']=a.text

    def steps(self):
        return [c.args[0].key or c.args[0].kind for c in self.d.execute.call_args_list]

    def send(self,**changes):
        item=dict(type='function_call',name='mac_keyboard',call_id='test',
                  arguments=json.dumps(dict(self.raw,**changes)))
        self.c.message(json.dumps(dict(type='response.event',event=dict(type='response.output_item.done',item=item))))

    async def run_call(self,**changes):
        self.send(**changes)
        await asyncio.gather(*list(self.c.work))
        self.assertIsNone(self.c.error)
        result=json.loads(self.c.channel.send.call_args_list[-2].args[0])['item']['output']
        return json.loads(result if isinstance(result,str) else result[0]['text'])

    async def test_find_and_verify_one_turn(self):
        result=await self.run_call()
        self.assertEqual(result['status'],'delivered',result)
        self.assertEqual(self.steps(),['cmd+f','cmd+a','type','enter'])
        self.assertEqual(self.c.channel.send.call_count,2)
        self.assertEqual(self.s.screen.get.call_count,2)
        self.assertNotIn('blue kite',str(self.s.record.call_args_list))
        self.assertNotIn('blue kite',str(result))

    async def test_existing_view_and_arrow_keys(self):
        await self.v.step('observe')
        data=await self.run_call(app='Frontmost',keys=['down']*6,text='',submit=False)
        self.assertEqual(data['status'],'delivered')
        self.assertEqual(self.steps(),['down']*6)
        self.assertEqual(self.c.channel.send.call_count,4)

    async def test_stale_focus_does_not_redirect(self):
        await self.v.step('observe')
        self.d.foreground.return_value=(101,'Unlabeled surface')
        self.assertEqual((await self.run_call(app='Unlabeled surface'))['status'],'blocked')
        self.assertFalse(self.steps())

    async def test_unknown_target(self):
        self.assertEqual((await self.run_call(app='Unlabeled surface'))['status'],'blocked')
        self.assertFalse(self.steps())

    async def test_no_blind_frontmost(self):
        self.assertEqual((await self.run_call(app='Frontmost'))['status'],'blocked')
        self.assertFalse(self.steps())

    async def test_recheck_between_steps(self):
        self.d.execute.side_effect=lambda *_:setattr(self.d.foreground,'return_value',(101,'Other'))
        self.assertEqual((await self.run_call())['status'],'blocked')
        self.assertEqual(self.steps(),['cmd+f'])

    async def test_stop_within_sequence(self):
        self.d.execute.side_effect=lambda *_:self.s.cancel.set()
        self.send()
        await asyncio.gather(*list(self.c.work))
        self.assertEqual(self.steps(),['cmd+f'])
        self.c.channel.send.assert_not_called()

    async def test_interrupt_while_queued(self):
        async with self.s.action_lock:
            self.send()
            self.s.input_activity(self.s.last_input+.1)
        await asyncio.gather(*list(self.c.work))
        self.assertFalse(self.steps())
        self.assertIn('cancelled',str(self.c.channel.send.call_args_list))

    async def test_no_submit_after_bad_echo(self):
        self.d.execute.side_effect=None
        self.assertEqual((await self.run_call())['status'],'blocked')
        self.assertEqual(self.steps(),['cmd+f','cmd+a','type'])

    async def test_no_secure_input(self):
        self.field['AXSubrole']='AXSecureTextField'
        self.assertEqual((await self.run_call())['status'],'blocked')
        self.assertFalse(self.steps())

    async def test_no_typing_after_failed_field_focus(self):
        self.field['AXRole']='AXButton'
        self.assertEqual((await self.run_call(keys=['cmd+f']))['status'],'blocked')
        self.assertEqual(self.steps(),['cmd+f'])

    async def test_invalid_final_key(self):
        self.assertEqual((await self.run_call(keys=['cmd+f','bad']))['status'],'blocked')
        self.assertFalse(self.steps())

    def test_no_unbounded_or_malformed_calls(self):
        for change in [dict(keys=['down']*7),dict(keys=['cmd+tab']),dict(text='a\nb'),
                       dict(keys='enter'),dict(keys=[1]),dict(submit='false'),dict(text=''),
                       dict(app=''),dict(unknown='abc'),dict(keys=['cmd+space'])]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                keyboard_args(dict(self.raw,**change))

    def test_low_effort_only_for_supported_models(self):
        for model in [DEFAULT_ACTION_MODEL,VISUAL_ACTION_MODEL]:
            cfg=config(True,model)['delegation']['responses']
            self.assertEqual(cfg['reasoning'],{'effort':'low'})
            self.assertEqual(cfg['model'],model)
            self.assertNotIn('service_tier',cfg)
        self.assertNotIn('reasoning',config(True,'gpt-custom')['delegation']['responses'])
        self.assertNotIn('mac_keyboard',str(config(False)))


class Search(unittest.TestCase):
    def setUp(self):
        self.web=w=test_search_actions.Search()
        w.setUp()
        self.node=w.w.nodes['search']
        self.node.update(AXDescription='Find in project')

    def test_native_search_subrole(self):
        self.node['AXSubrole']='AXSearchField'
        self.assertIn('Delivered search',self.web.w.step('search_field','sample'))
        self.assertEqual(self.web.steps(),['cmd+a','type','enter'])

    def test_unlabelled_native_search(self):
        self.node.update(AXRole='AXSearchField',AXDescription='')
        self.assertIn('Delivered search',self.web.w.step('search_field','sample'))

    def test_miss_returns_alternative_without_value(self):
        self.node['AXValue']='unrelated private text'
        result=self.web.w.step('search_field','sample')
        self.assertIn('Find in project',result)
        self.assertNotIn('unrelated private text',result)
        self.assertFalse(self.web.steps())
