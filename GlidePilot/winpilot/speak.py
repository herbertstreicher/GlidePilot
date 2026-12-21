"""Opt-in legacy speech output. Read from stdin so content is absent from process arguments."""
import sys
if __name__ == '__main__':
    from win32com.client import Dispatch
    voice = Dispatch('SAPI.SpVoice')
    voice.Speak(sys.stdin.buffer.read().decode('utf-8'), 16)  # SVSFIsNotXML
