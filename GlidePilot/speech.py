"""Streaming, local English speech. No audio or raw transcripts on disk."""
from __future__ import annotations
from collections import deque
import queue
import threading
import time
from pathlib import Path

MODEL=Path(__file__).resolve().parent/"speech_model"


class Decoder:
    """Segment real speech, then transcribe the whole phrase with context."""
    def __init__(self,model=MODEL):
        import sherpa_onnx as sherpa
        import numpy as np
        self.np=np
        cfg=sherpa.VadModelConfig()
        v=cfg.silero_vad
        v.model=str(model/'silero_vad.onnx')
        v.threshold=.5
        v.min_silence_duration=.66
        v.min_speech_duration=.16
        v.max_speech_duration=24
        self.vad=sherpa.VoiceActivityDetector(cfg,buffer_size_in_seconds=32)
        self.net=sherpa.OfflineRecognizer.from_transducer(
            tokens=str(model/"tokens.txt"),encoder=str(model/"encoder.int8.onnx"),
            decoder=str(model/"decoder.int8.onnx"),joiner=str(model/"joiner.int8.onnx"),
            feature_dim=128,num_threads=4,model_type="nemo_transducer")
        self.reset()

    def reset(self):
        self.vad.reset()
        # Keep onset audio for 24 s segments plus endpoint delay and 350 ms of lead-in.
        self.frames=deque(maxlen=830)
        self.cursor=0
        self.floor=0
        self.last=""
        self.pending=self.np.zeros(2048,dtype="float32")

    def feed(self,samples,rate):
        np=self.np
        if rate!=16000:
            # Each capture packet is 40 ms. Low pass before downsampling.
            if rate>16000:
                k=max(1,round(rate/16000))
                samples=np.convolve(samples,np.ones(k,dtype='float32')/k,'same')
            samples=np.interp(np.arange(round(len(samples)*16000/rate))*(rate/16000),
                              np.arange(len(samples)),samples).astype('float32')
        self.pending=np.concatenate((self.pending,samples))
        active=False
        while len(self.pending)>=512:
            self.frames.append(self.pending[:512].copy())
            self.cursor+=512
            self.vad.accept_waveform(self.pending[:512])
            self.pending=self.pending[512:]
            if self.vad.is_speech_detected() and not self.last:
                self.last="…"
                active=True
        if not self.vad.empty():
            seg=self.vad.front
            audio=np.asarray(seg.samples,dtype="float32")
            base=self.cursor-len(self.frames)*512
            start=max(self.floor,base,seg.start-5600)
            if start<seg.start<=self.cursor:
                audio=np.concatenate((np.concatenate(tuple(self.frames))[start-base:seg.start-base],audio))
            # Never reuse an earlier command or cross an interruption.
            self.floor=self.cursor
            self.frames.clear()
            self.vad.pop()
            self.last=""
            if len(audio)>16000*23: return "gap",True
            stream=self.net.create_stream()
            stream.accept_waveform(16000,np.pad(audio,(2400,3200)))
            self.net.decode_stream(stream)
            text=" ".join(stream.result.text.lower().split()).strip(" .,!?:;")
            return ("final",text) if text else ("partial","")
        if active: return "partial",self.last
        return None


class Microphone:
    """All audio work runs off Tk. Sessions and prompt revisions invalidate old input."""
    def __init__(self):
        self.events=queue.SimpleQueue()
        self.stop=threading.Event()
        self.revision=0
        self.quiet_until=0.
        self.level=0.
        self.thread=None
        self.blocks=0
        self.gaps=0
        self.dropped=0
        self.samples=0
        self.rate=0

    def request(self):
        if __import__('sys').platform=='win32':
            self.events.put(("permission",True,0))
            return
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
        status=AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)
        if status==0:
            def answered(ok):
                if not self.stop.is_set(): self.events.put(("permission",bool(ok),0))
            AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio,answered)
        else:
            self.events.put(("permission",status==3,0))

    def start(self):
        if self.thread is not None or self.stop.is_set(): return
        self.thread=threading.Thread(target=self._listen,daemon=True,name="local-speech")
        self.thread.start()

    def invalidate(self,seconds=0.):
        self.quiet_until=time.monotonic()+seconds
        self.revision+=1

    def close(self):
        self.stop.set()
        self.invalidate()

    def _listen(self):
        try:
            import numpy as np
            import sounddevice as sd
            decoder=Decoder()
            if self.stop.is_set(): return
            device=sd.query_devices(kind="input")
            rate=int(device["default_samplerate"])
            self.rate=rate
            # CoreAudio must keep draining while inference, Tk and speech
            # synthesis run. The callback copies samples and never decodes.
            block=max(1,int(rate*.04))
            packets=queue.Queue(maxsize=32)
            epoch=0
            def capture(samples,frames,timing,status):
                nonlocal epoch
                if self.stop.is_set(): return
                self.blocks+=1
                self.samples+=frames
                if status.input_overflow:
                    self.gaps+=1
                    epoch+=1
                if time.monotonic()<self.quiet_until: return
                try:
                    packets.put_nowait((self.revision,epoch,samples[:,0].copy()))
                except queue.Full:
                    self.dropped+=1
                    epoch+=1

            if self.stop.is_set(): return
            with sd.InputStream(channels=1,dtype="float32",samplerate=rate,latency="high",
                                blocksize=block,callback=capture) as stream:
                revision=self.revision
                seen=0
                retry_at=0.
                settling=0
                last_audio=time.monotonic()
                self.events.put(("ready",True,revision))
                while not self.stop.is_set():
                    try:
                        rev,seq,mono=packets.get(timeout=.15)
                    except queue.Empty:
                        if not stream.active or time.monotonic()-last_audio>4:
                            raise RuntimeError("Microphone stopped sending audio. Reconnect it and try again.")
                        continue
                    last_audio=time.monotonic()
                    if rev!=self.revision or seq!=epoch: continue
                    if revision!=rev or seq!=seen:
                        # Never stitch partial commands across missing audio.
                        # An idle buffer hiccup is not a missed command.
                        lost=revision==rev and bool(decoder.last)
                        decoder.reset()
                        revision,seen=rev,seq
                        settling=int(.65*rate) if lost else 0
                        if lost and last_audio>=retry_at:
                            self.events.put(("gap",True,rev))
                            retry_at=last_audio+10
                    rms=float(np.sqrt(np.mean(mono**2)))
                    self.level=min(1.,rms*11.)
                    if settling>0:
                        settling=settling-len(mono) if rms<.015 else int(.65*rate)
                        continue
                    result=decoder.feed(mono,rate)
                    if result and rev==self.revision and seq==epoch and not self.stop.is_set():
                        self.events.put((*result,rev))
        except Exception as error:
            if not self.stop.is_set():
                self.events.put(("error",str(error)[:180],0))
        finally:
            self.level=0.
