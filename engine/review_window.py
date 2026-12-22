"""Interactive human decisions. Only the caller can record a vote or start an application."""
from __future__ import annotations

import sys

import proposal_review
import test_preparation


def _safe(value):
    return "".join(c if c.isprintable() else " " for c in str(value))


def _terminal(title, card, name, pt, automatic, validate):
    if sys.stdin is None or not sys.stdin.isatty():
        raise RuntimeError("Abra um terminal interativo." if pt else "Open an interactive terminal.")
    print("\n" + title + "\n" + card, flush=True)
    if not automatic:
        print("Sem edição anexada. A aplicação depende do agente." if pt else
              "No attached edit. Implementation requires the agent.")
    while True:
        action = input("[a] Aprovar   [r] Rejeitar   [Enter] Adiar   [q] Sair  " if pt else
                       "[a] Approve   [r] Reject   [Enter] Later   [q] Quit  ").strip().lower()
        if action in ("", "q"):
            return None if not action else "quit"
        if action not in ("a", "r"):
            continue
        who = name or input("Nome completo: " if pt else "Full name: ")
        reason = input("Motivo: " if pt else "Reason: ")
        if not validate(who.strip(), reason.strip()):
            return ("accepted" if action == "a" else "rejected", who, reason)
        print("Informe seu nome e um motivo de pelo menos 10 caracteres." if pt else
              "Enter your name and a reason of at least 10 characters.")
        name = ""


def draws(version):
    """The Python that comes with macOS brings Tk 8.5, which opens this window without text or buttons."""
    return sys.platform != "darwin" or version >= 8.6


def _bring_forward(root):
    """A window opened by a background process can start behind the others. A hidden one stays hidden."""
    if root.state() == "normal":
        root.lift()
        root.attributes("-topmost", True)
        root.after(500, lambda: root.attributes("-topmost", False))


def ask(prop, position, total, name, language, terminal, validate):
    pt = language == "pt-BR"
    automatic = "change" in prop or (test_preparation.requested(prop) and test_preparation.enabled())
    title = f"Skill-Forge   {position} {'de' if pt else 'of'} {total}   ·   {_safe(prop.get('skill', ''))}"
    summary = proposal_review.decision_summary(prop, language)
    opinion = proposal_review.headline(summary)
    details = (_safe(prop["slug"]) + "\n" + _safe(prop.get("title", "")) + "\n\n"
               + proposal_review.details(prop, summary))
    if not terminal:
        try:
            import tkinter as tk
            from tkinter import ttk
            from tkinter.scrolledtext import ScrolledText
        except ImportError:
            terminal = True
        else:
            try:
                if draws(tk.TkVersion):
                    root = tk.Tk()
                else:
                    terminal = True
            except (tk.TclError, RuntimeError, OSError):
                terminal = True
    if terminal:
        # The question stays next to the opinion even after printing a long replacement file.
        return _terminal(title, details + "\n\n" + opinion, name, pt, automatic, validate)
    result = "quit"
    try:
        root.title(title)
        root.geometry(f"{min(790, root.winfo_screenwidth() - 60)}x{min(680, root.winfo_screenheight() - 100)}")
        box = ttk.Frame(root, padding=14)
        box.pack(fill="both", expand=True)
        box.columnconfigure(1, weight=1)
        box.rowconfigure(1, weight=1)
        if automatic:
            hint = ("Você pode decidir em sequência. As edições aprovadas seguem em segundo plano." if pt else
                    "Keep reviewing. Approved edits run in the background.")
        else:
            hint = ("Sem edição anexada. A aplicação depende do agente." if pt else
                    "No attached edit. Implementation requires the agent.")
        ttk.Label(box, text=opinion + "\n\n" + hint, wraplength=min(735, root.winfo_screenwidth() - 110),
                  justify="left").grid(row=0, columnspan=2, sticky="w")
        body = ScrolledText(box, wrap="word", padx=10, pady=10, width=40, height=8, font="TkDefaultFont")
        body.grid(row=1, columnspan=2, sticky="nsew", pady=12)
        body.insert("1.0", details)
        body.configure(state="disabled")
        who, why = ttk.Entry(box), ttk.Entry(box)
        who.insert(0, name)
        for row, label, entry in ((2, "Nome completo" if pt else "Full name", who),
                                  (3, "Motivo" if pt else "Reason", why)):
            ttk.Label(box, text=label).grid(row=row, column=0, sticky="w", padx=(0, 10))
            entry.grid(row=row, column=1, sticky="ew", pady=3)
        notice = ttk.Label(box, text="Mínimo de 10 caracteres no motivo." if pt else "Use at least 10 characters for the reason.")
        notice.grid(row=4, columnspan=2, sticky="w", pady=6)
        buttons = ttk.Frame(box)
        buttons.grid(row=5, columnspan=2, sticky="e")

        def choose(action):
            nonlocal result
            if action is None:
                result = None
            else:
                by, reason = who.get().strip(), why.get().strip()
                if validate(by, reason):
                    notice.configure(text="Confira o nome e o motivo da decisão." if pt else
                                     "Check the person's name and decision reason.")
                    return
                result = action, by, reason
            root.quit()

        approve = ("Aprovar e aplicar" if pt else "Approve and apply") if automatic else ("Aprovar" if pt else "Approve")
        for text, choice in (("Adiar" if pt else "Later", None), ("Rejeitar" if pt else "Reject", "rejected"),
                             (approve, "accepted")):
            ttk.Button(buttons, text=text, command=lambda val=choice: choose(val)).pack(side="left", padx=4)
        root.protocol("WM_DELETE_WINDOW", root.quit)
        root.bind("<Escape>", lambda _event: choose(None))
        (why if name else who).focus_set()
        _bring_forward(root)
        root.mainloop()
        return result
    finally:
        root.destroy()
