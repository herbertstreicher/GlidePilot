from unittest.mock import patch
import unittest,threading
import test_goals
from desktop import MacDesktop

import natural

class Focus(unittest.TestCase):
    def setUp(self):
        c=self.c=test_goals.Goals()
        c.setUp()
        self.focus=22
        def get(el,k,out):
            if k=='AXFocusedWindow':return (0,('win',self.focus)) if self.focus else (1,None)
            return c.attr(el,k,out)
        c.ax.AXUIElementCopyAttributeValue.side_effect=get
        c.d.front_window.side_effect=lambda pid:MacDesktop.front_window(c.d,pid)
        c.index.scan()
    def test_other_screen(self):
        self.c.rows[22]=(-900,100,500,500)
        self.assertEqual(self.c.d.front_window(100)[0],22)
    def test_no_ax(self):
        self.focus=None
        self.assertEqual(self.c.d.front_window(100)[0],21)
    def test_same_frame(self):
        self.c.rows[22]=self.c.rows[21]
        with self.assertRaises(RuntimeError):self.c.d.front_window(100)
    def test_active(self):
        self.assertIn('Verified',self.c.execute(self.c.args('focus_window','@2')))
        self.assertFalse(self.c.operations)
    @patch('window_index.time.sleep')
    def test_raise_without_key_focus(self,_):
        def change(el,k,v):
            self.assertEqual((el,k,v),(('app',100),'AXFocusedWindow',('win',21)))
            self.focus=21
            return 0
        self.c.ax.AXUIElementSetAttributeValue.side_effect=change
        self.assertIn('Verified',self.c.execute(self.c.args('focus_window','@1')))
        self.assertEqual(self.c.operations,[(('win',21),'AXRaise')])
    @patch('window_index.time.sleep')
    def test_never_infers_focus_from_raise(self,_):
        self.assertIn('Focus changed',self.c.execute(self.c.args('focus_window','@1')))
        self.c.d.execute.assert_not_called()
