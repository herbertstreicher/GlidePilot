"""Calculator accepts physical keypad events. Keep the entire operation on its verified PID."""
import time,re
from direct_actions import expression
from providers import Cancelled

KEYPAD=dict(zip('0123456789.*+/-=',(82,83,84,85,86,87,88,89,91,92,65,67,69,75,78,81)))

def is_calculator(driver,pid):
    app=driver.running.runningApplicationWithProcessIdentifier_(pid)
    return bool(app and str(app.bundleIdentifier())=='com.apple.calculator'
                and str(app.bundleURL().path())=='/System/Applications/Calculator.app')

def calculate(driver,frame,value,valid):
    if not expression(value) or expression(value)!=value or not is_calculator(driver,frame.target_pid):
        raise ValueError('Invalid Calculator target or expression.')
    q=driver.q
    if not driver.input_allowed(frame.target_pid): raise RuntimeError("Permission to control this app is missing.")
    # Escape clears the current entry. Keypad Equals evaluates once, without submitting
    # a general Return to any window that may take focus.
    for code in [53]+[KEYPAD[c] for c in value+'=']:
        if not valid(): raise Cancelled()
        driver.guard_input(frame,None)
        if driver.foreground()[0]!=frame.target_pid: raise RuntimeError("Foreground app changed; action blocked.")
        down,up=[q.CGEventCreateKeyboardEvent(None,code,pressed) for pressed in (True,False)]
        if down is None or up is None: raise RuntimeError('Unable to create input event.')
        for event in (down,up): q.CGEventSetFlags(event,0 if code==53 else q.kCGEventFlagMaskNumericPad)
        if not valid(): raise Cancelled()
        q.CGEventPostToPid(frame.target_pid,down)
        q.CGEventPostToPid(frame.target_pid,up)
        time.sleep(.045)
    time.sleep(.18)

def visible_result(driver,frame,expected):
    """Look for the expected integer on this Calculator window, never in another app."""
    pid=frame.target_pid
    if driver.foreground()[0]!=pid or not is_calculator(driver,pid): return False
    driver.guard_input(frame,None)
    ax=driver.ax
    def attr(obj,key):
        err,value=ax.AXUIElementCopyAttributeValue(obj,key,None)
        if not err: return value
    stack=[attr(ax.AXUIElementCreateApplication(pid),'AXFocusedWindow')]
    # macOS groups digits using local thousands separators.
    groups=[expected[max(0,i-3):i] for i in range(len(expected),0,-3)]
    number=r'[ ,.\u00a0\u202f]?'.join(reversed(groups))
    pattern=re.compile(r'(?<![0-9-])'+number+r'(?![0-9])')
    for _ in range(100):
        if not stack: break
        el=stack.pop()
        if el is None: continue
        role=attr(el,'AXRole')
        if role in ('AXList','AXScrollBar','AXTable','AXOutline'): continue
        if role in ('AXTextField','AXStaticText','AXTextArea','AXGroup'):
            for key in ('AXValue','AXDescription','AXTitle'):
                if pattern.search(str(attr(el,key) or '')):
                    driver.guard_input(frame,None)
                    return driver.foreground()[0]==pid
        stack.extend(attr(el,'AXChildren') or [])
    return False
