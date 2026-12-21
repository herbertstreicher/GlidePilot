"""Real action dispatcher, simulated opaque surfaces and a synthetic Mac keyboard."""
import unittest
from unittest.mock import patch
import sys

import action_sequence
import test_visual_loop
from mac_actions import validate
from live_desktop import config
from drag_control import drag_args,send_drag
from mac_keys import CODES
from visual_entry import key_pair


def entry(text='cube',**changes):
    return dict(dict(kind='visual_type',app='Screen',x=250,y=500,delta=0,text=text),**changes)


@unittest.skipIf(sys.platform=='win32','Mac-only custom input')
class CustomInput(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        v=self.v=test_visual_loop.Visual()
        v.setUp()
        self.s,self.d,self.q=v.s,v.d,v.d.q
        self.d.input_allowed.return_value=True
        self.q.CGEventCreateKeyboardEvent.side_effect=lambda _,code,down:(code,down)
        self.secure=self.enterContext(patch('visual_entry.secure_input',return_value=False))

    async def send(self,text='cube',x=250,y=500,app='Screen'):
        return await self.v.step('visual_type',app,x=x,y=y,text=text)

    async def test_first_click_then_explicit_focused_entry(self):
        await self.v.step('observe')
        self.assertEqual(await self.v.step('click',x=250,y=500),'delivered')
        self.v.posts.clear()
        self.assertEqual(await self.send(),'delivered')
        self.assertEqual(self.v.posts,[(CODES[c],down) for c in 'cube' for down in (True,False)])
        self.d.execute.assert_not_called()
        self.assertEqual(self.s.screen.get.call_count,5)
        self.assertNotIn('cube',str(self.s.record.call_args_list))

    async def test_zoomed_control(self):
        await self.v.step('magnify',x=250,y=500)
        self.assertEqual(await self.send('Aé🙂',x=500,app='Detail'),'delivered')
        self.assertEqual(self.q.CGEventKeyboardSetUnicodeString.call_args.args[1:],(2,'🙂'))
        self.assertEqual(len(self.v.posts),6)
        self.assertEqual(await self.send(),'blocked')

    async def test_no_blind_or_covered_input(self):
        self.assertEqual(await self.send(),'blocked')
        await self.v.step('observe')
        self.assertEqual(await self.send(x=750),'blocked')
        self.v.sim.rows={77:(-990,5,950,700),**self.v.sim.rows}
        self.v.sim.apps[77]=self.d.own_pid
        self.assertEqual(await self.send(),'blocked')
        self.assertFalse(self.v.posts)

    async def test_no_changed_pixels_or_window(self):
        await self.v.step('observe')
        self.v.image.paste('black',(400,300,600,500))
        self.assertEqual(await self.send(),'blocked')
        self.d.foreground.return_value=(101,self.v.sim.owner[101])
        self.assertEqual(await self.send(x=750),'blocked')
        self.assertFalse(self.v.posts)

    async def test_secure_or_native_focus_refused(self):
        await self.v.step('observe')
        self.secure.return_value=True
        self.assertEqual(await self.send(),'blocked')
        self.secure.return_value=False
        for role,sub in [('AXWindow','AXSecureTextField'),('AXTextField',''),('AXButton','')]:
            with patch('mac_actions.ax_context',return_value=(role,sub,'')):
                self.assertEqual(await self.send(),'blocked')
        self.assertFalse(self.v.posts)

    async def test_focus_loss_stops_after_matching_release(self):
        await self.v.step('observe')
        def move(_,evt):
            self.v.posts.append(evt)
            self.d.foreground.return_value=(101,self.v.sim.owner[101])
        self.q.CGEventPost.side_effect=move
        self.assertEqual(await self.send(),'blocked')
        self.assertEqual(self.v.posts,[(CODES['c'],True),(CODES['c'],False)])

    async def test_no_lost_permissions_or_stale_generation(self):
        await self.v.step('observe')
        self.d.input_allowed.return_value=False
        self.assertEqual(await self.send(),'blocked')
        self.d.input_allowed.return_value=True
        self.s.delegated()
        self.assertEqual(await self.send(),'blocked')
        self.assertFalse(self.v.posts)

    async def test_interruption_releases_last_key(self):
        await self.v.step('observe')
        def cancel(_,evt):
            self.v.posts.append(evt)
            self.s.cancel.set()
        self.q.CGEventPost.side_effect=cancel
        self.v.enqueue('visual_type',text='cube',x=250,y=500)
        import asyncio
        await asyncio.gather(*list(self.v.c.work))
        self.assertEqual(self.v.posts,[(CODES['c'],True),(CODES['c'],False)])

    async def test_middle_click(self):
        await self.v.step('observe')
        self.assertEqual(await self.v.step('middle_click',x=250,y=500),'delivered')
        self.assertEqual([x[0] for x in self.v.posts][1:],[self.q.kCGEventOtherMouseDown,self.q.kCGEventOtherMouseUp])

    def test_bounded_line_and_separate_return(self):
        step=entry('x'*2394)
        self.assertEqual(action_sequence.parse(dict(actions=[step])),step)
        self.assertEqual(len(validate(entry('x'*4096,kind='type',app='Frontmost',x=0,y=0)).text),4096)
        for invalid in [entry('a\nb'),entry('x'*4097),entry(''),entry('a\rb'),entry(app='Frontmost'),
                        entry(x=1001),entry(y=True),entry(delta=1)]:
            with self.assertRaises(ValueError):validate(invalid)
        enter=entry('enter',kind='key',app='Frontmost',x=0,y=0)
        for plan in [[step,enter],[enter,step]]:
            with self.assertRaises(ValueError):action_sequence.parse(dict(actions=plan))
        backend=config(True)['delegation']['responses']
        self.assertIn('visual_type',backend['instructions'])
        self.assertIn('visual_type',backend['tools'][0]['parameters']['properties']['actions']['items']['properties']['kind']['enum'])

    def test_shortcuts(self):
        for key in ['f3','shift+f4','ctrl+f20','numpad7','numpadplus','cmd+semicolon','grave','option+quote']:
            self.assertEqual(validate(entry(key,kind='key',app='Frontmost',x=0,y=0)).key,key)
        for alias in ('numpadperiod','numpaddot','numpad.'):
            step=entry('ctrl+'+alias,kind='key',app='Frontmost',x=0,y=0)
            self.assertEqual(validate(step).key,'ctrl+numpaddecimal')
        with self.assertRaises(ValueError):validate(entry('f21',kind='key',x=0,y=0))
        self.assertEqual(key_pair(self.q,':')[0][0],CODES['semicolon'])
        self.assertEqual(key_pair(self.q,'"')[0][0],CODES['quote'])

    def test_modified_mouse_gestures(self):
        args=dict(source='@1',destination='@1',x=100,y=200,end_x=400,end_y=450)
        for button in ['middle','right']:
            self.assertEqual(drag_args(dict(args,button=button,modifier='shift'))['button'],button)
        for change in [dict(button='middle'),dict(button='extra',modifier='shift'),dict(button='left',modifier='bad')]:
            with self.assertRaises(ValueError):drag_args(dict(args,**change))
        self.q.CGEventSourceButtonState.return_value=False
        with patch('drag_control.time.sleep'):
            result=send_drag(self.q,[(20,30),(50,90)],lambda:True,lambda:True,lambda:True,'middle','shift')
        self.assertIn('Delivered',result)
        self.assertEqual(self.v.posts[-1][0],self.q.kCGEventOtherMouseUp)
        self.assertIn(self.q.kCGEventOtherMouseDragged,[p[0] for p in self.v.posts])
        self.assertEqual(self.q.CGEventSetFlags.call_args.args[-1],self.q.kCGEventFlagMaskShift)

    def test_offline_preflight_excludes_indicator_and_intercepts_keys(self):
        import tempfile
        from pathlib import Path
        import app_check
        from live_desktop import DesktopSource
        driver=self.d
        driver.permissions.return_value=(True,True)
        driver.running.runningApplicationWithProcessIdentifier_.side_effect=None
        driver.running.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value='test.canvas'
        def prepare(source):
            indicator.assert_called_once()
            source.visual=True
            source.screen=self.s.screen
        with (tempfile.TemporaryDirectory() as folder,
              patch('app_check.entry_indicator') as indicator,
              patch('app_check.MacDesktop',return_value=driver),
              patch('app_check.tempfile.mkdtemp',return_value=folder),
              patch.object(DesktopSource,'prepare_desktop',prepare)):
            app_check.check_entry('test.canvas','500','500')
            result=(Path(folder)/'results.txt').read_text()
            self.assertIn('Passed. 8 simulated events',result)
            self.assertFalse(self.v.posts)
            indicator.return_value.orderOut_.assert_called_once_with(None)
