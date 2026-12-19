"""Build the Windows x64 distribution on macOS or Windows with CPython 3.12 and Zig."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

HERE=Path(__file__).resolve().parent
REPO=HERE.parent
SRC=REPO/'GlidePilot'
RUNTIME='https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-pc-windows-msvc-install_only.tar.gz'
SHA='b5bd28026facbca690b9bd546d98e638a1fa9351298de0896f0d31073c4e7a81'


def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def assemble(work,zig):
    work.mkdir(parents=True,exist_ok=True)
    dest=work/'stage'
    dest.mkdir(exist_ok=True)
    runtime=work/'win.tar.gz'
    if not runtime.exists():urllib.request.urlretrieve(RUNTIME,runtime)
    if digest(runtime)!=SHA:raise RuntimeError('Runtime checksum mismatch')
    with tarfile.open(runtime) as archive:
        archive.extractall(dest,filter='data')
    libs=work/'libs'
    subprocess.run([sys.executable,'-m','pip','install','--no-compile','--only-binary=:all:',
                    '--platform','win_amd64','--python-version','312','--implementation','cp',
                    '--abi','cp312','--no-deps','--target',str(libs),'-r',str(HERE/'requirements.lock')],check=True)
    subprocess.run([zig,'cc','-target','x86_64-windows-gnu','-municode','-Wl,--subsystem,windows',
                    '-Os','-s',str(HERE/'launcher.c'),'-luser32','-o',str(dest/'GlidePilot.exe')],check=True)
    return dest


def bundle(work,weights,notices,media):
    stage=work/'stage'
    app=stage/'app'
    app.mkdir(exist_ok=True)
    for name in ('launch.py','check.py'):shutil.copy2(HERE/name,app/name)
    for p in SRC.glob('*.py'):
        if not p.name.endswith('_check.py') and p.stem not in ('testpad','voice_fixture'):
            shutil.copy2(p,app/p.name)
    # The legacy single-frame visual challenge is used by the shared UI.
    shutil.copy2(SRC/'vision_check.py',app)
    (app/'winpilot').mkdir(exist_ok=True)
    for p in (SRC/'winpilot').glob('*.py'):shutil.copy2(p,app/'winpilot'/p.name)
    speech=app/'speech_model'
    speech.mkdir(exist_ok=True)
    for name in ('README.md','tokens.txt','silero.LICENSE'):shutil.copy2(SRC/'speech_model'/name,speech)
    for row in (REPO/'speech-model.sha256').read_text().splitlines():
        sha,path=row.split()
        name=Path(path).name
        if digest(weights/name)!=sha:raise RuntimeError('Invalid speech model '+name)
        shutil.copy2(weights/name,speech/name)
    (stage/'Check Windows.cmd').write_bytes(b'@echo off\r\n"%~dp0python\\python.exe" -I -B "%~dp0app\\check.py"\r\npause\r\n')
    for name in ('THIRD_PARTY.md','LICENSE','SECURITY.md'):shutil.copy2(REPO/name,stage)
    shutil.copy2(HERE/'README.md',stage/'Start Here.txt')
    shutil.copy2(HERE/'requirements.lock',stage)
    dest=stage/'Notices'
    dest.mkdir(exist_ok=True)
    for name in ('ONNXRuntime-ThirdPartyNotices.txt','ONNXRuntime.txt','PortAudio.txt','crc32c.txt','libffi.txt'):
        shutil.copy2(notices/name,dest)
    shutil.copytree(notices/'Media',dest/'Media',dirs_exist_ok=True)
    shutil.copytree(media,dest/'Media-Sources',dirs_exist_ok=True)
    archive=work/'GlidePilot-Windows-11-x64.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for base,prefix in ((stage,Path('GlidePilot')),(work/'libs',Path('GlidePilot/python/Lib/site-packages'))):
            for p in sorted(base.rglob('*')):
                rel=p.relative_to(base)
                if not p.is_file() or p.name=='.DS_Store' or p.suffix in ('.pdb','.pyc','.obj','.o','.lib'):continue
                if base!=stage and rel.parts[0] in ('bin','Scripts'):continue
                if '__pycache__' in rel.parts:continue
                if base==stage and rel.parts[:3]==("python","Lib","site-packages"):continue
                if base==stage and rel.parts[:2] in (('python','Scripts'),('python','include'),('python','libs')):continue
                if p.is_symlink() or p.suffix in ('.key','.log','.env','.jsonl','.pem') or p.name=='custom-instructions.txt':
                    raise ValueError('Unexpected private file '+str(rel))
                z.write(p,(prefix/rel).as_posix())
    print(digest(archive),archive.name,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('work',type=Path)
    parser.add_argument('--zig',default='zig')
    parser.add_argument('--prepared',action='store_true',help='Use a previously assembled, clean runtime and wheel directory')
    parser.add_argument('--weights',type=Path,default=SRC/'speech_model')
    parser.add_argument('--notices',type=Path)
    parser.add_argument('--media',type=Path)
    args=parser.parse_args()
    if not args.prepared:
        if args.work.exists() and any(args.work.iterdir()):parser.error('Use an empty staging directory')
        assemble(args.work,args.zig)
    if args.notices and args.media:bundle(args.work,args.weights,args.notices,args.media)
