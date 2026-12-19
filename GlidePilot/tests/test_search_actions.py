import unittest,time,asyncio,threading
from unittest.mock import Mock
import test_workspace_control,test_accessible_controls
from mac_actions import key_name
from accessible_controls import feedback

class Search(unittest.TestCase):
    def setUp(self):
        self.w=w=test_accessible_controls.Web()
        w.setUp()
        self.d=w.c.d
        self.s=w.s
        self.q='in:inbox category:promotions older_than:90d'
        self.d.execute.side_effect=self.action
    def action(self,a,*_):
        if a.kind=='type':self.w.nodes['search']['AXValue']=a.text
    def steps(self):
        return [a.args[0].key or a.args[0].kind for a in self.d.execute.call_args_list]
    def test_lookup(self):
        self.assertIn('Delivered search',self.w.step('search_field',self.q))
        self.assertEqual(self.steps(),['cmd+a','type','enter'])
    def test_bad_echo(self):
        self.d.execute.side_effect=None
        self.assertIn('Could not verify',self.w.step('search_field',self.q))
        self.assertNotIn('enter',self.steps())
    def test_lost_focus(self):
        def shift(*_):self.w.nodes['search']['AXFocused']=False
        self.d.execute.side_effect=shift
        self.w.step('search_field',self.q)
        self.assertEqual(self.steps(),['cmd+a'])
    def test_no_url(self):
        self.w.nodes['search']['AXDescription']='Search or enter website name'
        self.w.step('search_field',self.q)
        self.assertFalse(self.steps())
    def test_multiple(self):
        self.w.entry('another','AXSearchField','Search here',-500,80)
        self.w.step('search_field',self.q)
        self.assertFalse(self.steps())
    def test_gmail_browser_field(self):
        self.w.entry('address','AXTextField','Search or enter website name',-500,80)
        self.w.step('search_field',self.q)
        self.assertEqual(self.steps(),['cmd+a','type','enter'])
    def test_control_characters(self):
        self.w.step('search_field','test\nmore')
        self.assertFalse(self.steps())
    def test_context(self):
        self.w.nodes['search']['AXValue']='do not disclose'
        result=feedback(self.s,time.monotonic()+5,self.s.generation)
        self.assertIn('Search mail',result)
        self.assertNotIn('do not disclose',result)
        self.assertNotIn('Private',result)
    def test_stale(self):
        self.assertFalse(feedback(self.s,time.monotonic()+5,self.s.generation+1))
    def test_controls_after_many_rows(self):
        base=self.w.attr
        def extensions(el,key,out):
            if el=='web' and key=='AXChildren':return 0,['row'+str(i) for i in range(150)]+['search']
            if isinstance(el,str) and el.startswith('row'):
                return 0,{'AXRole':'AXRow','AXChildren':list('abcdefg')}.get(key)
            return base(el,key,out)
        self.d.ax.AXUIElementCopyAttributeValue.side_effect=extensions
        self.assertIn('Search mail',self.w.step('inspect_controls','Search'))
    def test_aliases(self):
        for name,target in [('Command-A','cmd+a'),('⌘F','cmd+f'),('Return','enter'),('↩','enter')]:
            self.assertEqual(key_name(name),target)
