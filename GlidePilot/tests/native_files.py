"""macOS integration check. Temporary application verifies the real launch and open event."""
import os,tempfile,plistlib,subprocess,threading,time,json
from pathlib import Path
from desktop import MacDesktop
from live_desktop import DesktopSource
from file_service import file_args

PROGRAM=r'''
#import <Cocoa/Cocoa.h>
static void receipt(NSString *s){
    NSString *root=[NSBundle.mainBundle.bundlePath stringByDeletingLastPathComponent];
    if(![root.lastPathComponent isEqualToString:@"Sample Applications"])return;
    [s writeToFile:[root stringByAppendingPathComponent:@"receipt"] atomically:YES encoding:NSUTF8StringEncoding error:nil];
}
@interface Receiver : NSObject<NSApplicationDelegate>
@end
@implementation Receiver
-(void)applicationDidFinishLaunching:(NSNotification *)notification { receipt(@"running"); }
-(BOOL)application:(NSApplication *)app openFile:(NSString *)filename {
    if([filename.lastPathComponent isEqualToString:@"GlidePilot temp note.txt"])receipt(@"opened");
    return YES;
}
@end
int main(void){
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Receiver *receiver=[Receiver new];
        NSApp.delegate=receiver;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,12*NSEC_PER_SEC),dispatch_get_main_queue(),^{[NSApp terminate:nil];});
        [NSApp run];
        (void)receiver;
    }
    return 0;
}
'''
def run():
    with tempfile.TemporaryDirectory(prefix='gp-file-check-') as t:
        root=Path(t).resolve()
        downloads=root/'Sample Downloads'
        apps=root/'Sample Applications'
        tool=downloads/'GlidePilot Receipt Viewer.app'
        binary=tool/'Contents/MacOS/Reader'
        binary.parent.mkdir(parents=True)
        (tool/'Contents/Info.plist').write_bytes(plistlib.dumps(dict(
            CFBundleName='GlidePilot Receipt Viewer',CFBundleIdentifier='local.glidepilot.receipt'+str(os.getpid()),
            CFBundleVersion='1',CFBundlePackageType='APPL',CFBundleExecutable='Reader',LSUIElement=True)))
        m=root/'reader.m'
        m.write_text(PROGRAM)
        subprocess.run(['/Library/Developer/CommandLineTools/usr/bin/clang','-isysroot','/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk',
                        '-framework','Cocoa','-o',str(binary),str(m)],check=True)
        subprocess.run(['/usr/bin/codesign','--sign','-',str(tool)],check=True)
        note=downloads/'GlidePilot temp note.txt'
        note.write_text('test note')
        d=MacDesktop()
        s=DesktopSource(d,None,None,True,lambda *a:None,threading.Event())
        def call(op,src,name='',dest='',category='any'):
            data=file_args(dict(operation=op,source=str(src),name=name,destination=dest,category=category,page=0))
            out=s.controls.run(data,s.cancel,time.monotonic()+15)
            assert out.startswith(('Observed','Requested','Verified')),out
            print('PASS',op,out.split('{')[0],flush=True)
            return json.loads(out[out.index('{'):]) if '{' in out else out
        def wait(expected):
            receipt=apps/'receipt'
            for _ in range(60):
                if receipt.exists() and receipt.read_text()==expected:break
                time.sleep(.05)
            else:raise RuntimeError('Missing '+expected+' receipt')
            print('PASS native receipt:',expected,flush=True)
        dest=call('create_folder',root,apps.name)['ref']
        found=call('find',root,'receipt viewer',category='app')['items']
        assert len(found)==1
        copy=call('copy',found[0]['ref'],dest=dest)
        assert Path(copy['path'])==apps/tool.name
        call('open',copy['ref'])
        wait('running')
        doc=call('find',downloads,'temp note')['items'][0]
        call('open',doc['ref'],dest=copy['ref'])
        wait('opened')
        moved=call('move',doc['ref'],dest=dest)
        renamed=call('rename',moved['ref'],'Finished.txt')
        assert Path(renamed['path']).read_text()=='test note'
        print('PASS document verified after move and rename')
if __name__=='__main__':run()
