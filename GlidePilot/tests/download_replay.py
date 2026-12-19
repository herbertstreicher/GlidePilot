"""Time the production dispatcher with a simulated Safari transfer and a fake Live channel."""
import asyncio
import json
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import Mock, patch

from file_service import FileService
from live_api import Call
from live_desktop import DesktopSource


class Report:
    def __call__(self, kind, value):
        pass

    def diagnostic(self, event, **fields):
        if event in ('download.wait', 'download.ready', 'tool.returned', 'action.result'):
            print(event, fields, flush=True)


async def replay():
    with tempfile.TemporaryDirectory() as root, patch('file_service.index_paths') as index, \
            patch('file_service.subprocess.run') as launch:
        home = Path(root).resolve()
        folder = home / 'Downloads'
        folder.mkdir()
        final = folder / 'Example.dmg'
        partial = folder / (final.name + '.download')
        partial.mkdir()
        data = partial / final.name
        data.write_bytes(b'partial')
        report = Report()
        source = DesktopSource(Mock(), None, None, True, report, threading.Event())
        source.controls.files = FileService(source, home)
        call = Call(source, source.stop, report)
        call.channel = Mock(readyState='open')
        call.deadline = time.monotonic() + 70

        def event(kind, **fields):
            call.message(json.dumps(dict(type=kind, **fields)))
            assert call.error is None

        event('session.started')
        event('session.input_transcript.delta', delta='Find the example')
        event('session.delegation.created', delegation={'id': 'test'})
        args = dict(operation='wait_download', source='Downloads', name='Example',
                    destination='', category='any', page=0)
        item = dict(type='function_call', name='mac_files', call_id='one', arguments=json.dumps(args))
        start = time.monotonic()
        event('response.event', delegation_id='test',
              event=dict(type='response.output_item.done', item=item, response_id='r1'))
        for _ in range(40):
            await asyncio.sleep(1)
            with data.open('ab') as stream:
                stream.write(b'progress')
            call.channel.send.assert_not_called()
        data.rename(final)
        partial.rmdir()
        changed = time.monotonic()
        await asyncio.wait_for(asyncio.gather(*list(call.work)), 2)
        index.assert_not_called()
        launch.assert_not_called()
        assert call.channel.send.call_count == 2
        output = json.loads(call.channel.send.call_args_list[0].args[0])['item']['output']
        response = json.loads(output)
        assert response['status'] == 'observed'
        assert 'Example.dmg' in response['result'] and '.download' not in response['result']
        print(f'Elapsed {time.monotonic()-start:.3f}s, detection delay {time.monotonic()-changed:.3f}s')


if __name__ == '__main__':
    asyncio.run(replay())
