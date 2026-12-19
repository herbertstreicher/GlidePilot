import asyncio,json,threading,unittest
from unittest.mock import Mock,patch
from aiortc import RTCPeerConnection,RTCConfiguration,RTCSessionDescription
from live_api import Call,LiveError,exchange
from live_probe import Probe

class Loopback(unittest.IsolatedAsyncioTestCase):
    async def test_both_tracks(self):
        await self.loopback(6)

    async def test_unlimited_local_stop(self):
        await self.loopback(None)

    async def loopback(self,limit):
        loop=asyncio.get_running_loop()
        other=RTCPeerConnection(RTCConfiguration(iceServers=[]))
        stop=threading.Event()
        received={'video':0,'audio':0}
        tasks=[]
        @other.on('datachannel')
        def connected(dc):
            self.assertEqual(dc.label,'oai-events')
            @dc.on('message')
            def event(raw):
                if json.loads(raw)['type']=='session.close':
                    dc.send(json.dumps({'type':'session.closed'}))
            dc.send(json.dumps({'type':'session.started'}))
        async def consume(track):
            while not stop.is_set():
                frame=await track.recv()
                if track.kind=='video': self.assertEqual(frame.width,960)
                received[track.kind]+=1
                if received['video']>=3 and received['audio']>=14: stop.set()
        @other.on('track')
        def track(t): tasks.append(asyncio.create_task(consume(t)))
        async def answer(sdp):
            await other.setRemoteDescription(RTCSessionDescription(sdp=sdp,type='offer'))
            await other.setLocalDescription(await other.createAnswer())
            return other.localDescription.sdp
        def offer(key,session,sdp):
            self.assertEqual(session['model'],'gpt-live-1.2')
            self.assertIn('H264',sdp)
            self.assertIn('opus',sdp)
            return asyncio.run_coroutine_threadsafe(answer(sdp),loop).result(timeout=5)
        c=Call(Probe(),stop,lambda *a:None,limit=limit)
        try:
            await asyncio.wait_for(c.run('test',offer=offer), timeout=15)
            self.assertTrue(c.ready and c.closed)
            self.assertGreaterEqual(received['video'],3)
            self.assertGreaterEqual(received['audio'],14)
        finally:
            for task in tasks: task.cancel()
            await other.close()
    def test_empty_key(self):
        with self.assertRaises(LiveError): exchange('',{},'')
    def test_no_key_leak(self):
        import urllib.error,io
        err=urllib.error.HTTPError('url',401,'sensitive',{},io.BytesIO(b'{"error":{"message":"sensitive","code":"invalid_api_key"}}'))
        with patch('urllib.request.build_opener') as factory:
            factory.return_value.open.side_effect=err
            with self.assertRaises(LiveError) as caught: exchange('sensitive',{},'')
        self.assertNotIn('sensitive',str(caught.exception))
        self.assertIn('401',str(caught.exception))
