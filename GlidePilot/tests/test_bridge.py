"""Exercise the production Live event path with fake I/O and no API billing."""
import asyncio,inspect,json,threading,time,unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace as NS
from live_api import Call
from live_desktop import DesktopSource,config
from mac_actions import Controls,validate,open_app
from live_probe import ActionProbe
import test_accessible_controls

class Bridge(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.w=w=test_accessible_controls.Web()
        w.setUp()
        self.s=s=w.s
        self.d=w.c.d
        self.c=c=Call(s,s.stop,Mock())
        c.channel=Mock(readyState='open')
        c.deadline=time.monotonic()+120
        self.event('session.started')
        self.serial=0
    def event(self,kind,**kw):
        self.c.message(json.dumps(dict(type=kind,**kw)))
    def caption(self,words):
        self.event('session.input_transcript.delta',delta=words)
    def delegate(self):
        self.event('session.delegation.created')
    def call(self,kind,text='',app=None,rid=None,identity=None,**kw):
        self.serial+=1
        args=dict(kind=kind,app=app or self.w.ref,text=text,x=0,y=0,delta=0)
        args.update(kw)
        item=dict(type='function_call',name='mac_control',call_id=identity or str(self.serial),arguments=json.dumps(args))
        self.event('response.event',event=dict(type='response.output_item.done',item=item,response_id=rid))
    async def flush(self):
        await asyncio.gather(*list(self.c.work))
        self.assertIsNone(self.c.error)
    async def test_caption_not_authority(self):
        for phrase in ('stop','end sharing','install GitHub Desktop','move it to trash','open Terminal'):
            self.caption(phrase)
        await self.flush()
        self.assertFalse(self.s.stop.is_set())
        self.assertEqual(self.s.generation,0)
        self.assertFalse(self.w.ops)
        self.d.execute.assert_not_called()
    async def test_fragmented_utterance(self):
        with patch('subprocess.run') as launch:
            self.caption('Can you open up a new tab?')
            self.delegate()
            self.caption(' Go to Google.')
            self.call('observe')
            self.event('session.output_transcript.delta',delta='Opening')
            self.caption(' And find and download')
            self.caption(' and install...')
            self.call('open_url','https://desktop.github.com/',app='Frontmost')
            self.caption(' GitHub Desktop.')
            await self.flush()
            self.assertEqual(self.s.generation,1)
            self.assertEqual(launch.call_args.args[0],['/usr/bin/open','https://desktop.github.com/'])
            self.assertNotIn('GitHub Desktop',str(self.c.channel.send.call_args_list))
    async def test_model_selects_actual_button(self):
        self.w.entry('target','AXButton','Delete',-520,420)
        self.caption('Put those in the bin')
        self.delegate()
        self.call('activate_control','Delete')
        await self.flush()
        self.assertEqual(self.w.ops,['target'])
    async def test_open_application(self):
        with patch('mac_actions.open_app',return_value='Active app: Preview') as op:
            self.call('open_app',app='Preview')
            await self.flush()
            self.assertEqual(op.call_args.args[1],'Preview')
    async def test_no_caption_required(self):
        self.call('activate_control','Archive')
        await self.flush()
        self.assertEqual(self.w.ops,['archive'])
    async def test_double_delivery(self):
        self.call('activate_control','Archive',identity='a')
        self.call('activate_control','Archive',identity='a')
        self.call('activate_control','Archive',identity='b')
        await self.flush()
        self.assertEqual(self.w.ops,['archive','archive'])
    async def test_queued_cancellation(self):
        self.call('activate_control','Archive',rid='old')
        self.event('response.event',event=dict(type='response.cancelled',response_id='old'))
        await self.flush()
        self.assertFalse(self.w.ops)
    async def test_finish_waits_for_new_delegation(self):
        self.delegate()
        self.call('activate_control','Archive',rid='first')
        self.call('finish_task',app='Frontmost',rid='first')
        self.call('activate_control','Archive',rid='first')
        await self.flush()
        self.assertEqual(self.w.ops,['archive'])
        self.assertFalse(self.s.stop.is_set())
        self.delegate()
        self.call('activate_control','Archive',rid='first')
        self.call('activate_control','Select all results',rid='second')
        await self.flush()
        self.assertEqual(self.w.ops,['archive','select'])
    async def test_stop_from_model(self):
        self.call('end_sharing',app='Frontmost')
        self.call('activate_control','Archive')
        await self.flush()
        self.assertTrue(self.s.stop.is_set())
        self.assertFalse(self.w.ops)
    async def test_hardware_stop(self):
        self.call('activate_control','Archive')
        self.s.stop.set()
        await self.flush()
        self.assertFalse(self.w.ops)
    async def test_superseded(self):
        self.call('activate_control','Archive',rid='a')
        self.delegate()
        self.call('activate_control','Select all results',rid='b')
        await self.flush()
        self.assertEqual(self.w.ops,['select'])
    async def test_secure_control(self):
        self.call('activate_control','Private')
        await self.flush()
        self.assertFalse(self.w.ops)
    async def test_no_url_schemes_or_paths(self):
        with patch('subprocess.run') as op:
            for text in ['file:///tmp/foo','javascript:alert(1)','data:text','ssh://server','https://user:secret@host/', 'https://','https://host:xyz/path','/tmp/test']:
                self.call('open_url',text,app='Frontmost')
            await self.flush()
            op.assert_not_called()
    async def test_invalid_then_valid(self):
        self.call('click',x=-1)
        self.call('activate_control','Search mail')
        await self.flush()
        self.assertEqual(self.w.ops,['search'])
    async def test_probe_never_opens_app(self):
        p=ActionProbe(Mock(),threading.Event())
        self.c.source=p
        with patch('subprocess.run') as launch:
            self.call('open_url','https://example.org/',app='Frontmost')
            self.call('open_app',app='TextEdit')
            self.call('type','green apple',app='TextEdit')
            await self.flush()
            self.assertTrue(p.dispatched)
            launch.assert_not_called()
    async def test_view_only(self):
        self.s.actions=False
        self.call('activate_control','Archive')
        await self.flush()
        self.assertFalse(self.w.ops)
    async def test_only_structured_fields(self):
        self.assertEqual(list(inspect.signature(Controls.run).parameters),['self','args','cancel','deadline'])
        self.assertFalse(hasattr(self.s,'transcript'))
        tool,drag,files,keyboard=config(True)['delegation']['responses']['tools']
        self.assertEqual(keyboard['name'],'mac_keyboard')
        self.assertEqual(drag['name'],'mac_drag')
        self.assertEqual(files['name'],'mac_files')
        self.assertEqual(tool['parameters']['required'],['actions'])
        self.assertEqual(set(tool['parameters']['properties']['actions']['items']['properties']),{'kind','app','text','x','y','delta'})
        self.assertEqual(config(False)['delegation'],{'type':'client'})
    async def test_expiry(self):
        self.c.deadline=0
        self.call('activate_control','Archive')
        await self.flush()
        self.assertFalse(self.w.ops)
