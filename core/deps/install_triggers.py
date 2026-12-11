# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""core/deps/install_triggers.py: the cheap test for whether a shell command could be one install-ask-hook.py asks
about, shared by that hook and the plugin's PreToolUse dispatcher (core/gate/ifs-pretool.py).

Owner: the implement-from-spec plugin. Standard library only (Python 3.9+), and it imports nothing at all: the
dispatcher runs wants_check on the raw payload of every Bash and PowerShell call, before it decides whether to
load install-ask-hook.py, so this module must cost no more than compiling a few lines (re, json and pathlib,
which the hook imports, were most of that call's added time). It is loaded by path and compiled from source by
both users (ifs_paths.load_source in the dispatcher, the hook's own source-only loader), never imported through
sys.path, and keeps no state.

What it holds:
  - DROPPED_CHARS and dropped(): the characters a shell drops from a word before running it (the PowerShell
    escape `, the cmd.exe escape ^, both quotes and the Bash escape \\), removed from a copy of the text. The hook
    matches its Windows install patterns in that copy, so `w`inget`, "winget" and w^inget are all seen as winget
  - TRIGGER_WORDS: every word the hook's patterns can match (install.py, the Windows installers and package
    formats, a download saved to a file), a superset of what the hook asks about
  - computed_call(text): whether PowerShell's call or dot-source operator runs a program named by an expression
    (& ('win'+'get'), & $tool, & ${tool}, & $_, . $(...)), whose name no lexical test can see, with any comment
    PowerShell reads as whitespace (<# ... #>, # to the end of the line) skipped between the operator and its
    target; the hook asks about such a PowerShell command. A "." counts only where the dot-source operator can
    stand (dot_source_at), so member access and a dot inside a word ($a.b, v1.$n, 1.5) do not
  - computed_target(text): the same operators given a target word that expands a variable or a subexpression
    anywhere in it (& "C:\\x\\$name.exe", & C:\\x\\$n\\tool.exe, . "$dir\\setup.ps1"), read in a copy that keeps its
    quotes, since a single-quoted part is literal; the hook asks about such a PowerShell command
  - computed_start(text): whether Start-Process (or its aliases saps and start) or Invoke-Item (ii) is given a
    file path that is computed (a variable other than $env:..., an expression, a splatted hash table), the same
    class as a computed call; the hook asks about such a PowerShell command
  - computed_iex(text): whether Invoke-Expression (iex) runs code that is not a plain literal (an argument that
    holds a variable, an expression or a script block, or no argument, so its code comes from the pipeline); the
    hook asks about such a PowerShell command
  - unescaped(raw): the raw JSON text with its escapes read as the hook's decoded command has them, as far as the
    triggers need: \\n and \\r become a line break, \\t, \\f and \\b a space (a tab between & and ( must not
    become the letter t once the backslash is dropped, and a line break must stay one, since it ends a # comment),
    an escaped backslash stays one backslash; None when the text holds a \\u escape, which may stand for any
    character
  - tool_name(raw): the payload's "tool_name" read from the raw text without parsing it, or None when that read
    is not certain (the key absent or present more than once, a value that is not a plain string)
  - wants_check(raw, tool=None): whether a raw payload could hold such a command. It only ever says yes too
    often (the hook then decides and prints nothing), never no for a command the hook would ask about: text that
    is not ASCII always qualifies, since folding (format characters dropped, caseless match) can turn it into a
    trigger, and so does text with a \\u escape (unescaped). A computed call (computed_call) selects the payload
    only for the PowerShell tool, the only one the hook asks about for it, or when the tool is not known: a caller
    that has already read the tool with certainty (the dispatcher's top_string) passes it, and otherwise tool_name
    reads it. start_candidate, the cheap superset of computed_start, selects the payload under the same condition
    as a computed call, and so does target_candidate, the cheap superset of computed_target; computed_iex needs
    no test of its own here, since iex and invoke-expression are trigger words
  - skip_blank(text, i): the index after the whitespace and PowerShell comments at text[i], shared by the
    readers above
  - continued(text): text with each Bash line continuation (a backslash right before a line break, LF or CRLF)
    removed, as Bash removes it before it splits words: inst\\<line break>all.py runs install.py. The hook matches
    its patterns in this copy as well as in the one that keeps the line break (a backslash before a line break is a
    path character to PowerShell, whose next line is a statement of its own), and wants_check selects for both
  - MAX_COMMAND: the longest command the hook analyses; a longer one is asked about as too long to analyse, and
    wants_check selects any payload longer than that, so the hook always sees it
  - TooComplex and WORK_PER_CHAR: the readers above count their steps (characters scanned, words read, comment
    and string searches) and stop with TooComplex past WORK_PER_CHAR steps per character of their text, so no
    command makes them slow (repeated candidates once made the work grow with the square of the length); the hook
    asks about such a command as too complex to analyse, and wants_check selects its payload

Usage (what the dispatcher does with a raw PreToolUse payload, whose tool it has already read):
  triggers = ifs_paths.load_source("ifs_install_triggers", "<plugin-root>/core/deps/install_triggers.py")
  if triggers.wants_check(raw, tool=tool): ...load install-ask-hook.py and run it
"""

# The characters a shell drops from a word (see the module docstring). A translate table, not a regular
# expression, so that this module imports nothing.
DROPPED_CHARS = "`^'\"\\"
_DROP_TABLE = {ord(ch): None for ch in DROPPED_CHARS}
# The words wants_check looks for in the raw payload, after the same normalisation: a superset of everything
# install-ask-hook.py asks about.
TRIGGER_WORDS = ("install.py", "winget", "msiexec", "choco", "cinst", "install-", "iex", "invoke-expression",
                 "scriptblock", "scoop", ".msi", ".msp", ".msu", ".appx", ".appinstaller", "add-app", "add-windows",
                 "dism", "wusa", "enable-windowsoptionalfeature", "-outf", "downloadfile", "bitstransfer", "curl",
                 "wget")
# The JSON escapes of whitespace (wants_check reads the raw payload, where a tab is the two characters \t). An
# escaped backslash is the pair \\, so the text is split on that pair first and each escape read inside a piece.
_WHITESPACE_ESCAPES = (("\\n", "\n"), ("\\r", "\n"), ("\\t", " "), ("\\f", " "), ("\\b", " "))
# What may follow PowerShell's call operator (&) or dot-source operator (.) when the program is computed: an
# expression in parentheses, a subexpression, an array subexpression or a variable other than $env:... .
_COMPUTED_STARTS = ("(", "$(", "@(")
# The environment drive, in both variable spellings: & $env:ProgramFiles\... and & ${env:ProgramFiles}\... name a
# program by its path, which the patterns read as text.
_ENV_PREFIXES = ("$env:", "${env:")
# What may follow "$" in a variable name PowerShell reads: a letter or digit, "_" ($_, $_x) or "{", which opens a
# braced name (${t}, ${global:t}, ${my tool}) that may hold any character.
_VARIABLE_STARTS = "_{"
# What may stand before PowerShell's dot-source operator, whitespace and block comments skipped: the start of the
# text or of a line, a statement or pipeline separator, an opening bracket, an assignment, a comma, or ":" (how a
# JSON string value starts once its quote is dropped). Anywhere else a "." is member access or part of a word
# ($a.b, "v1.$n", 1.5): about_Operators, "Dot sourcing operator" and "Member-access operator",
# https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_operators
_DOT_SOURCE_AFTER = ";|&({=:,\r\n"
# The quote characters PowerShell reads, the typographic ones included (about_Quoting_Rules). A single-quoted part
# of a word is literal and a double-quoted one expands variables, wherever in the word it stands: about_Parsing
# gives Write-Output a'$a' as "a$a" and Write-Output a"$a" as "a4",
# https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_parsing
_SINGLE_QUOTES = "'\u2018\u2019\u201a\u201b"
_DOUBLE_QUOTES = '"\u201c\u201d\u201e'
# Where an unquoted target word ends besides whitespace: the argument-mode metacharacters that start a new token
# (about_Parsing). "(" does too, since "()" after an unquoted literal starts a new argument; "$(" does not, and
# asks before this is reached. "{" is not listed: read as part of the word, it can only make the reader ask.
_TARGET_ENDS = ",;()}|&"
# Where a "#" or "<#" starts a comment: at the start of a token, so after whitespace or a character that starts a
# new one. Foo#Bar is one token (about_Comments, "Notes"),
# https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_comments
_TOKEN_BREAKS = ";|&(){},"  # nosec B105 - PowerShell token-break characters, no secret
# The cmdlets that start the file they are given, with whether the name counts wherever it occurs (the full names)
# or only where a command name is read (the aliases start, saps and ii; start and ii are common words).
_STARTER_NAMES = (("start-process", True), ("invoke-item", True), ("start", False), ("saps", False), ("ii", False))
# The parameters of Start-Process and Invoke-Item, with their aliases and the common parameters: those that name
# the file to start, the switches, which take no value, and those that take a value. Names from the cmdlet
# reference on Microsoft Learn (Start-Process, Invoke-Item, about_CommonParameters).
_START_PATH_PARAMETERS = ("filepath", "path", "pspath", "literalpath", "lp")
_START_SWITCHES = ("nonewwindow", "nnw", "passthru", "wait", "usenewenvironment", "loaduserprofile", "lup",
                   "whatif", "wi", "confirm", "cf", "verbose", "vb", "debug", "db")
_START_VALUES = ("argumentlist", "args", "credential", "runas", "workingdirectory", "redirectstandarderror", "rse",
                 "redirectstandardinput", "rsi", "redirectstandardoutput", "rso", "verb", "windowstyle",
                 "environment", "filter", "include", "exclude", "erroraction", "ea", "warningaction", "wa",
                 "informationaction", "infa", "errorvariable", "ev", "warningvariable", "wv", "informationvariable",
                 "iv", "outvariable", "ov", "outbuffer", "ob", "pipelinevariable", "pv", "progressaction", "proga")
# The longest command (in characters) the hook analyses. The largest Bash or PowerShell command found in 39,629
# real Claude Code tool calls (every session transcript on the maintainer's machine, 2026-12-08) was 61,337
# characters (a here-document writing a file), and 99.99 % were under 47,500; 64 KiB keeps every one of them
# analysed. A longer command is asked about as too long to analyse rather than read, and wants_check selects any
# payload longer than this: a payload is never shorter than the command it carries.
MAX_COMMAND = 65536
# The steps a reader may take per character of its text (TooComplex). The readers below take a handful of steps per
# candidate (an operator, a cmdlet name), and on the same transcripts never more than 4 per character; the bound
# stops the quadratic forms (thousands of iex, Start-Process or <# each read to the end of the statement) at a
# cost linear in the length.
WORK_PER_CHAR = 32
WORK_BASE = 4096


class TooComplex(Exception):
    """A reader took more than WORK_PER_CHAR steps per character of its text: the command is asked about (the
    hook) or selected (wants_check) instead of being read to the end."""


class _Work:
    """The steps a reader has left (WORK_PER_CHAR per character of its text, and WORK_BASE); spend() raises
    TooComplex once they run out."""
    __slots__ = ("left",)

    def __init__(self, text):
        self.left = WORK_PER_CHAR * len(text) + WORK_BASE

    def spend(self, steps):
        self.left -= steps
        if self.left < 0:
            raise TooComplex("the command needs more work to analyse than its length allows")


def dropped(text):
    """text with every character in DROPPED_CHARS removed."""
    return text.translate(_DROP_TABLE)


def continued(text):
    """text with each Bash line continuation removed: a backslash right before a line break (LF, or CR LF), which
    Bash drops with the line break before it splits the line into words (Bash manual, "Escape Character"). A
    backslash that is itself escaped (\\\\ then a line break) is removed too, which only joins more text."""
    if "\\\n" not in text and "\\\r\n" not in text:
        return text
    return text.replace("\\\r\n", "").replace("\\\n", "")


def skip_blank(text, i, lines=False, work=None):
    """The index of the first character at or after i that is neither whitespace nor part of a comment PowerShell's
    tokenizer reads as whitespace: a block comment <# ... #> (to the end of the text when it is not closed, which
    PowerShell refuses to run) or a line comment from # to the end of its line. With lines, a line break is not
    skipped (the index of the line break is returned), for a reader to which it ends the statement. Each
    character passed and searched is a step of work (_Work)."""
    n, start = len(text), i
    while i < n:
        ch = text[i]
        if ch in "\r\n":
            if lines:
                break
            i += 1
        elif ch.isspace():
            i += 1
        elif text.startswith("<#", i):
            close = text.find("#>", i + 2)
            i = n if close < 0 else close + 2
        elif ch == "#":
            close = text.find("\n", i + 1)
            i = n if close < 0 else close
        else:
            break
    if work is not None:
        work.spend(i - start + 1)
    return min(i, n)


def _variable_at(text, i):
    """Whether text[i:] starts with a variable PowerShell reads ($t, $_, $1, ${t}, ${global:t}) other than an
    environment variable."""
    following = text[i + 1:i + 2]  # empty at the end of the text, which "in" would accept
    return (text.startswith("$", i) and following != "" and
            (following.isalnum() or following in _VARIABLE_STARTS) and not text.startswith(_ENV_PREFIXES, i))


def dot_source_at(text, i, work=None):
    """Whether the "." at text[i] stands where PowerShell's dot-source operator can (_DOT_SOURCE_AFTER, with
    whitespace other than a line break and block comments in between skipped): not member access ($a.b), not part
    of a word or number (v1.$n, 1.5)."""
    ch = _preceding(text, i, work=work)
    return ch == "" or ch in _DOT_SOURCE_AFTER


def computed_call(text):
    """Whether lower-case text with the dropped characters removed holds & or . followed by a computed program:
    "(", "$(", "@(" or a variable that is not an environment variable ($t, $_, $1, ${t}, ${global:t}). Whitespace
    and comments between the operator and the program are skipped (skip_blank), as PowerShell's tokenizer skips
    them: & <# c #> $t is a computed call. A "." counts only where the dot-source operator can stand
    (dot_source_at). Over-reports (a Bash `cmd & $X` or `cmd & ${X}`, a "." after ";" or "(" in prose); the hook
    asks only for the PowerShell tool, and wants_check applies this test only to that tool's payload. Raises
    TooComplex past its work bound."""
    work = _Work(text)
    for op in ("&", "."):
        start = text.find(op)
        while start != -1:
            if op == "&" or dot_source_at(text, start, work):
                i = skip_blank(text, start + 1, work=work)
                if text.startswith(_COMPUTED_STARTS, i) or _variable_at(text, i):
                    return True
            start = text.find(op, start + 1)
    return False


def _call_targets(text, work=None):
    """The index after each call operator (&) in text, and after each dot-source operator: a "." where that
    operator can stand (dot_source_at) followed by whitespace, which about_Operators requires of it to tell it from
    the "." of the current directory (. .\\setup.ps1)."""
    at = text.find("&")
    while at != -1:
        yield at + 1
        at = text.find("&", at + 1)
    at = text.find(".")
    while at != -1:
        if text[at + 1:at + 2].isspace() and dot_source_at(text, at, work):
            yield at + 1
        at = text.find(".", at + 1)


def _skip_continued(text, i, work=None):
    """skip_blank, also past a backtick at the end of a line, which continues the line (about_Parsing)."""
    while True:
        i = skip_blank(text, i, work=work)
        if text.startswith("`\n", i):
            i += 2
        elif text.startswith("`\r\n", i):
            i += 3
        else:
            return i


def _target_expands(text, i, work=None):
    """Whether the word at text[i] (lower-case, quotes kept) expands a variable other than an environment variable
    or a subexpression anywhere in it. A single-quoted part is literal; a double-quoted part and an unquoted one
    expand, except a "$" escaped by a backtick. The word ends at whitespace or _TARGET_ENDS outside quotes; an
    unclosed quote runs to the end of the text, which can only make it ask. Each character read is a step of
    work."""
    n, quote, start, found = len(text), "", i, False
    while i < n:
        ch = text[i]
        if quote == "'":
            if ch in _SINGLE_QUOTES:
                quote = ""  # a doubled quote, PowerShell's escape for one, closes and reopens: still literal
        elif ch == "`":
            i += 2  # the escape character: the next character is literal
            continue
        elif ch == "$" and (text.startswith("$(", i) or _variable_at(text, i)):
            found = True
            break
        elif quote:
            if ch in _DOUBLE_QUOTES:
                quote = ""
        elif ch in _SINGLE_QUOTES:
            quote = "'"
        elif ch in _DOUBLE_QUOTES:
            quote = '"'
        elif ch.isspace() or ch in _TARGET_ENDS:
            break
        i += 1
    if work is not None:
        work.spend(i - start + 1)
    return found


def computed_target(text):
    """Whether lower-case text with its quotes kept runs & or the dot-source operator (_call_targets) on a word
    that expands a variable or a subexpression anywhere in it (_target_expands): & "c:\\x\\$name.exe",
    & c:\\x\\$n\\tool.exe, . "$dir\\setup.ps1". The program it names is computed, as in & $t, which
    computed_call sees only at the start of the word, in a copy whose quotes are gone. Over-reports a "&" or a "."
    after ";" inside a string, and a Bash `cmd & "$X"`; the hook asks only for the PowerShell tool. Raises
    TooComplex past its work bound."""
    work = _Work(text)
    return any(_target_expands(text, _skip_continued(text, i, work), work) for i in _call_targets(text, work))


def _expands(text):
    """Whether text expands a variable other than an environment variable or a subexpression anywhere ($t, ${t},
    $( ), not $env:x), the "$" every target computed_target asks about holds."""
    at = text.find("$")
    while at != -1:
        if text.startswith("$(", at) or _variable_at(text, at):
            return True
        at = text.find("$", at + 1)
    return False


def target_candidate(text, kept):
    """The cheap form of computed_target for wants_check. text has the dropped characters removed, kept is the
    same lower-case text before they were: a "$" after a "&", or after a "." followed by whitespace with nothing
    but whitespace other than a line break between it and the start of the text or a character of
    _DOT_SOURCE_AFTER or ">" (the end of a block comment), and kept expanding a variable or subexpression
    somewhere (_expands). True whenever computed_target is, for the raw payload as for the command: removing the
    dropped characters keeps every "&", ".", "$" and whitespace character in order, a "." the hook reads as the
    operator is preceded by one of those characters there too, and kept holds the command's "$" forms unchanged,
    since a JSON escape cannot stand inside one ($e\\"nv: is $e to the hook and to kept alike, while the dropped
    copy would read it as $env:). So & $env:ProgramFiles\\x\\y.exe does not load the hook."""
    last = text.rfind("$")
    if last < 0:
        return False
    if -1 < text.find("&") < last:
        return _expands(kept)
    at = text.find(".")
    while -1 < at < last:
        if text[at + 1:at + 2].isspace():
            j = at - 1
            while j >= 0 and text[j].isspace() and text[j] not in "\r\n":
                j -= 1
            if j < 0 or text[j] in _DOT_SOURCE_AFTER or text[j] == ">":
                return _expands(kept)
        at = text.find(".", at + 1)
    return False


def _name_char(ch):
    """Whether ch (one character, or empty at either end of the text) continues a command name: a letter, a digit,
    "-" or "_"."""
    return ch != "" and (ch.isalnum() or ch in "-_")


def _preceding(text, i, lines=False, work=None):
    """The character before text[i] with whitespace other than a line break and block comments in between
    skipped, or "" at the start of the text. With lines, line breaks are skipped too. Each character passed and
    searched back over is a step of work."""
    j, found, searched = i - 1, "", 0
    while j >= 0:
        ch = text[j]
        if ch.isspace() and (lines or ch not in "\r\n"):
            j -= 1
        elif ch == ">" and j > 0 and text[j - 1] == "#":
            opened = text.rfind("<#", 0, j - 1)
            if opened < 0:
                searched = j  # the search went back to the start of the text
                found = ch
                break
            j = opened - 1
        else:
            found = ch
            break
    if work is not None:
        work.spend(i - j + searched)
    return found


def _at_command_start(text, i, work=None):
    """Whether the word at text[i] is where PowerShell reads a command name: at the start of the text or of a
    line, or after ; | & ( { = or : (the last is how a JSON string value starts once its quote is dropped, so the
    raw payload reads as the command does), with other whitespace and block comments in between (_preceding)."""
    ch = _preceding(text, i, work=work)
    return ch == "" or ch in ";|&({=:\r\n"


def _program_starters(text, work=None):
    """The start index, end index and name of every name of a cmdlet that starts a file it is given
    (Start-Process, Invoke-Item) in text: the full names wherever they occur (a module-qualified name loses its
    backslash once the dropped characters are removed), their aliases (start, saps, ii) only where a command name
    is read (_at_command_start), since start and ii are common words."""
    for name, anywhere in _STARTER_NAMES:
        at = text.find(name)
        while at != -1:
            end = at + len(name)
            if (not _name_char(text[end:end + 1]) and
                    (anywhere or (not _name_char(text[at - 1:at]) and _at_command_start(text, at, work)))):
                yield at, end, name
            at = text.find(name, at + 1)


def _words(text, i, work=None, quoted=False):
    """The words of the PowerShell statement that starts at text[i], each with whether it is complete: a word
    ends at whitespace outside brackets, and the statement at ; | & a line break or a closing bracket outside
    brackets, or at the end of the text. A word whose brackets the text does not close is yielded as incomplete
    and ends the statement (quotes are dropped, so a bracket inside a string can open one that never closes).

    quoted is for a copy that keeps its quotes: a quoted string ('C:\\Program Files', "a b", the typographic
    quotes too) is part of the word it stands in, whitespace and brackets inside it included, and a backtick
    makes the next character literal, as about_Parsing and about_Quoting_Rules have it; an unclosed quote runs to
    the end of the text (PowerShell refuses to run it). Each character read is a step of work."""
    n = len(text)
    while True:
        i = skip_blank(text, i, lines=True, work=work)
        if i >= n or text[i] in ";|&\r\n)]}":
            return
        start, depth, quote = i, 0, ""
        while i < n:
            ch = text[i]
            if quote:
                if ch == "`" and quote == '"':
                    i += 1
                elif (ch in _SINGLE_QUOTES) if quote == "'" else (ch in _DOUBLE_QUOTES):
                    quote = ""
            elif quoted and ch == "`":
                i += 1
            elif quoted and ch in _SINGLE_QUOTES:
                quote = "'"
            elif quoted and ch in _DOUBLE_QUOTES:
                quote = '"'
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and (ch.isspace() or ch in ";|&"):
                break
            i += 1
        i = min(i, n)
        if work is not None:
            work.spend(i - start + 1)
        yield text[start:i], depth == 0
        if depth:
            return


def _computed_word(word, work=None):
    """Whether a PowerShell argument is computed: an expression, a subexpression, an array subexpression, a
    splatted hash table (@args), a script block, or a word that holds a variable other than an environment
    variable anywhere (C:\\$dir\\setup.exe, read with the backslashes dropped)."""
    if work is not None:
        work.spend(len(word) + 1)
    if word.startswith(("(", "@", "{")) or "$(" in word:
        return True
    at = word.find("$")
    while at != -1:
        if _variable_at(word, at):
            return True
        at = word.find("$", at + 1)
    return False


def _start_parameter(name):
    """What a parameter name given to Start-Process or Invoke-Item is: "path", "switch" or "value". PowerShell takes
    an exact name or alias first, then an unambiguous prefix. A name that may be a path parameter is one (its value
    is then checked), and a name not known here is a switch, so the word after it is read as a possible path rather
    than skipped: both mistakes only ask."""
    if any(path.startswith(name) for path in _START_PATH_PARAMETERS):
        return "path"
    if name in _START_SWITCHES:
        return "switch"
    if name in _START_VALUES:
        return "value"
    if any(switch.startswith(name) for switch in _START_SWITCHES):
        return "switch"
    return "value" if any(value.startswith(name) for value in _START_VALUES) else "switch"


def computed_start(text, quoted=False):
    """Whether lower-case text runs Start-Process (start, saps) or Invoke-Item (ii) with a file path that is
    computed (_computed_word): the value of a path parameter (-FilePath and its aliases, -Path, -LiteralPath, any
    unambiguous prefix, also as -FilePath:$t), or the first positional argument, which both cmdlets bind to the
    path when no path parameter names it; Invoke-Item after a pipe with no path given takes it from the pipeline,
    which asks too. A switch parameter takes no value; a parameter that takes one (_start_parameter) takes the next
    word, and the words after it while one ends in a comma (a list), and so does a path. The whole statement is
    read: a positional word does not end it, since a path parameter named later binds the path instead
    (Start-Process notepad -FilePath $t starts $t), and a later positional word is the argument list. A word whose
    brackets do not close asks (True), since it may hide the path.

    text has the dropped characters removed, or with quoted (_words) keeps its quotes, so a quoted value with a
    space in it (-WorkingDirectory 'C:\\Program Files') stays one word; each word is then read with the dropped
    characters removed, as before. The hook reads both copies. Over-reports a path in a word the cmdlets read as
    another parameter's value when that parameter is not known here; a name built in an earlier statement or a
    script stays unseen. Raises TooComplex past its work bound."""
    work = _Work(text)
    for at, end, cmdlet in _program_starters(text, work):
        value_of, path_given = None, False  # value_of: "path" while the next word is a path, "skip" for another
        for word, complete in _words(text, end, work, quoted):
            if not complete:
                return True
            if quoted:
                word = dropped(word)
            if value_of == "path":
                if _computed_word(word, work):
                    return True
                if not word.endswith(","):
                    value_of = None
                continue
            if value_of == "skip":
                if not word.endswith(","):
                    value_of = None
                continue
            if word.startswith("-") and len(word) > 1 and word != "--":
                param, colon, value = word[1:].partition(":")
                kind = _start_parameter(param)
                if kind == "path":
                    path_given = True
                    if not colon:
                        value_of = "path"
                    elif _computed_word(value, work):
                        return True
                elif kind == "value" and not colon:
                    value_of = "skip"
                continue
            if word == "--" or path_given:
                continue  # after the path, a positional word is the argument list
            path_given = True
            if _computed_word(word, work):
                return True
            if word.endswith(","):
                value_of = "path"
        # No path given: Invoke-Item takes its path from the pipeline ($f | ii), Start-Process takes no input.
        if not path_given and cmdlet in ("invoke-item", "ii") and _piped(text, at, work):
            return True
    return False


def _last_token_char(text, end, work=None):
    """The last character before text[end] that is neither whitespace nor inside a comment, or "" when there is
    none. A "#" or "<#" starts a comment only at the start of a token (_TOKEN_BREAKS), as about_Comments has it,
    so the # of C:\\a#b is part of the word."""
    last, i = "", 0
    while i < end:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch in "#<" and (i == 0 or text[i - 1].isspace() or text[i - 1] in _TOKEN_BREAKS):
            j = skip_blank(text, i, work=work)
            if j > i:
                i = j
                continue
        last = ch
        i += 1
    if work is not None:
        work.spend(end + 1)
    return last


def _piped(text, at, work=None):
    """Whether the command name at text[at] follows a pipe, line breaks and comments in between: $f | ii, and
    $f | # c, a line break, then ii, since PowerShell continues a pipeline past a line break after "|" and reads a
    comment as whitespace. Either of two readers saying so is enough: _preceding (block comments only), and
    _last_token_char, which also skips # comments; in these copies quotes are dropped, so "$x # y" | ii reads
    as a comment to the latter, and the former still sees its pipe."""
    return _preceding(text, at, lines=True, work=work) == "|" or _last_token_char(text, at, work) == "|"


def start_candidate(text):
    """The cheap form of computed_start for wants_check: Start-Process, Invoke-Item or one of their aliases where
    computed_start looks for one, followed anywhere later in the text by a character every computed path or
    unclosed bracket holds ($ ( @ { or [). It is true whenever computed_start is, for the raw payload as for the
    command (in either of its copies: a starter found where quotes are kept is one where they are dropped too), so
    the hook is never skipped for one it asks about; Invoke-Item with a "|" anywhere before it qualifies as well,
    a superset of the pipe computed_start reads (_piped) that needs no comment reader. Raises TooComplex past its
    work bound."""
    last = max(text.rfind(ch) for ch in "$(@{[")  # -1 when the text holds none
    pipe = text.find("|")  # the first pipe: Invoke-Item after it has one somewhere before it
    work = _Work(text)
    return any(end <= last or (name in ("invoke-item", "ii") and -1 < pipe < at)
               for at, end, name in _program_starters(text, work))


def computed_iex(text):
    """Whether lower-case text with the dropped characters removed runs Invoke-Expression (iex) on code that is not
    a plain literal: the statement after the name holds a computed word (_computed_word: a variable, an
    expression, a script block), a word whose brackets do not close, or no word at all (the code comes from the
    pipeline: $cmd | iex). Quotes are dropped, so a single-quoted literal that holds a $ also asks; only a literal
    with none of these characters (iex 'Get-Date') stays silent, and its text is matched by the other patterns.
    Raises TooComplex past its work bound."""
    work = _Work(text)
    for name in ("invoke-expression", "iex"):
        at = text.find(name)
        while at != -1:
            end = at + len(name)
            if not _name_char(text[end:end + 1]) and (name != "iex" or not _name_char(text[at - 1:at])):
                read = False
                for word, complete in _words(text, end, work):
                    read = True
                    if not complete or _computed_word(word, work):
                        return True
                if not read:
                    return True
            at = text.find(name, at + 1)
    return False


def unescaped(raw, carriage_return="\n"):
    """raw JSON text with its line-break escapes read as a line break, its other whitespace escapes as a space and
    each escaped backslash as one backslash (the other escapes, \\" and \\/, keep their backslash, which dropped()
    removes); None when it holds a \\u escape. A \\r escape becomes carriage_return: a line feed for the readers
    (one line break, as they need it), a carriage return for the copy whose Bash continuations are joined, where a
    backslash before CR LF must read as the hook's command has it."""
    if "\\" not in raw:
        return raw
    escapes = _WHITESPACE_ESCAPES if carriage_return == "\n" else tuple(
        (escape, carriage_return if escape == "\\r" else char) for escape, char in _WHITESPACE_ESCAPES)
    pieces = raw.split("\\\\")
    for i, piece in enumerate(pieces):
        if "\\" not in piece:
            continue
        if "\\u" in piece:
            return None
        for escape, char in escapes:
            piece = piece.replace(escape, char)
        pieces[i] = piece
    return "\\".join(pieces)


def tool_name(raw):
    """The value of the "tool_name" key in raw JSON text when that quoted key occurs exactly once, followed by a
    colon and a string with no escape in it; else None.

    The read is certain under those conditions: inside a JSON string a quote is always escaped (\\"), so the
    quoted key can only occur as a real key or string value, and one occurrence means no nested key or duplicate
    (json.loads keeps the last duplicate) can disagree with it. A key spelled with a \\u escape is not seen, so
    callers read the tool only from text with no \\u escape. The same rule as the dispatcher's top_string, kept
    here because this module imports nothing; wants_check uses it only when its caller passes no tool."""
    needle = '"tool_name"'
    i = raw.find(needle)
    if i < 0 or raw.find(needle, i + 1) >= 0:
        return None
    j, n = i + len(needle), len(raw)
    while j < n and raw[j] in " \t\r\n":
        j += 1
    if j >= n or raw[j] != ":":
        return None
    j += 1
    while j < n and raw[j] in " \t\r\n":
        j += 1
    if j >= n or raw[j] != '"':
        return None
    k = raw.find('"', j + 1)
    if k < 0:
        return None
    value = raw[j + 1:k]
    return None if "\\" in value else value


def wants_check(raw, tool=None):
    """Whether a raw PreToolUse payload could hold a command install-ask-hook.py asks about. Text that is not
    ASCII always qualifies, since folding can turn it into a trigger, and so does text with a \\u escape, and a
    payload longer than MAX_COMMAND, whose command the hook may refuse to analyse. A computed call, a call operator
    with a "$" after it (target_candidate), or a Start-Process or Invoke-Item that may be given a computed path
    (start_candidate), qualifies unless the tool is known with certainty to be one other than PowerShell: the hook
    asks about these only for the PowerShell tool, and a Bash `cmd & $X` would otherwise load the hook for nothing.
    A backslash before an escaped line break may be a Bash continuation (inst\\<line break>all.py), so the same test
    is applied to a second copy with the continuations joined (continued), as the hook reads both. A reader that
    passes its work bound (TooComplex) selects the payload.

    tool is the payload's tool_name as the caller read it with certainty (the dispatcher's top_string, the same
    rule as tool_name), so the payload is not scanned for the key twice. When it is None (the hook's own callers,
    or a caller that could not read the tool), tool_name reads it from raw, and a tool that cannot be read keeps
    the computed call (fails closed). A caller must never pass a tool it did not read with that rule."""
    if not raw.isascii() or len(raw) > MAX_COMMAND:
        return True
    text = unescaped(raw)
    if text is None:
        return True
    tools = [tool]
    try:
        if _selects(text, raw, tools):
            return True
        if "\\\\\\n" in raw or "\\\\\\r" in raw:  # a backslash, then the escape of a line break
            return _selects(continued(unescaped(raw, carriage_return="\r")), raw, tools)
    except TooComplex:
        return True
    return False


def _selects(text, raw, tools):
    """wants_check's test on one unescaped copy of the payload. tools[0] is the caller's tool; when it is None it
    is read from raw (tool_name) when it is needed, and a tool read there is kept for the second copy."""
    kept = text.lower()
    text = dropped(kept)
    if any(word in text for word in TRIGGER_WORDS):
        return True
    if tools[0] is None:
        tools[0] = tool_name(raw)  # unescaped() returned text: raw holds no \\u escape, every key is literal
    tool = tools[0]
    return (tool is None or tool == "PowerShell") and (computed_call(text) or target_candidate(text, kept) or
                                                       start_candidate(text))
