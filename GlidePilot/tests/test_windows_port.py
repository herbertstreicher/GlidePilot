"""Pure platform contract checks and additional native tests on the Windows runner."""
import json
import os
from pathlib import Path, PureWindowsPath
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from live_desktop import DesktopSource, config
from winpilot.protocol import panel_masks, configure, crop_box, local_path, validate_name, utf16_units
from display_map import DesktopMap
from file_service import Item
import custom_instructions


class Contract(unittest.TestCase):
    def test_tool_schemas_are_isolated(self):
        session=configure(config(True))
        options=session['delegation']['responses']
        self.assertEqual({t['name'] for t in options['tools']},
                         {'windows_control','windows_files','windows_drag','windows_keyboard'})
        self.assertNotIn('cmd+',json.dumps(options))
        self.assertIn('mac_control',str(config(True)))
        self.assertNotIn('responses',configure(config(False))['delegation'])

    def test_view_only_names_the_windows_control(self):
        session=configure(config(False))
        self.assertIn('Control my PC',session['instructions'])
        self.assertNotIn('Control my Mac',session['instructions'])
        self.assertNotIn('responses',session['delegation'])

    def test_literal_preferences(self):
        driver=Mock(platform='windows')
        s=DesktopSource(driver,None,None,True,Mock(),threading.Event())
        s.custom_instructions='My folder is named Finder and Dock. Keep the title Control my Mac'
        session=s.session()
        self.assertIn(s.custom_instructions,session['instructions'])
        self.assertIn(s.custom_instructions,session['delegation']['responses']['instructions'])

    def test_foreground_pixels_remain_visible_over_panel(self):
        # Back windows never unmask the panel. Layered windows lack an opaque client area.
        rows=[(1,10,0,(-40,0,70,60)),(2,13,0,(-40,0,70,60)),(3,11,0,(-50,0,80,80)),
              (4,12,0,(-100,0,100,100))]
        masks=list(panel_masks(rows,3,lambda h: (-40,15,30,60) if h==10 else None))
        self.assertEqual(sum((r-l)*(b-t) for l,t,r,b in masks),80*80-70*45)
        for x in range(-50,30):
            for y in range(80):
                masked=any(l<=x<r and t<=y<b for l,t,r,b in masks)
                self.assertEqual(masked,x< -40 or y<15 or y>=60)

    def test_control_references_are_scoped_to_the_returned_view(self):
        from winpilot.targets import resolve
        from action_sequence import parse
        view=Mock(targets=(Mock(ref='C1_2',x=789,y=241),))
        click=dict(kind='click',text='C1_2',app='Screen',x=0,y=0,delta=0)
        entry=dict(kind='type',text='C1_2',app='Frontmost',x=0,y=0,delta=0)
        raw=dict(actions=[click,entry])
        plan=parse(resolve(raw,view))
        self.assertEqual(plan['groups'][0][0],dict(click,x=789,y=241))
        self.assertEqual(plan['groups'][1][0]['steps'][0]['text'],'C1_2')
        self.assertEqual(click['x'],0)
        for invalid in (None,Mock(targets=())):
            with self.assertRaises(ValueError):resolve(raw,invalid)
        with self.assertRaises(ValueError):resolve(dict(actions=[dict(click,x=55)]),view)

    def test_transient_document_hit_and_replaced_control(self):
        from winpilot.targets import Target, unchanged
        fixture=Target('C1_1',5,42,(5,(11,)),'button','Draft',(0,0,70,20),10,10,False)
        native=Mock()
        native.at.return_value=native.gui.GetForegroundWindow.return_value=42
        native.pid.return_value=5
        with patch.dict(sys.modules,{'winpilot.native':native}),patch('winpilot.targets.match_at') as hit:
            hit.side_effect=[None,fixture.identity]
            self.assertTrue(unchanged(fixture,(10,10)))
            hit.side_effect=[(5,(12,)),fixture.identity]
            self.assertFalse(unchanged(fixture,(10,10)))
            native.at.return_value=44
            self.assertFalse(unchanged(fixture,(10,10)))
            self.assertEqual(hit.call_count,3)

    def test_coordinate_click_still_available(self):
        from winpilot.targets import resolve
        raw=dict(actions=[dict(kind='click',app='Detail',text='',x=256,y=511,delta=0)])
        self.assertEqual(resolve(raw,None),raw)
        settings=configure(config(True))['delegation']['responses']
        self.assertIn('control IDs',settings['instructions'])
        self.assertNotIn('For named controls prefer',settings['instructions'])
        self.assertIn('C2_3',str(settings['tools'][0]))
        self.assertNotIn('C2_3',str(config(True)))

    def test_paths(self):
        home=PureWindowsPath('C:/Users/Example')
        self.assertEqual(local_path(r'~\Notes\🪁.txt',home,{}),home/'Notes/🪁.txt')
        self.assertEqual(local_path('D:/abc',home,{}),PureWindowsPath('D:/abc'))
        self.assertEqual(local_path('Downloads/note',home,{'downloads':home/'local'}),home/'local/note')
        for bad in ('//server/share','C:/file:stream','Downloads/../bad','~/C:/bad','C:relative','D:/COM1.txt'):
            with self.assertRaises(ValueError):local_path(bad,home,{'downloads':home/'local'})

    def test_basename(self):
        for bad in ('../b',r'..\b','e:','file.','file ','aux','CON.txt','a*','a?','file:stream'):
            with self.assertRaises(ValueError):validate_name(bad)

    def test_unicode(self):
        self.assertEqual(utf16_units('Aé🚀'),[65,233,0xd83d,0xde80])

    def test_negative_origin(self):
        layout=DesktopMap([(2,False,(-1920,0,1920,1080)),(1,True,(0,0,1920,1080))])
        self.assertEqual(crop_box(layout.bounds[2:],(500,0,500,1000)),(1920,0,3840,1080))


@unittest.skipUnless(sys.platform=='win32','requires Windows')
class Native(unittest.TestCase):
    def test_dispatch(self):
        import host,win32api,sounddevice,sherpa_onnx
        from winpilot import input,access,settings
        from winpilot.controls import WindowsControls
        from mac_actions import validate
        import ctypes
        self.assertEqual(ctypes.sizeof(input.Input),40)
        self.assertTrue(host.WINDOWS)
        d=host.driver()
        source=DesktopSource(d,DesktopMap(d.displays()),None,True,Mock(),threading.Event())
        self.assertIsInstance(source.controls,WindowsControls)
        self.assertTrue(source.controls.run(dict(kind='observe',app='Frontmost',text='',x=0,y=0,delta=0),threading.Event(),float('inf')).startswith('Observed'))
        self.assertEqual(validate(dict(kind='key',text='win+e',app='Frontmost',x=0,y=0,delta=0)).key,'win+e')
        self.assertTrue(access.client().GetRootControl())
        self.assertTrue(settings.TARGET)

    def test_local_data(self):
        import diagnostics
        from file_service import FileService
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            with patch.object(custom_instructions,'PREFERENCES',home/'prefs.txt'):
                custom_instructions.save('One')
                custom_instructions.save('Two')
                self.assertEqual(custom_instructions.load(),'Two')
                custom_instructions.save('')
            service=FileService(Mock(),home)
            p=home/'a.txt'
            p.write_text('example')
            item=service.record(Item.capture(p))
            for op in ('copy','rename','move'):
                result=service.action(dict(operation=op,source=item['ref'],destination=str(home),name=op+'.txt'),lambda:True)
                self.assertTrue(result.startswith('Verified'))
                item=json.loads(result[result.index('{'):])
            log=diagnostics.Journal('app',directory=home/'Logs')
            log('log.end',state='finished')
            self.assertFalse(log.failed)
            self.assertIn('log.end',log.path.read_text())
