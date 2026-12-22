#!/usr/bin/env python3
"""Choices a person saves for this installation, for the features that send text out or open a notice.

    python3 engine/preferences.py                       # show the current choices
    python3 engine/preferences.py second-opinion on     # asks for confirmation in a terminal
    python3 engine/preferences.py notice off
    python3 engine/preferences.py reviewer off          # forget the saved name, the next review asks again

An app that starts the hooks may not pass the variables of your shell along, so the choice is also kept
in the data folder. An environment variable wins over the saved choice.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_io  # noqa: E402
import paths  # noqa: E402
from exitcodes import EXIT_ERROR, EXIT_REFUSED  # noqa: E402

NAMES = ("second-opinion", "notice")
_ON, _OFF = ("on", "1", "yes", "true"), ("off", "0", "no", "false")

DISCLOSURE = {
    "en": """Turning this on sends text from this computer to another provider.

What is sent   each pending proposal, the evidence written by the agent, the proposed edit and the
               SKILL.md it would change. Keys, long numbers, e-mail addresses and the path of your home
               folder are removed first. Any other private text in them is not recognized.
Who gets it    OpenAI through Codex CLI, or Anthropic through Claude Code, with the accounts signed in
               on this computer. A program that is not installed receives nothing.
What it costs  quota from your own plan. At most four rounds for each version of a proposal.
What it does   it can change the recommendation on the card. The vote stays with you.
""",
    "pt-BR": """Ao ligar, este computador passa a enviar texto a outro provedor.

O que vai      cada proposta pendente, a evidência escrita pelo agente, a edição proposta e o SKILL.md que
               ela mudaria. Chaves, números longos, e-mails e o caminho da sua pasta pessoal saem antes do
               envio. Qualquer outro texto privado neles não é reconhecido.
Quem recebe    a OpenAI pelo Codex CLI, ou a Anthropic pelo Claude Code, com as contas conectadas neste
               computador. Um programa que não está instalado não recebe nada.
Quanto custa   cota do seu próprio plano. No máximo quatro rodadas para cada versão de uma proposta.
O que faz      pode mudar a recomendação do cartão. O voto continua sendo seu.
""",
}


def _file() -> Path:
    return paths.data_dir() / "preferences.json"


def _saved() -> dict:
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(saved, dict):
        return {}
    known = {name: saved[name] for name in NAMES if saved.get(name) in ("on", "off")}
    if isinstance(saved.get("reviewer"), str) and saved["reviewer"].strip():
        known["reviewer"] = saved["reviewer"].strip()
    return known


def choice(name: str, variable: Optional[str]) -> str:
    """"on", "off" or "" when nobody chose. An unknown value in the variable counts as no choice."""
    value = variable.strip().lower() if variable and variable.strip() else _saved().get(name, "")
    return "on" if value in _ON else "off" if value in _OFF else ""


def save(name: str, value: str) -> None:
    kept = {key: kept_value for key, kept_value in {**_saved(), name: value}.items() if kept_value}
    kit_io.atomic_write_text(_file(), json.dumps(kept, sort_keys=True, ensure_ascii=False) + "\n", mode=0o600)


def reviewer() -> str:
    """The person who decides on this computer, typed by them in a review."""
    return _saved().get("reviewer", "")


def save_reviewer(name: str) -> None:
    save("reviewer", name)


def _consents(language: str) -> bool:
    """Only a person at a terminal can let text leave the computer."""
    pt = language == "pt-BR"
    if sys.stdin is None or not sys.stdin.isatty():
        print("Rode este comando você mesmo, em um terminal." if pt else
              "Run this command yourself, in a terminal.", file=sys.stderr)
        return False
    print(DISCLOSURE[language])
    answer = input("Digite sim para ligar: " if pt else "Type yes to turn it on: ")
    if answer.strip().lower() in ("yes", "sim"):
        return True
    print("Nada mudou." if pt else "Nothing changed.")
    return False


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Show or save the choices for this installation.")
    p.add_argument("name", nargs="?", choices=(*NAMES, "reviewer"))
    p.add_argument("value", nargs="?", choices=("on", "off"))
    p.add_argument("--language", choices=("en", "pt-BR"), default="en")
    args = p.parse_args(argv)
    if args.name and not args.value:
        p.error("choose on or off")
    if (args.name, args.value) == ("reviewer", "on"):
        p.error("the review asks for the name. Use off to forget it")
    if args.name:
        if (args.name, args.value) == ("second-opinion", "on") and not _consents(args.language):
            return EXIT_REFUSED
        try:
            save(args.name, "" if args.name == "reviewer" else args.value)
        except OSError as exc:
            print("Choice NOT saved (%s)" % type(exc).__name__, file=sys.stderr)
            return EXIT_ERROR
    import mac_notice
    import second_opinion

    print("second-opinion  " + ("on" if second_opinion.enabled() else "off"))
    print("notice  " + ("on" if mac_notice.enabled() else "off"))
    print("reviewer  " + (reviewer() or "asked in the next review"))
    for name, variable in (("SKILLFORGE_SECOND_OPINION", os.environ.get("SKILLFORGE_SECOND_OPINION")),
                           ("SKILLFORGE_NOTICE", os.environ.get("SKILLFORGE_NOTICE"))):
        if variable:
            print("%s is set and wins over the saved choice." % name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
