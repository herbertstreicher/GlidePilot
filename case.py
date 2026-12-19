from live_desktop import DesktopSource
from live_api import Call
from pathlib import Path
from unittest.mock import Mock,patch
import json,asyncio,time,threading,tempfile
class Report:
    def diagnostic(self,event,**kw):
        if event in ('file.results','speech.interrupt','action.result','delegation.stale'):print(event,kw)
    def __call__(self,*args):pass
async def scenario():
    report=Report()
    s=DesktopSource(Mock(),None,None,True,report,threading.Event())
    c=Call(s,s.stop,report);c.channel=Mock(readyState='open');c.deadline=time.monotonic()+40
    def event(t,**kw):c.message(json.dumps(dict(type=t,**kw)))
    event('session.started')
    event('session.input_transcript.delta',delta='Find the test item')
    event('session.delegation.created')
    async def tool(i,what,**params):
        item=dict(type='function_call',name=what,call_id=str(i),arguments=json.dumps(params))
        event('response.event',event=dict(type='response.output_item.done',item=item,response_id='r'+str(i)))
        await asyncio.gather(*list(c.work))
        result=json.loads(json.loads(c.channel.send.call_args_list[-2].args[0])['item']['output'])['result']
        return json.loads(result[result.index('{'):]) if '{' in result else result
    async def action(i,op,src,name='',dest=''):
        return await tool(i,'mac_files',operation=op,source=src,name=name,destination=dest,category='any',page=0)
    with tempfile.TemporaryDirectory() as tmp:
        doc=Path(tmp)/'Blue Kite.txt'
        doc.write_text('test')
        folder=Path(tmp)/'Flight Archive'
        folder.mkdir()
        hit=(await action(1,'find',tmp,'Blue Kite note'))['items'][0]
        with patch('file_service.subprocess.run',return_value=Mock(returncode=0)) as child:
            await action(2,'open',hit['ref'])
            assert child.call_args.args[0][-1]==str(doc.resolve())
        dest=(await action(3,'find',tmp,'Flight Archive'))['items'][0]
        moved=await action(4,'move',hit['ref'],dest=dest['ref'])
        assert not doc.exists() and (folder/doc.name).read_text()=='test'
        await tool(5,'mac_control',kind='finish_task',app='Frontmost',x=0,y=0,delta=0,text='')
        event('session.delegation.created')
        await action(6,'rename',moved['ref'],'stale.txt')
        assert (folder/doc.name).exists()
        print('PASS real temporary move and stale follow-up rejected, open simulated')
asyncio.run(scenario())
