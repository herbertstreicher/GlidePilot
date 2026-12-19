import asyncio,json,os,threading,time,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from live_desktop import DesktopSource,config
from file_service import FileService,file_args,app_candidates,FILE_TOOL
from diagnostics import Journal

def args(op,src='',name='',dest='',category='any',page=0):
    return dict(operation=op,source=str(src),name=name,destination=str(dest),category=category,page=page)

def parse(value):
    return json.loads(value[value.index('{'):])

class Files(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.down=self.home/'Downloads'
        self.down.mkdir()
        self.doc=self.down/'Résumé - budget.txt'
        self.doc.write_text('private contents')
        self.cancel=threading.Event()
        self.driver=Mock()
        self.source=DesktopSource(self.driver,None,None,True,Mock(),threading.Event())
        self.fs=self.source.controls.files=FileService(self.source,self.home)
        self.log=self.source.log=Journal('stream',self.home/'logs')
        mock=patch('file_service.index_paths',return_value=([],False))
        self.index=mock.start()
        self.addCleanup(mock.stop)
    def act(self,*a,**kw):
        return self.source.controls.run(file_args(args(*a,**kw)),self.cancel,time.monotonic()+15)
    def ref(self,p):return parse(self.act('info',p))['ref']
    def test_tool(self):
        self.assertIn(FILE_TOOL,config(True)['delegation']['responses']['tools'])
        self.assertNotIn('mac_files',str(config(False)))
    def test_download(self):
        result=parse(self.act('find','Downloads','resume budget'))
        self.assertEqual(result['items'][0]['path'],'~/Downloads/'+self.doc.name)
        self.assertNotIn('private contents',str(result))
    def test_scoped_search(self):
        nested=self.down/'nested'
        nested.mkdir()
        p=nested/'Report final.pdf'
        p.touch()
        self.assertEqual(parse(self.act('list','Downloads','Report'))['items'],[])
        self.assertEqual(parse(self.act('find','Downloads','report'))['items'][0]['ref'],self.ref(p))
    def test_missing(self):self.assertIn('missing',self.act('info','~/missing'))
    def test_name_fallback(self):
        p=self.down/'Example App.app'
        p.mkdir()
        with patch('file_service.index_paths',return_value=([],False)):
            self.assertEqual(app_candidates('Example App',lambda:True,self.home),[p])
    def test_siblings_and_install(self):
        original=self.down/'Sample Tool.app'
        (original/'Contents').mkdir(parents=True)
        (original/'Contents'/'test').write_text('fixture')
        dst=self.home/'Applications'
        dst.mkdir()
        item=parse(self.act('find','Downloads','Sample Tool',category='app'))['items'][0]
        copied=parse(self.act('copy',item['ref'],dest=self.ref(dst)))
        self.assertEqual(copied['category'],'app')
        self.assertNotEqual(item['ref'],copied['ref'])
        self.assertEqual((dst/original.name/'Contents/test').read_text(),'fixture')
        self.assertIn('conflict',self.act('copy',item['ref'],dest=self.ref(dst)))
        self.index.return_value=([original,dst/original.name],False)
        self.assertEqual(len(parse(self.act('find','','Sample Tool',category='app'))['items']),2)
    def test_live_calls(self):
        async def invoke():
            c=Mock(work=set(),deadline=time.monotonic()+15)
            for ix,params in enumerate([args('find','Downloads','budget'),args('rename','F1','Next.txt')]):
                msg=dict(type='response.output_item.done',item=dict(type='function_call',name='mac_files',
                         call_id=str(ix),arguments=json.dumps(params)))
                self.source.backend(c,msg)
                self.source.backend(c,msg)
                await asyncio.gather(*list(c.work))
            self.assertEqual(len(c.send.call_args_list),4)
            c.fail.assert_not_called()
        asyncio.run(invoke())
        self.assertTrue((self.down/'Next.txt').is_file())
        for text in ('budget','Next.txt','private contents',str(self.home)):
            self.assertNotIn(text,self.log.path.read_text())
        self.assertIn('file_rename',self.log.path.read_text())
    def test_view_only(self):
        self.source.actions=False
        self.assertIn('No action',self.act('list',self.home))
    def test_cancel(self):
        self.cancel.set()
        self.assertIn('cancelled',self.act('create_folder',self.home,'New'))
        self.assertFalse((self.home/'New').exists())
    def test_isolated(self):
        ref=self.ref(self.doc)
        self.fs.close()
        self.assertIn('bad_ref',self.act('open',ref))
    def test_link(self):
        link=self.down/'copy'
        link.symlink_to(self.doc)
        self.assertIn('invalid_target',self.act('open',self.ref(link)))
        self.assertIn('invalid_target',self.act('copy',self.ref(link),dest=self.home))
    def test_conflict(self):
        (self.down/'exists').write_text('safe')
        self.assertIn('conflict',self.act('rename',self.ref(self.doc),'exists'))
        self.assertEqual((self.down/'exists').read_text(),'safe')
    def test_stale(self):
        ref=self.ref(self.doc)
        self.doc.unlink()
        self.doc.write_text('new contents')
        self.assertIn('stale',self.act('move',ref,dest=self.home))
        self.assertTrue(self.doc.exists())
    def test_full_lifecycle(self):
        folder=parse(self.act('create_folder',self.home,'New'))['ref']
        copy=parse(self.act('copy',self.ref(self.doc),'sample.txt',folder))['ref']
        renamed=parse(self.act('rename',copy,'renamed.txt'))['ref']
        self.assertIn('stale',self.act('open',copy))
        moved=parse(self.act('move',renamed,dest='Downloads'))
        self.assertEqual(moved['path'],'~/Downloads/renamed.txt')
        self.assertEqual((self.down/'renamed.txt').read_bytes(),self.doc.read_bytes())
        self.assertTrue(self.doc.exists())
    def test_no_subfolder_moves(self):
        sub=self.down/'child'
        sub.mkdir()
        self.assertIn('invalid_target',self.act('move',self.ref(self.down),dest=sub))
    def test_trash(self):
        with patch('file_service.native_trash') as trash:
            self.act('trash',self.ref(self.doc))
            trash.assert_called_once_with(self.doc)
    def test_folder_ref_remains_valid(self):
        ref=self.ref(self.down)
        self.act('create_folder',ref,'abc')
        self.assertEqual(len(parse(self.act('list',ref))['items']),2)
    def test_open_by_ref_and_no_shell(self):
        p=self.down/'$(touch x);sample.txt'
        p.touch()
        with patch('file_service.subprocess.run',return_value=NS(returncode=0)) as run:
            self.assertIn('Requested open',self.act('open',self.ref(p)))
            self.assertEqual(run.call_args.args[0],['/usr/bin/open',str(p)])
            self.assertNotIn('OPENAI_API_KEY',run.call_args.kwargs['env'])
    def test_open_with(self):
        app=self.down/'Test.app'
        app.mkdir()
        with patch('file_service.subprocess.run',return_value=NS(returncode=0)) as run:
            self.act('open',self.ref(self.doc),dest=self.ref(app))
            self.assertEqual(run.call_args.args[0],['/usr/bin/open','-a',str(app),str(self.doc)])
    def test_malformed(self):
        for a in (args('rename','F1','../bad'),args('find','',''),args('delete','F1'),args('move','F1'),
                  args('create_folder','Downloads','.'),args('open','F1','a'),args('list','Home',page=True)):
            with self.assertRaises(ValueError):file_args(a)
    def test_reveal(self):
        self.assertIn('Requested',self.act('reveal',self.ref(self.doc)))
        self.driver.workspace.selectFile_inFileViewerRootedAtPath_.assert_called_once_with(str(self.doc),'')
    def test_no_raw_edit(self):
        self.assertIn('bad_ref',self.act('trash',self.doc))
        self.assertTrue(self.doc.exists())
    def test_incomplete(self):
        p=self.down/'pkg.download'
        p.mkdir()
        self.assertIn('incomplete',self.act('open',self.ref(p)))
    def test_pages(self):
        for i in range(25):(self.down/str(i)).touch()
        pages=[parse(self.act('list',self.down,page=i)) for i in range(3)]
        self.assertEqual(len({row['ref'] for p in pages for row in p['items']}),26)
        self.assertFalse(pages[-1]['more'])
    def test_app_same_name_collision(self):
        self.index.return_value=([self.down/'app.app'],False)
        with patch('mac_actions.app_candidates',return_value=[self.down/'app.app',self.home/'app.app']):
            from mac_actions import resolve_app
            self.assertIsNone(resolve_app(self.driver,'app'))
    def test_qualifier(self):
        hit=parse(self.act('find','Downloads','resume budget document'))
        self.assertTrue(hit['approximate'])
        self.assertEqual(hit['items'][0]['ref'],self.ref(self.doc))
    def test_exact_beats_suggestion(self):
        (self.down/'Budget resume document.txt').touch()
        hit=parse(self.act('find','Downloads','resume budget document'))
        self.assertFalse(hit['approximate'])
        self.assertEqual(len(hit['items']),1)
