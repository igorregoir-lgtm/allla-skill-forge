"""Interactive human decisions. Only the caller can record a vote or start an application.

Every screen shows the same text and the same three choices, whichever agent made the proposal. The name is
asked once on each computer, because the ledger records who decided. The reason is optional, and the record
says when nobody wrote one.

macOS uses its own dialog: the toolkit that comes with its Python opens an empty window. Other systems use Tk.
"""
from __future__ import annotations

import json
import subprocess
import sys

import proposal_review
import test_preparation

# The text goes in by stdin as data, never inside the code or the arguments of the process.
_DIALOG = r"""
ObjC.import('AppKit')
function run() {
    const raw = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile
    const d = JSON.parse(ObjC.unwrap($.NSString.alloc.initWithDataEncoding(raw, $.NSUTF8StringEncoding)))
    const app = $.NSApplication.sharedApplication
    if (!Number($.NSScreen.screens.count)) throw Error('no screen')
    // The person asked for this window, so unlike the notice it may take the keyboard.
    app.setActivationPolicy($.NSApplicationActivationPolicyAccessory)
    const W = 580, ROW = 32, LABEL = 150
    const alert = $.NSAlert.alloc.init
    alert.messageText = d.title
    alert.informativeText = (d.problem ? d.problem + '\n\n' : '') + d.opinion
    const fields = [], rows = [[d.name_label, ''], [d.reason_label, d.reason]].filter(r => r[0])
    const box = $.NSView.alloc.initWithFrame($.NSMakeRect(0, 0, W, 260 + rows.length * ROW))
    const scroll = $.NSTextView.scrollableTextView
    scroll.setFrame($.NSMakeRect(0, rows.length * ROW + 4, W, 256))
    const text = scroll.documentView
    text.editable = false
    text.font = $.NSFont.systemFontOfSize(13)
    text.textContainerInset = $.NSMakeSize(8, 8)
    text.string = d.details
    text.scrollRangeToVisible($.NSMakeRange(0, 0))
    box.addSubview(scroll)
    rows.forEach(([label, value], i) => {
        const y = (rows.length - 1 - i) * ROW
        const name = $.NSTextField.labelWithString(label)
        name.frame = $.NSMakeRect(0, y + 3, LABEL - 8, 20)
        box.addSubview(name)
        const field = $.NSTextField.alloc.initWithFrame($.NSMakeRect(LABEL, y, W - LABEL, 24))
        field.stringValue = value
        box.addSubview(field)
        fields.push(field)
    })
    alert.accessoryView = box
    const later = alert.addButtonWithTitle(d.later)
    alert.addButtonWithTitle(d.reject)
    alert.addButtonWithTitle(d.approve)
    later.keyEquivalent = '\u001b'
    alert.window.defaultButtonCell = later.cell
    alert.layout
    alert.window.initialFirstResponder = fields[0]
    if (d.probe) return 'ready'
    app.activateIgnoringOtherApps(true)
    const action = {1000: 'later', 1001: 'rejected', 1002: 'accepted'}[Number(alert.runModal)] || ''
    const typed = fields.map(f => ObjC.unwrap(f.stringValue))
    return JSON.stringify({action: action, name: d.name_label ? typed[0] : '', reason: typed[typed.length - 1]})
}
"""


class _NoWindow(RuntimeError):
    """This computer cannot show the window now. The terminal takes over."""


def _safe(value):
    return "".join(c if c.isprintable() else " " for c in str(value))


def _screen(prop, position, total, name, language):
    """What every screen shows, in one place, so that no two of them drift apart."""
    pt = language == "pt-BR"
    automatic = "change" in prop or (test_preparation.requested(prop) and test_preparation.enabled())
    summary = proposal_review.decision_summary(prop, language)
    if automatic:
        hint = ("Você pode decidir em sequência. As edições aprovadas seguem em segundo plano." if pt else
                "Keep reviewing. Approved edits run in the background.")
    else:
        hint = ("Sem edição anexada. A aplicação depende do agente." if pt else
                "No attached edit. Implementation requires the agent.")
    who = ("\n" + ("Decisão em nome de " if pt else "Deciding as ") + _safe(name) + ".") if name else ""
    return {
        "title": f"Skill-Forge   {position} {'de' if pt else 'of'} {total}   ·   {_safe(prop.get('skill', ''))}",
        "opinion": proposal_review.headline(summary) + "\n\n" + hint + who,
        "details": (_safe(prop["slug"]) + "\n" + _safe(prop.get("title", "")) + "\n\n"
                    + proposal_review.details(prop, summary)),
        "later": "Adiar" if pt else "Later", "reject": "Rejeitar" if pt else "Reject",
        "approve": ("Aprovar e aplicar" if pt else "Approve and apply") if automatic else ("Aprovar" if pt else "Approve"),
        "name_label": "" if name else ("Nome completo" if pt else "Full name"),
        "reason_label": "Motivo (opcional)" if pt else "Reason (optional)", "reason": "", "problem": "",
    }


def _vote(action, who, reason, pt, validate):
    """None when the name is not a person's. A missing or very short reason never stops the vote."""
    who, reason = who.strip(), " ".join(reason.split())
    if validate(who, reason):
        if reason:
            reason = ("Decisão tomada na revisão. Nota: " if pt else "Decided in the review. Note: ") + reason
        else:
            reason = ("Decisão tomada na revisão, sem motivo escrito." if pt else
                      "Decided in the review, without a written reason.")
    return None if validate(who, reason) else (action, who, reason)


def _problem(pt):
    return ("Informe o nome completo de quem decide." if pt else "Enter the full name of the person deciding.")


def _native(screen, name, pt, validate):
    while True:
        try:
            done = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", _DIALOG], input=json.dumps(screen),
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", check=False)
            reply = json.loads(done.stdout)
            action, typed, reason = reply["action"], reply["name"], reply["reason"]
        except (OSError, ValueError, KeyError, TypeError):
            raise _NoWindow from None
        if done.returncode or action not in ("later", "rejected", "accepted"):
            raise _NoWindow
        if action == "later":
            return None
        vote = _vote(action, name or typed, reason, pt, validate)
        if vote:
            return vote
        # Keep what was written: only the name has to be typed again.
        screen = dict(screen, problem=_problem(pt), reason=reason)


def _tk(screen, name, pt, validate):
    try:
        import tkinter as tk
        from tkinter import ttk
        from tkinter.scrolledtext import ScrolledText
    except ImportError:
        raise _NoWindow from None
    try:
        root = tk.Tk()
    except (tk.TclError, RuntimeError, OSError):
        raise _NoWindow from None
    result = "quit"
    try:
        root.title(screen["title"])
        root.geometry(f"{min(790, root.winfo_screenwidth() - 60)}x{min(680, root.winfo_screenheight() - 100)}")
        box = ttk.Frame(root, padding=14)
        box.pack(fill="both", expand=True)
        box.columnconfigure(1, weight=1)
        box.rowconfigure(1, weight=1)
        ttk.Label(box, text=screen["opinion"], wraplength=min(735, root.winfo_screenwidth() - 110),
                  justify="left").grid(row=0, columnspan=2, sticky="w")
        body = ScrolledText(box, wrap="word", padx=10, pady=10, width=40, height=8, font="TkDefaultFont")
        body.grid(row=1, columnspan=2, sticky="nsew", pady=12)
        body.insert("1.0", screen["details"])
        body.configure(state="disabled")
        fields = {}
        for row, key in ((2, "name_label"), (3, "reason_label")):
            if screen[key]:
                fields[key] = ttk.Entry(box)
                ttk.Label(box, text=screen[key]).grid(row=row, column=0, sticky="w", padx=(0, 10))
                fields[key].grid(row=row, column=1, sticky="ew", pady=3)
        notice = ttk.Label(box, text="")
        notice.grid(row=4, columnspan=2, sticky="w", pady=6)
        buttons = ttk.Frame(box)
        buttons.grid(row=5, columnspan=2, sticky="e")

        def choose(action):
            nonlocal result
            if action is None:
                result = None
            else:
                typed = name or fields["name_label"].get()
                vote = _vote(action, typed, fields["reason_label"].get(), pt, validate)
                if not vote:
                    notice.configure(text=_problem(pt))
                    return
                result = vote
            root.quit()

        for key, choice in (("later", None), ("reject", "rejected"), ("approve", "accepted")):
            ttk.Button(buttons, text=screen[key], command=lambda val=choice: choose(val)).pack(side="left", padx=4)
        root.protocol("WM_DELETE_WINDOW", root.quit)
        root.bind("<Escape>", lambda _event: choose(None))
        next(iter(fields.values())).focus_set()
        root.mainloop()
        return result
    finally:
        root.destroy()


def _terminal(screen, name, pt, validate):
    if sys.stdin is None or not sys.stdin.isatty():
        raise RuntimeError("Abra um terminal interativo." if pt else "Open an interactive terminal.")
    # The question stays next to the opinion even after printing a long replacement file.
    print("\n" + screen["title"] + "\n" + screen["details"] + "\n\n" + screen["opinion"], flush=True)
    while True:
        action = input(f"[a] {screen['approve']}   [r] {screen['reject']}   [Enter] {screen['later']}   "
                       + ("[q] Sair  " if pt else "[q] Quit  ")).strip().lower()
        if action in ("", "q"):
            return None if not action else "quit"
        if action not in ("a", "r"):
            continue
        who = name or input(screen["name_label"] + ": ")
        vote = _vote("accepted" if action == "a" else "rejected", who, input(screen["reason_label"] + ": "), pt, validate)
        if vote:
            return vote
        print(_problem(pt))


def ask(prop, position, total, name, language, terminal, validate):
    pt = language == "pt-BR"
    screen = _screen(prop, position, total, name, language)
    if not terminal:
        try:
            return (_native if sys.platform == "darwin" else _tk)(screen, name, pt, validate)
        except _NoWindow:
            pass
    return _terminal(screen, name, pt, validate)
