"""Synthesize the optional API check privately with Windows SAPI."""
import wave
from pathlib import Path


def generate(path):
    import pythoncom
    from win32com.client import Dispatch
    pythoncom.CoInitialize()
    try:
        speaker=Dispatch('SAPI.SpVoice')
        output=Dispatch('SAPI.SpFileStream')
        output.Format.Type=38  # SAFT48kHz16BitMono
        output.Open(str(path),3,False)
        try:
            speaker.AudioOutputStream=output
            question=('Type green apple in TextEdit.' if path.name=='action_question.wav'
                      else 'What two words do you see on the screen?')
            speaker.Speak(question,16)
        finally:
            output.Close()
    finally:
        pythoncom.CoUninitialize()
