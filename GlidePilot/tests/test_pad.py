import unittest,sys
from core import Action

@unittest.skipUnless(sys.platform=='darwin','macOS test pad')
class PadTests(unittest.TestCase):
    def test_pad_budget(self):
        from desktop_check import validate, TEXT
        for step,(x,y) in enumerate([(253,640),(500,525),(0,0),(762,732),(0,0)]):
            kind=['click','click','type','click','done'][step]
            a=Action(kind,'test','routine',x,y,TEXT)
            validate(a,step,(1100,550,780,510))
    def test_outside(self):
        from desktop_check import validate
        for action,step in [(Action('click','x','routine',940,951),0),
                            (Action('type','x','routine',text='wrong'),2),
                            (Action('key','x','routine',key='escape'),1)]:
            with self.assertRaises(ValueError):
                validate(action,step,(100,500,780,510))
