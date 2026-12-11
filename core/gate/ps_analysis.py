# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""ps_analysis.py: what a PowerShell tool call would do, read from PowerShell's own syntax tree against a positive
allowlist.

Owner: the implement-from-spec plugin; this file lives in the plugin's core/gate/ directory. Standard library only
(Python 3.9+). The approval gate (core/gate/spec-approval-gate.py) loads it by path, compiled from source
(ifs_paths.load_source), only for a PowerShell tool call in a gated session, so no other call pays for it.

Syntax comes from the engine, meaning from this module. parse() runs core/gate/ps-ast.ps1 with a trusted engine:
the command travels as data on standard input, the helper hands it to the language parser and prints the tree as
JSON; nothing is evaluated. The engine is the one Claude Code's PowerShell tool runs (core/platform host
tool_powershell: PowerShell 7 when it is installed, else Windows PowerShell 5.1), because the two parse different
languages: 7 accepts the pipeline-chain operators (&&, ||), the ternary and null-coalescing operators, null-conditional
member access and the background operator, which 5.1 rejects as parse errors. ps_tables.json "grammar_7" lists that
grammar, each construct analysed (a pipeline chain: both sides are walked) or refused as opaque on purpose.
analyse() then walks that tree. Every command must resolve to an entry it knows:

    a cmdlet of ps_tables.json "cmdlets", by its canonical, module-qualified name, an alias of the engine's
    built-in alias table (never the user's session), or a unique abbreviation of its parameters
                        read cmdlets (Get-ChildItem, Get-Content, Get-Item, Test-Path, Select-String,
                        Resolve-Path) and write cmdlets (Set-Content, Add-Content, Out-File, New-Item), whose
                        write paths the gate judges like any other write (inside ai-planning/ before approval)
    an AWS Tools cmdlet of "aws_cmdlets", classified by the service operation it calls: read_only only when that
                        operation changes nothing; Read-S3Object and a download by Copy-S3Object also write a
                        local file, which is judged as a write. Its arguments bind through its parameter table
                        (positions, aliases, switches; a parameter it does not list is opaque), and a parameter of
                        "aws_refused_parameters" (a profile, whose credential_process runs a program, credentials,
                        the endpoint, the client configuration) is opaque on every AWS cmdlet
    a native executable by program identity (the name without directory, letter case and a Windows or script
                        suffix: cdk.ps1 is cdk), resolved by the caller the way PowerShell finds it
                        (Context.resolve_native): git's read subcommands and the plugin's own scripts, run by the
                        program's own binary, are permitted before approval; others are
                        judged after approval by the gate's command rules and write analysis, like a Bash command.
                        A batch file (.cmd, .bat), whose command line cmd.exe parses again, is never permitted
                        before approval, and an argument cmd.exe would interpret makes the command opaque. A
                        PowerShell script is opaque, found on PATH or named by its path (.\\x.ps1: it runs in the
                        session, so a location it sets holds for the later commands), and so is a path without
                        the suffix of an executable or batch file; one exception, an npm launcher (name.ps1,
                        which npm writes beside name.cmd and PowerShell prefers) found on PATH whose text is
                        exactly the generated one, is judged as node running its target (npm_launcher), never
                        permitted before approval, and a comma list, -name:value or -- passed to it is opaque,
                        since it gets them as a script's arguments, not as one native word

Names resolve in PowerShell's command precedence (about_Command_Precedence): an alias, then a function, then a
cmdlet, then an external program. The functions of the default session ("functions": cd.., cd\\, the drive
functions A: to Z:, mkdir and the rest) are refused as opaque, since they change the location the later relative
paths are read against or run script code.

Each finding names the construct it is about and carries a severity:
    fatal   the command cannot be read at all, judged like opaque (denied before approval, asks after it): a parse
            error, a missing or untrusted engine, a helper that failed or ran out of its bounds
    opaque  denied before approval, asks after it: the analysis cannot see what runs (script blocks,
            Invoke-Expression and the other opaque commands, the call operator with a computed target, the
            dot-source operator, a built-in function, nested powershell, pwsh, cmd and other interpreters, an
            encoded command, a program the gate cannot be sure of (not found, refused, run through a file
            association, a PowerShell script, a path without an executable's or batch file's suffix), an
            argument cmd.exe would interpret for a batch file, a comma list it cannot read,
            subexpressions, splatting, an unknown or edition-dependent command, an ambiguous or unknown
            parameter, a provider other than FileSystem, a PSDrive other than a drive letter, a wildcard or
            computed destination, a write cmdlet fed its paths by the pipeline, an assignment, a function, a
            statement other than a pipeline, the ternary, null-coalescing and null-conditional operators of
            PowerShell 7)
    pre     denied before approval, nothing after it: a command that is not on the pre-approval allowlist but
            whose effects the gate does see after approval (a native program, an npm launcher judged as node,
            the call operator with a literal target)
Live changes are not findings: an AWS cmdlet whose operation is not read-only asks before and after approval
(Command.live), and a native command meets the skills' command rules in the gate.

    load_tables(path)          ps_tables.json, checked for its shape (check_tables) and indexed
    parse(command, ...)        the helper's tree (a dict); ParseFailed for a missing or untrusted engine or
                               helper, a time or output bound, output that is not the helper's JSON, a tree
                               from another edition than the engine's
    analyse(tree, tables, ctx) Analysis(commands, findings, edition)
    Context(...)               what the caller decides: the host (windows), how a bare native name resolves
                               (resolve_native, a path or a Native), whether an argument names one of the
                               plugin's own scripts (plugin_script) and which arguments a batch file may get
                               (batch_problem)
"""

import collections
import json
import os
import re

FORMAT = 1
OUTPUT_LIMIT = 16 * 1024 * 1024
COMMAND_LIMIT = 256 * 1024
TIMEOUT_SECONDS = 30
ENGINE_FLAGS = ["-NoProfile", "-NonInteractive", "-NoLogo", "-ExecutionPolicy", "Bypass", "-File"]
NATIVE_SUFFIXES = (".exe", ".cmd", ".bat", ".com")
# The suffixes a program's identity drops (program_identity): the ones PowerShell runs a file by (an executable, a
# batch file, a PowerShell script) and Windows' default PATHEXT, which also completes a bare name. A command rule names
# the program (cdk deploy), so cdk.ps1 deploy and cdk.CMD deploy must meet it as cdk.
IDENTITY_SUFFIXES = NATIVE_SUFFIXES + (".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msc", ".cpl")
# The file a program-specific exception (git's read subcommands, python running the plugin's scripts) trusts: the
# program's own binary, name.exe or name.com on Windows and name itself elsewhere; never a launcher or a script.
BINARY_SUFFIXES = (".exe", ".com")
BATCH_SUFFIXES = (".cmd", ".bat")
# What PowerShell starts itself rather than through cmd.exe or a file association: an executable, or (.ps1) a script it
# runs in the session.
DIRECT_SUFFIXES = (".exe", ".com", ".ps1")
WILDCARD_CHARS = frozenset("*?[]")
# The names a redirection discards output into when written as text: NUL, the Windows null device. The variable $null is
# recognised as a variable only ('x' > '$null' writes a file named $null).
NULL_DEVICES = {"nul"}
VERB_NOUN_RE = re.compile(r"^[A-Za-z]+-[A-Za-z0-9_.]+$")
PROVIDER_RE = re.compile(r"^(?:[A-Za-z0-9_.]+\\)?([A-Za-z0-9_.]+)::(.*)$", re.S)
DRIVE_PREFIX_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*):")
COMMON_SWITCHES = {"Verbose", "Debug"}
# What aws_parameter returns for a parameter of ps_tables.json aws_refused_parameters (its finding already made).
REFUSED = "\0refused"
# A path of the Environment provider (env:GIT_DIR, Env:\GIT_DIR, Microsoft.PowerShell.Core\Environment::GIT_DIR):
# the variable it names, empty for the drive itself.
ENV_PATH_RE = re.compile(r"^(?:(?:Microsoft\.PowerShell\.Core\\)?Environment::|env:)(.*)$", re.I | re.S)
# The shape of ps_tables.json native.git, which the Bash analysis reads too (spec-approval-gate.py git_table checks
# the same keys).
GIT_TABLE_LISTS = ("known_subcommands", "plain_global_options", "plain_environment", "program_environment",
                   "program_options", "program_subcommands", "help_options", "pre_approval_subcommands")
GIT_TABLE_MAPS = ("program_options_by_subcommand", "program_short", "program_forms", "abbreviation_exceptions",
                  "read_only_forms")
# How the walk treats a construct of PowerShell 7's grammar (ps_tables.json "grammar_7"): its parts are walked like
# any other, or it is refused as opaque.
GRAMMAR_HANDLING = ("analysed", "opaque")
ENCODED_RE = re.compile(r"^[-/]e(?:n(?:c(?:o(?:d(?:e(?:d(?:c(?:o(?:m(?:m(?:a(?:n(?:d)?)?)?)?)?)?)?)?)?)?)?)?)?$|"
                        r"^[-/]ec$", re.I)
# Statement and expression types the walk names when it refuses them (the rest are named by their class).
CONSTRUCTS = {
    "AssignmentStatementAst": "an assignment", "FunctionDefinitionAst": "a function definition",
    "IfStatementAst": "an if statement", "ForEachStatementAst": "a foreach loop", "ForStatementAst": "a for loop",
    "WhileStatementAst": "a while loop", "DoWhileStatementAst": "a do loop", "DoUntilStatementAst": "a do loop",
    "SwitchStatementAst": "a switch statement", "TryStatementAst": "a try statement",
    "TrapStatementAst": "a trap statement", "DataStatementAst": "a data section",
    "TypeDefinitionAst": "a class or enum definition", "UsingStatementAst": "a using statement",
    "ConfigurationDefinitionAst": "a DSC configuration", "DynamicKeywordStatementAst": "a dynamic keyword",
    "ReturnStatementAst": "a return statement", "ExitStatementAst": "an exit statement",
    "ThrowStatementAst": "a throw statement", "BreakStatementAst": "a break statement",
    "ContinueStatementAst": "a continue statement", "BlockStatementAst": "a parallel or sequence block",
    "ScriptBlockExpressionAst": "a script block", "SubExpressionAst": "a subexpression ($(...))",
    "ArrayExpressionAst": "an array subexpression (@(...))", "InvokeMemberExpressionAst": "a method call",
    "MemberExpressionAst": "a member access", "TypeExpressionAst": "a .NET type", "ConvertExpressionAst": "a cast",
    "HashtableAst": "a hashtable", "BinaryExpressionAst": "an operator expression",
    "UnaryExpressionAst": "an operator expression", "TernaryExpressionAst": "a ternary expression",
    "IndexExpressionAst": "an index expression", "AttributedExpressionAst": "an attributed expression",
    "UsingExpressionAst": "a $using: variable", "ErrorStatementAst": "a statement PowerShell could not parse",
    "ErrorExpressionAst": "an expression PowerShell could not parse",
}

Finding = collections.namedtuple("Finding", "severity construct text")
Analysis = collections.namedtuple("Analysis", "commands findings edition")
# What a bare native name resolves to (Context.resolve_native): path, the file PowerShell would run; kind, "executable",
# "batch" (a .cmd or .bat file cmd.exe runs) or "script" (a .ps1 file); problem, why the gate cannot rely on it
# (refused as untrusted or inside the repository, started through a file association, not found), or None.
Native = collections.namedtuple("Native", "path kind problem")


class ParseFailed(Exception):
    """The command could not be parsed by the helper (or the helper could not be run safely)."""


class Command:
    """One command of the tree. kind: "cmdlet", "aws" or "native"; name: the canonical cmdlet name or the native
    program's identity; entry: its table entry; writes: [(path text, construct)] the command writes; argv: a
    native command's arguments as static strings (None when one is computed); path: a native's resolved path;
    live: the reason an AWS operation that changes something asks; pre_approval: permitted before approval;
    text: the command's source text."""

    def __init__(self, kind, name, text):
        self.kind, self.name, self.text = kind, name, text
        self.entry, self.writes, self.argv, self.path, self.live, self.pre_approval = None, [], None, None, None, False
        self.named_by_path, self.batch, self.script, self.unsure = False, False, False, False
        self.launcher = None

    def __repr__(self):
        return f"Command({self.kind}, {self.name}, writes={self.writes}, argv={self.argv}, live={self.live})"


class Context:
    """windows: the host is Windows (paths are drive paths); resolve_native(name) -> an absolute path (an
    executable), a Native, or None when nothing is found; plugin_script(text) -> whether a script argument names one
    of the plugin's own scripts; batch_problem(args) -> why cmd.exe could read one of args as syntax, or None (the
    default refuses every argument list, so a caller that does not say how a batch file is judged gets opaque);
    read_script(path) -> the text of a PowerShell script resolve_native found, or None (the default reads at most
    LAUNCHER_LIMIT bytes of UTF-8), for npm_launcher."""

    def __init__(self, windows=False, resolve_native=None, plugin_script=None, batch_problem=None,
                 read_script=None):
        self.windows = windows
        self.resolve_native = resolve_native or (lambda name: None)
        self.plugin_script = plugin_script or (lambda text: False)
        self.batch_problem = batch_problem or (lambda args: "no rule for a batch file's arguments was given")
        self.read_script = read_script or read_launcher


# ------------------------------------------------------------------------------------------- tables

def load_tables(path):
    with open(path, encoding="utf-8") as fh:
        return check_tables(json.load(fh), path)


def check_aws_parameters(name, entry, refused, path):
    """An AWS cmdlet's parameter table (ps_tables.json aws_cmdlets.<name>.parameters), when it has one: each
    parameter with a list of aliases, a position of 1 or more and a switch flag, none of them refused (they are
    judged by aws_refused_parameters), and the local-write and download parameters among them. A cmdlet that writes
    a local file needs the table, since its positional arguments are placed by it (ps_analysis bind_aws)."""
    listed = entry.get("parameters")
    local = entry.get("local_write_parameters", []) + entry.get("download_parameters", [])
    if listed is None:
        if local:
            raise ValueError(f"{path}: AWS cmdlet {name} writes a local file and needs its parameters")
        return
    if not isinstance(listed, dict):
        raise ValueError(f"{path}: AWS cmdlet {name} parameters must be an object")
    for pname, spec in listed.items():
        position = spec.get("position") if isinstance(spec, dict) else None
        if not isinstance(spec, dict) or not isinstance(spec.get("aliases", []), list) or \
                not isinstance(spec.get("switch", False), bool) or \
                (position is not None and (not isinstance(position, int) or isinstance(position, bool) or
                                           position < 1)):
            raise ValueError(f"{path}: AWS cmdlet {name} parameter {pname} needs aliases, a position and a switch "
                             "of the documented shape")
        if pname in refused:
            raise ValueError(f"{path}: AWS cmdlet {name} lists {pname}, which aws_refused_parameters judges")
    for pname in local:
        if pname not in listed:
            raise ValueError(f"{path}: AWS cmdlet {name} names {pname}, which its parameters do not list")


def check_tables(tables, path):
    """The tables, checked for their shape (ValueError naming path otherwise) and indexed by lower-case name."""
    if not isinstance(tables, dict) or tables.get("format") != 1:
        raise ValueError(f"{path}: not a ps_tables.json of format 1")
    for key in ("aliases", "cmdlets", "aws_cmdlets", "common_parameters", "aws_common_parameters",
                "aws_refused_parameters", "native"):
        if not isinstance(tables.get(key), dict):
            raise ValueError(f"{path}: {key} must be an object")
    for key in ("edition_dependent", "functions", "opaque_commands", "nested_interpreters", "aws_modules",
                "aws_noun_prefixes", "grammar_7"):
        if not isinstance(tables.get(key), list):
            raise ValueError(f"{path}: {key} must be a list")
    for entry in tables["grammar_7"]:
        if not isinstance(entry, dict) or not entry.get("node") or not entry.get("example") or \
                entry.get("handling") not in GRAMMAR_HANDLING:
            raise ValueError(f"{path}: a grammar_7 entry needs a node, an example and a handling of "
                             + " or ".join(GRAMMAR_HANDLING))
    for name, entry in tables["cmdlets"].items():
        if entry.get("effect") not in ("read", "write") or not isinstance(entry.get("parameters"), dict):
            raise ValueError(f"{path}: cmdlet {name} needs an effect and parameters")
    for key in ("aws_common_parameters", "aws_refused_parameters"):
        for name, aliases in tables[key].items():
            if not isinstance(aliases, list) or not all(isinstance(a, str) and a for a in aliases):
                raise ValueError(f"{path}: {key}.{name} must be a list of aliases")
    for name, entry in tables["aws_cmdlets"].items():
        if not isinstance(entry.get("read_only"), bool) or not entry.get("operation"):
            raise ValueError(f"{path}: AWS cmdlet {name} needs an operation and read_only")
        check_aws_parameters(name, entry, tables["aws_refused_parameters"], path)
    git = tables["native"].get("git")
    if not isinstance(git, dict):
        raise ValueError(f"{path}: native.git must be an object")
    for key in GIT_TABLE_LISTS:
        if not isinstance(git.get(key), list) or not all(isinstance(v, str) for v in git[key]):
            raise ValueError(f"{path}: native.git.{key} must be a list of strings")
    for key in GIT_TABLE_MAPS:
        if not isinstance(git.get(key), dict):
            raise ValueError(f"{path}: native.git.{key} must be an object")
    index = {k.lower(): k for k in tables["cmdlets"]}
    tables["_cmdlets"] = index
    tables["_aws"] = {k.lower(): k for k in tables["aws_cmdlets"]}
    tables["_opaque"] = {k.lower(): k for k in tables["opaque_commands"]}
    tables["_nested"] = {k.lower() for k in tables["nested_interpreters"]}
    tables["_edition"] = {k.lower() for k in tables["edition_dependent"]}
    tables["_functions"] = {k.lower(): k for k in tables["functions"]}
    return tables


# ------------------------------------------------------------------------------------------- parsing

def parse(command, helper, engine, env, cwd, run=None, timeout=TIMEOUT_SECONDS, edition=None):
    """The helper's tree for `command`. `run(argv, input_bytes, env, cwd, timeout)` returns (returncode, stdout
    bytes); the default starts the engine with subprocess (an argument list, no shell, the command on standard
    input). `edition` ("Core" or "Desktop"), when given, is the edition the caller chose the engine for: a tree the
    helper reports from another edition is refused, so the command is never read in a grammar other than the one
    that runs it. ParseFailed for an engine or helper missing, a command over COMMAND_LIMIT, a time limit, output
    over OUTPUT_LIMIT, a non-zero exit, output that is not the helper's JSON, the helper's own error, or a tree of
    another edition."""
    if not engine or not os.path.isabs(engine):
        raise ParseFailed("no PowerShell engine was found at its install location")
    data = command.encode("utf-8")
    if len(data) > COMMAND_LIMIT:
        raise ParseFailed(f"the command is longer than {COMMAND_LIMIT} bytes")
    argv = [engine] + ENGINE_FLAGS + [helper]
    try:
        code, out = (run or _run)(argv, data, env, cwd, timeout)
    except TimeoutError:
        raise ParseFailed(f"the PowerShell parser helper did not finish within {timeout} seconds")
    except OSError as exc:
        raise ParseFailed(f"the PowerShell engine could not be started ({type(exc).__name__}: {exc})")
    if len(out) > OUTPUT_LIMIT:
        raise ParseFailed("the PowerShell parser helper printed more than its output limit")
    if code != 0:
        raise ParseFailed(f"the PowerShell parser helper exited {code}")
    try:
        tree = json.loads(out.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        raise ParseFailed("the PowerShell parser helper printed something that is not its JSON")
    if not isinstance(tree, dict) or tree.get("format") != FORMAT:
        raise ParseFailed("the PowerShell parser helper printed output of another format")
    if "error" in tree:
        raise ParseFailed(f"the PowerShell parser helper failed ({tree['error']})")
    if not isinstance(tree.get("ast"), dict) or not isinstance(tree.get("errors"), list):
        raise ParseFailed("the PowerShell parser helper printed no tree")
    if edition is not None and tree.get("edition") != edition:
        raise ParseFailed(f"the PowerShell parser helper reported the {tree.get('edition')!s} edition, not the "
                          f"{edition} edition its engine was chosen for")
    check_shape(tree["ast"], command)
    return tree


# What PowerShell's parser accepts with no statement in the script: whitespace, comments and statement separators.
_NO_STATEMENT_RE = re.compile(r"(?:\s|;|<#.*?#>|#[^\r\n]*)*", re.S)


# The named blocks of a script (ScriptBlockAst properties, each a NamedBlockAst). ParseInput gives a script that names
# none of them an unnamed EndBlock, empty or not; a script that names its blocks (begin { } process { }, PowerShell
# 7.3's clean { }) holds those and no EndBlock unless it names end { }, and the helper leaves the null ones out. So
# PowerShell 7's tree of `clean { Remove-Item x }` is a ScriptBlockAst holding only a CleanBlock (the first Windows
# run, 2026-12-08), where 5.1, which has no clean block, reads a command named clean in an unnamed EndBlock.
NAMED_BLOCKS = ("BeginBlock", "ProcessBlock", "EndBlock", "CleanBlock", "DynamicParamBlock")


def check_shape(root, command):
    """ParseFailed unless the tree has the shape ps-ast.ps1 always prints: a ScriptBlockAst holding at least one named
    block (NAMED_BLOCKS), every one of them a NamedBlockAst, and every node an object with its type and integer
    offsets. A script with no statement is accepted only when the command holds nothing but whitespace, comments and
    ';': a tree that lost its statements (a helper that printed part of it) would otherwise read as a command that
    does nothing, and be allowed."""
    named = [root[k] for k in NAMED_BLOCKS if k in root] if is_node(root) else []
    if not is_node(root) or root.get("type") != "ScriptBlockAst" or not named or \
            any(not is_node(block) or block.get("type") != "NamedBlockAst" for block in named):
        raise ParseFailed("the PowerShell parser helper printed a tree without its script block")
    pending = [root]
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, dict):
            if "type" in value and not (isinstance(value["type"], str) and
                                        all(isinstance(value.get(k), int) and not isinstance(value.get(k), bool)
                                            for k in ("start", "end"))):
                raise ParseFailed("the PowerShell parser helper printed a node without its type and offsets")
            pending.extend(value.values())
    blocks = ("ParamBlock", "BeginBlock", "ProcessBlock", "DynamicParamBlock", "CleanBlock")
    if not (root.get("EndBlock") or {}).get("Statements") and not any(k in root for k in blocks) and \
            not _NO_STATEMENT_RE.fullmatch(command or ""):
        raise ParseFailed("the PowerShell parser helper printed a tree with no statement for a command that holds one")


def _run(argv, data, env, cwd, timeout):
    import subprocess
    try:
        # Argument list: an engine found at its fixed install location, fixed flags, the plugin's own helper. The
        # command is data on standard input, never on the command line.
        done = subprocess.run(argv, input=data, capture_output=True, env=env, cwd=cwd,  # nosec B603 - argument list, no shell  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
                              timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise TimeoutError()
    return done.returncode, done.stdout


# ------------------------------------------------------------------------------------------- the walk

def is_node(value):
    return isinstance(value, dict) and "type" in value


def _variable(node):
    path = node.get("VariablePath") if is_node(node) else None
    return path.get("UserPath", "") if isinstance(path, dict) else ""


def _children(node):
    """{property: value} of the properties that hold nodes (a node, or a list holding one)."""
    out = {}
    for key, value in node.items():
        if is_node(value) or (isinstance(value, list) and any(is_node(v) or isinstance(v, dict) for v in value)):
            out[key] = value
        elif isinstance(value, dict) and value.get("clr") == "Tuple":
            out[key] = value
    return out


class _Walk:
    def __init__(self, tables, ctx, source):
        self.t, self.ctx, self.source = tables, ctx, source or ""
        self.commands, self.findings = [], []
        # The environment variables git reads (ps_tables.json native.git, as git_environment_name judges them) that an
        # earlier statement of the command sets: an assignment to $env:NAME, or a command given an env: path.
        self.git_environment = []

    def text(self, node):
        try:
            return " ".join(self.source[node["start"]:node["end"]].split())[:160]
        except (KeyError, TypeError):
            return ""

    def find(self, severity, construct, node=None):
        self.findings.append(Finding(severity, construct, self.text(node) if node else ""))

    def unexpected(self, node, allowed):
        """A finding for every child property of node the walk does not handle (fail closed on new grammar)."""
        for key in _children(node):
            if key not in allowed:
                self.find("opaque", f"a construct the gate does not analyse ({node['type']}.{key})", node)

    def refuse(self, node, severity="opaque"):
        self.find(severity, CONSTRUCTS.get(node.get("type"), f"a {node.get('type')} construct"), node)

    # ----------------------------------------------------------------------------------- statements

    def script(self, root):
        if root.get("type") != "ScriptBlockAst":
            self.refuse(root)
            return
        for key in ("ParamBlock", "BeginBlock", "ProcessBlock", "DynamicParamBlock", "CleanBlock"):
            if key in root:
                self.find("opaque", f"a script-level {key[:-5].lower()} block", root[key])
        for key in ("UsingStatements", "Attributes", "ScriptRequirements"):
            if key in root:
                self.find("opaque", f"a script-level {key}", root)
        self.unexpected(root, {"EndBlock", "ParamBlock", "BeginBlock", "ProcessBlock", "DynamicParamBlock",
                               "CleanBlock", "UsingStatements", "Attributes"})
        end = root.get("EndBlock")
        if end is None:
            return
        if end.get("type") != "NamedBlockAst":
            self.refuse(end)
            return
        if end.get("Traps"):
            self.find("opaque", "a trap statement", end)
        self.unexpected(end, {"Statements", "Traps"})
        for statement in end.get("Statements") or []:
            self.statement(statement)

    def statement(self, node):
        kind = node.get("type")
        if kind == "AssignmentStatementAst":
            # Refused as opaque below whatever it assigns; $env:GIT_DIR = ... also makes every later git opaque.
            self.note_environment(node.get("Left"))
            self.refuse(node)
        elif kind == "PipelineAst":
            self.pipeline(node)
        elif kind == "PipelineChainAst":
            # PowerShell 7's && and || (ps_tables.json grammar_7, analysed): each side is a pipeline (or a chain)
            # that may run, so both are walked whatever the operator; Windows PowerShell 5.1 rejects them.
            if node.get("Background"):
                self.find("opaque", "a background job (&)", node)
            self.unexpected(node, {"LhsPipelineChain", "RhsPipeline"})
            for key in ("LhsPipelineChain", "RhsPipeline"):
                if is_node(node.get(key)):
                    self.statement(node[key])
        else:
            self.refuse(node)

    def note_environment(self, target):
        """Record the git environment variables an assignment's target sets ($env:GIT_DIR, [string]$env:PAGER, a
        list of targets)."""
        if not is_node(target):
            return
        kind = target.get("type")
        if kind == "VariableExpressionAst":
            path = target.get("VariablePath") or {}
            if isinstance(path, dict) and (path.get("DriveName") or "").lower() == "env":
                self.note_variable(str(path.get("UserPath") or "").partition(":")[2])
        elif kind in ("ConvertExpressionAst", "AttributedExpressionAst"):
            self.note_environment(target.get("Child"))
        elif kind == "ArrayLiteralAst":
            for element in target.get("Elements") or []:
                self.note_environment(element)

    def note_variable(self, name):
        name = git_environment_name(name, self.t["native"]["git"])
        if name:
            self.git_environment.append(name)

    def pipeline(self, node):
        if node.get("Background"):
            self.find("opaque", "a background job (&)", node)
        self.unexpected(node, {"PipelineElements"})
        for position, element in enumerate(node.get("PipelineElements") or []):
            if element.get("type") == "CommandAst":
                self.command(element, position)
            elif element.get("type") == "CommandExpressionAst":
                self.unexpected(element, {"Expression", "Redirections"})
                self.value(element.get("Expression"))
                self.redirections(element)
            else:
                self.refuse(element)

    def redirections(self, node, command=None):
        for redirection in node.get("Redirections") or []:
            kind = redirection.get("type")
            if kind == "MergingRedirectionAst":
                continue
            if kind != "FileRedirectionAst":
                self.refuse(redirection)
                continue
            self.unexpected(redirection, {"Location"})
            location = redirection.get("Location")
            if is_node(location) and location.get("type") == "VariableExpressionAst" and \
                    _variable(location).lower() == "null":
                continue
            value = self.static(location)
            if not isinstance(value, str):
                self.find("opaque", "a redirection to a computed destination", redirection)
                continue
            if self.ctx.windows and value.lower() in NULL_DEVICES:  # elsewhere `> nul` writes a file named nul
                continue
            # A redirection resolves its target as a wildcard pattern, as -Path does; refused rather than expanded.
            path = self.filesystem_path(value, redirection, wildcards=True)
            if path is not None:
                target = command or self.anchor(redirection)
                target.writes.append((path, "a redirection"))

    def anchor(self, node):
        """A command record for the writes of a pipeline element that is an expression (`'x' > file`)."""
        record = Command("cmdlet", "Out-File", self.text(node))
        record.pre_approval = True
        self.commands.append(record)
        return record

    # ----------------------------------------------------------------------------------- values

    def value(self, node):
        """Checks an argument expression: findings for what may run code; nested pipelines are analysed."""
        if node is None:
            return
        if isinstance(node, list):
            for item in node:
                self.value(item)
            return
        if not is_node(node):
            return
        kind = node.get("type")
        if kind in ("StringConstantExpressionAst", "ConstantExpressionAst"):
            return
        if kind == "ExpandableStringExpressionAst":
            self.unexpected(node, {"NestedExpressions"})
            for inner in node.get("NestedExpressions") or []:
                self.value(inner)
            return
        if kind == "VariableExpressionAst":
            if node.get("Splatted"):
                self.find("opaque", "splatting (@variable)", node)
                return
            path = node.get("VariablePath") or {}
            drive = (path.get("DriveName") or "").lower() if isinstance(path, dict) else ""
            if isinstance(path, dict) and path.get("IsDriveQualified") and drive not in ("env", "variable"):
                self.find("opaque", f"a provider variable (${{{drive}:...}})", node)
            return
        if kind == "ArrayLiteralAst":
            self.unexpected(node, {"Elements"})
            self.value(node.get("Elements"))
            return
        if kind == "ParenExpressionAst":
            self.unexpected(node, {"Pipeline"})
            inner = node.get("Pipeline")
            if is_node(inner):
                self.statement(inner)
            return
        self.refuse(node)

    def static(self, node):
        """The argument's value when it is fixed text (a string or a list of strings); None when computed."""
        if not is_node(node):
            return None
        kind = node.get("type")
        if kind == "StringConstantExpressionAst":
            return node.get("Value", "")
        if kind == "ExpandableStringExpressionAst" and not node.get("NestedExpressions"):
            return node.get("Value", "")
        if kind == "ConstantExpressionAst":
            return str(node.get("Value", ""))
        if kind == "ArrayLiteralAst":
            items = [self.static(e) for e in node.get("Elements") or []]
            return items if all(isinstance(i, str) for i in items) else None
        return None

    def filesystem_path(self, text, node, wildcards):
        """The path text for the gate to resolve, or None with a finding: providers other than FileSystem, PSDrives
        other than a drive letter, UNC and device paths, and (wildcards: every write path that is not a -LiteralPath,
        and a -Path that reads) a pattern: * ? [ ], which a wildcard-resolving parameter or a redirection could match
        to an existing file of another name."""
        match = PROVIDER_RE.match(text)
        if match:
            if match.group(1).lower() != "filesystem":
                self.find("opaque", f"the {match.group(1)} provider", node)
                return None
            text = match.group(2)
        drive = DRIVE_PREFIX_RE.match(text)
        if drive and len(drive.group(1)) > 1:
            self.find("opaque", f"the PSDrive {drive.group(1)}:", node)
            return None
        if text.startswith(("\\\\", "//")):
            self.find("opaque", "a UNC or device path", node)
            return None
        if wildcards and WILDCARD_CHARS.intersection(text):
            self.find("opaque", "a wildcard destination", node)
            return None
        if "`" in text:
            self.find("opaque", "an escape character in a destination", node)
            return None
        return text

    # ----------------------------------------------------------------------------------- commands

    def command(self, node, position):
        self.unexpected(node, {"CommandElements", "Redirections"})
        elements = node.get("CommandElements") or []
        operator = node.get("InvocationOperator") or "Unknown"
        if not elements:
            self.refuse(node)
            return
        head = elements[0]
        name = self.static(head) if head.get("type") == "StringConstantExpressionAst" else None
        if operator == "Dot":
            self.find("opaque", "the dot-source operator (.)", node)
            for element in elements[1:]:
                self.argument_check(element)
            return
        if not isinstance(name, str) or not name:
            what = "the call operator (&) with a computed target" if operator == "Ampersand" else \
                "a command named by an expression"
            self.find("opaque", what, node)
            self.value(head)
            for element in elements[1:]:
                self.argument_check(element)
            return
        if operator == "Ampersand":
            self.find("pre", "the call operator (&)", node)
        record = self.resolve(name, node)
        if record is None or (record.kind == "cmdlet" and record.entry.get("effect") != "read"):
            # Set-Item env:GIT_DIR x, New-Item -Path env: -Name GIT_PAGER ...: a command that may set an environment
            # variable through the Environment provider (opaque for its own reasons) makes a later git opaque too.
            for element in elements[1:]:
                text = self.static(element.get("Argument") if element.get("type") == "CommandParameterAst"
                                   else element)
                for item in text if isinstance(text, list) else [text]:
                    match = ENV_PATH_RE.match(item) if isinstance(item, str) else None
                    if match:
                        self.note_variable(re.split(r"[\\/]", match.group(1))[-1])
        if record is not None and record.kind == "native" and record.name == "git" and self.git_environment:
            named = self.git_environment[0]
            what = "an environment variable the command does not name" if named == "*" else \
                f"the environment variable {named}"
            self.find("opaque", f"git after {what} is set in the same command, which can name a configuration, a "
                                "repository or a program git runs", node)
            record.unsure = True
        if record is None:
            for element in elements[1:]:
                if element.get("type") == "CommandParameterAst" and \
                        ENCODED_RE.match("-" + (element.get("ParameterName") or "")):
                    self.find("opaque", "an encoded command", node)  # pwsh -EncodedCommand, powershell -enc
                self.argument_check(element)
            return
        self.commands.append(record)
        if record.kind == "cmdlet":
            self.bind_cmdlet(record, elements[1:], node, position)
        elif record.kind == "aws":
            self.bind_aws(record, elements[1:], node, position)
        else:
            self.bind_native(record, elements[1:], node)
        self.redirections(node, record)

    def argument_check(self, element):
        if element.get("type") == "CommandParameterAst":
            self.unexpected(element, {"Argument"})
            self.value(element.get("Argument"))
        else:
            self.value(element)

    def resolve(self, name, node):
        """The Command for a command name, or None with a finding (opaque, edition-dependent or unknown)."""
        module, bare = "", name
        if "\\" in name:
            head, _, tail = name.rpartition("\\")
            if VERB_NOUN_RE.match(tail) and re.fullmatch(r"[A-Za-z0-9_.]+", head):
                module, bare = head, tail  # Module\Verb-Noun, a module-qualified command
        lower = bare.lower()
        if not module:
            if lower in self.t["_edition"]:
                self.find("opaque", f"{bare}, whose meaning differs between Windows PowerShell and PowerShell 7",
                          node)
                return None
            if lower in self.t["aliases"]:
                bare = self.t["aliases"][lower]
                lower = bare.lower()
            if lower in self.t["_functions"]:
                # Found before a cmdlet or program of the same name: cd.., cd\ and C: change the location the later
                # relative paths are read against; the others run script code.
                self.find("opaque", f"{self.t['_functions'][lower]}, a function of the session (it changes the "
                                    "location or runs script code the gate does not read)", node)
                return None
        if lower in self.t["_opaque"]:
            self.find("opaque", f"{self.t['_opaque'][lower]}, which runs or loads code the gate cannot see", node)
            return None
        if lower in self.t["_cmdlets"]:
            canonical = self.t["_cmdlets"][lower]
            entry = self.t["cmdlets"][canonical]
            if module and module.lower() != entry.get("module", "").lower():
                self.find("opaque", f"{name}, a module the gate does not know for {canonical}", node)
                return None
            record = Command("cmdlet", canonical, self.text(node))
            record.entry, record.pre_approval = entry, bool(entry.get("pre_approval"))
            return record
        if lower in self.t["_aws"]:
            canonical = self.t["_aws"][lower]
            entry = self.t["aws_cmdlets"][canonical]
            if module and not (module.lower() == entry.get("module", "").lower() or
                               any(module.lower().startswith(p.lower()) for p in self.t["aws_modules"])):
                self.find("opaque", f"{name}, a module the gate does not know for {canonical}", node)
                return None
            record = Command("aws", canonical, self.text(node))
            record.entry = entry
            return record
        if module or VERB_NOUN_RE.match(bare):
            noun = bare.partition("-")[2]
            aws = any(noun.upper().startswith(p) for p in self.t["aws_noun_prefixes"]) or \
                any(module.lower().startswith(p.lower()) for p in self.t["aws_modules"])
            what = "an AWS cmdlet the gate does not classify" if aws else "a command the gate does not know"
            self.find("opaque", f"{what} ({name})", node)
            return None
        identity = program_identity(bare)
        if identity in self.t["_nested"]:
            self.find("opaque", f"a nested interpreter ({bare})", node)
            return None
        record = Command("native", identity, self.text(node))
        record.named_by_path = is_path_like(bare)
        if record.named_by_path:
            return self.named_by_path(record, bare, node)
        # A program the gate cannot be sure of is opaque, and its command line is still judged by the command rules
        # (a terraform apply asks with its rule's reason); it is never permitted before approval.
        found = self.ctx.resolve_native(bare)
        if found is None:
            # Nothing on PATH: PowerShell then loads a module command of that name, if one exists, or fails.
            self.find("opaque", f"{bare}, a program the gate does not find outside the repository (PowerShell would "
                                "run a module's command of that name, or nothing)", node)
            record.unsure = True
            return record
        if isinstance(found, str):
            found = Native(found, "batch" if found.lower().endswith(BATCH_SUFFIXES) else "executable", None)
        record.path, record.batch, record.script = found.path, found.kind == "batch", found.kind == "script"
        if found.problem:
            self.find("opaque", f"{bare}, which PowerShell would run as {found.path} ({found.problem})", node)
            record.unsure = True
            return record
        if found.kind == "script":
            # npm writes name.ps1 beside name.cmd and name, and PowerShell runs the .ps1: a launcher whose text is
            # exactly the generated one only starts node with its target, so it is judged as that program.
            record.launcher = self.launcher(found.path)
            if record.launcher is not None:
                record.script = False  # judged as the program node, which is not a script of the session
                return record
            # A script PowerShell runs in the session, its arguments bound as its parameters, not a program's argv.
            self.find("opaque", f"{bare}, a PowerShell script ({found.path}), whose code the gate does not read",
                      node)
            record.script = record.unsure = True
        return record

    def named_by_path(self, record, bare, node):
        """The record of a program named by its path (.\\x.exe, C:\\Tools\\cdk.cmd). Only an executable (.exe, .com)
        or a batch file is read: a PowerShell script runs in the session, where a Set-Location it makes moves every
        later relative path; a path without a suffix may be completed to such a script (PowerShell tries name.ps1
        before PATHEXT); any other suffix starts through a file association. Those are opaque. No trust check is
        made on a path the command names (the caller's resolve_native judges bare names only), so an npm launcher
        named by its path stays opaque too."""
        record.path = bare
        lower = bare.lower()
        # A path without a suffix PowerShell starts directly may also be completed from PATHEXT to a batch file, so
        # it gets the batch file's argument rule as well.
        record.batch = not lower.endswith(DIRECT_SUFFIXES)
        if lower.endswith(".ps1"):
            self.find("opaque", f"a PowerShell script named by its path ({bare}), which runs in the session: the "
                                "gate does not read its code, and a location it sets holds for the commands after it",
                      node)
            record.script = record.unsure = True
        elif not lower.endswith(NATIVE_SUFFIXES):
            self.find("opaque", f"a program named by a path without the suffix of an executable or batch file "
                                f"({bare}): PowerShell may run it as a PowerShell script or through a file "
                                "association", node)
            record.unsure = True
        else:
            self.find("pre", f"a program named by its path ({bare})", node)
        return record

    def launcher(self, path):
        """(node, target) when the script at path is an npm launcher (npm_launcher) whose node is one the gate can
        rely on: the node beside the launcher, which the launcher prefers, only when it is the program the caller
        finds for that name (resolve_native, which judges its trust); else the node the caller finds. None
        otherwise, and then the script is opaque."""
        found = npm_launcher(path, self.ctx.windows, self.ctx.read_script)
        if found is None:
            return None
        base = os.path.dirname(path)
        # Test-Path: the first of the names beside the launcher that exists is the node it runs.
        beside = next((os.path.join(base, n) for n in found.beside if os.path.exists(os.path.join(base, n))), None)
        program = self.ctx.resolve_native(found.fallback)
        if isinstance(program, str):
            program = Native(program, "batch" if program.lower().endswith(BATCH_SUFFIXES) else "executable", None)
        if program is None or program.kind != "executable" or program.problem:
            return None
        if beside is not None and not same_path(beside, program.path):
            return None
        return program.path, os.path.join(base, *found.target.split("/"))

    # ----------------------------------------------------------------------------------- binding

    def parameter_names(self, entry):
        names = {}
        for pname, spec in entry["parameters"].items():
            names[pname.lower()] = pname
            for alias in spec.get("aliases", []):
                names[alias.lower()] = pname
        for pname, aliases in self.t["common_parameters"].items():
            names[pname.lower()] = pname
            for alias in aliases:
                names[alias.lower()] = pname
        return names

    def match_parameter(self, entry, given, node):
        """The canonical parameter `given` names (exact name or alias, else a unique prefix), or None with a
        finding for an unknown or ambiguous abbreviation."""
        names = self.parameter_names(entry)
        key = given.lower()
        if key in names:
            return names[key]
        found = sorted({canonical for alias, canonical in names.items() if alias.startswith(key)})
        if len(found) == 1:
            return found[0]
        if found:
            self.find("opaque", f"the ambiguous parameter -{given} ({', '.join('-' + f for f in found)})", node)
        else:
            self.find("opaque", f"the parameter -{given}, which the gate does not know", node)
        return None

    def bind(self, entry, elements, node):
        """{canonical parameter: [value node or True]} and the positional values, PowerShell's binding order:
        named parameters first, then the positional values in the entry's positional order."""
        bound, positional, i = {}, [], 0
        while i < len(elements):
            element = elements[i]
            if element.get("type") == "CommandParameterAst":
                self.unexpected(element, {"Argument"})
                pname = self.match_parameter(entry, element.get("ParameterName", ""), element)
                argument = element.get("Argument")
                spec = entry["parameters"].get(pname) or {"kind": "switch" if pname in COMMON_SWITCHES else "value"}
                if argument is None and spec.get("kind") != "switch" and i + 1 < len(elements) and \
                        elements[i + 1].get("type") != "CommandParameterAst":
                    argument = elements[i + 1]
                    i += 1
                self.value(argument)
                if pname:
                    bound.setdefault(pname, []).append(argument if argument is not None else True)
            else:
                self.value(element)
                positional.append(element)
            i += 1
        order = [p for p in entry.get("positional", []) if p not in bound]
        if len(positional) > len(order):
            self.find("opaque", "more positional arguments than the cmdlet takes", node)
        for pname, element in zip(order, positional):
            bound.setdefault(pname, []).append(element)
        return bound

    def bind_cmdlet(self, record, elements, node, position):
        entry = record.entry
        bound = self.bind(entry, elements, node)
        written, names, path_bound = [], [], False
        for pname, values in bound.items():
            spec = entry["parameters"].get(pname, {"kind": "value"})
            kind = spec.get("kind")
            if kind == "refused":
                self.find("opaque", f"the parameter -{pname} of {record.name}", node)
            elif kind == "restricted":
                allowed = {v.lower() for v in spec.get("values", [])}
                for value in values:
                    text = self.static(value)
                    if not isinstance(text, str) or text.lower() not in allowed:
                        self.find("opaque", f"-{pname} other than {', '.join(spec.get('values', []))}", node)
            elif kind in ("read-path", "write-path"):
                for value in values:
                    text = self.static(value)
                    texts = text if isinstance(text, list) else [text]
                    if kind == "read-path":
                        for item in texts:
                            if isinstance(item, str):
                                self.filesystem_path(item, node, wildcards=False)
                        continue
                    path_bound = True
                    if text is None or value is True:
                        self.find("opaque", f"a write path of {record.name} given by a variable or expression", node)
                        continue
                    # Every write path but a -LiteralPath refuses * ? [ ]: Out-File -FilePath and New-Item -Path are
                    # documented without wildcard support, but a pattern there is refused rather than trusted to be
                    # literal for every edition.
                    for item in texts:
                        path = self.filesystem_path(item, node, wildcards=not spec.get("literal"))
                        if path is not None:
                            written.append(path)
            elif kind == "write-name":
                for value in values:
                    text = self.static(value)
                    if not isinstance(text, str) or "\\" in text or "/" in text or text in ("", ".", "..") or \
                            WILDCARD_CHARS.intersection(text):
                        self.find("opaque", f"a -{pname} of {record.name} that is computed or holds a path", node)
                    else:
                        names.append(text)
        if entry["effect"] == "write":
            if names:
                written = [os.path.join(w, n) if not self.ctx.windows else w.rstrip("\\/") + "\\" + n
                           for w in (written or ["."]) for n in names]
            if not written and not path_bound and not names:
                what = "the pipeline" if position > 0 else "nothing the gate can see"
                self.find("opaque", f"{record.name} with its destination taken from {what}", node)
            record.writes.extend((w, record.name) for w in written)

    def aws_parameter(self, record, given, node):
        """The canonical parameter of an AWS cmdlet that -given names, None for one the table does not list (a
        finding when the cmdlet has a parameter table), or REFUSED. A credential, profile, endpoint or client
        configuration parameter (ps_tables.json aws_refused_parameters) is refused when -given is it, one of its
        aliases or a prefix of either: PowerShell binds a unique prefix, and an ambiguous one fails, so a refusal there
        only adds a check. Otherwise PowerShell's order: an exact name or alias, then a unique prefix of the cmdlet's
        own parameters, the AWS common ones (-Region) and PowerShell's common parameters."""
        key = given.lower()
        listed = record.entry.get("parameters")
        names = {}
        for pname, spec in (listed or {}).items():
            names[pname.lower()] = pname
            for alias in spec.get("aliases", []):
                names[alias.lower()] = pname
        for table in (self.t["aws_common_parameters"], self.t["common_parameters"]):
            for pname, aliases in table.items():
                names[pname.lower()] = pname
                for alias in aliases:
                    names[alias.lower()] = pname
        refused = {}
        for pname, aliases in self.t["aws_refused_parameters"].items():
            for alias in [pname] + aliases:
                refused[alias.lower()] = pname
        exact = names.get(key)
        if exact is None:
            hit = sorted({p for alias, p in refused.items() if alias.startswith(key)}) if key else []
            if key in refused or hit:
                self.find("opaque", f"-{given} of {record.name} ({', '.join('-' + h for h in hit)}), which chooses "
                                    "the credentials, a profile (whose credential_process the AWS SDK runs as a "
                                    "program), the endpoint or the client configuration", node)
                return REFUSED
        if listed is None:
            return exact
        if exact is not None:
            return exact
        found = sorted({p for alias, p in names.items() if alias.startswith(key)}) if key else []
        if len(found) == 1:
            return found[0]
        if found:
            options = ", ".join("-" + f for f in found)
            self.find("opaque", f"the ambiguous parameter -{given} of {record.name} ({options})", node)
        else:
            self.find("opaque", f"the parameter -{given} of {record.name}, which the gate does not know", node)
        return None

    def bind_aws(self, record, elements, node, position):
        """An AWS cmdlet's arguments bound as PowerShell binds them: named parameters first, then the positional
        values to the positions the cmdlet's table gives (ps_tables.json aws_cmdlets parameters) that no named
        parameter took. Where parameter sets share a position (Read-S3Object -Key and -KeyPrefix at 2, -File and
        -Folder at 3) a named one takes it in its set; both readings are kept (the position dropped, and only its
        unnamed parameters left), so a value either could bind is judged as either. A value bound to a local-write
        parameter is a local write; on a cmdlet that writes locally, a positional value the table cannot place, or
        a destination the pipeline may supply, is opaque. A cmdlet without a parameter table (one that is not
        read-only, which asks anyway, and writes no local file) only has its refused parameters checked."""
        entry = record.entry
        listed = entry.get("parameters")
        local = set(entry.get("local_write_parameters", []))
        download = set(entry.get("download_parameters", []))
        operation, read_only = entry["operation"], entry["read_only"]
        bound, positional, downloads, destination, i = set(), [], False, False, 0
        while i < len(elements):
            element = elements[i]
            if element.get("type") == "CommandParameterAst":
                self.unexpected(element, {"Argument"})
                given = element.get("ParameterName") or ""
                pname = self.aws_parameter(record, given, element)
                argument = element.get("Argument")
                switch = pname in COMMON_SWITCHES or (listed or {}).get(pname, {}).get("switch")
                if argument is None and not switch and i + 1 < len(elements) and \
                        elements[i + 1].get("type") != "CommandParameterAst":
                    argument = elements[i + 1]
                    i += 1
                self.value(argument)
                if pname and pname != REFUSED:
                    bound.add(pname)
                if pname in local:  # a cmdlet with local-write parameters has a table (check_aws_parameters)
                    destination = True
                    self.aws_destination(record, argument, node, "a download")
                    downloads = downloads or pname in download
            else:
                self.value(element)
                positional.append(element)
            i += 1
        if listed is not None:
            slots = {}
            for pname, spec in listed.items():
                if spec.get("position") is not None:
                    slots.setdefault(spec["position"], []).append(pname)
            taken = [n for n in sorted(slots) if not any(p in bound for p in slots[n])]
            open_ = [n for n in sorted(slots) if not all(p in bound for p in slots[n])]
            for index, element in enumerate(positional):
                candidates = set()
                for order in (taken, open_):
                    if index < len(order):
                        candidates.update(p for p in slots[order[index]] if p not in bound)
                if not candidates:
                    if local:
                        self.find("opaque", f"a positional argument of {record.name} the gate cannot place on one of "
                                            "its parameters", node)
                    continue  # PowerShell refuses it: "A positional parameter cannot be found"
                if candidates & local:
                    destination = True
                    self.aws_destination(record, element, node, "a possible download")
                    if download and not downloads and candidates - local:
                        read_only = False  # Copy-S3Object's third position may be -DestinationKey: an S3 copy
        if local and position > 0 and not destination:
            self.find("opaque", f"{record.name} with its local destination taken from the pipeline", node)
        if downloads and entry.get("download_operation"):
            operation, read_only = entry["download_operation"], True
        if not read_only:
            record.live = f"{record.name} calls {entry['service']} {operation}, which changes AWS resources"
        record.pre_approval = read_only

    def aws_destination(self, record, argument, node, what):
        text = self.static(argument)
        if not isinstance(text, str):
            self.find("opaque", f"a local destination of {record.name} given by a variable or expression", node)
            return
        path = self.filesystem_path(text, node, wildcards=False)
        if path is not None:
            record.writes.append((path, f"{record.name} ({what})"))

    def bind_native(self, record, elements, node):
        argv, computed = [], False
        for element in elements:
            if element.get("type") == "CommandParameterAst":
                self.unexpected(element, {"Argument"})
                given = element.get("ParameterName") or ""
                argument = element.get("Argument")
                self.value(argument)
                text = "-" + given
                if argument is not None and record.launcher is not None:
                    # A launcher is a PowerShell script: -name:value reaches it as script arguments ($args), not as
                    # the one word a native program gets, and what node then receives is not read here.
                    self.find("opaque", f"a parameter with an attached value (-{given}:...) passed to {record.name}, "
                                        "an npm launcher, which gets it as script arguments", node)
                    computed = True
                    continue
                if argument is not None:
                    value = self.static(argument)
                    if not isinstance(value, str):
                        computed = True
                        continue
                    text += ":" + value
                if text == "--" and record.launcher is not None:
                    self.end_of_parameters(record, node)
                argv.append(text)
                if ENCODED_RE.match(text):
                    self.find("opaque", "an encoded command", node)
                continue
            self.value(element)
            value = self.static(element)
            if isinstance(value, list) and record.launcher is not None:
                # A launcher is a PowerShell script: a,b reaches it as an array in $args, which the launcher passes on
                # to node as more than the one word a native program gets.
                self.find("opaque", f"a comma list passed to {record.name}, an npm launcher, which gets it as an "
                                    "array rather than one argument", node)
                computed = True
            elif isinstance(value, list):
                # An unquoted a,b is one argument to a native program (about_Parsing: commas are "part of the
                # expandable string" there). The text as written is that argument; a list written otherwise (quoted
                # items, spaces around a comma) is not read here.
                joined = ",".join(value)
                if self.text(element) == joined and joined:
                    argv.append(joined)
                else:
                    self.find("opaque", "a comma list passed to a program, written in a form the gate does not "
                                        "read as one argument", node)
                    computed = True
            elif isinstance(value, str):
                if value == "--%":
                    self.find("opaque", "the stop-parsing token (--%)", node)
                if value == "--" and record.launcher is not None:
                    self.end_of_parameters(record, node)
                if value == "" or '"' in value:
                    # Windows PowerShell and PowerShell 7 pass these differently (PSNativeCommandArgumentPassing)
                    self.find("opaque", "an empty argument or one holding a double quote", node)
                argv.append(value)
            else:
                computed = True
        if computed:
            self.find("opaque", f"an argument of {record.name} that is computed", node)
        else:
            record.argv = argv
        if record.batch:
            # cmd.exe parses a batch file's command line again (about_Parsing: "the arguments are passed as raw
            # command-line strings to cmd.exe"), so what the program gets is not the argv read here unless every
            # argument holds none of the characters it interprets.
            problem = self.ctx.batch_problem((argv or []) + [record.path or record.name])
            if problem:
                self.find("opaque", f"an argument cmd.exe would read again for the batch file {record.path} "
                                    f"({problem})", node)
                record.argv = None
            record.pre_approval = False
            self.find("pre", f"{record.name}, a batch file ({record.path}), which is not permitted before approval",
                      node)
            return
        record.pre_approval = self.native_pre_approval(record)
        if not record.pre_approval and not record.named_by_path:
            self.find("pre", f"{record.name}, which is not on the list permitted before approval", node)

    def end_of_parameters(self, record, node):
        # The parameter binder of a script consumes -- (end of parameters), so the launcher's $args may lack the word
        # a native program would get.
        self.find("opaque", f"the end-of-parameters token (--) passed to {record.name}, an npm launcher, whose "
                            "parameter binder may remove it", node)

    def native_pre_approval(self, record):
        # An exception for a program applies to that program's own binary only: an npm launcher named git.ps1 found
        # first on PATH runs node with a script of its own, whatever its name, and git.cmd or git.js is not git.
        if record.argv is None or record.script or record.batch or record.unsure or record.launcher is not None:
            return False
        if not program_binary(record.path, record.name, self.ctx.windows):
            return False
        if record.name == "git":
            return git_read_only(record.argv, self.t["native"]["git"])
        if record.name in self.t["native"].get("python", {}).get("names", []):
            args = list(record.argv)
            while args and args[0] in ("-I", "-S", "-B", "-u", "-E", "-s", "-P"):
                args.pop(0)
            return bool(args) and not args[0].startswith("-") and self.ctx.plugin_script(args[0])
        return False


def program_identity(name):
    """A native program's identity: its name without directory, letter case and one suffix of IDENTITY_SUFFIXES or of
    the PATHEXT environment variable (where it is set, Windows), so a name spelt with the suffix of the file it runs
    is the program the command rules name. The longest matching suffix is dropped, and only one: cdk.ps1.exe is not
    cdk."""
    base = re.split(r"[\\/]", name)[-1].lower()
    suffixes = set(IDENTITY_SUFFIXES)
    suffixes.update(e.strip().lower() for e in os.environ.get("PATHEXT", "").split(";")
                    if e.strip().startswith(".") and len(e.strip()) > 1)
    for suffix in sorted(suffixes, key=len, reverse=True):
        if base.endswith(suffix) and len(base) > len(suffix):
            return base[:-len(suffix)]
    return base


def program_binary(path, identity, windows):
    """Whether the file at path is the program identity itself (name.exe or name.com on Windows, name elsewhere, in
    any letter case), the only file a program-specific exception applies to."""
    base = re.split(r"[\\/]", path or "")[-1].lower()
    if windows:
        return base in {identity + suffix for suffix in BINARY_SUFFIXES}
    return base == identity


def is_path_like(name):
    return "\\" in name or "/" in name


def same_path(a, b):
    """Whether two paths name one file (device and file number), or when either cannot be read, the same text in
    the host's letter case."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


# ------------------------------------------------------------------------------------------- npm launchers
# npm installs a package's program as three files side by side: name (a sh script), name.cmd and name.ps1, and
# PowerShell runs name.ps1, the first of its search patterns. The Node.js installer puts npm's own npm.ps1 and
# npx.ps1 beside node.exe. Their text is generated from fixed templates; a script that is exactly one of them only
# starts node (the one beside it if present, else the one found on PATH) with a script below its own directory and
# the caller's arguments. Anything else, a single character changed, is a script the gate does not read.
LAUNCHER_LIMIT = 8 * 1024
Launcher = collections.namedtuple("Launcher", "beside fallback target")
# The template of npm's cmd-shim (its lib/index.js, the pwsh text written for a bin whose first line is
# `#!/usr/bin/env node`, with no arguments to node). {target} is the bin's path relative to the launcher, with "/".
CMD_SHIM_TEMPLATE = (
    '#!/usr/bin/env pwsh\n'
    '$basedir=Split-Path $MyInvocation.MyCommand.Definition -Parent\n'
    '\n'
    '$exe=""\n'
    'if ($PSVersionTable.PSVersion -lt "6.0" -or $IsWindows) {{\n'
    '  # Fix case when both the Windows and Linux builds of Node\n'
    '  # are installed in the same directory\n'
    '  $exe=".exe"\n'
    '}}\n'
    '$ret=0\n'
    'if (Test-Path "$basedir/node$exe") {{\n'
    '  # Support pipeline input\n'
    '  if ($MyInvocation.ExpectingInput) {{\n'
    '    $input | & "$basedir/node$exe"  "$basedir/{target}" $args\n'
    '  }} else {{\n'
    '    & "$basedir/node$exe"  "$basedir/{target}" $args\n'
    '  }}\n'
    '  $ret=$LASTEXITCODE\n'
    '}} else {{\n'
    '  # Support pipeline input\n'
    '  if ($MyInvocation.ExpectingInput) {{\n'
    '    $input | & "node$exe"  "$basedir/{target}" $args\n'
    '  }} else {{\n'
    '    & "node$exe"  "$basedir/{target}" $args\n'
    '  }}\n'
    '  $ret=$LASTEXITCODE\n'
    '}}\n'
    'exit $ret\n')
CMD_SHIM_TARGET_RE = re.compile(r'^    & "\$basedir/node\$exe"  "\$basedir/([^"$`\r\n]+)" \$args$', re.M)
# npm's bin/npm.ps1; npx.ps1 is the same text for npx-cli.js ({cli} "npm" or "npx", {var} "NPM" or "NPX").
NPM_TEMPLATE = (
    '#!/usr/bin/env pwsh\n'
    '\n'
    '$NODE_EXE="$PSScriptRoot/node.exe"\n'
    'if (-not (Test-Path $NODE_EXE)) {{\n'
    '  $NODE_EXE="$PSScriptRoot/node"\n'
    '}}\n'
    'if (-not (Test-Path $NODE_EXE)) {{\n'
    '  $NODE_EXE="node"\n'
    '}}\n'
    '\n'
    '$NPM_PREFIX_JS="$PSScriptRoot/node_modules/npm/bin/npm-prefix.js"\n'
    '${var}_CLI_JS="$PSScriptRoot/node_modules/npm/bin/{cli}-cli.js"\n'
    '$NPM_PREFIX=(& $NODE_EXE $NPM_PREFIX_JS)\n'
    '\n'
    'if ($LASTEXITCODE -ne 0) {{\n'
    '  Write-Host "Could not determine Node.js install directory"\n'
    '  exit 1\n'
    '}}\n'
    '\n'
    '$NPM_PREFIX_{var}_CLI_JS="$NPM_PREFIX/node_modules/npm/bin/{cli}-cli.js"\n'
    'if (Test-Path $NPM_PREFIX_{var}_CLI_JS) {{\n'
    '  ${var}_CLI_JS=$NPM_PREFIX_{var}_CLI_JS\n'
    '}}\n'
    '\n'
    '# Support pipeline input\n'
    'if ($MyInvocation.ExpectingInput) {{\n'
    '  $input | & $NODE_EXE ${var}_CLI_JS $args\n'
    '}} else {{\n'
    '  & $NODE_EXE ${var}_CLI_JS $args\n'
    '}}\n'
    '\n'
    'exit $LASTEXITCODE\n')


def read_launcher(path):
    """The text of the script at path, at most LAUNCHER_LIMIT bytes of UTF-8 (a byte order mark dropped), or None
    when it is longer, cannot be read or is not UTF-8."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(LAUNCHER_LIMIT + 1)
    except OSError:
        return None
    if len(data) > LAUNCHER_LIMIT:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def npm_launcher(path, windows, read=read_launcher):
    """Launcher(beside, fallback, target) when the script at path is exactly one of npm's launchers (CRLF line ends
    read as LF, which PowerShell treats alike): beside, the names of the node programs it tests for in its own
    directory, in order; fallback, the name it runs when none is there (found the way PowerShell finds a program);
    target, the node script it runs, relative to its directory, with "/". None for any other text, and for a
    target that is absolute or leaves the launcher's directory. npm.ps1 may run the npm-cli.js of the prefix npm is
    configured with instead (npm-prefix.js decides); target names the one beside it."""
    text = read(path)
    if not isinstance(text, str):
        return None
    text = text.replace("\r\n", "\n")
    suffix = ".exe" if windows else ""
    for cli in ("npm", "npx"):
        if text == NPM_TEMPLATE.format(cli=cli, var=cli.upper()):
            return Launcher(("node.exe", "node"), "node", f"node_modules/npm/bin/{cli}-cli.js")
    match = CMD_SHIM_TARGET_RE.search(text)
    if not match:
        return None
    target = match.group(1)
    parts = target.split("/")
    if target.startswith("/") or ":" in target or "\\" in target or any(p in ("", ".", "..") for p in parts):
        return None
    if text != CMD_SHIM_TEMPLATE.format(target=target):
        return None
    return Launcher(("node" + suffix,), "node" + suffix, target)


def git_environment_name(name, spec):
    """The environment variable `name` (letter case folded, as Windows reads it) when git reads it to find a
    configuration, a repository or a program (spec: ps_tables.json native.git), "*" for one the command does not
    name (the env: drive itself, a wildcard), else None."""
    name = name.upper()
    if not name or WILDCARD_CHARS.intersection(name):
        return "*"
    if (name.startswith("GIT_") and name not in spec["plain_environment"]) or name in spec["program_environment"]:
        return name
    return None


def git_spelled(name, names, sub, spec):
    """The option of `names` that the long option `name` spells: itself, or an abbreviation (git's option parser
    takes any unambiguous prefix: ls-remote --upload-p=CMD runs CMD), unless spec "abbreviation_exceptions" lists
    `name` as a real option of `sub` (grep --text is not --textconv). The Bash analysis reads options the same way
    (spec-approval-gate.py git_spelled)."""
    if name in names:
        return name
    if not name.startswith("--") or len(name) < 3 or sub in spec["abbreviation_exceptions"].get(name, ()):
        return None
    return next((full for full in sorted(names) if full.startswith(name)), None)


def git_read_only(argv, spec):
    """git with a read subcommand and nothing that writes or runs a program, read against ps_tables.json "native"
    "git", the table the Bash analysis (spec-approval-gate.py git_opaque) reads too. Everything that table makes
    opaque is refused: a subcommand or form that starts a program (git help among them), a request for help
    (--help, a lone -h), a subcommand option that starts a program, in full or abbreviated. Where the two shells'
    rules differ the PowerShell allowlist keeps the stricter one: every global option but --no-pager and -P is
    refused (also -C, --git-dir and --work-tree that stay in the repository, which the Bash analysis lets through),
    so is --output (also abbreviated) and -O in any subcommand, and branch, tag, remote and config pass only in their
    listing forms. The environment (an assignment to $env:GIT_DIR) is the walk's (_Walk.git_environment)."""
    args, i = list(argv), 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in spec["plain_global_options"]:
            i += 1
        else:
            return False
    if i >= len(args):
        return False
    sub, rest = args[i], args[i + 1:]
    if sub not in spec.get("pre_approval_subcommands", []) or sub not in spec["known_subcommands"] or \
            sub in spec["program_subcommands"]:
        return False
    operands = [a for a in rest if not a.startswith("-")]
    form = spec["program_forms"].get(sub)
    if (form and operands[:1] == [form]) or rest == ["-h"]:
        return False
    starts = set(spec["program_options"]) | set(spec["program_options_by_subcommand"].get(sub, ()))
    short = spec["program_short"].get(sub, "")
    for arg in rest:
        if arg == "--":
            break
        name = arg.partition("=")[0]
        if name in spec["help_options"] or git_spelled(name, starts, sub, spec) or name.startswith("--output") or \
                git_spelled(name, {"--output"}, sub, spec) or arg.startswith("-O") or \
                (short and re.match(r"^-[A-Za-z]*[%s]" % re.escape(short), arg)):
            return False
    forms = spec.get("read_only_forms", {})
    if sub in forms:
        allowed = forms[sub]
        if sub == "config":
            # A listing option, and no other option that is or abbreviates one git config writes or edits with
            # (--ed is --edit, --glob is --global): every option must be spelled as a listed one or not be a prefix
            # of a writing one.
            writes = {"--edit", "--add", "--unset", "--unset-all", "--replace-all", "--rename-section",
                      "--remove-section", "--global", "--system", "--file"}
            if any(a == "-e" or a == "-f" or (a.startswith("--") and a.partition("=")[0] not in allowed and
                                              git_spelled(a.partition("=")[0], writes, sub, spec)) for a in rest):
                return False
            return any(a in allowed for a in rest)
        if sub == "remote":
            return not rest or rest[0] in allowed
        return not operands or any(a in allowed for a in rest)
    return True


def analyse(tree, tables, ctx, source=None):
    """Analysis(commands, findings, edition) of the helper's tree (parse); `source` is the command text the
    findings quote (by the offsets the tree records)."""
    walk = _Walk(tables, ctx, source)
    for error in tree.get("errors") or []:
        message = error.get("message") if isinstance(error, dict) else str(error)
        walk.findings.append(Finding("fatal", f"a parse error ({message})", ""))
    if not walk.findings:
        walk.script(tree.get("ast") or {})
    return Analysis(walk.commands, walk.findings, f"{tree.get('edition', '?')} {tree.get('version', '?')}")
