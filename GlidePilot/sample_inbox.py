"""Offline test data. No network, account, or external resources."""
HTML="""<!doctype html><html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; form-action 'none';base-uri 'none'">
<style>body{font:17px system-ui;color:#132b42;margin:32px;background:#f6fafc}
input,button{font:inherit;padding:9px}button{margin:5px}label{display:inline-block;padding:12px}
#q{width:445px}p{border-top:1px solid #bacbd7;padding:7px;margin:0}h2{color:#00755d}</style>
<title>ready</title><h2>Sample inbox · Offline test</h2>
<div role="heading" aria-level="1"><div role="group"><div role="search" aria-label="Search mail">
<input id="q" type="text" aria-label="Search mail" placeholder="Search mail"><button onclick="filterRows()">Search</button>
</div></div></div>
<label><input type="checkbox" id="select" aria-label="Select all results" disabled> Select all results</label>
<button id="archive" onclick="storeRows()" disabled>Archive</button>
<div id="rows"></div><div role="status" id="status"></div>
<script>
const rows=[['Sale',122,true],['Travel offer',95,true],['New promotion',8,true],['Family news',220,false]];
let visible=rows.slice(),archived=[];
const box=document.getElementById('select'),q=document.getElementById('q'),btn=document.getElementById('archive');
function draw(){ document.getElementById('rows').innerHTML=visible.map(r=>'<p>'+r[0]+' · '+r[1]+' days ago</p>').join(''); }
function filterRows(){
 if(q.value.trim()!=='in:inbox category:promotions older_than:90d'){document.title='unexpected search';return}
 visible=rows.filter(r=>r[1]>90 && r[2] && !archived.includes(r));
 box.checked=false;box.disabled=visible.length===0;btn.disabled=true;draw();document.title='results '+visible.length
}
q.addEventListener('keydown',e=>{if(e.key==='Enter')filterRows()});
box.onchange=()=>{btn.disabled=!box.checked;document.title=box.checked?'selected '+visible.length:'ready'};
function storeRows(){
 if(!box.checked||!visible.length)return;
 archived.push(...visible);visible=rows.filter(r=>!archived.includes(r));box.checked=false;box.disabled=true;btn.disabled=true;draw();
 document.getElementById('status').textContent=archived.length+' messages archived';
 document.title=JSON.stringify({archived:archived.map(r=>r[0]),remaining:visible.map(r=>r[0])})
}
draw();
</script></html>"""

def show(form):
    import AppKit as A,objc
    if not A.NSBundle.bundleWithPath_('/System/Library/Frameworks/WebKit.framework').load():
        raise RuntimeError('WebKit not available')
    WK=objc.lookUpClass('WKWebView')
    cfg=objc.lookUpClass('WKWebViewConfiguration').alloc().init()
    cfg.setWebsiteDataStore_(objc.lookUpClass('WKWebsiteDataStore').nonPersistentDataStore())
    box=A.NSMakeRect(0,0,720,460)
    form.window=A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        box,A.NSWindowStyleMaskTitled|A.NSWindowStyleMaskClosable,A.NSBackingStoreBuffered,False)
    form.window.setTitle_('GlidePilot Test Pad · Sample inbox')
    form.window.setReleasedWhenClosed_(False)
    form.web=WK.alloc().initWithFrame_configuration_(box,cfg)
    form.window.setContentView_(form.web)
    form.web.loadHTMLString_baseURL_(HTML,None)
    form.window.center()
    form.window.makeKeyAndOrderFront_(None)
    A.NSApp.activateIgnoringOtherApps_(True)
