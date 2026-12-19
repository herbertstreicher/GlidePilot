"""Map the shared validated tool schema to Windows terminology at the wire boundary."""
import json
from pathlib import PureWindowsPath

TOOLS = {'windows_control':'mac_control', 'windows_drag':'mac_drag',
         'windows_keyboard':'mac_keyboard', 'windows_files':'mac_files'}


def translate(text):
    for new,old in TOOLS.items():
        text=text.replace(old,new)
    return (text.replace('the Mac','the Windows 11 desktop').replace('cmd+','ctrl+')
            .replace('Dock','Taskbar').replace('Finder','File Explorer')
            .replace('Trash','Recycle Bin').replace('iCloud, Volumes','OneDrive, Videos')
            .replace('Desktop or Menu Bar','Desktop or Screen'))


def configure(session):
    # Run on built-in templates only. Never rewrite literal names or personal preferences.
    session['instructions']=translate(session['instructions'])
    backend=session['delegation'].get('responses')
    if backend:
        backend['tools']=json.loads(translate(json.dumps(backend['tools'])))
        backend['instructions']=translate(backend['instructions']) + (
            ' This is Windows 11. Use Windows shortcuts like ctrl+l, alt+left, win+e, '
            'and alt+f4. Use Screen for taskbar, flyouts and desktop clicks. '
            'Never type commands into a shell or Run dialog to automate a task. '
            'Use the Start menu or open_app for installed programs. '
            'Do not interact with secure prompts or elevated windows.')
    return session


def validate_name(name):
    if (not name or name in ('.','..') or name.rstrip('. ')!=name
            or any(c in name for c in '<>:"/\\|?*') or PureWindowsPath(name).is_reserved()
            or any(ord(c)<32 for c in name)):
        raise ValueError('Invalid Windows file name')
    return name


def local_path(value, home, places):
    value=value.replace('\\','/')
    root,_,rest=value.partition('/')
    if root=='~' or root.casefold() in places:
        base=home if root=='~' else places[root.casefold()]
    elif len(root)==2 and root[0].isascii() and root[0].isalpha() and root[1]==':' and '/' in value:
        base=PureWindowsPath(root+'/')
    else:
        raise ValueError('Expected a drive path or a shortcut')
    for part in rest.rstrip('/').split('/') if rest.rstrip('/') else ():
        base=base/validate_name(part)
    return base


def crop_box(size,crop):
    w,h=size
    x,y,bw,bh=crop
    return round(x*w/1000),round(y*h/1000),round((x+bw)*w/1000),round((y+bh)*h/1000)


def utf16_units(text):
    data=text.encode('utf-16-le')
    return [a+(b<<8) for a,b in zip(data[::2],data[1::2])]
