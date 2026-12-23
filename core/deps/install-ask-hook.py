#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""core/deps/install-ask-hook.py — PreToolUse hook (Bash and PowerShell): a human approves every setup install.

Whenever a Bash or PowerShell command runs install.py with --apply, this hook answers permissionDecision "ask" and
puts the plan's summary in the permission prompt. install.py is matched in any letter case and with format
characters dropped (folded), since a volume that ignores case or skips such characters (APFS and HFS+ in their
default form) runs it for INSTALL.PY or inst<U+200C>all.py, and both words are also matched with the quotes and
escapes a shell removes from a word taken out (inst''all.py, --ap''ply; normalised, below). The summary is
rendered from the plan saved by the dry run (plans/<digest>.json) only after the plan is checked against the
digest (install.py's digest_of and summary_line), never from the saved summary text: the file is ordinary user
state, and an edited summary would misdescribe the plan the user approves. A plan that no longer matches its
digest is not described at all. The digest alone is not consent: the model could copy it from the dry run, so the
user sees the plan and approves the command in the prompt.

A command that installs software on Windows by other means asks too, with what was recognised in the prompt:
`winget install` (and its alias add, upgrade, import and configure), `msiexec` with a switch, `choco install` or
upgrade and `cinst`, `scoop install` or update, the PowerShell Install-Package, Install-Module, Install-Script,
Install-PSResource and Install-WindowsFeature cmdlets, Add-AppxPackage (and Add-AppPackage,
Add-AppxProvisionedPackage), Add-WindowsPackage and Add-WindowsCapability, Enable-WindowsOptionalFeature, dism with
/add-package, /add-capability or /enable-feature, wusa, an installer package run directly (a .msi, .msix,
.msixbundle, .appx, .appxbundle, .msp, .msu or .appinstaller file as a command, or given to Start-Process or
Invoke-Item), a download run as code
(irm, iwr, Invoke-RestMethod, Invoke-WebRequest, the curl and wget aliases of Windows PowerShell, or a WebClient
download, together with iex, Invoke-Expression or [scriptblock]::Create), and a download saved to a file
(iwr -OutFile, curl -o, wget -O, Start-BitsTransfer, WebClient.DownloadFile) that the same command then runs
(runs_file: the saved file as the command word, with or without the call or dot-source operator, quotes holding a
space in it or not, given to Start-Process or Invoke-Item, the call operator on a computed name, handed to an
interpreter where a command word can stand, or fed to one through a pipe (cat x.js | node, type s.ps1 |
powershell -); naming the file is not running it, so ls -la x.js, grep ... x.js and cat x.exe after a download are
not matches, and neither is an interpreter's name read as another program's argument, grep python x.txt). The
file that is run is not compared to the one the download saved, so curl -o a.js && node b.js asks as well: the
pair is read as a download followed by an execution, which is the shape the rule is about (maintainer's decision,
Denis Demichev, 2026-12-23: left as it is, since a name the command computes or a renamed file would make the
comparison miss the case the rule exists for). Setup
itself installs only through install.py, so such a command is never part of a plan the user approved. This whole
scan — every pattern except install.py --apply, the too-long and too-complex prompts for a command it could not
analyse included — is the plugin option install_scan, off by default (scan_enabled), which
is read only for a command the patterns matched, so an ordinary curl or npm install reads no settings file.
These are matched in a normalised copy of the command (folded, a backtick
at the end of a line joined to the next line as PowerShell continues it, a line break inside parentheses or after a
comma or a pipe read as a space, and the quote and escape characters PowerShell, cmd.exe and Bash drop from a word
removed: ` ^ ' " and backslash), so `w`inget`, "winget", w^inget and a winget split over continued lines all ask;
each pattern is also matched in the same copy with a backslash read as a space, so a tool named by a Windows path
(C:\\Tools\\choco.exe install) keeps the word boundary in front of its name;
a match where nothing is installed (a word inside a longer one, an echo) only asks once more, never allows. A
PowerShell command whose call or dot-source operator runs a program named by an expression (& ('win'+'get'),
& $tool, & ${tool}, & $_, also with a comment between the operator and the program: & <# c #> $t, or a
variable anywhere in an unquoted or double-quoted target: & "C:\\x\\$name.exe", . "$dir\\setup.ps1") asks as well,
since its program cannot be read from the text, and so do the same class of commands through a cmdlet:
Start-Process (start, saps) or Invoke-Item (ii) given a computed path (Start-Process $t 'install Git.Git',
-FilePath ($a + $b), "$dir\\setup.exe"), and Invoke-Expression (iex) given code that is not a plain literal
(iex "$t install x", iex $cmd, $cmd | iex).

What lexical matching cannot see: a program name built by other means (an environment variable, & $env:T or
Start-Process $env:T, which the patterns read as path text; a name assembled in a script file; an alias or
function defined earlier in the session), an installer started by a script or program the command runs, a
computed path passed to a parameter of Start-Process or Invoke-Item not known here, and a download run as code
through a construct not listed above. In a gated session the approval gate's PowerShell analysis refuses
computed names and scripts as opaque; outside one this hook is the only check, so those forms are not caught.
Every other command gets no output, so the hook is inert in sessions that never install anything.

Run by the plugin's one PreToolUse hook, core/gate/ifs-pretool.py (registered once in hooks/hooks.json, in
isolated mode: -I keeps the script's directory, PYTHONPATH and the user's site-packages off sys.path, so
nothing planted there runs in the hook), which calls main() in-process for a shell command that could be one it
asks about (wants_check, in the sibling install_triggers.py, is the cheap test the dispatcher applies to the raw
payload without loading this file). It imports only the standard library (shlex where it is needed) and
install_triggers.py, compiled from source by path; when a command runs
install.py --apply it loads its siblings depslib.py and install.py by path from its own resolved directory,
and when the scan patterns matched and no environment variable answered it loads core/scripts/spec-external-review.py
by path for the saved option (about 26 ms, _settings_module); it adds nothing to sys.path. It still runs on its
own the same way, for a check by hand:
  python3 -I <plugin-root>/core/deps/install-ask-hook.py < payload.json

The prompt names every reason the command asks for. The plan is described only when the command is one Python
call of install.py --apply and nothing else (install_arguments), with --confirm read from that call's own
arguments, the last one winning as with install.py's parser: a --confirm elsewhere in the command (: --confirm A;
install.py --apply --confirm B) must not be the plan the user is shown while another is applied. Any other shape
(more than one statement, a pipeline, a subshell, a redirection, a word the shell computes, another program or
interpreter option around install.py) gets a reason that says the command is compound and names no plan. Every
other install and computed program in the same call is named as well. Bash line continuations (a backslash before
a line break, which Bash removes before it splits words: inst\\<line break>all.py) are joined in an extra copy of
the command, which is matched alongside the one that keeps the line break (variants).

Cost: the Windows patterns are matched once per statement (_head_then_tail) and the comment, word and string
readers of install_triggers.py stop at a work bound linear in the length (TooComplex, which asks), so no command
makes a decision slow; a command longer than install_triggers.MAX_COMMAND (64 KiB, above the largest real command
measured) is not read by the patterns at all, and with the scan on is asked about as too long to analyse — with
it off no question is asked about it, since that prompt is part of the scan (Denis's decision 2026-12-23: a long
pasted script or heredoc is exactly the question about work the user did not ask about that the default removes).
Whether it runs install.py --apply is still read from it, so that prompt is unaffected.

Failure policy: a payload that cannot be parsed produces no output (the hook must never block unrelated
work); a command that mentions install.py and --apply is asked about even when the plan cannot be found or
the command cannot be tokenised. A crash that escapes main() denies the command in the dispatcher (fail
closed; it is loaded only for shell commands install_triggers.wants_check selects). main()'s own fallback,
for a bug inside decide(), is the one place where install_scan does not decide: it asks for an over-long
command and for a recognised Windows install or computed program whatever the option is, because with
decide() broken the option cannot be resolved as the user set it and a prompt the user can read is the safer
answer than silence (maintainer's decision, Denis Demichev, 2026-12-23). The scan being off therefore means no
question from a working check, not a guarantee of none.

Python 3.9 compatible, standard library only.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import List, Optional
from time import monotonic as _monotonic  # the opt-in timing log (run_timed) counts from here

_HOOK_T0 = _monotonic()

APPLY_RE = re.compile(r"(?<![\w-])--apply(?![\w-])")
# Matched in the folded command (folded), so every spelling a volume may take as install.py asks.
INSTALL_RE = re.compile(r"install\.py\b")
MAX_REASON = 1800
# The tools whose command this hook reads: Claude Code's Bash tool, and its PowerShell tool on Windows.
SHELL_TOOLS = ("Bash", "PowerShell")


def _load_source(name, path):
    """The module at path (resolved) as `name`, compiled from its source: no bytecode is read or written, so no .pyc
    file can stand in for it and no __pycache__ is written into the plugin's tree. Setup's scripts run as
    `python3 -I`, which keeps their directory off sys.path, and nothing is added back (TM-40). The one hand-written
    loader of doctor.py, install.py, install-ask-hook.py and session-notice.py, identical in all four: it loads
    depslib.py (and, in the ask hook, install_triggers.py and core/gate/ifs_paths.py), and depslib.load_sibling
    loads the rest. A module of that name already loaded from the same file is reused; one that cannot be read or
    compiled raises as before and is removed from sys.modules again."""
    loaded = sys.modules.get(name)
    if loaded is not None and Path(getattr(loaded, "__file__", "") or ".").resolve() == path:
        return loaded
    try:
        import _frozen_importlib as bootstrap
        import _frozen_importlib_external as external
    except ImportError:
        import importlib._bootstrap as bootstrap
        import importlib._bootstrap_external as external

    class SourceOnly(external.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    spec = bootstrap.spec_from_loader(name, SourceOnly(name, str(path)))
    mod = sys.modules[name] = bootstrap.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod


def _depslib():
    """depslib.py from this file's own resolved directory. Loaded only for an install.py --apply command (and, on
    Windows, the data directory that command's plan is saved in), so every other command imports nothing beyond
    the standard library, install_triggers.py and, for a command the scan patterns matched, the settings reader
    (_settings_module)."""
    return _load_source("depslib", Path(__file__).resolve().parent / "depslib.py")


# The hook's small helpers are loaded with _load_source, not depslib.load_sibling: that would compile
# depslib.py (about 30 ms) in every hook call for a candidate command, where it is needed only for install.py --apply.
def _triggers():
    """core/deps/install_triggers.py (the cheap pre-test and the dropped characters, shared with the dispatcher),
    from this file's own resolved directory; the copy the dispatcher already loaded from the same file is reused."""
    return _load_source("ifs_install_triggers", Path(__file__).resolve().parent / "install_triggers.py")


# Characters a shell drops from a word before it runs it (install_triggers.DROPPED_CHARS: the PowerShell escape `,
# the cmd.exe escape ^, quotes and the Bash escape \). Removed in the copy the Windows install patterns are matched
# in; a Windows path loses its separators there, so the patterns are matched in a second copy where a backslash is
# a space (separated), which keeps the word boundary in front of C:\Tools\choco.exe.
_TRIGGERS = _triggers()
# Commands that install software on Windows, matched in that normalised, folded copy: a label, a pattern, and for
# most a second pattern that must follow the first in the same pipeline element (before the next ; & | or line
# break), so `winget list; npm install` does not ask, `Start-Process winget -ArgumentList install` does. The pair
# is matched by one scan per statement (_head_then_tail) rather than as one pattern with a lazy gap in between,
# whose work grew with the square of the length when a candidate word repeated without its verb (5,000 times
# "winget " took 2.7 s, 20,000 took 39 s). Matching inside a word is deliberate for the patterns without a
# leading \b: a path in front of the tool (C:\...\winget.exe) loses its separators in the normalised copy.
PACKAGE_NAMES = "msi|msix|msixbundle|appx|appxbundle|msp|msu|appinstaller"
PACKAGE_EXTENSIONS = "(?:" + PACKAGE_NAMES + ")"
WINDOWS_INSTALLS = (
    ("winget install", re.compile(r"winget(?:\.exe)?\b"), re.compile(r"\b(?:install|add|upgrade|import|configure)\b")),
    ("msiexec", re.compile(r"msiexec(?:\.exe)?\b"), re.compile(r"(?:^|\s)[/-][a-z]")),
    ("choco install", re.compile(r"\bchoco(?:\.exe)?\b"), re.compile(r"\b(?:install|upgrade)\b")),
    ("choco install", re.compile(r"\bcinst\b"), None),
    ("scoop install", re.compile(r"\bscoop(?:\.cmd|\.ps1)?\b"), re.compile(r"\b(?:install|update)\b")),
    ("PowerShell install cmdlet", re.compile(r"\binstall-(?:package|module|script|psresource|windowsfeature)\b"), None),
    ("Windows package cmdlet", re.compile(r"\badd-(?:appxpackage|apppackage|appxprovisionedpackage|windowspackage|"
                                          r"windowscapability)\b|\benable-windowsoptionalfeature\b"), None),
    ("dism", re.compile(r"\bdism(?:\.exe)?\b"), re.compile(r"/(?:add-package|add-capability|enable-feature)\b")),
    ("wusa", re.compile(r"\bwusa(?:\.exe)?\b"), None),
    # A package file as a command: at the start of the text or of a statement, a bracket or a block, after the
    # call or dot-source operator. The word may not hold "(" or "{", each of which starts a candidate of its own
    # (the match after the last one is the same match), so no candidate reads past the next one; the blanks in
    # front exclude the line break, which is a start of its own, for the same reason.
    ("an installer package run directly",
     re.compile(r"(?:^|[;&|({\n])[^\S\n]*(?:[&.][^\S\n]*)?[^\s;&|({]*\." + PACKAGE_EXTENSIONS + r"\b"), None),
    ("an installer package run directly", re.compile(r"\b(?:start-process|saps|start|invoke-item|ii)\b"),
     re.compile(r"\." + PACKAGE_EXTENSIONS + r"\b")),
)
# How far past the end of its statement the second pattern of a pair may reach: a pattern that starts with \s may
# start at the line break that ends the statement (msiexec, then /i on the next line), as the single pattern it
# replaces could. Longer than any second pattern.
TAIL_REACH = 24
# A download run as code (irm ... | iex, iex (iwr ...), & ([scriptblock]::Create((irm ...)))): both halves in the
# same command.
DOWNLOAD_RE = re.compile(r"\b(?:irm|iwr|invoke-restmethod|invoke-webrequest|curl|wget|start-bitstransfer)\b"
                         r"|downloadstring|downloadfile|downloaddata|net\.webclient")
EXECUTE_RE = re.compile(r"\biex\b|\binvoke-expression\b|scriptblock\]::create")
# A download saved to a file, and then (later in the same command) a program, script or package file named, or a
# program started: iwr -OutFile i.ps1; .\i.ps1, curl -o setup.exe && setup.exe. Pairs as in WINDOWS_INSTALLS.
SAVED = (
    (re.compile(r"\b(?:irm|iwr|invoke-restmethod|invoke-webrequest)\b"), re.compile(r"\s-outf")),
    (re.compile(r"\b(?:curl|wget)(?:\.exe)?\b"), re.compile(r"\s(?:-o|--output|--output-document|-outfile)\b")),
    (re.compile(r"start-bitstransfer|downloadfile"), None),
)
# What counts as running the saved file, rather than only naming it: the extensions a program, script or
# installer package carries, and the four shapes that execute one. The operand is not compared to the download's
# destination (`curl -o a.js && node b.js` matches): a destination the command computes or a file renamed in
# between would make that comparison miss the case this rule is about (maintainer decision 2026-12-23).
# Naming a file is not running it, so
# `ls -la x.js`, `grep ... x.js` and `cat x.exe` after a download are not matches (maintainer decision
# 2026-12-22, after `curl -o ws_main.js && ls -la ws_main.js` asked: the rule it replaces required only a
# later statement to hold a runnable extension anywhere in it).
RUN_EXTENSIONS = "ps1|psm1|exe|cmd|bat|com|vbs|vbe|js|jse|wsf|wsh|sh|py|pl|rb|" + PACKAGE_NAMES
# The saved file as the command word, with or without the call or dot-source operator (.\setup.exe, & .\i.ps1):
# the shape of the "installer package run directly" pattern above, so it cannot cross a space — the word that
# holds the extension must be the one the statement starts with, not an argument of ls or grep.
RUN_COMMAND_WORD_RE = re.compile(r"(?:^|[;&|({\n])[^\S\n]*(?:[&.][^\S\n]*)?[^\s;&|({]*\.(?:" + RUN_EXTENSIONS + r")\b")
# The call operator on a computed name (& $tool), as in the rule this replaces.
RUN_CALL_RE = re.compile(r"&\s*\$")
RUN_STARTER_RE = re.compile(r"\b(?:start-process|saps|invoke-item|ii)\b")
# An interpreter as a word of its own, with a path in front of it or not (node, /usr/bin/python3, msiexec).
_INTERPRETER_WORD = (r"(?:[^\s;&|({]*[/\\])?"
                     r"(?:node|deno|bun|pythonw?[\d.]*|py|powershell|pwsh|cmd|wscript|cscript|bash|sh|zsh|"
                     r"perl|ruby|java|dotnet|msiexec|rundll32|regsvr32)(?:\.exe)?(?=[\s;&|)]|$)")
# An interpreter given an argument (node ws_main.js, python installer.py, msiexec /i x.msi): the interpreter where
# a command word can stand, and then a word that is not an option. A pair, matched by _head_then_tail, so the
# argument must be in the same statement as the interpreter. The head is anchored at a statement start, not at any
# whitespace: an interpreter's name as another program's argument (grep python catalog.txt) runs nothing, and read
# as a head it made that command report a saved download as run (round 1, 2026-12-23).
RUN_INTERPRETER = (re.compile(r"(?:^|[;&|({\n])[^\S\n]*" + _INTERPRETER_WORD),
                   re.compile(r"\s[^-\s;&|(){}]"))
# The saved script fed to an interpreter through a pipe (cat x.js | node, type s.ps1 | powershell -): the
# interpreter reads it from its standard input, so no argument follows it and RUN_INTERPRETER's argument tail
# cannot see it, including an interpreter that ends the statement. v0.6.0's rule matched these through the
# runnable extension alone; restored as its own shape (round 1, 2026-12-23).
RUN_PIPED_INTERPRETER_RE = re.compile(r"\|[^\S\n]*" + _INTERPRETER_WORD)
STATEMENT_END_RE = re.compile(r"[;&|\n]")
# The words wants_check looks for in the raw payload, after the same normalisation: a superset of everything above.
TRIGGER_WORDS = _TRIGGERS.TRIGGER_WORDS
# The cheap test a dispatcher runs on the raw payload before loading this file (install_triggers.wants_check), kept
# under this name for callers that already hold this module.
wants_check = _TRIGGERS.wants_check
# The longest command analysed (install_triggers.MAX_COMMAND, where the length is chosen); a longer one asks.
MAX_COMMAND = _TRIGGERS.MAX_COMMAND


def folded(command: str) -> str:
    """The command as a volume that ignores letter case, Unicode normalisation and format characters compares
    names: format characters (Unicode category Cf) dropped, then the Unicode canonical caseless match
    (NFD, casefold, NFD), the fold core/gate/ifs_paths.py applies (fold). Kept here rather than loaded from there,
    because matching must not depend on a module this hook otherwise loads only for the opt-in timing log. ASCII
    text is only lower-cased, without loading unicodedata."""
    if command.isascii():
        return command.lower()
    import unicodedata
    visible = "".join(ch for ch in command if unicodedata.category(ch) != "Cf")
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", visible).casefold())


def variants(command: str) -> tuple:
    """The command, and when it holds a Bash line continuation also the command with every continuation joined
    (install_triggers.continued): Bash runs inst\\<line break>all.py --ap\\<line break>ply as install.py --apply,
    while to PowerShell the backslash is a path character and the next line a statement of its own, so each copy
    is matched and either one matching asks."""
    joined = _TRIGGERS.continued(command)
    return (command,) if joined == command else (command, joined)


def mentions_apply(command: str) -> bool:
    """Whether the command runs install.py with --apply. Each is matched in the command as written (install.py
    folded) and in the normalised copy, where the quotes and escapes a shell removes from a word are gone: Bash runs
    inst''all.py and inst\\all.py as install.py and reads --ap''ply as --apply, PowerShell does the same with
    inst`all.py; and in both again with Bash continuations joined (variants). Any copy matching is enough, so the
    extra copies only ever add an ask."""
    for text in variants(command):
        clean = normalised(text)
        if ((INSTALL_RE.search(folded(text)) or INSTALL_RE.search(clean)) and
                (APPLY_RE.search(text) or APPLY_RE.search(clean))):
            return True
    return False


def joined_lines(command: str) -> str:
    """The command with the line breaks that do not end a PowerShell statement replaced by a space: a backtick at
    the end of a line (with the line break), a line break inside parentheses, brackets or braces, and one after a
    comma or a pipe. Quotes are not tracked, so a line break inside a string may be joined too, which only makes a
    match more likely."""
    text = re.sub(r"`\r?\n", " ", command)
    out, depth, last = [], 0, ""
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(depth - 1, 0)
        if ch in "\r\n" and (depth > 0 or last in ",|"):
            out.append(" ")
            continue
        out.append(ch)
        if not ch.isspace():
            last = ch
    return "".join(out)


def normalised(command: str) -> str:
    """The folded command with continued lines joined (joined_lines) and the characters shells drop from a word
    removed (install_triggers.dropped). Bash continuations are joined by the callers (variants)."""
    return _TRIGGERS.dropped(joined_lines(folded(command)))


def separated(command: str) -> str:
    """normalised(), with each backslash read as a space instead of dropped: a path separator in front of a tool's
    name (C:\\Tools\\choco.exe) keeps the word boundary the patterns start with."""
    return _TRIGGERS.dropped(joined_lines(folded(command)).replace("\\", " "))


# Stands for a space inside a quoted span in the copy runs_file reads (quoted_words): no shell command holds a
# NUL, and it is not whitespace, so a quoted path keeps the word the patterns look for.
_QUOTED_SPACE = "\x00"


def _quoted_spaces(text: str) -> str:
    """text with every space and tab inside a quoted span replaced by _QUOTED_SPACE, one character for one, so
    the copy stays aligned with the one the quotes are only removed from. Quotes do not nest in either shell, so
    the first ' or " opens a span and the same character closes it; an unclosed one runs to the end."""
    out, quote = [], ""
    for ch in text:
        if quote:
            if ch == quote:
                quote = ""
            elif ch in " \t":
                ch = _QUOTED_SPACE
        elif ch in "'\"":
            quote = ch
        out.append(ch)
    return "".join(out)


def quoted_words(command: str, separate_paths: bool = False) -> str:
    """normalised() (separated(), with separate_paths), with the spaces inside a quoted span replaced rather than
    left as word breaks: a literal path whose quotes hold a space (& ".\\Example App.exe") is one word to the
    shell, while the command-word patterns cannot cross a space, so the run went unrecognised (round 1,
    2026-12-23). Character-for-character aligned with that copy, and read only for the saved-download rule: the
    install patterns keep reading the copies with their real word breaks, where a quoted argument of one of them
    (choco install "a b") is unchanged."""
    text = _quoted_spaces(joined_lines(folded(command)))
    return _TRIGGERS.dropped(text.replace("\\", " ") if separate_paths else text)


def windows_installs(command: str) -> List[str]:
    """Everything a command that installs software on Windows was recognised as, in any normalised copy (of each
    variant), in the order of WINDOWS_INSTALLS, each named once; empty for any other command."""
    found: List[str] = []
    for text in variants(command):
        # The quoted copy is built only for a command that holds a quote at all: without one it is the same text,
        # and building it costs another pass over the command (the file's cost rule).
        quoted = "'" in text or '"' in text
        for copy, runnable in ((normalised(text), quoted_words(text) if quoted else None),
                               (separated(text), quoted_words(text, separate_paths=True) if quoted else None)):
            for label in installs_in(copy, runnable):
                if label not in found:
                    found.append(label)
    return found


def _head_then_tail(text: str, head, tail):
    """The match of tail after a match of head in the same pipeline element (before the next ; & | or line break,
    tail starting at that break at the latest), or None; with no tail, head's own match. One scan per statement: a
    later head in the same statement can only see part of what the first one sees, so it is not searched from."""
    if tail is None:
        return head.search(text)
    pos, n = 0, len(text)
    while True:
        found = head.search(text, pos)
        if found is None:
            return None
        end = STATEMENT_END_RE.search(text, found.end())
        stop = end.start() if end else n
        match = tail.search(text, found.end(), min(n, stop + TAIL_REACH))
        if match is not None and match.start() <= stop:
            return match
        if stop >= n:
            return None
        pos = stop


def runs_file(text: str) -> bool:
    """Whether normalised text runs a program, script or installer package file: the file as the command word
    (with or without the call or dot-source operator), the call operator on a computed name, Start-Process or
    Invoke-Item, an interpreter given an argument, or an interpreter fed from a pipe. A statement that only names
    such a file does not."""
    if (RUN_COMMAND_WORD_RE.search(text) or RUN_CALL_RE.search(text) or RUN_STARTER_RE.search(text) or
            RUN_PIPED_INTERPRETER_RE.search(text)):
        return True
    return _head_then_tail(text, *RUN_INTERPRETER) is not None


def installs_in(text: str, runnable: Optional[str] = None) -> List[str]:
    """Everything normalised text was recognised as, in the order of WINDOWS_INSTALLS, each named once. runnable
    is the same text with the spaces inside its quoted spans replaced (quoted_words), aligned character for
    character with it and read for the saved-download rule alone; without one, text is read for that too."""
    found = []
    for label, head, tail in WINDOWS_INSTALLS:
        if label not in found and _head_then_tail(text, head, tail):
            found.append(label)
    if DOWNLOAD_RE.search(text) and EXECUTE_RE.search(text):
        found.append("a download run as code (irm | iex)")
    ends = [m.end() for m in (_head_then_tail(text, head, tail) for head, tail in SAVED) if m is not None]
    if ends:
        rest = (text if runnable is None else runnable)[min(ends):]
        end = STATEMENT_END_RE.search(rest)
        # From the separator itself, not past it: a single `;` or `&` still introduces the next statement, which
        # is what the command-word anchor of runs_file looks for.
        if end and runs_file(rest[end.start():]):
            found.append("a download saved to a file and then run")
    return found


def unjoined(command: str) -> str:
    """The folded command with the characters shells drop from a word removed, its line breaks kept. The comment
    and statement readers use it: joined_lines does not know comments, so in its copy a # comment inside
    parentheses runs on past the line break that ends it."""
    return _TRIGGERS.dropped(folded(command))


def computed_call(command: str) -> bool:
    """Whether a PowerShell command runs a program named by an expression (install_triggers.computed_call), read in
    the copy whose line breaks end its # comments (unjoined): that reader takes any line break as whitespace, so
    the joined copy adds nothing but comments that run on. A variable or subexpression later in the target word
    (& "C:\\x\\$name.exe") is read by install_triggers.computed_target in the folded copy, which keeps the quotes:
    a single-quoted part is literal, and the unjoined copy has lost the quotes that say which part that is."""
    return _TRIGGERS.computed_call(unjoined(command)) or _TRIGGERS.computed_target(folded(command))


CALL_REASON = "the call or dot-source operator with a computed name, so it runs a program named by an expression"
START_REASON = "Start-Process or Invoke-Item with a computed path, so it starts a file named by an expression"
IEX_REASON = "Invoke-Expression on code that is not a plain literal, so the code it runs cannot be read"


def computed_programs(command: str) -> List[str]:
    """What makes a PowerShell command run a program or code the text does not name, each named once (empty when
    nothing does): a computed call, a computed path given to Start-Process or Invoke-Item, Invoke-Expression on code
    that is not a plain literal; in each variant. The cmdlet readers end a statement at a line break, so they read
    both the joined copy (a backtick or an open bracket continues the line) and the unjoined one (a line break ends
    a # comment); Start-Process and Invoke-Item are read again in the same two copies with their quotes kept, so a
    quoted value with a space in it stays one word (-WorkingDirectory 'C:\\Program Files' -FilePath $t). Raises
    install_triggers.TooComplex when a reader passes its work bound."""
    found: List[str] = []

    def add(reason):
        if reason not in found:
            found.append(reason)
    for text in variants(command):
        if computed_call(text):
            add(CALL_REASON)
        copies = (normalised(text), unjoined(text))
        quoted = (joined_lines(folded(text)), folded(text))
        if (any(_TRIGGERS.computed_start(copy) for copy in copies) or
                any(_TRIGGERS.computed_start(copy, quoted=True) for copy in quoted)):
            add(START_REASON)
        if any(_TRIGGERS.computed_iex(copy) for copy in copies):
            add(IEX_REASON)
    return found


# The program that may run install.py in a command whose plan the prompt describes: python, python3, python3.15,
# pythonw or the py launcher, with a path or not; and the interpreter options that may stand between it and the
# script, none of which takes a value or runs other code (-c and -m do, -W and -X take one).
_PYTHON_RE = re.compile(r"(?:.*[/\\])?(?:pythonw?(?:\d+(?:\.\d+)*)?|py)(?:\.exe)?")
_PYTHON_OPTION_RE = re.compile(r"-[bBdEiIOPqsSuvx]+|-\d+(?:\.\d+)*(?:-(?:32|64))?")
_INSTALL_WORD_RE = re.compile(r"(?:.*[/\\])?install\.py")
# Characters that end a simple command or join it to another: statement separators, pipes, subshells and groups,
# redirections.
_SHELL_PUNCTUATION = frozenset("();<>|&")
# Characters that make a shell compute a word rather than take it as written, so the words the hook reads may not
# be the ones install.py gets: Bash expansions (parameter, command substitution, globs, braces, the tilde), and in
# PowerShell variables and subexpressions, splatting, script blocks, the stop-parsing token (--%) and the comma that
# makes an array of a word.
_BASH_EXPANDS = frozenset("$`*?[]{}~")
_POWERSHELL_EXPANDS = frozenset("$@{}[]%,")


def _shell_words(text: str, escape: str) -> Optional[List[str]]:
    """text split into words as a POSIX shell quotes them (shlex), with escape as the escape character, or None
    when it does not split (an unclosed quote) or holds shell punctuation outside quotes."""
    import shlex
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.escape = escape
    lexer.commenters = ""  # a bare "#" is not a shell comment here; "#" inside a word must stay in that word, not
    # silently truncate the text and hide a second, differently-flagged command after it (WP11 security)
    try:
        words = list(lexer)
    except ValueError:
        return None
    return None if any(set(word) <= _SHELL_PUNCTUATION for word in words) else words


def _invocation(words: Optional[List[str]]) -> Optional[List[str]]:
    """The arguments install.py gets when words are one Python call of it with --apply among its options, or
    None. Words from a shell comment are dropped first: both shells start one at a word boundary, so install.py
    never gets that word or any after it."""
    if not words:
        return None
    # The lexer keeps "#" as an ordinary word character on purpose, so that a ";" hidden behind it is still read
    # as the statement separator it is and no plan is named (_shell_words, WP11 security). That copy must not be
    # read as install.py's arguments as well: a --confirm written in a comment is passed to nothing, and reading
    # it named a plan the command never applies, or replaced the digest the call does name (round 1, 2026-12-23).
    comment = next((i for i, word in enumerate(words) if word.startswith("#")), None)
    if comment is not None:
        words = words[:comment]
    if not words:
        return None
    scripts = [i for i, word in enumerate(words) if _INSTALL_WORD_RE.fullmatch(folded(word))]
    if len(scripts) != 1 or scripts[0] == 0:
        return None
    at = scripts[0]
    if not _PYTHON_RE.fullmatch(folded(words[0])) or not all(_PYTHON_OPTION_RE.fullmatch(w) for w in words[1:at]):
        return None
    args = words[at + 1:]
    options = args[:args.index("--")] if "--" in args else args
    return args if "--apply" in options else None


def install_arguments(command: str, tool: str) -> Optional[List[str]]:
    """The arguments of the one install.py --apply invocation the command consists of, or None when the command is
    anything else: more than one statement (a line break, ; & && ||), a pipeline, a subshell or group, a
    redirection, a word the shell computes (_BASH_EXPANDS, _POWERSHELL_EXPANDS) or text that is not ASCII,
    install.py inside another word (bash -c '...'), more than one install.py, or install.py run by anything but a
    Python interpreter with options that take no value (-c, -m, an environment assignment, sudo and the like). In
    all of those the plan the prompt shows could belong to another part of the command than the one that runs
    (: --confirm A; install.py --apply --confirm B applies B), so only a command that is just this invocation has
    its plan described, and --confirm is read from that invocation's own arguments (option_value).

    Words are read after Bash continuations are joined, as Bash reads them (shlex), or for the PowerShell tool with
    the backtick as the escape character and backslashes kept (a backtick inside a double-quoted string, where it
    starts PowerShell's special characters, makes the command too uncertain to describe). When the PowerShell
    reading is not one install.py --apply call, PowerShell runs none (it runs another program, or install.py
    without --apply or with an argument its parser refuses), and the Bash reading, which earlier versions of this
    hook applied to both tools, is used instead: inst\\all.py is a path to PowerShell, but the prompt still names
    the plan the words point at."""
    text = _TRIGGERS.continued(command)
    if not text.isascii() or "\n" in text or "\r" in text:
        return None
    if tool == "PowerShell":
        if _POWERSHELL_EXPANDS & set(text) or ("`" in text and '"' in text):
            return None
        found = _invocation(_shell_words(text, "`"))
        return found if found is not None else _invocation(_shell_words(text, "\\"))
    if _BASH_EXPANDS & set(text):
        return None
    return _invocation(_shell_words(text, "\\"))


def option_value(args: List[str], name: str) -> Optional[str]:
    """The value install.py's parser (argparse, allow_abbrev=False) takes for the option name: the last of
    name VALUE and name=VALUE before a "--", which ends the options."""
    value, i = None, 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            break
        if arg == name and i + 1 < len(args):
            value = args[i + 1]
            i += 2
            continue
        if arg.startswith(name + "="):
            value = arg.split("=", 1)[1]
        i += 1
    return value


def setup_dirs(data_dir: Optional[str], environ: dict) -> List[Path]:
    """The setup directories a saved dry run is looked for in: the one --data-dir names, then install.py's
    default."""
    dirs = []
    if data_dir:
        dirs.append(Path(os.path.expanduser(data_dir)) / "setup")
    if sys.platform == "win32":
        # install.py's own default there: the platform layer's state root (LocalAppData), never an environment
        # variable. Only reached for an install.py --apply command, which loads depslib anyway.
        dirs.append(_depslib().data_dir(None, None))
        return dirs
    home = environ.get("HOME") or os.path.expanduser("~")
    state = environ.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state")
    dirs.append(Path(state) / "implement-from-spec" / "setup")
    return dirs


def installer():
    """install.py as a module, for digest_of and summary_line. Called only for an install.py --apply command,
    so every other Bash call imports nothing beyond the standard library."""
    return _depslib().load_sibling("implement_from_spec_install", "install.py")


COMPOUND_REASON = ("implement-from-spec setup wants to run install.py --apply inside a compound or nested command "
                   "(more than one statement, a pipeline, a subshell, a redirection, or another program or "
                   "interpreter option around it), so no single dry-run plan can describe what it runs and none is "
                   "shown. Read the whole command and approve only if every part of it is what you asked for")


def plan_summary(args: List[str], environ: dict) -> str:
    """The prompt for install.py run with args (install_arguments): the plan saved by the dry run whose digest
    --confirm names, rendered from the plan once it matches that digest."""
    digest = option_value(args, "--confirm") or ""
    if not re.fullmatch(r"[0-9a-f]{16}", digest):
        return ("implement-from-spec setup wants to run install.py --apply without a valid dry-run digest; "
                "it will refuse, but check the command before approving")
    for d in setup_dirs(option_value(args, "--data-dir"), environ):
        path = d / "plans" / f"{digest}.json"
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        inst = installer()
        plan = saved.get("plan") if isinstance(saved, dict) else None
        try:
            matches = isinstance(plan, dict) and saved.get("digest") == digest and inst.digest_of(plan) == digest
        except (KeyError, TypeError, ValueError):
            matches = False
        if not matches:
            return (f"implement-from-spec setup wants to apply plan {digest}, but the saved dry run {path} does not "
                    "match its digest: it was edited after the dry run, so it is not described here. install.py "
                    "recomputes the plan and refuses on any difference. Do not approve; run the dry run again")
        summary = inst.summary_line(plan)
        return (f"{summary[:MAX_REASON]} [plan {digest}: {path}]. Steps that need administrator rights are "
                "printed for you, never run. Approve only if this is what you asked for")
    return (f"implement-from-spec setup wants to apply plan {digest}, but no saved dry run with that digest "
            "was found; install.py recomputes the plan and refuses on any difference. Check the command before approving")


def apply_reason(command: str, tool: str, environ: dict) -> str:
    """The prompt for a command that runs install.py --apply: the plan when the command is that one invocation
    and nothing else (install_arguments), else the compound-command reason, which names no plan."""
    args = install_arguments(command, tool)
    return COMPOUND_REASON if args is None else plan_summary(args, environ)


def too_long(command: str) -> str:
    return (f"this command is {len(command)} characters long, more than the {MAX_COMMAND} the implement-from-spec "
            "install check analyses, so it was not checked for an install; implement-from-spec setup installs "
            "only through install.py. Approve only if you know what it runs")


TOO_COMPLEX = ("this PowerShell command needs more work to analyse than its length allows (a candidate word "
               "repeated many times), so it was not fully checked for an install; implement-from-spec setup "
               "installs only through install.py. Approve only if you know what it runs")


# The heuristic install scan (every pattern except install.py --apply) is OFF by default: maintainer decision
# 2026-12-22, after it asked about `curl -sS <url> -o ws_main.js && ls -la ws_main.js && grep ... ws_main.js`,
# where nothing is executed and the "download saved to a file and then run" rule matched the .js in `ls`. The
# rule is fixed above (runs_file), and the scan is the plugin option `install_scan`; a lexical guess about
# commands that are not setup's belongs behind a choice, because a question about work the user did not ask
# about teaches approving prompts unread. The install.py --apply prompt is unaffected and always asks: that is
# the consent gate setup depends on.
SCAN_OPTION_KEY = "install_scan"
SCAN_DEFAULT_ON = False
# The environment tier, as literal names: a variable answering must cost no settings read, so the prefixes of
# core/scripts/spec-external-review.py are not loaded to build them (a test holds them to those prefixes).
SCAN_ENV_VARS = ("IMPLEMENT_FROM_SPEC_INSTALL_SCAN", "EVAL_IMPLEMENT_FROM_SPEC_INSTALL_SCAN",
                 "CLAUDE_PLUGIN_OPTION_INSTALL_SCAN")
SCAN_OFF_VALUES = ("false", "0", "no", "off")
SCAN_ON_VALUES = ("true", "1", "yes", "on")
SETTINGS_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "spec-external-review.py"


def _settings_module():
    """core/scripts/spec-external-review.py, for its settings readers (no side effects on import): compiled from
    its source and loaded once per process, under the name core/deps/session-notice.py reuses. Loaded with this
    file's own _load_source, not depslib.load_sibling, which is the same source-only loader with the same reuse
    rule but would compile depslib.py (about 30 ms) first, in a hook process that is new per tool call. Reached
    only when no environment variable answered, for a command the patterns matched."""
    return _load_source("spec_external_review_settings", SETTINGS_SCRIPT)


def _as_bool(value: object) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in SCAN_OFF_VALUES:
        return False
    if text in SCAN_ON_VALUES:
        return True
    return None


def scan_enabled(environ: dict) -> tuple:
    """(whether the heuristic install scan runs, where the value came from). The resolution order and failure
    policy of session-notice.py's `enabled`: IMPLEMENT_FROM_SPEC_INSTALL_SCAN, then
    EVAL_IMPLEMENT_FROM_SPEC_INSTALL_SCAN, then CLAUDE_PLUGIN_OPTION_INSTALL_SCAN (what Claude Code exports to
    plugin hooks for a saved option), then the saved plugin options (pluginConfigs in the managed or user
    settings file), then the default, off. An unrecognised value, and any failure to read the option, keep the
    default: the scan is a heuristic, so a broken settings file must never turn it on behind the user's back
    nor break the install.py --apply prompt, which is decided before this is read."""
    for var in SCAN_ENV_VARS:
        if str(environ.get(var, "")).strip():
            value = _as_bool(environ[var])
            return (SCAN_DEFAULT_ON, f"default ({var} is not a boolean)") if value is None else (value, var)
    try:
        mod = _settings_module()
        saved = mod.saved_options(mod.Config())
    except Exception:  # noqa: BLE001 - an unreadable settings file keeps the default, never breaks a decision
        saved = None
    if saved and str(saved[0].get(SCAN_OPTION_KEY, "")).strip():
        value = _as_bool(saved[0][SCAN_OPTION_KEY])
        if value is not None:
            return value, saved[1]
    return SCAN_DEFAULT_ON, "default"


def decide(payload: dict, environ: Optional[dict] = None) -> Optional[dict]:
    """The hook's output for one payload, or None for no output. Every reason the command asks for is named in
    the one prompt: an install.py --apply, each other install recognised, and each computed program."""
    environ = dict(os.environ if environ is None else environ)
    tool = payload.get("tool_name")
    if tool not in SHELL_TOOLS:
        return None
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str):
        return None
    reasons = []
    if mentions_apply(command):
        reasons.append(apply_reason(command, tool, environ))
    if len(command) > MAX_COMMAND:
        # Too long for the pattern work, so the heuristic patterns are not run at all; saying so is one of them
        # and part of the option (Denis's decision 2026-12-23). Off, a long pasted script or heredoc gets no
        # question, as the option promises; the apply prompt above is decided first and asks whatever it is.
        if scan_enabled(environ)[0]:
            reasons.append(too_long(command))
        return ask(". Also: ".join(reasons)) if reasons else None
    # The patterns run first and the option is read only when one of them would produce a reason: the cheap
    # pre-test also selects ordinary commands (a curl, an npm install), and those must read no settings file.
    found = windows_installs(command)
    computed: List[str] = []
    too_complex = False
    if tool == "PowerShell":
        try:
            computed = computed_programs(command)
        except _TRIGGERS.TooComplex:
            too_complex = True
    if (found or computed or too_complex) and scan_enabled(environ)[0]:
        if found:
            reasons.append(f"this command installs software ({', '.join(found)}); implement-from-spec setup "
                           "installs only through install.py, after a dry run you saw, so this is not part of a "
                           "setup plan. Approve only if you asked for this install")
        if too_complex:
            reasons.append(TOO_COMPLEX)
        elif computed:
            reasons.append(f"this PowerShell command uses {'; and '.join(computed)}, so it cannot be checked "
                           "for an install; implement-from-spec setup installs only through install.py. "
                           "Approve only if you know what it runs")
    return ask(". Also: ".join(reasons)) if reasons else None


def ask(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                   "permissionDecisionReason": reason}}


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0
    if not isinstance(payload, dict):
        return 0
    try:
        out = decide(payload)
    except Exception:  # noqa: BLE001 - a guard bug must still ask, never silently allow
        command = str((payload.get("tool_input") or {}).get("command", ""))
        out = None
        try:
            asks = len(command) > MAX_COMMAND or mentions_apply(command) or bool(windows_installs(command)) or (
                payload.get("tool_name") == "PowerShell" and bool(computed_programs(command)))
        except Exception:  # noqa: BLE001 - even the match failed (TooComplex included): ask
            asks = True
        if asks:
            out = ask("implement-from-spec setup install: review the command before approving")
    if out:
        print(json.dumps(out))
    return 0


# --------------------------------------------------------------------------------- opt-in timing log
# Off unless IFS_HOOK_TIMING_LOG (or EVAL_IFS_HOOK_TIMING_LOG, the form `claude plugin eval` passes to its
# sessions) names a log in ~/.local/state/implement-from-spec/hook-timing/ (on Windows
# <LocalAppData>\implement-from-spec\hook-timing\; timing_log_path in core/gate/ifs_paths.py, loaded by path
# from the plugin tree; any other value is refused, so no hook appends to a file elsewhere, the project included):
# then each call appends one line,
# <start, ISO 8601 UTC>\t<hook>\t<tool or ->\t<agent_id or ->\t<duration ms>\t<session_id or ->, for the eval
# timeline tool. The duration runs from the
# first statement of this file (interpreter start-up is not included) to the end of the decision. The line is
# written by ifs_paths.write_timing, only to a private regular file of this user with one link in that directory:
# on POSIX one O_APPEND write, the directory reached from HOME with no symlink followed, the file 0600 and opened
# non-blocking; on Windows through the platform layer (no reparse point followed, an owner-only DACL). A line
# that cannot be written is not added to the log; write_timing counts it as one line of <log name minus
# .tsv>.failures.tsv beside it (unless the directory itself is refused), the hook prints nothing, and timing
# never changes or fails a decision.
# Unset, the hook reads one clock value and the two variables, nothing else.
TIMING_ENV = ("IFS_HOOK_TIMING_LOG", "EVAL_IFS_HOOK_TIMING_LOG")


def _gate_paths():
    """core/gate/ifs_paths.py, from this file's plugin tree; the same module the PreToolUse checks locate their
    state and the timing log with, and the copy the dispatcher already loaded is reused."""
    return _load_source("ifs_gate_paths", Path(__file__).resolve().parent.parent / "gate" / "ifs_paths.py")


def timing_log_path():
    if not any(os.environ.get(n) for n in TIMING_ENV):
        return None
    try:
        return _gate_paths().timing_log_path()
    except Exception:  # noqa: BLE001 - timing never changes a decision
        return None


def run_timed(run, hook, log_path):
    """run() with stdin buffered (so the payload's ids can be logged), then the timing line."""
    import io
    raw = sys.stdin.read()
    sys.stdin = io.StringIO(raw)
    try:
        return run()
    finally:
        try:
            import datetime
            import time as clock
            ms = (_monotonic() - _HOOK_T0) * 1000.0
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = None
            payload = payload if isinstance(payload, dict) else {}
            start = datetime.datetime.fromtimestamp(clock.time() - ms / 1000.0, datetime.timezone.utc)
            fields = [start.strftime("%Y-%m-%dT%H:%M:%S.") + f"{start.microsecond // 1000:03d}Z", hook]
            fields += [str(payload.get(k) or "-") for k in ("tool_name", "agent_id")]
            fields += [f"{ms:.1f}", str(payload.get("session_id") or "-")]
            line = "\t".join(" ".join(f.split()) or "-" for f in fields) + "\n"
            _gate_paths().write_timing(log_path, line)
        except Exception:  # noqa: BLE001 - the timing log is best effort; the hook's decision stands
            pass


if __name__ == "__main__":
    _log = timing_log_path()
    sys.exit(run_timed(main, "install-ask-hook", _log) if _log else main())
