"""Optional playback of the incoming Live audio track. Never opens an input."""
import asyncio
from collections import deque
from contextlib import suppress
import local_flags

from av import AudioResampler

from diagnostics import recorder
import host

PREFERENCE = host.DATA / 'spoken-responses.txt'


def enabled():
    return local_flags.enabled(PREFERENCE)


def save(on):
    local_flags.save(PREFERENCE, on)


class ReplyAudio:
    """Tk changes the request, the session loop owns the stream, PortAudio pulls PCM."""
    def __init__(self, stop, report):
        self.stop, self.report = stop, report
        self.log = recorder(report)
        self.request = self.playing = None
        self.stream = self.converter = None

    def enable(self, on):
        # A new identity invalidates both queued packets and partial callback
        # buffers immediately, even if off/on occurs between two session ticks.
        self.request = object() if on else None

    def _open(self, request):
        import sounddevice as sd
        info = sd.query_devices(kind='output')
        rate = int(info['default_samplerate'])
        self.rate = rate
        channels = min(2, info['max_output_channels'])
        if rate <= 0 or channels < 1:
            raise ValueError('No audio output')
        packets = deque(maxlen=10)  # About 200 ms at Live packet size.
        tail = None

        def render(out, frames, timing, status):
            nonlocal tail
            out.fill(0)
            if request is not self.request or self.stop.is_set():
                return
            pos = 0
            while pos < frames:
                if tail is None or not len(tail):
                    try:
                        tail = packets.popleft()
                    except IndexError:
                        break
                n = min(frames-pos, len(tail))
                out[pos:pos+n] = tail[:n, None]
                tail = tail[n:]
                pos += n

        self.packets = packets
        self.converter = AudioResampler(format='s16', layout='mono', rate=rate)
        self.stream = sd.OutputStream(samplerate=rate, channels=channels,
                                      dtype='int16', latency='low', callback=render)
        self.stream.start()

    def close(self):
        self.playing = self.converter = None
        stream, self.stream = self.stream, None
        if stream is not None:
            # close() discards pending audio without waiting for it to play.
            with suppress(Exception):
                stream.close()
            self.log("speaker.closed")
        self.packets = None

    def _failed(self, request, exc):
        self.log('speaker.error', exc=exc)
        if self.request is request:
            self.enable(False)
            self.report('speaker_error', None)

    async def sync(self):
        request = self.request
        if request is self.playing:
            if request is not None:
                try:
                    if not self.stream.active:
                        raise RuntimeError('Output stopped')
                except Exception as exc:
                    self._failed(request, exc)
            return
        if self.stream is not None:
            await asyncio.to_thread(self.close)
        if request is None or self.stop.is_set() or self.request is not request:
            return
        try:
            await asyncio.to_thread(self._open, request)
            self.playing = request
            self.log("speaker.open",rate=self.rate)
        except Exception as exc:
            await asyncio.to_thread(self.close)
            self._failed(request, exc)

    def feed(self, frame):
        request = self.playing
        if request is None or request is not self.request or self.stop.is_set():
            return
        try:
            for packet in self.converter.resample(frame):
                self.packets.append(packet.to_ndarray().reshape(-1))
        except Exception as exc:
            # A playback problem must never disconnect voice input or captions.
            self._failed(request, exc)
