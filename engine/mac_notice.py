"""A small macOS notice, the same over every agent, that a skill improvement awaits a decision.

Most agents do not let an extension draw this kind of card. The notice belongs to macOS: it follows the
window of the agent in use, hides when another app comes to the front and never takes the keyboard. On
any other system nothing opens.

It only notifies. "Read and decide" opens the review window that already exists, and the vote is cast there.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import kit_io
import notice_state
import paths
import preferences
import proposal_review
import second_opinion

# Codex, Antigravity, Claude Code, Cursor and Grok. Hermes runs in a terminal.
AGENTS = ("com.openai.codex", "com.google.antigravity", "com.google.antigravity-ide", "com.anthropic.claudefordesktop",
          "com.todesktop.230313mzl4w4u92", "com.anysphere.sand")
# In a terminal the notice needs one of these agents to be running.
TERMINALS = ("com.apple.Terminal", "com.mitchellh.ghostty", "com.googlecode.iterm2", "dev.warp.Warp-Stable")
PROGRAMS = ("codex", "agy", "claude", "cursor-agent", "grok", "hermes")
SNOOZE_S = notice_state.SNOOZE_S
LIFE_S = 2 * 3600  # Then the process ends, and the next event of an agent opens the notice again.

_WINDOW = r"""
ObjC.import('AppKit'); ObjC.import('CoreGraphics'); ObjC.import('stdlib')
function run() {
    const raw = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile
    const d = JSON.parse(ObjC.unwrap($.NSString.alloc.initWithDataEncoding(raw, $.NSUTF8StringEncoding)))
    const app = $.NSApplication.sharedApplication
    // Prohibited, never accessory: opened by a child of the front app, an accessory becomes the active app and
    // takes the keyboard from whoever is typing. The window still appears and still receives the click.
    app.setActivationPolicy($.NSApplicationActivationPolicyProhibited)
    const system = Application.currentApplication()
    system.includeStandardAdditions = true
    const finish = (text) => {
        $.NSFileHandle.fileHandleWithStandardOutput.writeData($(text + '\n').dataUsingEncoding($.NSUTF8StringEncoding))
        $.exit(0)
    }
    const W = 380, M = 16
    ObjC.registerSubclass({name: 'SkillForgeButton', superclass: 'NSButton', methods: {
        'acceptsFirstMouse:': {types: ['bool', ['id']], implementation: () => true},
    }})
    const label = (text, font, color) => {
        const t = $.NSTextField.wrappingLabelWithString($(text))
        t.font = font
        t.textColor = color
        t.selectable = false
        t.preferredMaxLayoutWidth = W - 2 * M
        const height = Math.ceil(t.cell.cellSizeForBounds($.NSMakeRect(0, 0, W - 2 * M, 4000)).height)
        return {view: t, height: height}
    }
    const items = [[label(d.title, $.NSFont.boldSystemFontOfSize(14), $.NSColor.labelColor), 10]]
    for (const [title, text] of d.blocks) {
        items.push([label(title, $.NSFont.boldSystemFontOfSize(11), $.NSColor.secondaryLabelColor), 1])
        items.push([label(text, $.NSFont.systemFontOfSize(13), $.NSColor.labelColor), 9])
    }
    const height = items.reduce((sum, [i, gap]) => sum + i.height + gap, 0) + 2 * M + 34
    const panel = $.NSPanel.alloc.initWithContentRectStyleMaskBackingDefer(
        $.NSMakeRect(0, 0, W, height), $.NSWindowStyleMaskBorderless | $.NSWindowStyleMaskNonactivatingPanel,
        $.NSBackingStoreBuffered, false)
    panel.floatingPanel = true
    panel.level = $.NSFloatingWindowLevel
    panel.hidesOnDeactivate = false
    panel.hasShadow = true
    panel.opaque = false
    panel.backgroundColor = $.NSColor.clearColor
    panel.collectionBehavior = $.NSWindowCollectionBehaviorCanJoinAllSpaces | $.NSWindowCollectionBehaviorFullScreenAuxiliary
    panel.title = $(d.title)
    const back = $.NSBox.alloc.initWithFrame($.NSMakeRect(0, 0, W, height))
    back.boxType = $.NSBoxCustom
    back.titlePosition = $.NSNoTitle
    back.cornerRadius = 12
    back.borderColor = $.NSColor.separatorColor
    back.fillColor = $.NSColor.windowBackgroundColor
    back.contentViewMargins = $.NSMakeSize(0, 0)
    panel.contentView = back
    let y = height - M
    for (const [i, gap] of items) {
        y -= i.height
        i.view.frame = $.NSMakeRect(M, y, W - 2 * M, i.height)
        back.addSubview(i.view)
        y -= gap
    }
    const running = {at: 0, names: []}
    const place = () => {
        const front = $.NSWorkspace.sharedWorkspace.frontmostApplication
        if (!front || front.isNil()) return null
        const id = ObjC.unwrap(front.bundleIdentifier) || ''
        if (d.terminals.includes(id)) {
            if (Date.now() - running.at > 5000) {
                const list = system.doShellScript('/bin/ps -axo pid=,tty=,comm=')
                running.names = []
                for (const line of list.split(/[\r\n]+/)) {
                    const parts = line.trim().split(/\s+/)
                    if (parts.length < 3 || parts[1].startsWith('?')) continue
                    running.names.push(parts.slice(2).join(' ').split('/').pop())
                    // The Hermes launcher can run as Python. Match its specific process only.
                    if (d.hermesPid && Number(parts[0]) === d.hermesPid) running.names.push('hermes')
                }
                running.at = Date.now()
            }
            if (!d.programs.some(p => running.names.includes(p))) return null
        } else if (!d.agents.includes(id)) return null
        const windows = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(17, 0))) || []
        const own = windows.find(w => w.kCGWindowOwnerPID === front.processIdentifier && w.kCGWindowLayer === 0
            && w.kCGWindowBounds.Width > 400 && w.kCGWindowBounds.Height > 300)
        const total = $.NSScreen.screens.objectAtIndex(0).frame.size.height
        const area = $.NSScreen.mainScreen.visibleFrame
        const right = own ? own.kCGWindowBounds.X + own.kCGWindowBounds.Width : area.origin.x + area.size.width
        const top = own ? total - own.kCGWindowBounds.Y - 44 : area.origin.y + area.size.height
        return $.NSMakePoint(right - W - 16, top - height - 8)
    }
    const start = Date.now()
    let visible = false
    const tick = () => {
        if (Date.now() - start >= d.life * 1000) finish('expired')
        const where = place()
        if (where) {
            panel.setFrameOrigin(where)
            if (!visible) panel.orderFrontRegardless
        } else if (visible) panel.orderOut(null)
        visible = Boolean(where)
    }
    ObjC.registerSubclass({name: 'SkillForgeTarget', superclass: 'NSObject', methods: {
        'decide:': {types: ['void', ['id']], implementation: () => finish('decide')},
        'later:': {types: ['void', ['id']], implementation: () => finish('later')},
        'tick:': {types: ['void', ['id']], implementation: tick},
    }})
    const target = $.SkillForgeTarget.alloc.init
    const button = (text, action, x, width) => {
        const b = $.SkillForgeButton.alloc.initWithFrame($.NSMakeRect(x, M - 4, width, 30))
        b.title = $(text)
        b.bezelStyle = $.NSBezelStyleRounded
        b.target = target
        b.action = action
        back.addSubview(b)
    }
    if (d.decide) button(d.decide, 'decide:', W - M - 140, 140)
    button(d.later, 'later:', d.decide ? W - M - 140 - 8 - 90 : W - M - 90, 90)
    $.NSTimer.scheduledTimerWithTimeIntervalTargetSelectorUserInfoRepeats(1, target, 'tick:', null, true)
    tick()
    app.run
}
"""


def enabled() -> bool:
    return sys.platform == "darwin" and preferences.choice("notice", os.environ.get("SKILLFORGE_NOTICE")) != "off"


def _card(proposal: dict, pt: bool, blocks: list, later: str, decide: str) -> dict:
    pid = os.environ.get("SKILLFORGE_HERMES_PID", "")
    hermes = int(pid) if pid.isascii() and pid.isdigit() and len(pid) <= 10 else 0
    return {"slug": proposal["slug"], "hermesPid": hermes,
            "title": ("Melhoria de skill: " if pt else "Skill improvement: ") + str(proposal.get("skill", "")),
            "blocks": [block for block in blocks if block[1]], "later": later, "decide": decide,
            "agents": list(AGENTS), "terminals": list(TERMINALS), "programs": list(PROGRAMS), "life": LIFE_S}


def content(proposal: dict) -> dict:
    """The same summary every other screen shows, in short blocks."""
    summary = proposal_review.decision_summary(proposal)
    pt = summary["language"] == "pt-BR"
    second = summary.get("second_opinion", {})
    verdict = {"approve": "aprovar", "reject": "rejeitar"}[summary["recommendation"]] if pt else summary["recommendation"]
    return _card(proposal, pt, [
        ["O que muda" if pt else "What changes", summary["what"]], ["Por que" if pt else "Why", summary["why"]],
        [("Recomendação: " if pt else "Recommendation: ") + verdict, summary["reason"]],
        ["Segunda opinião" if pt else "Second opinion", second.get("note", "")],
        ["Principal objeção" if pt else "Strongest objection", second.get("objection", "")],
    ], "Adiar" if pt else "Later", "Ler e decidir" if pt else "Read and decide")


def _not_opened(proposal: dict) -> dict:
    """A click that does nothing would look like a decision."""
    pt = proposal_review.language(proposal, "") == "pt-BR"
    command = 'python3 "%s" --review %s --terminal' % (_engine(), proposal["slug"])
    return _card(proposal, pt, [
        ["A janela de revisão não abriu" if pt else "The review window did not open",
         ("Nada foi decidido. Rode em um terminal: " if pt else "Nothing was decided. Run in a terminal: ") + command],
    ], "OK", "")


def ask(card: dict, valid) -> str:
    """decide, later, expired, superseded (decided elsewhere) or failed."""
    try:
        window = subprocess.Popen(["/usr/bin/osascript", "-l", "JavaScript", "-e", _WINDOW], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8")
    except OSError:
        return "failed"
    text = json.dumps(card)
    while True:
        try:
            out, _ = window.communicate(input=text, timeout=5)
        except subprocess.TimeoutExpired:
            text = None
            if valid():
                continue
            window.terminate()
            window.communicate()
            return "superseded"
        answer = out.strip()
        return answer if window.returncode == 0 and answer in ("decide", "later", "expired") else "failed"


def _engine() -> Path:
    return Path(__file__).resolve().with_name("session_learning.py")


def review(proposal: dict) -> bool:
    """Open the review window. The agent that caused the notice leaves no trace in the voter's environment."""
    signals = {key for keys in second_opinion.SIGNALS.values() for key in keys}
    env = {key: value for key, value in os.environ.items() if key not in signals}
    env.pop("SKILLFORGE_HERMES_PID", None)
    env["PATH"] = os.pathsep.join([env.get("PATH", os.defpath), *second_opinion.extra_path()])
    done = subprocess.run([sys.executable, "-B", str(_engine()), "--review", proposal["slug"],
                           "--language", proposal_review.language(proposal, "")],
                          env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return done.returncode == 0


def _snoozed_file() -> Path:
    return notice_state.snoozed_file()


def _lock_file() -> Path:
    return paths.state_dir() / ".notice.lock"


def _cycle(queue, decide=review, clock=time.time) -> None:
    """One proposal at a time. Another agent may have decided or postponed it."""
    def waiting():
        items = queue()
        try:
            return notice_state.available(items, clock=clock)
        except OSError:
            return []  # Unable to check whether the user postponed this card.

    def versions():
        return {second_opinion.version(proposal) for proposal in waiting()}

    while True:
        for proposal in waiting():
            version = second_opinion.version(proposal)
            record = second_opinion.read(proposal)
            if not (record and record["state"] == "running"):
                break
        else:
            return
        answer = ask(content(proposal), lambda: version in versions())
        if answer in ("expired", "failed"):
            return
        # A nonzero exit after a vote is about applying it, and --pending reports that.
        if answer == "decide" and not decide(proposal) and version in versions():
            ask(_not_opened(proposal), lambda: version in versions())
            return  # Leave the proposal available without reopening it in this loop.
        if answer != "superseded" and version in versions():
            try:
                notice_state.snooze(proposal, clock=clock)
            except OSError:
                return  # Do not ask again in a loop if the deadline could not be stored.


def show(queue) -> bool:
    """`queue` returns the intact pending proposals. Whoever finds a notice open leaves: that one reads the queue again."""
    def current():
        return queue() if paths.follow_up_allowed() else []

    if not enabled() or not current():
        return False
    for attempt in range(3):
        if attempt:
            time.sleep(1)
        with kit_io.try_lock(_lock_file()) as mine:
            if mine:
                _cycle(current)
                return True
    return False
