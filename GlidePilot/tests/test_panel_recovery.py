import unittest

from panel_recovery import placement


class PanelRecovery(unittest.TestCase):
    screens=[(3,(0,90,3008,1572)),(1,(-1710,580,1710,1074.5))]

    def test_stays_on_left_display(self):
        self.assertEqual(placement((-1550,620,380,600),self.screens),(1,(-1550,620)))

    def test_crossing_seam_and_dock(self):
        self.assertEqual(placement((-325,500,380,600),self.screens),(1,(-380,580)))
        self.assertEqual(placement((20,0,380,600),self.screens),(3,(20,90)))

    def test_removed_screen(self):
        self.assertEqual(placement((-1200,650,380,600),self.screens[:1]),(3,(2604,1038)))

    def test_review_prefers_spare_screen(self):
        self.assertEqual(placement((100,500,380,600),self.screens,3),(1,(-404,1030.5)))
        self.assertEqual(placement((100,500,380,600),self.screens[:1],3),(3,(100,500)))

    def test_above_primary_and_small_monitor(self):
        screens=self.screens+[(5,(0,1720,1280,800)),(6,(0,-500,480,480))]
        self.assertEqual(placement((600,2000,380,600),screens),(5,(600,1920)))
        self.assertEqual(placement((0,-480,380,600),screens)[0],3)
