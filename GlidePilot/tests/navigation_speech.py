"""Optional offline recognition smoke test. No input devices or Mac control."""
import subprocess
import tempfile
from pathlib import Path
import wave
import time

import numpy as np

from intent import boundary
from local_navigation import command, load_decoder


def main():
    decoder=load_decoder()
    samples=['open safari', 'page down', 'scroll up', 'next tab', 'keep scrolling', 'stop']
    for phrase in samples:
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'test.wav'
            subprocess.run(['/usr/bin/say','-v','Samantha','-o',str(path),'--file-format=WAVE',
                            '--data-format=LEI16@48000',phrase],check=True,timeout=20)
            with wave.open(str(path),'rb') as f:
                data=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype('float32')/32768
        decoder.reset()
        data=np.pad(data,(24000,60000))
        result=[]
        for i in range(0,len(data)-959,960):
            start=time.monotonic()
            event=decoder.feed(data[i:i+960],48000)
            if event and event[0]=='final':
                result.append(event[1])
                print(phrase,'=>',event[1],round((time.monotonic()-start)*1000),'ms final decode')
        assert len(result)==1,phrase
        if phrase=='stop':
            assert boundary(result[0])=='stop'
        else:
            assert command(result[0])==command(phrase),phrase


if __name__=='__main__':
    main()
