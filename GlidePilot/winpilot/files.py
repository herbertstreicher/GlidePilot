"""Windows Search and Explorer operations for the common session-scoped FileService."""
import os
from pathlib import Path
import shutil
import time


def locations(home):
    import winreg
    paths={'home':home, 'applications':Path(os.environ['ProgramFiles']),
           'onedrive':Path(os.environ.get('OneDrive',home/'OneDrive'))}
    for key in ('Downloads','Desktop','Documents','Music','Pictures','Videos','Public'):
        paths[key.lower()]=home/key
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as shell:
            for key,name in [('Desktop','desktop'),('Personal','documents'),
                             ('{374DE290-123F-4565-9164-39C4925E467B}','downloads')]:
                try:
                    value=Path(os.path.expandvars(winreg.QueryValueEx(shell,key)[0]))
                    if value.is_absolute() and not value.drive.startswith('\\'):paths[name]=value
                except OSError:pass
    except OSError:pass
    return paths


def places(home):
    roots=locations(home)
    return list(dict.fromkeys([roots[k] for k in ('downloads','desktop','documents','applications','onedrive','home')]+
        [Path(os.environ[k])/'Microsoft/Windows/Start Menu/Programs' for k in ('APPDATA','PROGRAMDATA')]))


def search(word,scope,ok,budget):
    from file_service import check,tokens
    from .access import client
    from win32com.client import Dispatch
    words=tokens(word)
    if not words:return [],False
    client()
    deadline=time.monotonic()+budget
    result=[]
    connection=None
    try:
        check(ok)
        connection=Dispatch('ADODB.Connection')
        connection.ConnectionTimeout=1
        connection.CommandTimeout=1
        connection.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
        term=max(words,key=len)
        sql="SELECT TOP 3500 System.ItemPathDisplay FROM SYSTEMINDEX WHERE System.FileName LIKE '%"+term+"%'"
        if scope:sql+=" AND SCOPE='file:"+str(scope).replace("'","''")+"'"
        rows,_=connection.Execute(sql)
        while not rows.EOF and time.monotonic()<deadline and ok():
            raw=rows.Fields.Item(0).Value
            if raw and Path(raw).is_absolute() and not raw.startswith('\\'):
                result.append(Path(raw))
            rows.MoveNext()
        return result,not rows.EOF or len(result)==3500
    except Exception:
        return result,True
    finally:
        if connection is not None:
            try:connection.Close()
            except Exception:pass


def reveal_item(path):
    from .access import client
    from win32com.shell import shell
    client()
    item=shell.SHILCreateFromPath(str(path),0)[0]
    shell.SHOpenFolderAndSelectItems(item[:-1],[item[-1:]],0)


def copy(source,target,ok):
    from file_service import check,Issue
    def transfer(src,dst):
        check(ok)
        path=Path(src)
        if path.is_symlink() or path.is_junction():raise Issue('invalid_target')
        with open(src,'rb') as inp,open(dst,'xb') as out:
            while chunk:=inp.read(1024*1024):
                check(ok)
                out.write(chunk)
        shutil.copystat(src,dst)
        return dst
    if source.is_dir():
        def filter_entries(parent,names):
            check(ok)
            if any((Path(parent)/n).is_junction() or (Path(parent)/n).is_symlink() for n in names):
                raise Issue('invalid_target')
            return []
        shutil.copytree(source,target,ignore=filter_entries,copy_function=transfer)
    else:transfer(source,target)
