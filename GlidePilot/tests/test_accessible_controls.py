import time,threading,asyncio,unittest,json
from unittest.mock import Mock,patch
from types import SimpleNamespace as NS
import test_goals,test_workspace_control

from display_map import DesktopMap
from mac_actions import validate
from accessible_controls import read
import natural

class Web(unittest.TestCase):
    goal='Find promotions older than 90 days and archive them'
    def setUp(self):
        self.c=c=test_goals.Goals()
        c.setUp()
        self.s=c.s
        self.s.did=DesktopMap(c.d.displays())
        c.owner[100]='Safari'
        c.d.foreground.return_value=(100,'Safari')
        c.rows={21:(-970,10,950,650)}
        self.ref=next(iter(c.index.scan()))
        self.ax=c.d.ax
        self.ax.AXUIElementGetPid.side_effect=lambda el,out:(0,100)
        self.ax.AXUIElementCopyAttributeValue.side_effect=self.attr
        self.ax.AXUIElementCopyElementAtPosition.side_effect=self.at
        self.ax.AXUIElementPerformAction.side_effect=self.press
        self.ax.AXUIElementSetAttributeValue.side_effect=self.focus
        self.ops=[]
        self.nodes={}
        self.entry('search','AXTextField','Search mail',-890,100)
        self.entry('select','AXCheckBox','Select all results',-890,210)
        self.nodes['select']['AXValue']=0
        self.entry('archive','AXButton','Archive',-500,210)
        self.entry('secure','AXTextField','Private',-890,345)
        self.nodes['secure']['AXSubrole']='AXSecureTextField'
        self.attrs=[]
    def entry(self,k,role,name,x,y):
        self.nodes[k]=dict(AXDescription=name,AXRole=role,AXPosition=NS(x=x,y=y),AXSize=NS(width=140,height=29))
    def at(self,sys,x,y,out):
        for k,val in self.nodes.items():
            p=val['AXPosition']
            if p.x<x<p.x+140 and p.y<y<p.y+29:return 0,k
        return 1,None
    def attr(self,el,key,out):
        self.attrs.append((el,key))
        if el==('win',21) and key=='AXChildren':return 0,['web']
        if el=='web':return 0,dict(AXRole='AXWebArea',AXChildren=list(self.nodes)).get(key)
        if type(el)==tuple:return self.c.attr(el,key,out)
        return 0,self.nodes.get(el,{}).get(key)
    def press(self,el,action):
        self.ops.append(el)
        if el=='select':self.nodes[el]['AXValue']=1
        return 0
    def focus(self,el,k,v):
        self.nodes[el][k]=v
        self.ops.append(el)
        return 0
    def step(self,kind,text,goal=None):
        return self.c.execute(self.c.args(kind,self.ref,text),goal or self.goal)
    def test_workflow(self):
        self.assertIn('Search mail',self.step('inspect_controls','Search'))
        self.assertIn('focused',self.step('activate_control','Search mail'))
        self.assertIn('unchecked',self.step('inspect_controls','Select'))
        self.assertIn('checked',self.step('activate_control','Select all results'))
        self.assertIn('Delivered',self.step('activate_control','Archive'))
        self.assertEqual(self.ops,['search','select','archive'])
        self.c.d.execute.assert_not_called()
    def test_any_label(self):
        self.entry('save','AXButton','Zoom to selection',-640,430)
        self.assertIn('Delivered',self.step('activate_control','Zoom to selection','Zoom in please'))
        self.assertEqual(self.ops,['save'])
    def test_secret_and_value(self):
        output=self.step('inspect_controls','')
        self.assertNotIn('Private',output)
        self.assertNotIn(('search','AXValue'),self.attrs)
        self.assertNotIn(('secure','AXValue'),self.attrs)
    def test_hidden(self):
        self.nodes['archive']['AXHidden']=True
        self.step('activate_control','Archive')
        self.assertFalse(self.ops)
    def test_disabled(self):
        self.nodes['archive']['AXEnabled']=False
        self.step('activate_control','Archive')
        self.assertFalse(self.ops)
    def test_ambiguous(self):
        self.entry('second','AXButton','Archive',-510,420)
        self.step('activate_control','Archive')
        self.assertFalse(self.ops)
    def test_moved(self):
        self.c.d.guard_input.side_effect=lambda *a:self.nodes['archive'].update(AXDescription='Delete')
        self.step('activate_control','Archive')
        self.assertFalse(self.ops)
    def test_focus_lost(self):
        self.c.d.guard_input.side_effect=lambda *a:setattr(self.c.d.foreground,'return_value',(33,'Mail'))
        self.step('activate_control','Archive')
        self.assertFalse(self.ops)
    def test_obscured(self):
        self.ax.AXUIElementCopyElementAtPosition.side_effect=lambda *a:(0,'search')
        self.step('activate_control','Archive')
        self.assertFalse(self.ops)
    def test_control_without_any_transcript(self):
        self.assertIn('Delivered',self.step('activate_control','Archive'))
        self.assertEqual(self.ops,['archive'])
    def test_unverified_prefix(self):
        self.step('activate_control','Arch')
        self.assertFalse(self.ops)
    def test_cancel(self):
        self.c.d.guard_input.side_effect=lambda *a:self.s.stop.set()
        self.step('activate_control','Archive')
        self.assertFalse(self.ops)
    def test_keyboard(self):
        for old,new in [('Return','enter'),('command + return','cmd+enter'),('esc','escape')]:
            self.assertEqual(validate(self.c.args('key',self.ref,old)).key,new)
