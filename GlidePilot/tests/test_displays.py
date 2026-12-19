import unittest
from dataclasses import replace
from unittest.mock import Mock
from PIL import Image, ImageDraw
from desktop import MacDesktop, Frame, contains, display_for_rect, diff, matching_patch
from core import Action, action_position

EXT=(3,False,(0,0,3008,1692))
INT=(1,True,(-1710,0,1710,1112))
LAYOUT=(EXT,INT)
BOX=(120,60,800,600)
CLICK=Action('click','Select field','routine',x=500,y=500)

def window(number,owner,layer,box):
    return dict(kCGWindowNumber=number,kCGWindowOwnerPID=owner,kCGWindowLayer=layer,
                kCGWindowBounds=dict(zip(('X','Y','Width','Height'),box)))

class Screens(unittest.TestCase):
    def setUp(self):
        self.d=MacDesktop.__new__(MacDesktop)
        self.d.displays=Mock(return_value=LAYOUT)
        self.d.running=Mock()
        self.d.running.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value='com.apple.dock'
        self.d._hit_target=Mock(return_value=True)
        self.d._visible_patch=Mock(return_value=False)
        self.frame=Frame(b'',(1600,1200),BOX,10,'Test',44,BOX,EXT,LAYOUT)
        self.dock=window(77,11,20,EXT[2])
        self.app=window(44,10,0,BOX)
        self.d.windows=Mock(return_value=[self.dock,self.app])

    def test_negative_display(self):
        box=(-1510,140,900,400)
        self.assertEqual(display_for_rect(LAYOUT,box),INT)
        self.assertEqual(action_position(CLICK,box),(-1060,340))

    def test_edges_and_gap(self):
        self.assertFalse(contains(INT[2],(0,50)))
        self.assertTrue(contains(EXT[2],(0,50)))
        self.assertIsNone(display_for_rect(LAYOUT,(-1010,1200,720,240)))

    def test_spanning(self):
        self.assertEqual(display_for_rect(LAYOUT,(-490,30,600,460)),INT)
        self.assertEqual(display_for_rect(LAYOUT,(-90,30,600,460)),EXT)

    def test_window_change(self):
        for alt in [replace(self.frame,window_id=56),replace(self.frame,layout=(EXT,)),
                    replace(self.frame,window_bounds=(-100,80,700,600))]:
            self.assertFalse(diff(self.frame,alt,CLICK))
            with self.assertRaises(RuntimeError): self.d.guard_input(alt,(420,360))

    def test_dock_hit(self):
        self.d.guard_input(self.frame,(420,360))
        self.d._hit_target.assert_called_once_with(10,(420,360))
        self.d._visible_patch.assert_not_called()

    def test_dock_unverified(self):
        self.d._hit_target.return_value=False
        with self.assertRaises(RuntimeError): self.d.guard_input(self.frame,(420,360))

    def test_real_obstruction(self):
        self.d.windows.return_value.insert(1,window(87,12,10,BOX))
        with self.assertRaises(RuntimeError): self.d.guard_input(self.frame,(420,360))

    def test_other_fullscreen_layer(self):
        self.d.running.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value='example.unknown'
        with self.assertRaises(RuntimeError): self.d.guard_input(self.frame,(420,360))

    def test_one_small_dock_panel(self):
        self.d.windows.return_value=[window(33,11,20,(330,300,200,200)),self.app]
        with self.assertRaises(RuntimeError): self.d.guard_input(self.frame,(420,360))

    def test_pixels(self):
        image=Image.new('RGB',(96,96),'white')
        self.assertFalse(matching_patch(image,image))
        ImageDraw.Draw(image).line((0,0,95,95),fill='black',width=6)
        self.assertTrue(matching_patch(image,image))
        self.assertFalse(matching_patch(Image.new('RGB',(96,96),'blue'),image))
