"""Structural fixtures only. No inbox or account data."""
import unittest
import test_accessible_controls

class Header(unittest.TestCase):
    def setUp(self):
        self.web=w=test_accessible_controls.Web()
        w.setUp()
        self.d=w.c.d
        w.entry('address','AXTextField','smart search field',-620,40)
        self.tree={
            ('win',21):('AXWindow',['split','chrome']),
            'split':('AXSplitGroup',['tabs']),
            'tabs':('AXTabGroup',['scroll']),
            'scroll':('AXScrollArea',['web']),
            'web':('AXWebArea',['heading','archive']),
            'heading':('AXHeading',['group']),
            'group':('AXGroup',['searchGroup']),
            'searchGroup':('AXGroup',['title','search']),
            'title':('AXHeading',['text']),
            'text':('AXStaticText',[]),
            'chrome':('AXToolbar',['address'])
        }
        self.extra={}
        def get(el,key,out):
            if (el,key) in self.extra:return 0,self.extra[el,key]
            if el in self.tree:
                role,kids=self.tree[el]
                if key=='AXRole':return 0,role
                if key=='AXChildren':return 0,kids
                if el!=('win',21):return 0,None
            return w.attr(el,key,out)
        self.d.ax.AXUIElementCopyAttributeValue.side_effect=get
        def action(a,*_):
            if a.kind=='type':w.nodes['search']['AXValue']=a.text
        self.d.execute.side_effect=action
    def query(self):
        return self.web.step('search_field','older_than:1y','Find mail older than 12 months')
    def test_header(self):
        self.assertIn('Search mail',self.web.step('inspect_controls','Search mail'))
        self.assertIn('Delivered search',self.query())
        self.assertEqual(self.web.ops,['search'])
        self.assertEqual([a.args[0].key or a.args[0].kind for a in self.d.execute.call_args_list],['cmd+a','type','enter'])
    def test_tab_list_is_not_page(self):
        self.extra['tabs','AXVisibleChildren']=['tab']
        self.tree['tab']=('AXRadioButton',[])
        self.assertIn('Delivered search',self.query())
    def test_opaque_heading(self):
        self.extra['heading','AXHidden']=True
        self.query()
        self.assertEqual(self.web.ops,[])
    def test_address_only(self):
        self.tree['web']=('AXWebArea',[])
        self.query()
        self.assertFalse(self.web.ops)
    def test_only_visible_field(self):
        self.d.ax.AXUIElementCopyElementAtPosition.side_effect=lambda *_:(0,'archive')
        self.query()
        self.assertFalse(self.web.ops)
    def test_other_header_control(self):
        self.tree['group']=('AXGroup',['select'])
        self.assertIn('Select all results',self.web.step('inspect_controls','Select'))
