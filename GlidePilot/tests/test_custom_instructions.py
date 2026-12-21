import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import custom_instructions as prefs
from live_desktop import DesktopSource, config, VISUAL_ACTION_MODEL


class InstructionsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'app'/'custom.txt'
        p = patch.object(prefs,'PREFERENCES',self.path)
        p.start()
        self.addCleanup(p.stop)
        self.sample = 'My friend is Alex.\nUse the café playlist. 🎼'

    def test_persist_and_clear(self):
        self.assertEqual(prefs.load(),'')
        prefs.save(self.sample)
        self.assertEqual(prefs.load(),self.sample)
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777,0o700)
        prefs.save('  ')
        self.assertFalse(self.path.exists())

    def test_write_failure_preserves_old_file(self):
        prefs.save(self.sample)
        with patch('custom_instructions.os.replace',side_effect=OSError):
            with self.assertRaises(OSError):
                prefs.save('new text')
        self.assertEqual(prefs.load(),self.sample)
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])

    def test_length(self):
        prefs.save('a'*prefs.MAX_CHARS)
        with self.assertRaises(ValueError):
            prefs.save('b'*(prefs.MAX_CHARS+1))
        self.assertEqual(prefs.load(),'a'*prefs.MAX_CHARS)

    def test_no_follow(self):
        prefs.save(self.sample)
        target = self.path.with_suffix('.old')
        self.path.rename(target)
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            prefs.load()
        prefs.save('new text')
        self.assertEqual(target.read_text(),self.sample)

    def test_defaults_never_load_user_data(self):
        prefs.save(self.sample)
        for enabled in (True,False):
            self.assertNotIn(self.sample,json.dumps(config(enabled)))
            self.assertNotIn('My friend',str(config(enabled)))
            self.assertEqual(config(enabled),config(enabled,custom_instructions='   '))

    def test_automatic_delegation(self):
        with patch('live_desktop.Mic'):
            source=DesktopSource(None,None,None,True,lambda *_:None,None)
        source.custom_instructions=self.sample
        for model in (None,VISUAL_ACTION_MODEL):
            source.action_model=model
            session=source.session()
            self.assertEqual(session['instructions'].count(self.sample),1)
            operator=session['delegation']['responses']
            self.assertEqual(operator['instructions'].count(self.sample),1)
            self.assertTrue(operator['tools'])

    def test_view_only_preserves_mode(self):
        session=config(False,custom_instructions=self.sample)
        self.assertIn(self.sample,session['instructions'])
        self.assertIn('View only',session['instructions'])
        self.assertNotIn('responses',session['delegation'])
