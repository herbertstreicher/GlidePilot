"""Full tool dispatch with artificial pixels and a window server with no AX labels."""
import asyncio, base64, io, json, threading, time, unittest
from unittest.mock import Mock,patch
from PIL import Image
from display_map import DesktopMap
from live_desktop import DesktopSource,config
from live_api import Call
from visual_loop import image_event,MAX_MESSAGE
import test_goals

class Visual(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sim=w=test_goals.Goals()
        w.setUp()
        self.s=s=w.s
        self.d=d=w.d
        s.did=DesktopMap(d.displays())
        d.target_only=False
        w.owner={100:'One pure canvas',101:'Unlabeled surface'}
        w.rows={21:(-980,20,900,650),22:(15,20,980,650)}
        w.apps={21:100,22:101}
        d.foreground.return_value=(100,w.owner[100])
        d.ax.AXUIElementCopyElementAtPosition.return_value=(1,None)
        d.ax.AXUIElementCopyAttributeValue.side_effect=lambda *a:(1,None)
        self.posts=[]
        q=d.q
        q.CGEventCreateMouseEvent.side_effect=lambda _,kind,pos,btn:(kind,pos)
        q.CGEventPost.side_effect=lambda _,e:self.posts.append(e)
        s.visual=True
        s.screen=Mock()
        self.image=Image.new('RGB',s.did.size,'white')
        s.screen.get.side_effect=lambda:self.image.copy()
        self.c=c=Call(s,s.stop,Mock())
        c.channel=Mock(readyState='open')
        c.deadline=time.monotonic()+80
        c.ready=True
        s.input_activity(time.monotonic()-5)
        s.delegated()
        self.seq=0
    def enqueue(self,kind,app='Screen',x=0,y=0,text='',delta=0):
        self.seq+=1
        args=dict(kind=kind,app=app,x=x,y=y,text=text,delta=delta)
        item=dict(type='function_call',name='mac_control',call_id=str(self.seq),arguments=json.dumps(args))
        self.c.message(json.dumps(dict(type='response.event',event=dict(type='response.output_item.done',item=item))))
    async def step(self,*args,**kwargs):
        self.enqueue(*args,**kwargs)
        await asyncio.gather(*list(self.c.work))
        self.assertIsNone(self.c.error)
        raw=self.c.channel.send.call_args_list[-2].args[0]
        self.assertLessEqual(len(raw),MAX_MESSAGE)
        content=json.loads(raw)['item']['output']
        self.assertEqual([x['type'] for x in content],['input_text','input_image'])
        self.pixel=Image.open(io.BytesIO(base64.b64decode(content[1]['image_url'].split(',')[1])))
        return json.loads(content[0]['text'])['status']
    def test_live_schema(self):
        tools=config(True)['delegation']['responses']['tools']
        kinds=tools[0]['parameters']['properties']['actions']['items']['properties']['kind']['enum']
        self.assertIn('magnify',kinds)
        self.assertTrue({'inspect_controls','search_field','activate_control','navigate','scroll_run'} <= set(kinds))
        self.assertTrue({'zoom_window','raise_window'}.isdisjoint(kinds))
        self.assertNotIn('delegation.responses',config(False)['delegation'])
    async def test_coordinate_click_both_displays_without_labels(self):
        await self.step('observe')
        self.assertEqual(await self.step('click',x=250,y=500),'delivered')
        self.assertEqual(await self.step('right_click',x=750,y=500),'delivered')
        self.assertEqual([p[1] for p in self.posts],[(-500,400)]*3+[(500,400)]*3)
        self.d.ax.AXUIElementPerformAction.assert_not_called()
        self.d.activate.assert_not_called()
    async def test_popup_and_release(self):
        old=self.d.windows.side_effect
        self.d.windows.side_effect=lambda:[dict(kCGWindowNumber=500,kCGWindowOwnerPID=101,
            kCGWindowLayer=101,kCGWindowBounds=dict(X=100,Y=100,Width=600,Height=500))]+old()
        await self.step('observe')
        self.assertEqual(await self.step('double_click',x=750,y=500),'delivered')
        self.assertEqual(len(self.posts),5)
        self.assertEqual(self.posts[-1][0],self.d.q.kCGEventLeftMouseUp)
    async def test_closeup_at_left_edge_and_reset(self):
        await self.step('magnify',x=10,y=120)
        self.assertEqual(self.s.view.crop,(0,0,300,400))
        self.assertEqual(self.pixel.size,(600,320))
        await self.step('click','Detail',x=500,y=500)
        self.assertEqual(self.posts[-1][1],(-700,160))
        self.assertEqual(self.s.view.crop,(0,0,300,400))
        await self.step('observe')
        self.assertEqual(await self.step('click','Detail',x=500,y=500),'blocked')
        self.assertEqual(len(self.posts),3)
    async def test_movement_and_pixels_since_observation(self):
        await self.step('observe')
        self.image.paste('black',(0,0,*self.image.size))
        self.s.picture()
        self.assertEqual(await self.step('click',x=250,y=500),'blocked')
        self.sim.rows[21]=(-978,20,900,650)
        self.assertEqual(await self.step('click',x=250,y=500),'blocked')
        self.assertFalse(self.posts)
    async def test_cannot_click_behind_own_panel(self):
        self.sim.apps[21]=self.d.own_pid
        self.d.foreground.return_value=(self.d.own_pid,'GlidePilot')
        await self.step('observe')
        self.assertEqual(await self.step('click',x=250,y=500),'blocked')
        self.assertFalse(self.posts)
    async def test_reference_mismatch(self):
        await self.step('observe')
        self.assertEqual(await self.step('click','@1',x=750,y=500),'blocked')
        self.assertFalse(self.posts)
    async def test_secure_field(self):
        await self.step('observe')
        with patch('mac_actions.ax_context',return_value=('','AXSecureTextField','')):
            self.assertEqual(await self.step('click',x=250,y=500),'blocked')
        self.assertFalse(self.posts)
    async def test_earlier_view_is_not_authority(self):
        await self.step('observe')
        self.s.delegated()
        self.assertEqual(await self.step('click',x=250,y=500),'blocked')
        self.assertFalse(self.posts)
    async def test_key_focus_change(self):
        await self.step('observe')
        self.d.foreground.return_value=(101,self.sim.owner[101])
        self.assertEqual(await self.step('key','Frontmost',text='enter'),'blocked')
        self.d.execute.assert_not_called()
    async def test_typed_and_fresh_pixels(self):
        await self.step('observe')
        self.d.execute.side_effect=lambda *args:self.image.paste('red',(0,0,*self.image.size))
        self.assertEqual(await self.step('type','Frontmost',text='apple'),'delivered')
        self.assertGreater(self.pixel.getpixel((1,1))[0],240)
        self.assertLess(self.pixel.getpixel((1,1))[1],10)
    async def test_interruption_before_inflight_key(self):
        await self.step('observe')
        async with self.s.action_lock:
            self.enqueue('key','Frontmost',text='enter')
            await asyncio.sleep(0)
            self.s.input_activity(time.monotonic())
        await asyncio.gather(*list(self.c.work))
        self.d.execute.assert_not_called()
        last=json.loads(self.c.channel.send.call_args_list[-2].args[0])
        self.assertEqual(json.loads(last['item']['output'])['status'],'cancelled')
        self.assertEqual(self.c.channel.send.call_count,4)
    async def test_cancel_while_capturing_no_pixels_sent(self):
        started=threading.Event()
        release=threading.Event()
        def freeze():
            started.set()
            release.wait(2)
            return self.image
        self.s.screen.get.side_effect=freeze
        self.enqueue('observe')
        self.assertTrue(await asyncio.to_thread(started.wait,1))
        self.s.input_activity(time.monotonic())
        release.set()
        await asyncio.gather(*list(self.c.work))
        self.assertEqual(self.c.channel.send.call_count,2)
        self.assertNotIn('image/jpeg',str(self.c.channel.send.call_args_list))
    def test_noisy_event_fits_even_with_escaped_text(self):
        im=Image.effect_noise((2304,860),100).convert('RGB')
        event=image_event('call','雪'*3200,im)
        self.assertIsNotNone(event)
        self.assertLessEqual(len(json.dumps(event)),MAX_MESSAGE)
    async def test_more_than_eight_frames(self):
        for i in range(10):
            self.image.paste((i*20,0,0),(0,0,*self.image.size))
            self.assertEqual(await self.step('observe'),'observed')
            self.assertAlmostEqual(self.pixel.getpixel((1,1))[0],i*20,delta=5)

    async def test_dialog_edit_one_closeup(self):
        # A simulated canvas. Only a press within the unlabeled box can commit.
        self.image.paste('blue',(590,390,610,410))
        self.d.foreground.return_value=(101,self.sim.owner[101])
        committed=[]
        def press(_,event):
            kind,(x,y)=event
            if kind==self.d.q.kCGEventLeftMouseUp and abs(x-500)<10 and abs(y-400)<10:
                committed.append(True)
                self.image.paste('green',(1490,390,1510,410))
        self.d.q.CGEventPost.side_effect=press
        self.d.execute.side_effect=lambda *a:self.image.paste('purple',(1310,330,1390,380))
        await self.step('magnify',x=750,y=500)
        before=self.s.view.crop
        await self.step('click','Detail',x=250,y=350)
        await self.step('key','Frontmost',text='cmd+a')
        await self.step('type','Frontmost',text='revised')
        self.assertEqual(self.s.view.crop,before)
        self.assertEqual(self.pixel.size,(600,320))
        self.assertEqual(await self.step('click','Detail',x=500,y=500),'delivered')
        self.assertEqual(committed,[True])
        self.assertGreater(self.pixel.getpixel((300,160))[1],100)
        self.assertEqual(self.s.view.crop,before)
        await self.step('observe')
        self.assertIsNone(self.s.view.crop)

    def test_crisp_detail_at_seam(self):
        from display_capture import detail_image
        from display_map import DesktopMap
        from visual_loop import selected_crop
        scope=DesktopMap(((1,True,(-1710,0,1710,1112)),(3,False,(0,0,3008,1692))))
        crop=selected_crop(scope,dict(kind='magnify',x=363,y=500),1,None)
        tiles={1:Image.new('RGB',(1710,1112),'red'),3:Image.new('RGB',(3008,1692),'blue')}
        frame=detail_image(scope,crop,tiles)
        self.assertTrue(995<=frame.width<=1005 and 555<=frame.height<=565)
        self.assertEqual(frame.getpixel((4,30)),(255,0,0))
        self.assertEqual(frame.getpixel((frame.width-5,30)),(0,0,255))
        self.assertEqual(frame.getpixel((4,frame.height-1)),(22,25,32))

    async def test_changed_pixel_evidence_does_not_repeat(self):
        from visual_loop import changed_pixels
        await self.step('magnify',x=250,y=500)
        before=self.s.view
        await self.step('click','Detail',x=500,y=500)
        self.assertEqual(changed_pixels(before,self.s.view),0)
        self.assertEqual(len(self.posts),3)
        self.image.paste('black',(400,300,410,310))
        await self.step('magnify',x=250,y=500)
        self.assertEqual(changed_pixels(before,self.s.view),100)
        self.assertEqual(len(self.posts),3)

    async def test_detail_click_compares_same_sampling_pipeline(self):
        # A fixed text patch can look different when captured via the compact
        # video configuration. Compare two observations using identical scaling.
        from display_capture import DesktopCapture
        from PIL import ImageDraw
        self.s.screen=Mock(spec=DesktopCapture)
        tile=Image.new('RGB',(150,116),'black')
        for line in range(12,102,16):
            ImageDraw.Draw(tile).text((7,line),'Confirm changes',fill='white')
        native=self.image.copy()
        compact=self.image.copy()
        native.paste(tile.resize((72,56),Image.Resampling.BILINEAR),(464,372))
        compact.paste(tile.resize((72,56),Image.Resampling.NEAREST),(464,372))
        self.s.screen.get.return_value=compact
        self.s.screen.get_detail.side_effect=lambda region:(native.copy(),native.crop((200,240,800,560)))
        await self.step('magnify',x=250,y=500)
        self.assertEqual(await self.step('click','Detail',x=500,y=500),'delivered')
        self.assertEqual(len(self.posts),3)
        native.paste('red',(464,372,536,428))
        self.assertEqual(await self.step('click','Detail',x=500,y=500),'blocked')
        self.assertEqual(len(self.posts),3)
