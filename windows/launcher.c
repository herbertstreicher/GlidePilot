#define UNICODE
#define _UNICODE
#include <windows.h>
#include <wchar.h>

/* Portable launch, relative to this executable. No shell or PATH lookup. */
int WINAPI wWinMain(HINSTANCE here,HINSTANCE previous,LPWSTR arguments,int show) {
    wchar_t root[32768], exe[32768], cmd[32768];
    DWORD n=GetModuleFileNameW(NULL,root,32768);
    if(!n || n>15000 || !wcsrchr(root,L'\\')) return 1;
    *wcsrchr(root,L'\\')=0;
    swprintf(exe,32768,L"%ls\\python\\pythonw.exe",root);
    swprintf(cmd,32768,L"\"%ls\" -I -B \"%ls\\app\\launch.py\"",exe,root);
    STARTUPINFOW startup={0};
    startup.cb=sizeof(startup);
    PROCESS_INFORMATION proc={0};
    if(!CreateProcessW(exe,cmd,NULL,NULL,FALSE,0,NULL,root,&startup,&proc)){
        MessageBoxW(NULL,L"Extract the complete GlidePilot folder before opening the app.",L"GlidePilot",MB_ICONERROR);
        return 1;
    }
    CloseHandle(proc.hThread);
    CloseHandle(proc.hProcess);
    return 0;
}
