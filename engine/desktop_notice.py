"""Brief non-activating reminders. No votes or review actions.

The caller owns eligibility and duplicate suppression and runs this in a worker.
A display receipt only proves that a window was visible, never that a person read it.
"""
from __future__ import annotations

import html
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager

_LIFETIME = 4.0

_MAC = r"""
ObjC.import('AppKit'); ObjC.import('CoreGraphics'); ObjC.import('stdlib')
function run() {
    const raw = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile
    const data = JSON.parse(ObjC.unwrap($.NSString.alloc.initWithDataEncoding(raw, $.NSUTF8StringEncoding)))
    const app = $.NSApplication.sharedApplication
    app.setActivationPolicy($.NSApplicationActivationPolicyProhibited)
    const area = $.NSScreen.mainScreen.visibleFrame
    const margin = 16
    const width = Math.min(420, area.size.width - 2 * margin)
    const title = $.NSTextField.labelWithString($('Skill-Forge'))
    title.font = $.NSFont.boldSystemFontOfSize(13)
    title.textColor = $.NSColor.secondaryLabelColor
    const text = $.NSTextField.wrappingLabelWithString($(data.line.replace(/^\[Skill-Forge\] /i, '')))
    text.font = $.NSFont.systemFontOfSize(14)
    text.textColor = $.NSColor.labelColor
    const column = width - 2 * margin
    text.preferredMaxLayoutWidth = column
    const textHeight = Math.ceil(text.cell.cellSizeForBounds($.NSMakeRect(0, 0, column, 4000)).height)
    const height = 2 * margin + textHeight + 24
    if (column < 150 || height > area.size.height - 2 * margin) return
    const panel = $.NSPanel.alloc.initWithContentRectStyleMaskBackingDefer(
        $.NSMakeRect(area.origin.x + area.size.width - width - margin, area.origin.y + margin,
                     width, height),
        $.NSWindowStyleMaskBorderless | $.NSWindowStyleMaskNonactivatingPanel,
        $.NSBackingStoreBuffered, false)
    panel.floatingPanel = true
    panel.level = $.NSFloatingWindowLevel
    panel.hidesOnDeactivate = false
    panel.ignoresMouseEvents = true
    panel.hasShadow = true
    panel.opaque = false
    panel.backgroundColor = $.NSColor.clearColor
    panel.collectionBehavior = $.NSWindowCollectionBehaviorCanJoinAllSpaces | $.NSWindowCollectionBehaviorFullScreenAuxiliary
    const back = $.NSBox.alloc.initWithFrame($.NSMakeRect(0, 0, width, height))
    back.boxType = $.NSBoxCustom
    back.titlePosition = $.NSNoTitle
    back.cornerRadius = 12
    back.borderColor = $.NSColor.separatorColor
    back.fillColor = $.NSColor.windowBackgroundColor
    back.contentViewMargins = $.NSMakeSize(0, 0)
    panel.contentView = back
    title.frame = $.NSMakeRect(margin, margin + textHeight + 6, column, 18)
    text.frame = $.NSMakeRect(margin, margin, column, textHeight)
    back.addSubview(title)
    back.addSubview(text)

    const pid = $.NSProcessInfo.processInfo.processIdentifier
    const onScreen = () => {
        if (!panel.isVisible) return false
        const windows = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(17, 0))) || []
        // JXA can return the panel number as a string and CoreGraphics as a number.
        return windows.some(j => Number(j.kCGWindowNumber) === Number(panel.windowNumber) &&
            Number(j.kCGWindowOwnerPID) === Number(pid) && j.kCGWindowAlpha > 0 &&
            j.kCGWindowBounds.Width > 0 && j.kCGWindowBounds.Height > 0)
    }
    const start = Date.now()
    let since = null, confirmed = false
    const tick = () => {
        const now = Date.now()
        if (now - start >= 4000) $.exit(0)
        if (confirmed) return
        if (!onScreen()) { since = null; return }
        if (since === null) since = now
        if (now - since >= 300) {
            confirmed = true
            $.NSFileHandle.fileHandleWithStandardOutput.writeData($('displayed\n').dataUsingEncoding($.NSUTF8StringEncoding))
        }
    }
    ObjC.registerSubclass({name: 'SkillForgeNotice', superclass: 'NSObject', methods: {
        'tick:': {types: ['void', ['id']], implementation: tick},
    }})
    const target = $.SkillForgeNotice.alloc.init
    $.NSTimer.scheduledTimerWithTimeIntervalTargetSelectorUserInfoRepeats(0.1, target, 'tick:', null, true)
    panel.orderFrontRegardless
    app.run
}
"""


def _mac(line, current, displayed):
    payload = json.dumps({"line": line}).encode("ascii")
    end = time.monotonic() + 5
    child = subprocess.Popen(["/usr/bin/osascript", "-l", "JavaScript", "-e", _MAC],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    confirmed = False
    try:
        while (remaining := end - time.monotonic()) > 0:
            try:
                data, _ = child.communicate(input=payload, timeout=min(0.2, remaining))
                finished = True
            except subprocess.TimeoutExpired as wait:
                # communicate resumes reading the same pipes and retains previous output.
                payload = None
                data, finished = wait.output, False
            if not current():
                return "superseded"
            if not confirmed and data == b"displayed\n":
                confirmed = True
                displayed()
            if finished:
                break
    finally:
        if child.poll() is None:
            try:
                child.kill()
                child.communicate(timeout=0.4)
            except (OSError, subprocess.TimeoutExpired):
                pass
    return "displayed" if confirmed else "unconfirmed"


def _watch(visible, current, displayed):
    """Require 300 ms of continuous visibility and keep checking for cancellation."""
    end = time.monotonic() + _LIFETIME
    since = None
    confirmed = False
    while (now := time.monotonic()) < end:
        if not current():
            return "superseded"
        if not visible():
            since = None
        elif since is None:
            since = now
        elif not confirmed and now - since >= 0.3:
            confirmed = True
            displayed()
        time.sleep(0.1)
    return "displayed" if confirmed else "unconfirmed"


def _x11(line, current, displayed):
    try:
        import tkinter as tk
    except ImportError:
        return "unavailable"

    class Window(tk.Tk):
        def readprofile(self, *args):
            # Tk otherwise looks for Python and Tcl startup scripts in HOME.
            pass

    try:
        root = Window(className="SkillForge")
    except tk.TclError:
        return "unavailable"
    try:
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        tk.Label(root, text=line, background="#20314a", foreground="white", justify="left",
                 wraplength=380, padx=16, pady=14, takefocus=False).pack()
        root.update_idletasks()
        x = root.winfo_screenwidth() - root.winfo_reqwidth() - 16
        y = root.winfo_screenheight() - root.winfo_reqheight() - 16
        if min(x, y) < 0:
            return "unavailable"
        root.geometry(f"+{x}+{y}")
        unobscured = False

        def visibility(event):
            nonlocal unobscured
            unobscured = event.state != "VisibilityFullyObscured"

        def visible():
            root.update()
            return unobscured and root.winfo_viewable() and root.winfo_width() > 1 and root.winfo_height() > 1

        root.bind("<Visibility>", visibility)
        if not current():
            return "superseded"
        root.deiconify()
        root.lift()
        return _watch(visible, current, displayed)
    except tk.TclError:
        return "unconfirmed"
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass


def _linux(line, current, displayed):
    if os.environ.get("DISPLAY"):
        outcome = _x11(line, current, displayed)
        if outcome != "unavailable":
            return outcome
    # Wayland without XWayland, or no Tk. The daemon may accept a message
    # even on a muted desktop. Its exit status cannot certify visibility.
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return "unavailable"
    if not current():
        return "superseded"
    try:
        result = subprocess.run(["/usr/bin/notify-send", "-t", "4000", "--", "Skill-Forge", html.escape(line)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
    except subprocess.TimeoutExpired:
        return "unconfirmed"
    if not current():
        return "superseded"
    return "emitted" if result.returncode == 0 else "unavailable"


def _interactive_desktop():
    """Reject service desktops and locked or switched-away Windows sessions."""
    import ctypes as c
    from ctypes import wintypes as w

    user = c.WinDLL("user32")
    user.OpenInputDesktop.restype = user.GetThreadDesktop.restype = w.HDESK
    desktop = user.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS
    if not desktop:
        return False

    def name(handle):
        buf = c.create_unicode_buffer(256)
        size = w.DWORD()
        if handle and user.GetUserObjectInformationW(w.HDESK(handle), 2, buf, c.sizeof(buf), c.byref(size)):
            return buf.value
        return ""

    try:
        own = name(user.GetThreadDesktop(c.WinDLL("kernel32").GetCurrentThreadId()))
        return bool(own and own == name(desktop))
    finally:
        user.CloseDesktop(w.HDESK(desktop))


@contextmanager
def _win32_window(line):
    """A built-in static label, initially hidden and transparent to mouse events."""
    import ctypes as c
    import textwrap
    from ctypes import wintypes as w

    user = c.WinDLL("user32", use_last_error=True)
    user.CreateWindowExW.restype = user.GetForegroundWindow.restype = w.HWND
    user.CreateWindowExW.argtypes = (w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                                    c.c_int, c.c_int, c.c_int, c.c_int,
                                    w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
    area = w.RECT()
    if not user.SystemParametersInfoW(48, 0, c.byref(area), 0):  # SPI_GETWORKAREA
        raise c.WinError(c.get_last_error())
    text = "\r\n" + "\r\n".join(textwrap.wrap(line, width=40))
    width = min(480, area.right - area.left - 32)
    height = 24 + 22 * (1 + text.count("\n"))
    if width < 250 or height > area.bottom - area.top - 32:
        raise OSError("No room for a notice")
    # WS_EX_NOACTIVATE | LAYERED | TRANSPARENT | TOOLWINDOW | TOPMOST
    ex_style = 0x08000000 | 0x80000 | 0x20 | 0x80 | 0x8
    # WS_POPUP | BORDER | SS_NOPREFIX | CENTER
    style = 0x80000000 | 0x800000 | 0x80 | 1
    hwnd = w.HWND(user.CreateWindowExW(ex_style, "STATIC", text, style,
                                      area.right - width - 16, area.bottom - height - 16,
                                      width, height, None, None, None, None))
    if not hwnd.value:
        raise c.WinError(c.get_last_error())

    def present():
        # HWND_TOPMOST with SWP_NOSIZE | NOMOVE | NOACTIVATE | SHOWWINDOW.
        if not user.SetWindowPos(hwnd, w.HWND(-1), 0, 0, 0, 0, 0x53):
            raise c.WinError(c.get_last_error())
        user.UpdateWindow(hwnd)

    def visible():
        msg = w.MSG()
        while user.PeekMessageW(c.byref(msg), hwnd, 0, 0, 1):
            user.TranslateMessage(c.byref(msg))
            user.DispatchMessageW(c.byref(msg))
        bounds = w.RECT()
        return bool(user.IsWindowVisible(hwnd) and not user.IsIconic(hwnd)
                    and user.GetForegroundWindow() != hwnd.value
                    and user.GetWindowRect(hwnd, c.byref(bounds))
                    and area.left <= bounds.left < bounds.right <= area.right
                    and area.top <= bounds.top < bounds.bottom <= area.bottom)

    try:
        if not user.SetLayeredWindowAttributes(hwnd, 0, 255, 2):  # LWA_ALPHA
            raise c.WinError(c.get_last_error())
        gdi = c.WinDLL("gdi32")
        gdi.GetStockObject.restype = w.HFONT
        user.SendMessageW(hwnd, 48, w.WPARAM(gdi.GetStockObject(17)), 1)  # WM_SETFONT, DEFAULT_GUI_FONT
        yield present, visible
    finally:
        user.DestroyWindow(hwnd)


def _windows(line, current, displayed):
    if not _interactive_desktop():
        return "unavailable"
    with _win32_window(line) as (present, visible):
        if not current():
            return "superseded"
        present()
        return _watch(lambda: visible() and _interactive_desktop(), current, displayed)


def show(line: str, current: Callable[[], bool], displayed: Callable[[], None]) -> str:
    """Notify once while current. Only an observed window calls displayed()."""
    if not isinstance(line, str) or not line.strip() or len(line) > 512 or not line.isprintable():
        return "unavailable"
    try:
        if not current():
            return "superseded"
        if sys.platform == "darwin":
            return _mac(line, current, displayed)
        if sys.platform.startswith("linux"):
            return _linux(line, current, displayed)
        if sys.platform == "win32":
            return _windows(line, current, displayed)
    except (OSError, RuntimeError, ValueError):
        return "unavailable"
    return "unavailable"
