"""Map the shared validated tool schema to Windows terminology at the wire boundary."""
import json
from pathlib import PureWindowsPath

TOOLS = {'windows_control':'mac_control', 'windows_drag':'mac_drag',
         'windows_keyboard':'mac_keyboard', 'windows_files':'mac_files'}


def translate(text):
    for new,old in TOOLS.items():
        text=text.replace(old,new)
    return (text.replace('Control my Mac','Control my PC').replace('the Mac','the Windows 11 desktop').replace('cmd+','ctrl+')
            .replace('Dock','Taskbar').replace('Finder','File Explorer')
            .replace('Trash','Recycle Bin').replace('iCloud, Volumes','OneDrive, Videos')
            .replace('Desktop or Menu Bar','Desktop or Screen'))


def configure(session):
    # Run on built-in templates only. Never rewrite literal names or personal preferences.
    session['instructions']=translate(session['instructions'])
    backend=session['delegation'].get('responses')
    if backend:
        backend['tools']=json.loads(translate(json.dumps(backend['tools'])))
        properties=backend['tools'][0]['parameters']['properties']['actions']['items']['properties']
        properties['text']['description']+=(
            ' For click, optionally supply a current control ID like C2_3 as text with app Screen and x=y=0. '
            'For a coordinate click use empty text.')
        # A partial accessibility tree is useful evidence, never a list of allowed actions.
        instructions=translate(backend['instructions'])
        instructions=instructions.replace(
            'For named controls prefer activate_control or search_field by unique app or @ref. Use inspect_controls for ambiguity, visual tools if unavailable.',
            'Choose controls by meaning from the image and current visible control IDs. '
            'Click a listed control with kind click, app Screen, text equal to its ID, x=y=0. '
            'Use an ordinary coordinate click for anything missing. IDs expire after each result. '
            'You can combine a control click and typing. For autocomplete, type the query, inspect the suggestions '
            'and choose the intended match before proceeding. Never guess personal details.')
        backend['instructions']=instructions + (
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


def panel_masks(rows, own_pid, client_rect):
    """Only blank GlidePilot regions that can still be seen in desktop z-order."""
    covers=[]
    for owner,hwnd,_,box in rows:
        if owner!=own_pid:
            covers.append((hwnd,box))
            continue
        x,y,w,h=box
        pieces=[(x,y,x+w,y+h)]
        for handle,(l,t,width,height) in covers:
            if not pieces:break
            if l>=x+w or t>=y+h or l+width<=x or t+height<=y:continue
            cover=client_rect(handle)
            if not cover:continue
            a,b,c,d=cover
            remaining=[]
            for left,top,right,bottom in pieces:
                u,v,r,s=max(left,a),max(top,b),min(right,c),min(bottom,d)
                if u>=r or v>=s:
                    remaining.append((left,top,right,bottom))
                    continue
                remaining.extend(p for p in ((left,top,right,v),(left,s,right,bottom),
                                               (left,v,u,s),(r,v,right,s))
                                 if p[0]<p[2] and p[1]<p[3])
            pieces=remaining
        yield from pieces
