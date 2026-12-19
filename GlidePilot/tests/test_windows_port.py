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
from winpilot.protocol import configure, crop_box, local_path, validate_name, utf16_units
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

    def test_literal_preferences(self):
        driver=Mock(platform='windows')
        s=DesktopSource(driver,None,None,True,Mock(),threading.Event())
        s.custom_instructions='My folder is named Finder and Dock'
        session=s.session()
        self.assertIn(s.custom_instructions,session['instructions'])
        self.assertIn(s.custom_instructions,session['delegation']['responses']['instructions'])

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
