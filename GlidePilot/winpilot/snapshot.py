"""Capture only the selected HWND for the optional single-window provider."""
import ctypes
from ctypes import wintypes
from PIL import Image
import win32gui as gui
import win32ui


def capture_window(hwnd,width,height):
    dc=gui.GetWindowDC(hwnd)
    try:
        source=win32ui.CreateDCFromHandle(dc)
        memory=source.CreateCompatibleDC()
        bitmap=win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(source,width,height)
        previous=memory.SelectObject(bitmap)
        try:
            if not ctypes.windll.user32.PrintWindow(wintypes.HWND(hwnd),wintypes.HDC(memory.GetSafeHdc()),2):
                raise RuntimeError('Windows could not capture this app.')
            return Image.frombytes('RGB',(width,height),bitmap.GetBitmapBits(True),'raw','BGRX',0,1)
        finally:
            memory.SelectObject(previous)
            memory.DeleteDC()
            gui.DeleteObject(bitmap.GetHandle())
    finally:
        gui.ReleaseDC(hwnd,dc)
