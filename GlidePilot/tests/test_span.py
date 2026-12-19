import unittest
from app_check import adjacent,placement,span_info
from desktop import contains

LEFT=(1,True,(-1710,0,1710,1112))
RIGHT=(3,False,(0,0,3008,1692))
PAIR=(LEFT,RIGHT)


class SpanTests(unittest.TestCase):
    def test_no_shared_edge(self):
        with self.assertRaises(RuntimeError): adjacent([LEFT])
        with self.assertRaises(RuntimeError): adjacent([LEFT,(4,False,(0,1030,1600,900))])

    def test_order(self):
        self.assertEqual(adjacent([RIGHT,LEFT]),PAIR)

    def test_nonzero_boundary(self):
        pair=((1,False,(0,0,1440,900)),(2,True,(1440,0,1710,1112)))
        self.assertEqual(span_info(pair,(1200,100,700,520)),(240,460))

    def test_safari(self):
        x,y=placement(PAIR,1710,1074,True)
        self.assertEqual(span_info(PAIR,(x,y,1710,1074)),(770,940))
        self.assertTrue(contains(RIGHT[2],(x+855,y+565)))
        self.assertTrue(contains(LEFT[2],(x+678,y+652)))

    def test_textedit(self):
        x,y=placement(PAIR,727,545,False)
        self.assertEqual(span_info(PAIR,(x,y,727,545)),(184,543))

    def test_not_spanning(self):
        for x in [-720,0,380]:
            with self.assertRaises(RuntimeError): span_info(PAIR,(x,50,720,500))


class HiddenClickTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import Mock
        from desktop import Frame, MacDesktop
        self.d=MacDesktop.__new__(MacDesktop)
        self.d.separate_spaces=True
        self.d.foreground=Mock(return_value=(100,'Test'))
        self.d.own_pid=105
        self.d.q=Mock()
        self.d.input_allowed=Mock(return_value=True)
        self.d.displays=Mock(return_value=PAIR)
        self.d.front_window=Mock(return_value=(17,(-770,38,1710,1074)))
        self.d._visible_patch=Mock(return_value=False)
        self.frame=Frame(b'',(1320,818),(-245,396,660,409),100,'Test',17,(-770,38,1710,1074),RIGHT,PAIR)

    def test_no_event_delivery(self):
        from core import Action
        from desktop import ClippedWindow
        from threading import Event
        for kind in ('click','point','scroll','double_click','right_click','type','key'):
            with self.subTest(kind=kind):
                action=Action(kind,'Test','routine',x=232,y=718) if kind not in ('type','key') else Action(kind,'Test','routine')
                with self.assertRaises(ClippedWindow):
                    self.d.execute(action,self.frame,Event())
        self.d.q.CGEventPost.assert_not_called()
        self.d.q.CGEventPostToPid.assert_not_called()
        self.d.q.CGEventCreateMouseEvent.assert_not_called()

    def test_no_capture_of_clipped_content(self):
        from desktop import ClippedWindow
        from unittest.mock import patch
        from threading import Event
        with patch('desktop.subprocess.run') as grab:
            with self.assertRaises(ClippedWindow):
                self.d.capture(1500,Event())
            grab.assert_not_called()

    def test_hidden_patch_fails_even_without_spaces(self):
        from desktop import ClippedWindow
        self.d.separate_spaces=False
        with self.assertRaises(ClippedWindow):
            self.d.guard_input(self.frame,(-92,690))
        self.d._visible_patch.assert_called_once()
