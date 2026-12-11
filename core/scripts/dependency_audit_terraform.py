# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""
dependency_audit_terraform.py — the Terraform half of core/scripts/dependency-audit.py: a static supply-chain audit
of a Terraform configuration's provider and module declarations, read from its committed files, and the TERRAFORM
ecosystem the audit's report and attribution are given.

Owner: the implement-from-spec plugin. Owns no command: dependency-audit.py loads it by path and injects the shared
module as `osv` before this code runs, so both use one instance of it (one NotRun class, one registry of ecosystems).

Static only. Terraform never runs (`terraform init`, `providers lock` and `show` download providers and modules,
and a provider binary is code), nothing is evaluated (no variable, local value, function or template), nothing is
imported and nothing is fetched: the files are read as data, the way dependency_audit_pypi.py reads lock files.

What is read, in every directory of the project directory that holds a `.tf` or `.tf.json` file (outside
EXCLUDED_DIRS; a file Terraform ignores, a name starting with ".", is ignored here too), and in every directory a
local module source of one of them names inside the repository:
    - `terraform { required_providers { ... } }`, `provider "<name>" { ... }` (its alias and its deprecated version
      argument) and `module "<name>" { ... }` (its source and version), from `.tf` files through a structural
      parser of the HCL native syntax and from `.tf.json` files through the standard library's JSON parser;
    - `terraform { backend ... }` and `terraform { cloud ... }`, which make the directory a root module, as a
      provider block and a lock file do; and whether the directory declares a resource, data source or ephemeral
      resource (which needs a provider, so a root that holds one needs a lock file);
    - the static credential arguments of a `provider` block whose provider is the AWS or AWS Cloud Control one
      (CREDENTIAL_ARGUMENTS), judged literal or not; the value is never printed and never part of an occurrence
      id (its digest is held in memory, for attribution against the base alone);
    - the test files Terraform reads for that directory (`.tftest.hcl` and `.tftest.json`, beside the configuration
      and in its `tests` directory): the module of each `run` block (`terraform init` installs it; a local source
      is relative to the configuration directory) and the static credentials of their provider blocks;
    - `.terraform.lock.hcl`, whose `provider "<address>" { version, constraints, hashes }` blocks are the only
      content a lock file may hold;
    - override files (override.tf, *_override.tf and their .tf.json forms), merged after the other files in
      lexical order with Terraform's rule for these arguments: an override's source, version or alias replaces the
      original's, and its required_providers entries replace the original's one by one.
Every other argument and block is skipped structurally (balanced brackets, strings, heredocs, the template modes
of interpolations and heredocs, and comments), never read as a value. In the declarations above only a subset of
the language is accepted: a literal string (no template sequence), an object of literal strings, a tuple of
references (configuration_aliases). Anything else there (an interpolation, a function call, a variable or local
value, a const variable, a heredoc, a duplicate argument, block or declaration, an override of nothing) makes the
file's declarations "declarations not read": the module directory is partial and nothing the file declares is used,
so doubt never reads as a pass.

A root module is a directory that declares a provider configuration, a backend or a cloud block, that holds a lock
file, or that no module call of the repository names as its local source (root_identity): a root that only
requires providers and declares resources, with Terraform's default local backend, is one. When a module call that
could name it was not read, a directory that would be a root only because nothing calls it is reported "root
module not established", never judged clean.

Findings (stable ids, each with its class; a Blocker or Major the change introduced fails the audit):
    IAC-DEP-01  Major    root module that requires providers or declares resources and has no .terraform.lock.hcl
                         (Minor for a root known only because nothing calls it: a reusable module needs no lock file)
    IAC-DEP-02  Major    provider a root module (or a local module it calls) requires, absent from its lock file, or
                         present with no h1: or zh: checksum (a version pin with no content pin)
    IAC-DEP-03  Major    locked provider version outside a constraint the configuration declares
    IAC-DEP-04  Major    registry module without an exact version
    IAC-DEP-05  Major    git module without exactly one ref that is a full commit hash, or with depth (which makes
                         ref a branch or tag); Mercurial module without exactly one rev that is a full changeset id
    IAC-DEP-06  Major    module archive fetched by HTTPS URL or from S3 or GCS (Blocker over plain http)
    IAC-DEP-07  Major    local module source outside the repository (a `../` path past its root, an absolute path)
    IAC-DEP-08  Minor    provider required or configured without a source address (implied `hashicorp/` namespace)
    IAC-DEP-09  Blocker  static credential in a provider block: a literal secret_key or token of the aws or awscc
                         provider (Minor for a literal access_key, a key id and not the secret); the one entry that is
                         the catalogue's IAC-SEC-80, not IAC-SEC-81. A variable, an interpolation, a function call, a
                         template or an empty string is not judged here (the reviewer judges where the value comes
                         from); a literal heredoc and a string whose only template-like text is the escaped $${ or
                         %%{ are literal; the provider blocks of test and query files included
    IAC-DEP-10  Blocker  committed provider or module cache: a .terraform/modules, .terraform/providers or
                         .terraform/plugins directory, or terraform.d/plugins (the implied local mirror Terraform scans
                         in its working directory), whose content Terraform uses instead of the pinned release
Not findings: a lock entry with zh: hashes only, and a child module's provider constraint with no upper bound.
Every entry also has an occurrence id (the rule id and a digest of its directory and declaration), which --accept
takes to accept that one entry; the rule id alone accepts every entry of the rule.

Coverage: provider advisory coverage is not available in this release, and module vulnerability coverage is not
available: an entry means a declaration breaks a rule above, and no entry never means no advisory affects a
provider or a module. Not in the inventory: providers that only a resource or data source implies (they make a root
need a lock file, IAC-DEP-01, but are not looked up in it), the providers and modules of a remote module, what a
remote module holds, test files run from a test directory other than `tests`, mock_provider blocks.

Every file is hostile input, read through the caller's source (a working tree's candidate files or a revision's
tree; a link that leaves the repository is never followed, a file with a second name, a hard link, never read),
each at most MAX_FILE_BYTES; one side reads at most MAX_FILES files and MAX_TOTAL_BYTES in all and stops at the
audit's deadline (Budget); one file holds at most MAX_TOKENS tokens, MAX_BLOCKS blocks and MAX_DEPTH levels of
nesting. No value read reaches a report without passing its grammar: a module source is printed with its user
information and every query value but ref, depth and archive withheld (a source can carry a token or an ssh key),
and anything else that does not pass is replaced by its digest.

It must stay importable by python3 3.9, the plugin's stated minimum: no syntax newer than 3.9 at module level.

Usage: not run directly; dependency-audit.py loads it with load_sibling(..., inject={"osv": <shared module>}).
"""
from __future__ import annotations

import json
import posixpath
import re
import time

osv = globals().get("osv")  # injected by dependency-audit.py's load_sibling before this code runs
if osv is None:
    raise ImportError("dependency_audit_terraform.py is loaded by dependency-audit.py, which supplies its shared module")

# Limits. Real Terraform files are kilobytes; these bound what a hostile repository can make the audit read and
# hold, and each one ends in a result that names it, never in a pass.
MAX_FILE_BYTES = 1024 * 1024
MAX_FILES = 2000  # Terraform and lock files read for one side
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_TOKENS = 250_000  # of one file
MAX_BLOCKS = 10_000  # of one file
MAX_DEPTH = 32  # nested blocks, brackets, strings and interpolations in one file
MAX_DECLARATIONS = 20_000  # provider requirements and module calls kept for one side
# Report entries kept for one side: lock findings multiply (every root times every provider its closure requires),
# and each entry costs memory and report space, so past this the side is partial ("too many entries")
MAX_ENTRIES = 10_000
MAX_NOTES = 20
CHECK_EVERY = 4096  # tokens lexed between two checks of the deadline

LOCK_FILE = ".terraform.lock.hcl"
# Directories that are not the project's own configuration: Terraform's download directory (.terraform holds the
# modules `terraform init` fetched, which are not reviewed with the change), Terragrunt's cache, git's own. No
# declaration is read from them; a committed .terraform cache is an IAC-DEP-10 entry all the same (CACHE_DIRS).
EXCLUDED_DIRS = frozenset((".terraform", ".terragrunt-cache", ".git"))
DEFAULT_HOST = "registry.terraform.io"
BUILTIN_PROVIDER = "terraform"  # terraform.io/builtin/terraform, never installed and never locked

RULES = {
    "IAC-DEP-01": ("Major", "Root module without a dependency lock file"),
    "IAC-DEP-02": ("Major", "Provider missing from the dependency lock file or locked without checksums"),
    "IAC-DEP-03": ("Major", "Locked provider version outside the declared constraints"),
    "IAC-DEP-04": ("Major", "Registry module without an exact version"),
    "IAC-DEP-05": ("Major", "Version-control module not pinned to a full commit hash"),
    "IAC-DEP-06": ("Major", "Module archive fetched by URL or from S3 or GCS"),
    "IAC-DEP-07": ("Major", "Local module source outside the repository"),
    "IAC-DEP-08": ("Minor", "Provider without an explicit source address"),
    "IAC-DEP-09": ("Blocker", "Static credentials in a provider block"),
    "IAC-DEP-10": ("Blocker", "Committed provider or module cache: Terraform uses it instead of the pinned release"),
}
COVERAGE = ("provider advisory coverage not available in this release; module vulnerability coverage not "
            "available")
ABSENT_COVERAGE = f"Terraform: {COVERAGE}"


# ---------------------------------------------------------------- what may appear in a report
ADDRESS_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,252}/[a-z0-9][a-z0-9_-]{0,63}/[a-z0-9][a-z0-9-]{0,63}\Z")
SOURCE_RE = re.compile(r"^[A-Za-z0-9_./:@?&=+~%,-]{1,240}\Z")
CONSTRAINT_RE = re.compile(r"^[0-9A-Za-z.,<>=!~ +-]{1,64}\Z")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}\Z")  # a local name, a module call name, an alias
PRINTED_QUERY_KEYS = ("ref", "depth", "archive")  # every other query value of a source is withheld


def shown_source(source: str) -> str:
    """A module source for a report: user information (a token or a password before @ in a URL) and every query
    value but PRINTED_QUERY_KEYS replaced by "(withheld)", then the source grammar; a source that still fails it is
    replaced by its digest. go-getter takes credentials in both places (an sshkey, an aws_access_key_secret).
    User information is the part before the last @ of a URL's authority, or of the first path segment of a form
    with no scheme (git's scp-like user@host:path, after a forced getter's prefix too); an @ anywhere else is no
    form a source has, so a source that still holds one is replaced by its digest whole."""
    if not isinstance(source, str):
        return osv.withheld("source", source)
    marks = [i for i in (source.find("?"), source.find("#")) if i >= 0]
    if marks and "@" in source[min(marks):]:
        # an @ after a ? or # is user information holding an unencoded ? or # (Go's url.Parse refuses it, so no
        # getter uses it) or text no source form has: either way the split below would print part of it
        return osv.withheld("source", source)
    head, sep, query = source.partition("?")
    forced = FORCED_RE.match(head)
    prefix, head = (forced.group(1) + "::", forced.group(2)) if forced else ("", head)
    scheme, has_scheme, rest = head.partition("://")
    authority, slash, path = (rest if has_scheme else head).partition("/")
    user = "@" in authority
    authority = authority.rpartition("@")[2]
    if "@" in path:
        return osv.withheld("source", source)
    head = prefix + (f"{scheme}://" if has_scheme else "") + ("WITHHELD@" if user else "") + authority + slash + path
    if sep:
        parts = []
        for pair in query.split("&"):
            key, eq, _value = pair.partition("=")
            # a value-less pair is printed only when it is a key the report names: anything else may be a token
            parts.append(pair if key in PRINTED_QUERY_KEYS else f"{key}=(withheld)" if eq else "(withheld)")
        head += "?" + "&".join(parts)
    head = head.replace("(withheld)", "WITHHELD")
    shown = osv.safe(head, SOURCE_RE, "source")
    return shown.replace("WITHHELD", "(withheld)")


def shown_name(name) -> str:
    return osv.safe(name, NAME_RE, "name")


def shown_constraint(text) -> str:
    return osv.safe(text, CONSTRAINT_RE, "version constraint")


def shown_address(address) -> str:
    return osv.safe(address, ADDRESS_RE, "provider address")


# ---------------------------------------------------------------- the ecosystem
def occurrence_id(rule: str, module_id: str, key: tuple) -> str:
    """The id that accepts one entry: the rule id and twelve hex digits of its directory and declaration."""
    digest = osv.sha256(json.dumps([module_id, list(key)], ensure_ascii=True).encode("ascii"))[:12]
    return f"{rule}-{digest}"


def occurrence(module: dict, node: dict) -> dict:
    """One report entry in the shape the shared report keeps (render_json, capped_entry, the blocks' order): the rule
    takes an advisory's place, with severity "RULE" and the occurrence id as its alias; there is no fix (no advisory
    data), the remedy says what to do. entry_line words it in the text report. Every value is a fixed phrase or
    passed its grammar."""
    rule = node["rule"]
    cls = node["class"]
    oid = occurrence_id(rule, module["id"], node["key"])
    return {"module": osv.safe_path(module["id"]), "tool": None, "ecosystem": "Terraform",
            "coordinate": node["coordinate"], "version": node["version"], "scope": node["scope"],
            # a .tf.json file has no line numbers the audit keeps: its entries name the file alone
            "path": [osv.safe_path(node["file"])] + ([f"line {int(node['line'])}"] if node["line"] else []) +
                    [node["subject"]],
            "advisories": [{"id": rule, "aliases": [oid], "severity": "RULE", "class": cls, "unsure": False,
                            "basis": "declaration"}],
            "class": cls, "fix": None, "fix_checked": True, "rule": rule, "title": RULES[rule][1],
            "remedy": node["remedy"]}


def entry_line(entry: dict, labelled: bool = False) -> str:
    """The text report's line for one Terraform entry: the rule, its title and the remedy, never advisory words."""
    advisory = entry["advisories"][0]
    return (f"- module {entry['module']}; {entry['coordinate']} {entry['version']} ({entry['scope']}); "
            f"at: {' > '.join(entry['path'])}; rule: {advisory['id']} ({', '.join(advisory['aliases'])}) "
            f"{entry['class']}: {entry['title']}; remedy: {entry['remedy']}")


INVENTORY_TEXT = ("the provider requirements (required_providers and provider blocks), the module calls and the "
                  "dependency lock files of every Terraform module directory of the project and of every local "
                  "module they call inside the repository, and the literal credential arguments of its aws and "
                  "awscc provider blocks (named, never shown), read as data: Terraform did not run and nothing was "
                  "evaluated. The module calls and provider credentials of their test files, the provider credentials "
                  "of their query files and any committed .terraform or terraform.d/plugins cache are in it too. "
                  "Not in it: providers that only a resource or data source implies (a root that declares one still needs "
                  "a lock file), the providers and modules of a remote module, what a remote module holds, test "
                  "files outside the tests directory, mock providers. An entry means a declaration breaks the "
                  "IAC-DEP rule it names; with no entry, no declaration broke one. Provider advisory coverage: not "
                  "available in this release; module vulnerability coverage: not available.")


def inventory_line(resolution) -> str:
    return f"Inventory: for Terraform, {INVENTORY_TEXT}"


def resolution_line(resolution) -> str:
    if not resolution:
        return "Resolution: Terraform: none (the audit stopped before the Terraform result was complete)"
    return (f"Resolution: Terraform: {resolution['selection']}; project: {resolution['project']}; candidate: "
            f"{resolution['candidate']}; modules ({len(resolution['modules'])}, coverage {resolution['coverage']}): "
            f"{', '.join(resolution['modules'][:40]) or 'none'}; base: {resolution['base']}")


def _no_advisory_data(*_args, **_kwargs):
    raise osv.NotRun("no advisory data", f"the Terraform audit has no advisory source: {COVERAGE}")


# No export, no cache and no matcher: the shared Ecosystem fields that only advisory matching reads are set to
# what refuses use, so a code path that reached them would stop with a not-run, never match against nothing.
TERRAFORM = osv.register(osv.Ecosystem(
    name="Terraform", accepts=lambda name: False, export_url=None, minimum=None,
    label="no advisory source", attribution="", compare=_no_advisory_data, occurrence=occurrence,
    resolution_line=resolution_line, inventory_line=inventory_line, refresh_command=None,
    refresh_remedy=f"the Terraform audit has no advisory data to refresh: {COVERAGE}", separator=" ",
    entry_line=entry_line,
    # not an Ecosystem field the shared module reads: dependency-audit.py sets it as a result's data_text, the Data
    # line of a result that used no advisory data
    data_text=f"none for Terraform ({COVERAGE})"))


# ---------------------------------------------------------------- the files of a project
def excluded(rel: str) -> bool:
    """Whether a path lies in an EXCLUDED_DIRS directory, matched without case: on a case-insensitive file system
    (macOS, Windows) Terraform's .terraform is whatever case the repository spells it, so no case variant is ever
    read as declarations either."""
    return any(part.lower() in EXCLUDED_DIRS for part in rel.split("/")[:-1])


TEST_SUFFIXES = (".tftest.hcl", ".tftest.json")
TEST_DIR = "tests"  # `terraform test -test-directory` "defaults to "tests"" (terraform test -help)


def ignored_name(name: str) -> bool:
    """A file name Terraform skips in a module directory (internal/configs/parser_config_dir.go IsIgnoredFile, read
    2026-11-27: a "." prefix, a "~" suffix, or "#" at both ends): an editor's or a tool's file, never configuration."""
    return name.startswith(".") or name.endswith("~") or (name.startswith("#") and name.endswith("#"))


def is_config(rel: str) -> bool:
    """A Terraform configuration file: a .tf or .tf.json file outside EXCLUDED_DIRS that Terraform does not ignore."""
    name = rel.split("/")[-1]
    return name.endswith((".tf", ".tf.json")) and not ignored_name(name) and not excluded(rel)


def is_test(rel: str) -> bool:
    """A Terraform test file (.tftest.hcl, .tftest.json) outside EXCLUDED_DIRS that Terraform does not ignore."""
    name = rel.split("/")[-1]
    return name.endswith(TEST_SUFFIXES) and not ignored_name(name) and not excluded(rel)


QUERY_SUFFIXES = (".tfquery.hcl", ".tfquery.json")  # `terraform query` files, read beside the configuration


def is_query(rel: str) -> bool:
    """A Terraform query file (.tfquery.hcl, .tfquery.json) outside EXCLUDED_DIRS that Terraform does not ignore:
    its provider blocks configure the providers `terraform query` runs."""
    name = rel.split("/")[-1]
    return name.endswith(QUERY_SUFFIXES) and not ignored_name(name) and not excluded(rel)


# Caches Terraform uses in place of what the configuration pins, so a committed one is IAC-DEP-10 and never just a
# directory the declarations are not read from: .terraform/modules (modules.json maps each call to its directory,
# which runs instead of the registry or git release), .terraform/providers and the legacy .terraform/plugins (the
# installed provider binaries), and terraform.d/plugins, the implied local mirror: "If a `terraform.d/plugins`
# directory exists in the current working directory then Terraform will also include that directory, regardless of
# your operating system" (developer.hashicorp.com/terraform/cli/config/config-file, read 2026-11-30).
CACHE_DIRS = (".terraform/modules", ".terraform/providers", ".terraform/plugins", "terraform.d/plugins")


def cache_root(rel: str):
    """(directory that holds the cache, the cache's two directory names as the repository spells them) of a path
    inside a committed cache, None when it is in none (or inside .git, which is no working tree file). Matched
    without case, as excluded() is: on macOS and Windows `.TERRAFORM/providers` or `Terraform.D/plugins` is the
    directory Terraform opens; on a case-sensitive system a variant is reported too, which only adds an entry."""
    parts = rel.split("/")
    for i in range(len(parts) - 2):
        if parts[i].lower() == ".git":
            return None
        if f"{parts[i]}/{parts[i + 1]}".lower() in CACHE_DIRS:
            return "/".join(parts[:i]), f"{parts[i]}/{parts[i + 1]}"
    return None


def is_input(rel: str, project: str = "") -> bool:
    """Whether a repository-relative path can change the Terraform inventory, so a --files snapshot must hold it
    and the JSON report records its digest: every configuration, test, query and lock file of the repository (a
    local module outside the project directory is read too) and every file of a committed cache (cache_root)."""
    return is_config(rel) or is_test(rel) or is_query(rel) or cache_root(rel) is not None or \
        (rel.split("/")[-1].lower() == LOCK_FILE and not excluded(rel))  # any case: what macOS opens for it


def in_project(rel: str, project: str) -> bool:
    return not project or rel == project or rel.startswith(project + "/")


def selected(source, project: str) -> list:
    """The Terraform configuration files of the project directory, which make it a Terraform project to audit."""
    return sorted(p for p in source.paths if in_project(p, project) and is_config(p))


def is_override(name: str) -> bool:
    stem = name[:-len(".json")] if name.endswith(".tf.json") else name
    return stem == "override.tf" or stem.endswith("_override.tf")


class Problems:
    """What keeps an inventory from being complete: the first problem names the category and remedy of the
    status line, every one adds a note under Could not be evaluated (at most MAX_NOTES, then a count)."""

    def __init__(self) -> None:
        self.first = None
        self.notes: list = []
        self.dropped = 0

    def add(self, category: str, remedy: str, note: str) -> None:
        if self.first is None:
            self.first = (category, remedy)
        if len(self.notes) < MAX_NOTES:
            self.notes.append(note)
        else:
            self.dropped += 1

    def rendered(self) -> list:
        return self.notes + ([f"{self.dropped} more Terraform files or declarations that could not be evaluated"]
                             if self.dropped else [])


class Budget:
    """What one pass over a side may read: MAX_FILES distinct files and MAX_TOTAL_BYTES in all, MAX_DECLARATIONS
    declarations, and the audit's deadline (time.monotonic(), None for none). A file read twice (selection, then
    inventory, then its digest) is charged once. Past a file or byte limit the side is not run; past the
    deadline it is not run, checked before each file and every CHECK_EVERY tokens."""

    def __init__(self, deadline=None) -> None:
        self.files = self.bytes = self.declarations = self.entries = 0
        self.charged: set = set()
        self.deadline = deadline
        self.entries_dropped = False

    def charge(self, rel: str, size: int) -> None:
        if rel in self.charged:
            return
        self.charged.add(rel)
        self.files += 1
        self.bytes += size
        if self.files > MAX_FILES or self.bytes > MAX_TOTAL_BYTES:
            raise osv.NotRun("too many Terraform files",
                             f"more than {MAX_FILES} Terraform and lock files or {osv.mib(MAX_TOTAL_BYTES)} in all, at "
                             f"{osv.safe_path(rel)}: audit a smaller project directory with --project-dir")

    def check_time(self) -> None:
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise osv.NotRun("time limit", osv.time_limit_remedy("the audit reached its total limit while it read "
                                                                 "the Terraform files"))

    def take_declaration(self) -> bool:
        if self.declarations >= MAX_DECLARATIONS:
            return False
        self.declarations += 1
        return True

    def take_entry(self) -> bool:
        """Whether one more report entry fits MAX_ENTRIES; past it the side records that entries were dropped."""
        if self.entries >= MAX_ENTRIES:
            self.entries_dropped = True
            return False
        self.entries += 1
        return True


# ---------------------------------------------------------------- the HCL native syntax, structurally
# The lexical rules are those of the HCL native syntax specification
# (https://github.com/hashicorp/hcl/blob/main/hclsyntax/spec.md, read 2026-11-27): line comments start with # or
# // and inline comments with /* ... */; identifiers are letters, digits, underscores and dashes; a quoted
# template allows the escapes \n \r \t \" \\ \uNNNN \UNNNNNNNN and no literal newline, its ${ and %{ start an
# interpolation or a directive, and "The `${` sequence is escaped as `$${` and the `%{` sequence is escaped as
# `%%{`"; a heredoc is "`<<` or `<<-`, followed by an identifier" and "ends when the given identifier subsequently
# appears again on a line of its own"; "Attribute = Identifier "=" Expression Newline" and
# "Block = Identifier (StringLit|Identifier)* "{" Newline Body "}" Newline". Nothing is evaluated: a template is
# recorded as one, never expanded.
class SyntaxProblem(Exception):
    """The file is not in the language subset the audit reads (category declarations not read)."""

    category = "declarations not read"

    def __init__(self, why: str, line: int) -> None:
        super().__init__(why)
        self.why, self.line = why, line


class LimitProblem(SyntaxProblem):
    """The file passes one of the per-file limits (category file over a limit)."""

    category = "file over a limit"


class Token:
    __slots__ = ("kind", "value", "line")

    def __init__(self, kind: str, value, line: int) -> None:
        self.kind, self.value, self.line = kind, value, line  # kind: ident, string, template, heredoc, number,
        # punct, nl, eof; a string's value is its decoded text, a template's None, a heredoc's its literal text or None


PUNCT_3 = ("...",)
PUNCT_2 = ("==", "!=", "<=", ">=", "&&", "||", "=>")
PUNCT_1 = frozenset("{}[]()=,:.?!<>+-*/%")
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
# What Go's bytes.TrimSpace strips (unicode.IsSpace: "'\t', '\n', '\v', '\f', '\r', ' ', U+0085 (NEL), U+00A0
# (NBSP)" and the other Unicode White_Space characters), which HCL applies to a heredoc's closing line.
GO_SPACE = ("\t\n\v\f\r \x85\xa0\u1680" + "".join(chr(c) for c in range(0x2000, 0x200b)) +
            "\u2028\u2029\u202f\u205f\u3000")


def go_trim_space(text: str) -> str:
    return text.strip(GO_SPACE)
HEX = frozenset("0123456789abcdefABCDEF")


class Lexer:
    def __init__(self, text: str, budget: Budget) -> None:
        self.text, self.pos, self.line = text, 0, 1
        self.tokens: list = []
        self.depth = 0
        self.budget = budget

    def peek(self, offset: int = 0) -> str:
        i = self.pos + offset
        return self.text[i] if i < len(self.text) else ""

    def emit(self, kind: str, value=None, line=None) -> None:
        if len(self.tokens) >= MAX_TOKENS:
            raise LimitProblem(f"more than {MAX_TOKENS} tokens", self.line)
        if len(self.tokens) % CHECK_EVERY == 0:
            self.budget.check_time()
        self.tokens.append(Token(kind, value, self.line if line is None else line))

    def nest(self, delta: int) -> None:
        self.depth += delta
        if self.depth > MAX_DEPTH:
            raise LimitProblem(f"more than {MAX_DEPTH} levels of nesting", self.line)

    def run(self) -> list:
        while self.pos < len(self.text):
            self.step()
        self.emit("eof")
        return self.tokens

    def step(self) -> None:
        ch = self.peek()
        if ch in " \t\r":
            self.pos += 1
        elif ch == "\n":
            if not self.tokens or self.tokens[-1].kind != "nl":
                self.emit("nl")
            self.pos += 1
            self.line += 1
        elif ch == "#" or (ch == "/" and self.peek(1) == "/"):
            self.line_comment()
        elif ch == "/" and self.peek(1) == "*":
            if self.inline_comment() and (not self.tokens or self.tokens[-1].kind != "nl"):
                self.emit("nl")  # a comment that spans lines ends the line it started on, as a newline would
        elif ch == '"':
            line = self.line
            value, templated = self.quoted()
            self.emit("template" if templated else "string", value, line)
        elif ch == "<" and self.peek(1) == "<":
            line = self.line
            self.emit("heredoc", self.heredoc(), line)
        elif ch.isdigit():
            start = self.pos
            while True:
                nxt = self.peek()  # "" at the end, which no membership test below may take for a character
                if nxt and (nxt.isdigit() or nxt in ".eE" or (nxt in "+-" and self.text[self.pos - 1] in "eE")):
                    self.pos += 1
                    continue
                break
            self.emit("number", self.text[start:self.pos])
        elif ch.isalpha() or ch == "_":
            start = self.pos
            while self.peek() and (self.peek().isalnum() or self.peek() in "_-"):
                self.pos += 1
            self.emit("ident", self.text[start:self.pos])
        else:
            self.punctuation(ch)

    def punctuation(self, ch: str) -> None:
        for group in (PUNCT_3, PUNCT_2):
            for op in group:
                if self.text.startswith(op, self.pos):
                    self.pos += len(op)
                    self.emit("punct", op)
                    return
        if ch not in PUNCT_1:
            raise SyntaxProblem("a character the Terraform language does not hold", self.line)
        if ch in "{[(":
            self.nest(1)
        elif ch in "}])":
            self.depth = max(0, self.depth - 1)
        self.pos += 1
        self.emit("punct", ch)

    def line_comment(self) -> None:
        end = self.text.find("\n", self.pos)
        self.pos = len(self.text) if end < 0 else end

    def inline_comment(self) -> bool:
        """Skips /* ... */ and tells whether it spanned a line break."""
        end = self.text.find("*/", self.pos + 2)
        if end < 0:
            raise SyntaxProblem("an inline comment that is not closed", self.line)
        lines = self.text.count("\n", self.pos, end)
        self.line += lines
        self.pos = end + 2
        return lines > 0

    def quoted(self) -> tuple:
        """(decoded text or None, whether it holds a template sequence) of the quoted template at self.pos."""
        start_line = self.line
        self.nest(1)
        self.pos += 1
        out: list = []
        templated = False
        while True:
            ch = self.peek()
            if ch == "":
                raise SyntaxProblem("a quoted string that is not closed", start_line)
            if ch == "\n":
                raise SyntaxProblem("a quoted string that is not closed on its line", start_line)
            if ch == '"':
                self.pos += 1
                self.depth -= 1
                return (None if templated else "".join(out)), templated
            if ch == "\\":
                out.append(self.escape())
                continue
            if ch in "$%" and self.peek(1) == ch and self.peek(2) == "{":
                out.append(ch + "{")  # $${ and %%{ are the literal ${ and %{
                self.pos += 3
                continue
            if ch in "$%" and self.peek(1) == "{":
                templated = True
                self.pos += 2
                self.interpolation()
                continue
            out.append(ch)
            self.pos += 1

    def escape(self) -> str:
        kind = self.peek(1)
        if kind in ESCAPES:
            self.pos += 2
            return ESCAPES[kind]
        width = {"u": 4, "U": 8}.get(kind)
        digits = self.text[self.pos + 2:self.pos + 2 + width] if width else ""
        if not width or len(digits) != width or not all(c in HEX for c in digits):
            raise SyntaxProblem("an escape sequence the Terraform language does not hold", self.line)
        code = int(digits, 16)
        if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            raise SyntaxProblem("an escape sequence the Terraform language does not hold", self.line)
        self.pos += 2 + width
        return chr(code)

    def interpolation(self) -> None:
        """Skips the expression of a ${ or %{ sequence up to its closing brace. The expression is HCL's full
        expression mode (the scanner's `fcall main`), so it can hold strings, comments, nested braces and heredocs,
        each skipped by its own rule; the expression is never read."""
        start_line = self.line
        self.nest(1)
        braces = 0
        while True:
            ch = self.peek()
            if ch == "":
                raise SyntaxProblem("a template interpolation that is not closed", start_line)
            if ch == "\n":
                self.line += 1
                self.pos += 1
            elif ch == '"':
                self.quoted()
            elif ch == "<" and self.peek(1) == "<":
                self.heredoc()  # HCL has no << operator: anything else here is refused as no heredoc
            elif ch == "#" or (ch == "/" and self.peek(1) == "/"):
                self.line_comment()
            elif ch == "/" and self.peek(1) == "*":
                self.inline_comment()
            elif ch == "{":
                braces += 1
                self.nest(1)
                self.pos += 1
            elif ch == "}":
                self.pos += 1
                if braces == 0:
                    self.depth -= 1
                    return
                braces -= 1
                self.depth -= 1
            else:
                self.pos += 1

    def heredoc(self):
        """Skips a heredoc: <<ID or <<-ID and a newline, then template lines up to one that holds ID alone. As in
        HCL's scanner (hclsyntax/scan_tokens.rl, read 2026-11-27): the body is a template, whose ${ and %{ start
        an interpolation in full expression mode ($${ and %%{ are literal text); a line ends the heredoc only when
        no interpolation started on it and it equals the marker after Go's bytes.TrimSpace ("maybeMarker :=
        bytes.TrimSpace(data[ts:te])"), never Python's str.strip(), which also strips U+001C..U+001F, so a line
        Terraform reads as text never ends the heredoc here. Returns the body's literal text (the escapes
        decoded, the indented form's indentation kept) when it holds no template sequence, else None."""
        start_line = self.line
        self.nest(1)
        self.pos += 2
        if self.peek() == "-":
            self.pos += 1
        start = self.pos
        while self.peek() and (self.peek().isalnum() or self.peek() in "_-"):
            self.pos += 1
        marker = self.text[start:self.pos]
        if self.peek() == "\r":
            self.pos += 1
        if not marker or not (marker[0].isalpha() or marker[0] == "_") or self.peek() != "\n":
            raise SyntaxProblem("a heredoc that does not start with an identifier and a newline", start_line)
        self.pos += 1
        self.line += 1
        out: list = []
        templated = False
        line_start, start_of_line = self.pos, True
        while True:
            ch = self.peek()
            if ch == "" or ch == "\n":
                if start_of_line and go_trim_space(self.text[line_start:self.pos]) == marker:
                    self.depth -= 1  # the newline after the marker is the attribute's own: left for the lexer
                    return None if templated else "".join(out[:len(out) - (self.pos - line_start)])
                if ch == "":
                    raise SyntaxProblem("a heredoc that is not closed", start_line)
                out.append(ch)
                self.pos += 1
                self.line += 1
                line_start, start_of_line = self.pos, True
            elif ch in "$%" and self.peek(1) == ch and self.peek(2) == "{":
                out.extend((ch, "{"))  # $${ and %%{ are the literal ${ and %{
                self.pos += 3
            elif ch in "$%" and self.peek(1) == "{":
                templated, start_of_line = True, False
                self.pos += 2
                self.interpolation()
            else:
                out.append(ch)
                self.pos += 1


class Parser:
    """A structural parser over the tokens: a body is attributes and blocks; a value is a literal string, an
    object, a tuple, a reference, a number or keyword, or "other" with why, which is skipped with its balanced
    brackets and never read."""

    def __init__(self, tokens: list) -> None:
        self.t = tokens
        self.i = 0
        self.blocks = 0

    def peek(self) -> Token:
        return self.t[self.i]

    def take(self) -> Token:
        tok = self.t[self.i]
        if tok.kind != "eof":
            self.i += 1
        return tok

    def at(self, kind: str, value=None) -> bool:
        tok = self.t[self.i]
        return tok.kind == kind and (value is None or tok.value == value)

    def skip_nl(self) -> None:
        while self.at("nl"):
            self.take()

    def body(self, closing: bool, depth: int) -> list:
        if depth > MAX_DEPTH:
            raise LimitProblem(f"more than {MAX_DEPTH} levels of nesting", self.peek().line)
        items: list = []
        while True:
            self.skip_nl()
            tok = self.peek()
            if tok.kind == "eof":
                if closing:
                    raise SyntaxProblem("a block that is not closed", tok.line)
                return items
            if tok.kind == "punct" and tok.value == "}":
                if not closing:
                    raise SyntaxProblem("a closing brace with no block to close", tok.line)
                self.take()
                return items
            if tok.kind != "ident":
                raise SyntaxProblem("something that is neither an argument nor a block", tok.line)
            self.take()
            if self.at("punct", "="):
                self.take()
                value = self.value(("nl", "}", "eof"), depth)
                items.append(("attr", tok.value, value, tok.line))
                if not (self.at("nl") or self.at("eof") or self.at("punct", "}")):
                    raise SyntaxProblem("an argument that does not end its line", tok.line)
                continue
            labels = []
            while self.at("string") or self.at("ident") or self.at("template"):
                label = self.take()
                if label.kind == "template":
                    raise SyntaxProblem("a block label that is a template", label.line)
                labels.append(label.value)
            if not self.at("punct", "{"):
                raise SyntaxProblem("a block without its opening brace", tok.line)
            self.take()
            self.blocks += 1
            if self.blocks > MAX_BLOCKS:
                raise LimitProblem(f"more than {MAX_BLOCKS} blocks", tok.line)
            inner = self.body(True, depth + 1)
            items.append(("block", tok.value, labels, inner, tok.line))
            if not (self.at("nl") or self.at("eof") or self.at("punct", "}")):
                raise SyntaxProblem("a block that does not end its line", tok.line)

    def terminator(self, terminators) -> bool:
        tok = self.peek()
        return tok.kind in terminators or (tok.kind == "punct" and tok.value in terminators)

    def value(self, terminators, depth: int) -> tuple:
        """The value up to a terminator (not consumed): a simple form when the whole expression is one, else
        ("other", why) after skipping it."""
        if depth > MAX_DEPTH:
            raise LimitProblem(f"more than {MAX_DEPTH} levels of nesting", self.peek().line)
        tok = self.peek()
        simple = None
        why = "an expression"
        if tok.kind == "string":
            self.take()
            simple = ("str", tok.value)
        elif tok.kind == "template":
            self.take()
            why = "a template"
        elif tok.kind == "heredoc":
            self.take()
            why = "a heredoc"
            if tok.value is not None:  # a literal heredoc: a string to a credential check, never a declaration
                simple = ("heredoc", tok.value)
        elif tok.kind == "number":
            self.take()
            simple = ("lit", tok.value)
        elif tok.kind == "punct" and tok.value == "{":
            simple = self.object(depth + 1)
        elif tok.kind == "punct" and tok.value == "[":
            simple = self.tuple(depth + 1)
        elif tok.kind == "ident":
            names = [self.take().value]
            while self.at("punct", "."):
                self.take()
                if not self.at("ident"):
                    names = []
                    break
                names.append(self.take().value)
            if names and self.at("punct", "("):
                why = "a function call"
            elif len(names) == 1 and names[0] in ("true", "false", "null"):
                simple = ("lit", names[0])
            elif names:
                simple = ("ref", ".".join(names))
        if simple is not None and simple[0] == "other":
            why, simple = simple[1], None
        if simple is not None and self.terminator(terminators):
            return simple
        self.skip_expression(terminators)
        return ("other", why)

    def object(self, depth: int) -> tuple:
        self.take()  # {
        items = []
        while True:
            self.skip_nl()
            if self.at("punct", "}"):
                self.take()
                return ("obj", items)
            key = self.peek()
            if key.kind not in ("ident", "string"):
                self.skip_to_close("}")
                return ("other", "an expression")
            self.take()
            if not (self.at("punct", "=") or self.at("punct", ":")):
                self.skip_to_close("}")
                return ("other", "an expression")  # a for expression, a key that is an expression
            self.take()
            items.append((key.value, self.value(("nl", ",", "}", "eof"), depth), key.line))
            if self.at("punct", ","):
                self.take()
            elif not (self.at("nl") or self.at("punct", "}")):
                raise SyntaxProblem("an object that is not closed", key.line)

    def tuple(self, depth: int) -> tuple:
        self.take()  # [
        values = []
        while True:
            self.skip_nl()
            if self.at("punct", "]"):
                self.take()
                return ("tuple", values)
            if self.at("ident", "for"):
                self.skip_to_close("]")
                return ("other", "an expression")
            values.append(self.value(("nl", ",", "]", "eof"), depth))
            self.skip_nl()
            if self.at("punct", ","):
                self.take()
            elif not self.at("punct", "]"):
                self.skip_to_close("]")
                return ("other", "an expression")

    def skip_to_close(self, closer: str) -> None:
        """Skips to and past the bracket that closes the one already taken."""
        self.skip_expression((closer,), inside=True)
        if not self.at("punct", closer):
            raise SyntaxProblem("a bracket that is not closed", self.peek().line)
        self.take()

    def skip_expression(self, terminators, inside: bool = False) -> None:
        """Skips tokens up to a terminator at nesting 0 (not consumed), brackets balanced; newlines inside
        brackets, and everywhere when `inside`, are part of the expression."""
        stack: list = []
        pairs = {"{": "}", "[": "]", "(": ")"}
        while True:
            tok = self.peek()
            if tok.kind == "eof":
                if stack or inside:
                    raise SyntaxProblem("a bracket that is not closed", tok.line)
                return
            if not stack:
                if tok.kind == "punct" and tok.value in terminators:
                    return
                if not inside and tok.kind in terminators:
                    return
            if tok.kind == "punct" and tok.value in pairs:
                stack.append(pairs[tok.value])
                if len(stack) > MAX_DEPTH:
                    raise LimitProblem(f"more than {MAX_DEPTH} levels of nesting", tok.line)
            elif tok.kind == "punct" and tok.value in ")]}":
                if not stack or stack.pop() != tok.value:
                    raise SyntaxProblem("brackets that do not match", tok.line)
            self.take()


def parse_hcl(text: str, budget: Budget) -> list:
    return Parser(Lexer(text, budget).run()).body(False, 0)


# ---------------------------------------------------------------- the declarations of one file
class Unread(Exception):
    """A declaration outside the subset: the file's declarations are not read (why, line)."""

    def __init__(self, why: str, line: int) -> None:
        super().__init__(why)
        self.why, self.line = why, line


def new_decls() -> dict:
    # resources: (file, line) of the first resource, data source or ephemeral resource of an installed provider
    # (BUILTIN_TYPES excepted), None when there is none
    return {"required": [], "required_blocks": 0, "providers": [], "modules": [], "root": False, "credentials": [],
            "resources": None}


RESOURCE_BLOCKS = ("resource", "data", "ephemeral")  # each names a type of a provider, which must be installed
# The types of the built-in provider, which is never installed and never locked: "You can use the `terraform_data`
# resource without requiring or configuring a provider. It is always available through a built-in provider with the
# source address `terraform.io/builtin/terraform`", and the same words for the `terraform_remote_state` data source
# (developer.hashicorp.com/terraform/language/resources/terraform-data and .../state/remote-state-data, read
# 2026-11-27). Only these two, and only with no provider meta-argument (which binds the block to another provider):
# any other type, or one this audit cannot read, needs a lock file.
BUILTIN_TYPES = {"resource": frozenset(("terraform_data",)), "data": frozenset(("terraform_remote_state",))}


def builtin_only(kind: str, rtype, has_provider: bool) -> bool:
    """Whether a resource, data or ephemeral block of this type uses the built-in provider alone."""
    return isinstance(rtype, str) and rtype in BUILTIN_TYPES.get(kind, ()) and not has_provider


def json_needs_provider(kind: str, value) -> bool:
    """Whether a .tf.json resource, data or ephemeral property declares a block of an installed provider: any type
    but a built-in one, or any shape this audit does not read as {type: {name: body}} (arrays allowed)."""
    for group in value if isinstance(value, list) else [value]:
        if not isinstance(group, dict):
            return True
        for rtype, named in group.items():
            if rtype == "//":
                continue
            for entries in named if isinstance(named, list) else [named]:
                if not isinstance(entries, dict):
                    return True
                for name, bodies in entries.items():
                    for body in bodies if isinstance(bodies, list) else [bodies]:
                        built_in = isinstance(body, dict) and builtin_only(kind, rtype, "provider" in body)
                        if name != "//" and not built_in:
                            return True
    return False


# Static credentials in a provider block (IAC-DEP-09, the catalogue's IAC-SEC-80). The provider documentation (read
# 2026-11-27): the AWS provider's "access_key - (Optional) AWS access key", "secret_key - (Optional) AWS secret key"
# and "token - (Optional) Session token for validating temporary credentials", with the warning "Hard-coded
# credentials are not recommended in any Terraform configuration and risks secret leakage should this file ever be
# committed to a public version control system."
# (https://github.com/hashicorp/terraform-provider-aws/blob/main/website/docs/index.html.markdown); the AWS Cloud
# Control provider documents the same three arguments and the same warning
# (https://github.com/hashicorp/terraform-provider-awscc/blob/main/docs/index.md). The list is kept to these two
# providers, top-level arguments only: they are the ones the AWS catalogue covers; a nested block's credential
# (assume_role_with_web_identity's web_identity_token) and other providers' arguments are the reviewer's. A provider
# is matched by the type of its resolved source address, whatever its namespace or host, since a fork or a private
# registry mirror keeps the arguments. The class follows IAC-SEC-80's severity: a committed secret key or session
# token is a Blocker; an access key id alone is an identifier, not the secret, which the catalogue rates below a
# Major (Minor is this audit's lowest class).
CREDENTIAL_CLASSES = {"access_key": "Minor", "secret_key": "Blocker", "token": "Blocker"}
CREDENTIAL_ARGUMENTS = {"aws": CREDENTIAL_CLASSES, "awscc": CREDENTIAL_CLASSES}
CREDENTIAL_NAMES = frozenset(name for names in CREDENTIAL_ARGUMENTS.values() for name in names)


def template_sequence(text: str) -> bool:
    """Whether a string holds a template sequence in HCL's template syntax, which a .tf.json string in expression
    position is ("its value is first parsed as a string template", developer.hashicorp.com/terraform/language/
    syntax/json, read 2026-11-27): an unescaped ${ or %{; $${ and %%{ are the literal text ${ and %{, scanned left to
    right as HCL's scanner does (so "$$${" is a literal $ then the escape). The .tf lexer makes the same distinction
    on the source text itself (Lexer.quoted, Lexer.heredoc), so its decoded strings are never searched for ${."""
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in "$%" and text.startswith(ch + "{", i + 1):
            i += 3
        elif ch in "$%" and text.startswith("{", i + 1):
            return True
        else:
            i += 1
    return False


def literal_credential(value: tuple) -> bool:
    """Whether a credential argument's parsed value is a literal secret: a quoted string or a heredoc that holds no
    template sequence (the lexer's decision, made on the source text) and is not empty. A variable, a function
    call, an interpolation or a template is not judged (the value comes from elsewhere, which the reviewer judges),
    and an empty string sets nothing."""
    return value[0] in ("str", "heredoc") and isinstance(value[1], str) and bool(value[1].strip())


def credential_record(local: str, alias, argument: str, text: str, rel: str, line: int) -> dict:
    """A literal credential argument of a provider block. The value itself is dropped here: only a digest of it is
    kept, so a change that replaces one committed literal by another reads as introduced (see attribution)."""
    return {"local": local, "alias": alias, "argument": argument, "file": rel, "line": line,
            "digest": osv.sha256(text.encode("utf-8", "surrogatepass"))}


def literal(value: tuple, what: str, line: int) -> str:
    """The text of a literal string value, else Unread naming what it is instead."""
    if value[0] == "str":
        if "${" in value[1] or "%{" in value[1]:
            raise Unread(f"the {what} holds a template sequence", line)
        return value[1]
    reason = {"ref": "names a variable or local value (a const variable is evaluated)", "heredoc": "is a heredoc",
              "obj": "is an object", "tuple": "is a tuple", "lit": "is not a string"}.get(value[0])
    raise Unread(f"the {what} {reason or 'is ' + value[1]}", line)


def unique(names: list, what: str) -> None:
    seen = set()
    for name, line in names:
        if name in seen:
            raise Unread(f"a duplicate {what}", line)
        seen.add(name)


def attributes(body: list, wanted: tuple, kind: str) -> dict:
    """{name: (value, line)} of the wanted arguments of a block body, after checking that no argument is given
    twice (HCL refuses that, so a file that does it is not one Terraform reads)."""
    attrs = [(item[1], item[3]) for item in body if item[0] == "attr"]
    unique(attrs, f"argument in a {kind} block")
    return {item[1]: (item[2], item[3]) for item in body if item[0] == "attr" and item[1] in wanted}


def requirement(local: str, value: tuple, line: int, rel: str) -> dict:
    if value[0] == "str":  # the version-only form of Terraform 0.12: "the legacy syntax"
        version = literal(value, "version constraint", line)
        return {"local": local, "source": None, "version": version, "file": rel, "line": line}
    if value[0] != "obj":
        literal(value, f"requirement of provider {shown_name(local)}", line)
    unique([(k, ln) for k, _v, ln in value[1]], "key in a provider requirement")
    found = {"local": local, "source": None, "version": None, "file": rel, "line": line}
    for key, item, key_line in value[1]:
        if key == "source":
            found["source"] = literal(item, "provider source", key_line)
        elif key == "version":
            found["version"] = literal(item, "version constraint", key_line)
        elif key == "configuration_aliases":
            if item[0] != "tuple" or any(v[0] != "ref" for v in item[1]):
                raise Unread("configuration_aliases that is not a list of provider references", key_line)
        else:
            raise Unread("a provider requirement key the audit does not read", key_line)
    return found


def hcl_provider(found: dict, labels: list, body: list, line: int, rel: str) -> dict:
    """A provider block of a .tf or test file: its record, its literal credentials added to `found`."""
    if len(labels) != 1:
        raise Unread("a provider block without exactly one label", line)
    attrs = attributes(body, ("alias", "version"), "provider")
    alias = literal(attrs["alias"][0], "provider alias", attrs["alias"][1]) if "alias" in attrs else None
    version = literal(attrs["version"][0], "provider version", attrs["version"][1]) if "version" in attrs else None
    for x in body:
        if x[0] == "attr" and x[1] in CREDENTIAL_NAMES and literal_credential(x[2]):
            found["credentials"].append(credential_record(labels[0], alias, x[1], x[2][1], rel, x[3]))
    return {"local": labels[0], "alias": alias, "version": version, "file": rel, "line": line, "set": set(attrs)}


def test_call(label, source, version, rel: str, line: int, attrs: set) -> dict:
    """The module call of a test file's run block. Its name keys it apart from the configuration's calls and from
    another test file's run of the same name; its subject is how the report names it."""
    return {"name": f"{rel}:run.{label}", "subject": f"run.{shown_name(label)} module", "source": source,
            "version": version, "file": rel, "line": line, "set": attrs}


def hcl_test_declarations(items: list, rel: str) -> dict:
    """The declarations of a .tftest.hcl file (developer.hashicorp.com/terraform/language/tests, read 2026-11-27:
    "Terraform test files only support local and registry modules within the `source` attribute", and provider
    blocks "Terraform will then pass ... into its configuration as each run block executes"): the module of every
    run block, and the literal credentials of the provider blocks. Its provider blocks are no requirement or
    configuration of the module (the configuration declares those); everything else is skipped structurally."""
    found = new_decls()
    runs = []
    for item in items:
        if item[0] != "block":
            continue
        _kind, block, labels, body, line = item
        if block == "provider":
            hcl_provider(found, labels, body, line, rel)
        elif block == "run":
            if len(labels) != 1:
                raise Unread("a run block without exactly one label", line)
            runs.append((labels[0], line))
            modules = [x for x in body if x[0] == "block" and x[1] == "module"]
            if len(modules) > 1 or (modules and modules[0][2]):
                raise Unread("a run block whose module block is not one block without labels", line)
            if modules:
                inner, at = modules[0][3], modules[0][4]
                attrs = attributes(inner, ("source", "version"), "module")
                source = literal(attrs["source"][0], "module source", attrs["source"][1]) if "source" in attrs else None
                version = literal(attrs["version"][0], "module version", attrs["version"][1]) \
                    if "version" in attrs else None
                found["modules"].append(test_call(labels[0], source, version, rel, at, set(attrs)))
    unique(runs, "run block")
    return found


def hcl_declarations(items: list, rel: str) -> dict:
    """The declarations of a .tf file's parsed body."""
    found = new_decls()
    for item in items:
        if item[0] != "block":
            continue
        _kind, block, labels, body, line = item
        if block in RESOURCE_BLOCKS and found["resources"] is None and not builtin_only(
                block, labels[0] if labels else None, any(x[0] == "attr" and x[1] == "provider" for x in body)):
            found["resources"] = (rel, line)
        if block == "terraform":
            if labels:
                raise Unread("a terraform block with labels", line)
            attributes(body, (), "terraform")
            for inner in body:
                if inner[0] != "block":
                    continue
                if inner[1] in ("backend", "cloud"):
                    found["root"] = True
                elif inner[1] == "required_providers":
                    found["required_blocks"] += 1
                    if inner[2]:
                        raise Unread("a required_providers block with labels", inner[4])
                    if any(x[0] == "block" for x in inner[3]):
                        raise Unread("a block inside required_providers", inner[4])
                    unique([(x[1], x[3]) for x in inner[3]], "provider in required_providers")
                    found["required"] += [requirement(x[1], x[2], x[3], rel) for x in inner[3]]
        elif block == "provider":
            found["root"] = True
            found["providers"].append(hcl_provider(found, labels, body, line, rel))
        elif block == "module":
            if len(labels) != 1:
                raise Unread("a module block without exactly one label", line)
            attrs = attributes(body, ("source", "version"), "module")
            source = literal(attrs["source"][0], "module source", attrs["source"][1]) if "source" in attrs else None
            version = literal(attrs["version"][0], "module version", attrs["version"][1]) \
                if "version" in attrs else None
            found["modules"].append({"name": labels[0], "source": source, "version": version, "file": rel,
                                     "line": line, "set": set(attrs)})
    return found


# The JSON syntax (https://developer.hashicorp.com/terraform/language/syntax/json, read 2026-11-27): "any JSON-based
# Terraform configuration is a JSON object"; "properties named `"//"` are ignored"; in a terraform block "all
# setting values are taken literally. String values are not interpreted as string templates"; in a module block
# "The `source` and `version` meta-arguments must be literal strings without template interpretation"; for
# several blocks of one type "you must use a JSON array". A "${" in one of these is therefore never evaluated: it
# is not a source or version Terraform can use, and the file is not read.
class _Duplicate(Exception):
    pass


def _no_duplicates(pairs):
    keys = [k for k, _v in pairs]
    if len(keys) != len(set(keys)):
        raise _Duplicate()
    return dict(pairs)


def json_blocks(value, line_hint: str) -> list:
    """The bodies of a block type in JSON: an object, or an array of objects."""
    listed = value if isinstance(value, list) else [value]
    if not all(isinstance(v, dict) for v in listed):
        raise Unread(f"a {line_hint} that is not an object or an array of objects", 0)
    return [{k: v for k, v in body.items() if k != "//"} for body in listed]


def json_labelled(value, kind: str) -> list:
    """(label, body) of the labelled blocks of one type in JSON."""
    out = []
    for group in json_blocks(value, f"{kind} property"):
        for label, bodies in group.items():
            for body in json_blocks(bodies, f"{kind} block"):
                out.append((label, body))
    return out


def json_string(value, what: str) -> str:
    if not isinstance(value, str):
        raise Unread(f"the {what} is not a string", 0)
    return literal(("str", value), what, 0)


def json_provider(found: dict, local: str, body: dict, rel: str) -> dict:
    """A provider block of a .tf.json or .tftest.json file: its record, its literal credentials added to `found`.
    Its arguments are expressions, so a string is a template: one with a template sequence (template_sequence) is
    not a literal, one whose only ${ or %{ is escaped is."""
    alias = json_string(body["alias"], "provider alias") if "alias" in body else None
    found["credentials"] += [credential_record(local, alias, name, body[name], rel, 0)
                             for name in sorted(CREDENTIAL_NAMES & set(body))
                             if isinstance(body[name], str) and not template_sequence(body[name])
                             and literal_credential(("str", body[name]))]
    return {"local": local, "file": rel, "line": 0, "set": set(body) & {"alias", "version"}, "alias": alias,
            "version": json_string(body["version"], "provider version") if "version" in body else None}


def json_test_declarations(doc, rel: str) -> dict:
    """The declarations of a .tftest.json file, as hcl_test_declarations reads a .tftest.hcl one."""
    if not isinstance(doc, dict):
        raise Unread("the JSON document is not an object", 0)
    found = new_decls()
    for local, body in json_labelled(doc["provider"], "provider") if "provider" in doc else ():
        json_provider(found, local, body, rel)
    runs = json_labelled(doc["run"], "run") if "run" in doc else []
    unique([(label, 0) for label, _body in runs], "run block")
    for label, body in runs:
        if "module" not in body:
            continue
        modules = json_blocks(body["module"], "module property")
        if len(modules) != 1:
            raise Unread("a run block whose module block is not one block", 0)
        module = modules[0]
        source = json_string(module["source"], "module source") if "source" in module else None
        version = json_string(module["version"], "module version") if "version" in module else None
        found["modules"].append(test_call(label, source, version, rel, 0, set(module) & {"source", "version"}))
    return found


def json_declarations(doc, rel: str) -> dict:
    if not isinstance(doc, dict):
        raise Unread("the JSON document is not an object", 0)
    found = new_decls()
    if any(doc.get(kind) and json_needs_provider(kind, doc[kind]) for kind in RESOURCE_BLOCKS):
        found["resources"] = (rel, 0)
    for body in json_blocks(doc["terraform"], "terraform property") if "terraform" in doc else ():
        if "backend" in body or "cloud" in body:
            found["root"] = True
        if "required_providers" in body:
            for group in json_blocks(body["required_providers"], "required_providers property"):
                found["required_blocks"] += 1
                for local, value in group.items():
                    if isinstance(value, str):
                        found["required"].append(requirement(local, ("str", value), 0, rel))
                    elif isinstance(value, dict):
                        items = [(k, ("str", v) if isinstance(v, str) else
                                  ("tuple", [("ref", x) for x in v]) if isinstance(v, list) and
                                  all(isinstance(x, str) for x in v) else ("other", "not a string"), 0)
                                 for k, v in value.items() if k != "//"]
                        found["required"].append(requirement(local, ("obj", items), 0, rel))
                    else:
                        raise Unread(f"the requirement of provider {shown_name(local)} is not an object", 0)
    if "provider" in doc:
        found["root"] = True
        for local, body in json_labelled(doc["provider"], "provider"):
            found["providers"].append(json_provider(found, local, body, rel))
    if "module" in doc:
        for name, body in json_labelled(doc["module"], "module"):
            found["modules"].append({"name": name, "file": rel, "line": 0, "set": set(body) & {"source", "version"},
                                     "source": json_string(body["source"], "module source") if "source" in body else None,
                                     "version": json_string(body["version"], "module version")
                                     if "version" in body else None})
    return found


def json_depth(text: str) -> int:
    """The deepest nesting of objects and arrays in a JSON text, strings skipped: checked before json.loads, whose
    own limit is the interpreter's recursion limit, far past MAX_DEPTH."""
    depth = deepest = 0
    in_string = escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            deepest = max(deepest, depth)
        elif ch in "]}":
            depth -= 1
    return deepest


def query_declarations(doc_or_items, rel: str, json_syntax: bool) -> dict:
    """The declarations of a .tfquery.hcl or .tfquery.json file: the literal credentials of its provider blocks,
    which `terraform query` configures its providers with; its list blocks and everything else are skipped (a
    module block there is not installed by `terraform init`)."""
    found = new_decls()
    if json_syntax:
        if not isinstance(doc_or_items, dict):
            raise Unread("the JSON document is not an object", 0)
        for local, body in json_labelled(doc_or_items["provider"], "provider") if "provider" in doc_or_items else ():
            json_provider(found, local, body, rel)
        return found
    for item in doc_or_items:
        if item[0] == "block" and item[1] == "provider":
            hcl_provider(found, item[2], item[3], item[4], rel)
    return found


def file_declarations(rel: str, text: str, budget: Budget, as_config: bool = False) -> dict:
    """The declarations of one configuration, test or query file. SyntaxProblem, LimitProblem or Unread when it is
    not read. `as_config` reads a test or query file as ordinary configuration: Checkov's terraform framework loads
    every .hcl file so, and iac-scan.py's module pre-check must see the module calls Checkov will follow."""
    test, query = rel.endswith(TEST_SUFFIXES), rel.endswith(QUERY_SUFFIXES)
    if as_config:
        test = query = False
    if rel.endswith((".tf.json", ".tftest.json", ".tfquery.json")):
        if json_depth(text) > MAX_DEPTH:
            raise LimitProblem(f"more than {MAX_DEPTH} levels of nesting", 0)
        try:
            doc = json.loads(text, object_pairs_hook=_no_duplicates)
        except _Duplicate:
            raise Unread("a JSON object that names one property twice", 0) from None
        except RecursionError:
            raise LimitProblem(f"more than {MAX_DEPTH} levels of nesting", 0) from None
        except ValueError:
            raise SyntaxProblem("it is not valid JSON", 0) from None
        if query:
            return query_declarations(doc, rel, True)
        return json_test_declarations(doc, rel) if test else json_declarations(doc, rel)
    items = parse_hcl(text, budget)
    if query:
        return query_declarations(items, rel, False)
    return hcl_test_declarations(items, rel) if test else hcl_declarations(items, rel)


# ---------------------------------------------------------------- the dependency lock file
# https://developer.hashicorp.com/terraform/language/files/dependency-lock (read 2026-11-27): the lock file
# "belongs to the configuration as a whole", sits in the root module's directory, and "tracks only _provider_
# dependencies. Terraform does not remember version selections for remote modules"; each entry is
# `provider "registry.terraform.io/hashicorp/aws" { version = "2.1.0" constraints = "~> 2.1.0" hashes = [...] }`.
LOCK_KEYS = ("version", "constraints", "hashes")


HASH_SCHEMES = ("h1:", "zh:")  # the checksum schemes a lock file records ("h1:" and "zh:" in the page above)


def lock_entries(text: str, budget: Budget) -> dict:
    """{address: (version, whether a checksum of a known scheme is recorded)} of a lock file; SyntaxProblem or Unread
    when it holds anything outside its format. An entry with no checksum pins a version but no content: Terraform
    verifies a package against the checksums "it previously recorded in the lock file, if any", so with none it
    installs whatever the registry serves for that version."""
    entries = {}
    for item in parse_hcl(text, budget):
        if item[0] != "block" or item[1] != "provider" or len(item[2]) != 1:
            raise Unread("something other than a provider block", item[3] if item[0] == "attr" else item[4])
        _kind, _type, labels, body, line = item
        if any(x[0] == "block" for x in body):
            raise Unread("a block inside a provider entry", line)
        attrs = attributes(body, LOCK_KEYS, "lock provider")
        if any(x[1] not in LOCK_KEYS for x in body):
            raise Unread("a provider entry key the audit does not read", line)
        address = normalise_address(labels[0])
        if address is None or address != labels[0]:
            raise Unread("a provider entry whose address is not a full provider address", line)
        if address in entries:
            raise Unread("two entries for one provider", line)
        if "version" not in attrs:
            raise Unread("a provider entry without a version", line)
        version = literal(attrs["version"][0], "locked version", attrs["version"][1])
        if parse_version(version) is None:
            raise Unread("a locked version that is not a version", line)
        if "hashes" in attrs and (attrs["hashes"][0][0] != "tuple" or
                                  any(v[0] != "str" for v in attrs["hashes"][0][1])):
            raise Unread("hashes that are not a list of strings", line)
        hashes = [v[1] for v in attrs["hashes"][0][1]] if "hashes" in attrs else []
        entries[address] = (version, any(h.startswith(HASH_SCHEMES) for h in hashes))
    return entries


# ---------------------------------------------------------------- provider addresses and versions
# https://developer.hashicorp.com/terraform/language/providers/requirements (read 2026-11-27): "Source addresses
# consist of three parts delimited by slashes (`/`), as follows: `[<HOSTNAME>/]<NAMESPACE>/<TYPE>`", the hostname
# defaulting to registry.terraform.io, and "If you omit the `source` argument when requiring a provider, Terraform
# uses an implied source address of `registry.terraform.io/hashicorp/<LOCAL NAME>`". A part "may contain only
# letters, digits, and dashes" and is compared case-insensitively (terraform-registry-address, ParseProviderPart).
PART_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?\Z")
HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?)+(?::[0-9]{1,5})?\Z")


def normalise_address(source):
    """The fully qualified, lower-case provider address of a source, None when it is not one. A one-part source
    takes the hashicorp namespace, as an omitted one does."""
    if not isinstance(source, str) or not source.isascii():
        return None
    parts = source.lower().split("/")
    if len(parts) == 1:
        parts = [DEFAULT_HOST, "hashicorp"] + parts
    elif len(parts) == 2:
        parts = [DEFAULT_HOST] + parts
    if len(parts) != 3 or not HOST_RE.match(parts[0]) or not PART_RE.match(parts[1]) or not PART_RE.match(parts[2]):
        return None
    return "/".join(parts)


VERSION_RE = re.compile(r"^(\d{1,9})(?:\.(\d{1,9}))?(?:\.(\d{1,9}))?(?:-([0-9A-Za-z.-]{1,64}))?(?:\+[0-9A-Za-z.-]{1,64})?\Z")


def parse_version(text):
    """(numbers, given, pre-release) of a Terraform version, None when it is not one: numbers padded to three, given
    the count written (~> reads it), pre-release a tuple of its identifiers or None."""
    m = VERSION_RE.match(text.strip()) if isinstance(text, str) else None
    if not m:
        return None
    given = [g for g in m.groups()[:3] if g is not None]
    numbers = tuple(int(g) for g in given) + (0,) * (3 - len(given))
    pre = tuple(m.group(4).split(".")) if m.group(4) else None
    return numbers, len(given), pre


def _pre_key(pre):
    # semver 2.0.0 section 11: a release sorts after its pre-releases; numeric identifiers sort numerically and
    # before alphanumeric ones; more identifiers with an equal start sort after fewer
    if pre is None:
        return (1,)
    return (0, tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre))


def version_key(parsed) -> tuple:
    return parsed[0], _pre_key(parsed[2])


CONDITION_RE = re.compile(r"^\s*(~>|>=|<=|!=|=|>|<)?\s*(\S+)\s*\Z")


def satisfies(version: str, constraint: str):
    """Whether a version meets a version constraint string, None when either cannot be read. The operators are
    those of https://developer.hashicorp.com/terraform/language/expressions/version-constraints (read 2026-11-27):
    "=" or none is an exact match, "!=", the four comparisons, and "~>", which "Allows only the right-most version
    component to increment"; and "Terraform does not match pre-release versions on `>`, `>=`, `<`, `<=`, or `~>`
    operators". The exact bounds are those of the parser Terraform uses for provider constraints
    (internal/getproviders/providerreqs/version.go: "constraints.ParseRubyStyleMulti(str)", from
    apparentlymart/go-versions, read 2026-11-27): constraints/ruby_style.go makes "~>" patch-only with three
    components and minor-only otherwise, and versions/parse.go bounds minor-only at the next major ("upper.Major.Num++")
    and patch-only at the next minor ("upper.Minor.Num++"), both from AtLeast(the operand), so "~> 1" is >= 1.0.0,
    < 2.0.0. A pre-release operand is a bound like any other (AtLeast(1.0.0-beta) holds 1.2.0); a pre-release
    version is matched by = alone."""
    have = parse_version(version)
    if have is None or not isinstance(constraint, str) or not constraint.strip():
        return None
    key = version_key(have)
    for condition in constraint.split(","):
        m = CONDITION_RE.match(condition)
        want = parse_version(m.group(2)) if m else None
        if want is None:
            return None
        op = m.group(1) or "="
        if op in ("=", "!="):
            equal = key == version_key(want)
            if equal != (op == "="):
                return False
            continue
        if have[2] is not None:
            return False  # a pre-release version is matched by = alone
        lower = version_key(want)
        if op == "~>":
            # at least the operand, below the next major (one or two components) or the next minor (three)
            kept = 2 if want[1] >= 3 else 1
            if key < lower or have[0][:kept] != want[0][:kept]:
                return False
            continue
        compare = (key > lower) - (key < lower)
        if not {">": compare > 0, ">=": compare >= 0, "<": compare < 0, "<=": compare <= 0}[op]:
            return False
    return True


EXACT_RE = re.compile(r"^\s*=?\s*([^\s,=<>!~]+)\s*\Z")


def exact_version(constraint) -> bool:
    """Whether a module version constraint selects one release: one condition, = or no operator."""
    m = EXACT_RE.match(constraint) if isinstance(constraint, str) else None
    return bool(m) and parse_version(m.group(1)) is not None


# ---------------------------------------------------------------- module sources
# https://developer.hashicorp.com/terraform/language/block/module (read 2026-11-27): "You must specify a literal
# string for the `source` value"; local paths use "the `./` or `../` prefix"; the registry form is
# "<NAMESPACE>/<NAME>/<PROVIDER>", with a hostname before it for another registry; git uses "the `git::` prefix
# followed by any valid Git URL" or an scp-like URL, GitHub sources `github.com/...` and BitBucket ones
# `bitbucket.org`; "Use the `hg::` prefix followed by a valid Mercurial URL"; ref "Specifies a branch name, full or
# short SHA-1 hash, or tag name to clone"; "Use the `s3::` prefix followed by an S3 bucket object URL" and "the
# `gcs::` prefix followed by a GCS bucket object URL"; an HTTP URL may redirect through X-Terraform-Get; "Add `//` to
# the source path to indicate that the rest of the path after that point is a sub-directory within the package".
# The registry address grammar is terraform-registry-address's ParseModuleSource (read 2026-11-27): three or four
# slash-separated parts, a four-part address's first part a hostname, "github.com" and "bitbucket.org" refused as
# registry hosts, namespace and name ^[0-9A-Za-z](?:[0-9A-Za-z-_]{0,62}[0-9A-Za-z])?$, the target system
# ^[0-9a-z]{1,64}$, no query string. Terraform tries a local path first, then a registry address, then go-getter.
LOCAL_PREFIXES = ("./", "../", ".\\", "..\\")
REGISTRY_NAME_RE = re.compile(r"^[0-9A-Za-z](?:[0-9A-Za-z_-]{0,62}[0-9A-Za-z])?\Z")
REGISTRY_SYSTEM_RE = re.compile(r"^[0-9a-z]{1,64}\Z")
FORCED_RE = re.compile(r"^([A-Za-z0-9]+)::(.+)\Z")
SCP_RE = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:")
COMMIT_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")  # a full SHA-1 or SHA-256 object name
PLAIN_SOURCE_RE = re.compile(r"^[\x21-\x7e]{1,2048}\Z")  # printable ASCII, no space: anything else is not judged
# An absolute filesystem path in another platform's form (a drive letter, a UNC share): go-getter's file detector
# takes it on that platform, and on any platform it names nothing inside the repository.
WINDOWS_ABSOLUTE_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


def split_subdir(source: str) -> tuple:
    """(package, sub-directory) at the first // that is not a URL scheme's."""
    start = source.find("://")
    start = start + 3 if start >= 0 else 0
    at = source.find("//", start)
    if at < 0:
        return source, ""
    return source[:at], source[at + 2:]


def registry_source(source: str) -> bool:
    package, subdir = split_subdir(source)
    if subdir.startswith("../") or "?" in source:
        return False
    parts = package.split("/")
    if len(parts) == 4:
        host = parts[0].lower()
        if not HOST_RE.match(host) or host in ("github.com", "bitbucket.org"):
            return False
        parts = parts[1:]
    return len(parts) == 3 and bool(REGISTRY_NAME_RE.match(parts[0])) and bool(REGISTRY_NAME_RE.match(parts[1])) \
        and bool(REGISTRY_SYSTEM_RE.match(parts[2]))


def go_unescape(text: str):
    """Go's url.QueryUnescape: "+" is a space and %XX a byte; None where Go returns an error (a % not followed by two
    hex digits, or bytes that are not UTF-8, which Go keeps but no ref or rev of the grammars below matches)."""
    out = bytearray()
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "%":
            pair = text[i + 1:i + 3]
            if len(pair) != 2 or not all(c in HEX for c in pair):
                return None
            out.append(int(pair, 16))
            i += 3
            continue
        out += b" " if ch == "+" else ch.encode("utf-8", "surrogatepass")
        i += 1
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return None


def go_query(source: str) -> dict:
    """{decoded key: [decoded values]} of a source's query as go-getter reads it: url.Parse takes the text after the
    first ? up to a #, and url.Values (url.ParseQuery) splits it at &, skips a pair holding a ; ("invalid semicolon
    separator in query", since Go 1.17), an empty pair and a pair whose key or value does not unescape, then
    percent-decodes keys and values; get_git.go then takes q.Get("ref") and q.Get("depth"), get_hg.go q.Get("rev")
    (github.com/hashicorp/go-getter, read 2026-11-30), Get being the first value. So `?r%65f=main&ref=<hash>` checks
    out main: a decoded key is what counts, never the raw text."""
    _head, sep, rest = source.partition("?")
    values: dict = {}
    if not sep:
        return values
    for pair in rest.partition("#")[0].split("&"):
        if not pair or ";" in pair:
            continue
        key, _eq, value = pair.partition("=")
        key, value = go_unescape(key), go_unescape(value)
        if key is None or value is None:
            continue
        values.setdefault(key, []).append(value)
    return values


HG_NODE_RE = re.compile(r"^[0-9a-f]{40}\Z")  # a full Mercurial changeset id


def source_kind(source: str) -> str:
    """local, registry, git, hg, s3, gcs, http, https, file, or unknown, as Terraform tries them. A filesystem path
    is classified before any character restriction: what a path holds (a space, a non-ASCII letter, a control
    character) does not change that Terraform reads it from disk, so a local path is always judged for containment
    and an absolute one is always outside the repository. The restriction to printable ASCII applies to the other
    forms only, and what fails it is unknown (not judged), never presumed remote."""
    if not isinstance(source, str) or not source:
        return "unknown"
    if source.startswith(LOCAL_PREFIXES):
        return "local"
    if source.startswith("/") or WINDOWS_ABSOLUTE_RE.match(source) or source[:6].lower() == "file::" or \
            source[:7].lower() == "file://":
        return "file"
    if not PLAIN_SOURCE_RE.match(source):
        return "unknown"
    if registry_source(source):
        return "registry"
    forced = FORCED_RE.match(source)
    if forced:
        getter, rest = forced.group(1).lower(), forced.group(2)
        if getter in ("git", "hg", "s3", "gcs"):
            return getter
        if getter in ("http", "https"):
            return "http" if rest.lower().startswith("http://") else "https"
        return "unknown"
    lower = source.lower()
    if lower.startswith(("github.com/", "bitbucket.org/")) or SCP_RE.match(source) or lower.startswith("ssh://"):
        return "git"
    host = lower.split("://", 1)[-1].split("/", 1)[0]
    if host.endswith(".amazonaws.com"):
        return "s3"
    if host == "www.googleapis.com" and "/storage/" in lower:
        return "gcs"
    if lower.startswith("https://"):
        return "https"
    if lower.startswith("http://"):
        return "http"
    return "unknown"


# ---------------------------------------------------------------- the findings
def finding(rule: str, node: dict, **fields) -> dict:
    cls = fields.pop("cls", None) or RULES[rule][0]
    return dict(node, rule=rule, **{"class": cls}, **fields)


def call_subject(call: dict) -> str:
    """How a report names a module call: module.<name>, or a test file's run.<name> module."""
    return call.get("subject") or f"module.{shown_name(call['name'])}"


def module_call_findings(call: dict, directory: str, problems: Problems, children: list) -> list:
    """The findings of one module call; a local source's directory is added to `children` to be read."""
    source, version, name = call["source"], call["version"], call["name"]
    subject = call_subject(call)
    base = {"file": call["file"], "line": call["line"], "subject": subject, "scope": "module call",
            "coordinate": f"terraform:module:{shown_source(source)}",
            "version": f"version {shown_constraint(version)}" if version else "no version"}
    key = ("module", name, source, version)
    kind = source_kind(source)
    if kind == "local":
        target = posixpath.normpath(posixpath.join(directory, source.replace("\\", "/")))
        if target == ".." or target.startswith("../"):
            return [finding("IAC-DEP-07", base, key=key, remedy=(
                "move the module into the repository, or call it from a registry with an exact version or from git "
                "at a full commit hash, so the code it runs is reviewed"))]
        target = "" if target == "." else target
        children.append((target, call))
        return []
    if kind == "registry":
        if version and exact_version(version):
            return []
        return [finding("IAC-DEP-04", base, key=key, remedy=(
            'set version = "<one exact release>" on the module call (a range or none takes whatever the registry '
            "publishes next)"))]
    if kind == "git":
        query = go_query(source)
        if "depth" in query:
            # "When the `source` argument includes the `depth` parameter, Terraform passes the `ref` argument to the
            # `--branch` option" and "You cannot use raw commit IDs" (developer.hashicorp.com/terraform/language/
            # block/module, read 2026-11-30): with depth, ref names a branch or tag whatever it looks like
            return [finding("IAC-DEP-05", base, key=key, remedy=(
                "drop depth from the source and pin ?ref=<full commit hash>: with depth, Terraform passes ref to git "
                "clone --branch, so it names a branch or tag (one named like a hash included), which can move"))]
        refs = query.get("ref", [])
        if len(refs) == 1 and COMMIT_RE.match(refs[0]):
            return []
        return [finding("IAC-DEP-05", base, key=key, remedy=(
            "add ?ref=<full commit hash> to the source, once (a branch, a tag or a short hash names a commit that can "
            "change)"))]
    if kind == "hg":
        revs = go_query(source).get("rev", [])  # go-getter's Mercurial getter reads rev, never ref
        if len(revs) == 1 and HG_NODE_RE.match(revs[0]):
            return []
        return [finding("IAC-DEP-05", base, key=key, remedy=(
            "add ?rev=<full changeset id> to the source, once (Terraform's Mercurial getter reads rev: a ref, a "
            "branch, a tag or a short id leaves the revision it clones free to change)"))]
    if kind in ("s3", "gcs", "https", "http"):
        plain = kind == "http"
        return [finding("IAC-DEP-06", base, key=key, cls="Blocker" if plain else None, remedy=(
            ("never fetch module code over plain http, which anyone on the path can change; " if plain else "") +
            "publish the module to a registry and pin an exact version, or call it from git at a full commit hash: an "
            "archive by URL or from a bucket has no content pin"))]
    if kind == "file":
        return [finding("IAC-DEP-07", base, key=key, remedy=(
            "move the module into the repository and call it with a ./ or ../ path, so the code it runs is "
            "reviewed"))]
    problems.add("module source not recognised",
                 f"{osv.safe_path(call['file'])} calls {subject} from a source this audit does not recognise: use a "
                 "local path, a registry address with an exact version or a git source at a full commit hash, then "
                 "run the audit again", f"{osv.safe_path(call['file'])}: {subject}: source not recognised")
    return []


def implied_finding(local: str, node: dict, scope: str) -> dict:
    return finding("IAC-DEP-08", dict(node, subject=f"provider {shown_name(local)}", scope=scope,
                                      coordinate=f"terraform:provider:{shown_address(normalise_address(local))}",
                                      version="implied source"),
                   key=("implied", local, scope), remedy=(
                       f'add source = "<namespace>/{shown_name(local)}" for {shown_name(local)} in required_providers '
                       f'("hashicorp/{shown_name(local)}" when the HashiCorp provider is meant): without it Terraform '
                       "installs registry.terraform.io/hashicorp/<name>"))


CREDENTIAL_REMEDY = ("remove the literal from the provider block and let the provider take its credentials from the "
                     "default chain (the environment, a named profile, IAM Identity Center, an instance or task role) "
                     "or assume_role into the deploy role; the value stays in the repository history, so treat it as "
                     "exposed: deactivate and replace the access key it belongs to")
ACCESS_KEY_REMEDY = ("remove the literal from the provider block: an access key id is not the secret, but it names a "
                     "long-term key, whose secret must then be somewhere; take credentials from the default chain "
                     "(the environment, a named profile, IAM Identity Center, a role) or assume_role, and check that "
                     "the secret key is committed nowhere")


def credential_findings(decls: dict) -> list:
    """The IAC-DEP-09 findings of one module: every literal credential argument of a provider block whose provider,
    resolved through the module's required_providers (else the implied hashicorp address), is one of
    CREDENTIAL_ARGUMENTS. The entry names the argument, its file and line, never the value."""
    sources = {r["local"]: (r["source"] if r["source"] is not None else r["local"]) for r in decls["required"]}
    found = []
    for cred in decls["credentials"]:
        address = normalise_address(sources.get(cred["local"], cred["local"]))
        classes = CREDENTIAL_ARGUMENTS.get(address.rsplit("/", 1)[1]) if address else None
        if not classes or cred["argument"] not in classes:
            continue  # another provider's argument of that name, or a source not read (reported where it is read)
        local, alias, argument = cred["local"], cred["alias"], cred["argument"]
        name = shown_name(local) + (f".{shown_name(alias)}" if alias else "")
        # key: what the occurrence id digests, so never the value; match: what attribution compares, so a literal
        # the change replaced by another is introduced, not pre-existing
        key = ("credential", local, alias, argument, cred["file"])
        found.append(finding("IAC-DEP-09", {
            "file": cred["file"], "line": cred["line"], "subject": f"provider {name} argument {argument}",
            "scope": "provider configuration", "coordinate": f"terraform:provider:{shown_address(address)}",
            "version": "static credential"}, cls=classes[argument], key=key, match=key + (cred["digest"],),
            remedy=ACCESS_KEY_REMEDY if argument == "access_key" else CREDENTIAL_REMEDY))
    return found


# ---------------------------------------------------------------- one module directory
def read_text(source, rel: str, budget: Budget, problems: Problems, what: str):
    budget.check_time()
    data, reason = source.read(rel)
    if data is None:
        problems.add("file not read", f"{osv.safe_path(rel)} {reason}: replace it with a regular file inside the "
                                      "repository, then run the audit again",
                     f"{osv.safe_path(rel)}: {what} not read ({reason})")
        return None
    budget.charge(rel, len(data))
    if len(data) > MAX_FILE_BYTES:
        problems.add("file over a limit", f"{osv.safe_path(rel)} is over {osv.mib(MAX_FILE_BYTES)}: split it, then "
                                          "run the audit again",
                     f"{osv.safe_path(rel)}: {what} not read (over {osv.mib(MAX_FILE_BYTES)})")
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        problems.add("file not read", f"{osv.safe_path(rel)} is not UTF-8: save it as UTF-8, then run the audit "
                                      "again", f"{osv.safe_path(rel)}: {what} not read (not UTF-8)")
        return None


def not_read(problems: Problems, rel: str, exc, what: str = "declarations") -> None:
    """The problem of a file whose declarations (or lock entries) are not read; every why is a fixed phrase."""
    why = f"{exc.why}, at line {exc.line}" if exc.line else exc.why
    category = getattr(exc, "category", "declarations not read")
    if what == "lock" and category == "declarations not read":
        category = "lock file not read"
    if what == "lock":
        remedy = (f"{osv.safe_path(rel)} is not read ({why}): regenerate it with `terraform providers lock`, which "
                  "downloads the providers to record their checksums, then run the audit again")
    elif category == "file over a limit":
        remedy = f"{osv.safe_path(rel)} is not read ({why}): split it into smaller files, then run the audit again"
    else:
        remedy = (f"{osv.safe_path(rel)} is not read ({why}): write the provider and module declarations as literal "
                  "strings (no variable, function or template), one declaration each, then run the audit again")
    problems.add(category, remedy,
                 f"{osv.safe_path(rel)}: {'lock file' if what == 'lock' else 'declarations'} not read ({why})")


def merge(files: list, budget: Budget | None = None) -> dict:
    """The declarations of one module from its files' (rel, declarations), override files applied last in lexical
    order (https://developer.hashicorp.com/terraform/language/files/override, read 2026-11-27: Terraform "processes
    each one in turn (in lexicographical order)"; an override's arguments replace the original's, and for
    required_providers "an override block [can] adjust the constraint for a single provider without affecting the
    constraints for other providers"). Unread on what Terraform itself refuses: two module calls, provider
    configurations or required_providers entries of one name, more than one required_providers block, an override
    of a block the module does not have. Linear in the declarations (each override finds its original through an
    index), and the budget's deadline is checked before each override file."""
    primary = [(rel, d) for rel, d in files if not is_override(rel.split("/")[-1])]
    overrides = sorted(((rel, d) for rel, d in files if is_override(rel.split("/")[-1])), key=lambda x: x[0])
    out = new_decls()
    for rel, decls in primary:
        out["root"] = out["root"] or decls["root"]
        out["resources"] = out["resources"] or decls["resources"]
        out["required_blocks"] += decls["required_blocks"]
        out["required"] += decls["required"]
        out["providers"] += decls["providers"]
        out["modules"] += decls["modules"]
        out["credentials"] += decls["credentials"]
    if out["required_blocks"] > 1:
        raise Unread("more than one required_providers block in one module", 0)
    unique([(r["local"], r["line"]) for r in out["required"]], "provider in required_providers")
    unique([((p["local"], p["alias"]), p["line"]) for p in out["providers"]], "provider configuration")
    unique([(m["name"], m["line"]) for m in out["modules"]], "module call")
    required = {r["local"]: r for r in out["required"]}  # insertion order kept: the report's order
    index = {"providers": {(p["local"], p["alias"]): p for p in out["providers"]},
             "modules": {m["name"]: m for m in out["modules"]}}
    for rel, decls in overrides:
        if budget is not None:
            budget.check_time()
        out["root"] = out["root"] or decls["root"]
        out["resources"] = out["resources"] or decls["resources"]
        # not merged: a literal an override replaces is still committed, so every file's literals are findings
        out["credentials"] += decls["credentials"]
        for r in decls["required"]:
            required[r["local"]] = r
        for kind, name_of in (("providers", lambda p: (p["local"], p["alias"])), ("modules", lambda m: m["name"])):
            for item in decls[kind]:
                original = index[kind].get(name_of(item))
                if original is None:
                    raise Unread(f"an override of a {kind[:-1]} the module does not declare", item["line"])
                for key in item["set"]:
                    original[key] = item[key]
                original["file"], original["line"] = item["file"], item["line"]
    out["required"] = list(required.values())
    for call in out["modules"]:
        if not call["source"]:
            raise Unread("a module block without a source", call["line"])
    return out


def read_module(source, directory: str, files: list, budget: Budget, problems: Problems) -> tuple:
    """(module record, its declarations or None, the local children it calls) of one module directory."""
    label = directory or "."
    # calls_known: every module call of the directory was read, so root_identity can rely on what it calls
    module = {"id": label, "nodes": [], "complete": True, "declarations": 0, "calls_known": False}
    parsed, broken = [], False
    for rel in files:
        text = read_text(source, rel, budget, problems, "Terraform file")
        if text is None:
            broken = True
            continue
        try:
            parsed.append((rel, file_declarations(rel, text, budget)))
        except (SyntaxProblem, Unread) as exc:
            not_read(problems, rel, exc)
            broken = True
    try:
        decls = merge(parsed, budget)
    except Unread as exc:
        not_read(problems, files[0] if len(files) == 1 else f"{label}/", exc)
        module["complete"] = False
        return module, None, []
    if broken:
        module["complete"] = False
    children: list = []
    overflow = False
    for req in decls["required"]:
        if not budget.take_declaration():
            overflow = True
            break
        module["declarations"] += 1
        node = {"file": req["file"], "line": req["line"]}
        if req["source"] is None:
            if req["local"] != BUILTIN_PROVIDER:
                module["nodes"].append(implied_finding(req["local"], node, "provider requirement"))
        elif normalise_address(req["source"]) is None:
            exc = Unread(f"the source of provider {shown_name(req['local'])}, which is not a provider address",
                         req["line"])
            not_read(problems, req["file"], exc)
            module["complete"] = False
    implied = {r["local"] for r in decls["required"]} | {BUILTIN_PROVIDER}
    for config in decls["providers"]:
        if config["local"] not in implied:  # one entry per local name, whatever its aliases
            implied.add(config["local"])
            module["nodes"].append(implied_finding(config["local"], {"file": config["file"], "line": config["line"]},
                                                   "provider configuration"))
    module["nodes"] += credential_findings(decls)
    for call in decls["modules"]:
        if not budget.take_declaration():
            overflow = True
            break
        module["declarations"] += 1
        module["nodes"] += module_call_findings(call, directory, problems, children)
    if overflow:
        problems.add("too many declarations", f"more than {MAX_DECLARATIONS} provider requirements and module calls: "
                                              "audit a smaller project directory with --project-dir",
                     f"{osv.safe_path(label)}: declarations past {MAX_DECLARATIONS} not read")
        module["complete"] = False
    module["calls_known"] = not (broken or overflow)
    return module, decls, children


def builtin(address: str) -> bool:
    """Whether an address is a provider built into Terraform (terraform.io/builtin/<name>), never locked."""
    return address.startswith("terraform.io/builtin/")


def provider_requirements(decls: dict) -> list:
    """(address, constraint or None, local name, file, line) of every provider a module requires: its
    required_providers entries, and its provider blocks that have no entry (the implied hashicorp address)."""
    found = []
    declared = set()
    for req in decls["required"]:
        declared.add(req["local"])
        if req["local"] == BUILTIN_PROVIDER and req["source"] is None:
            continue
        address = normalise_address(req["source"] if req["source"] is not None else req["local"])
        if address is not None and not builtin(address):
            found.append((address, req["version"], req["local"], req["file"], req["line"]))
    by_local = {}
    for req in decls["required"]:
        by_local[req["local"]] = normalise_address(req["source"] if req["source"] is not None else req["local"])
    for config in decls["providers"]:
        if config["local"] == BUILTIN_PROVIDER:
            continue
        address = by_local.get(config["local"]) if config["local"] in declared else normalise_address(config["local"])
        if address is not None and not builtin(address):
            found.append((address, config["version"], config["local"], config["file"], config["line"]))
    return found


def lock_needed(closure: list):
    """(file, line) the lock file is needed for, None when it is not: the first provider the root and the local
    modules it calls require, else their first resource, data source or ephemeral resource (its provider is
    installed and locked even though no block names it)."""
    for decls in closure:
        for _address, _constraint, _local, rel, line in provider_requirements(decls):
            return rel, line
    for decls in closure:
        if decls["resources"]:
            return decls["resources"]
    return None


def keep(root: dict, node: dict, budget) -> None:
    """Adds one entry to a module record while it fits the side's MAX_ENTRIES; past it the record is not whole."""
    if budget is None or budget.take_entry():
        root["nodes"].append(node)
    else:
        root["complete"] = False


def lock_findings(root: dict, lock_rel, lock, closure: list, problems: Problems, inferred: bool = False,
                  budget: Budget | None = None) -> None:
    """The lock-file findings of one root module, over the providers it and the local modules it calls require.
    `lock` is lock_entries' {address: (version, hashed)}. `inferred`: the directory is a root only because no
    module call names it (no provider, backend or cloud block, no lock file), which a reusable module published on
    its own also is: its missing lock file is then a Minor, which never fails the audit, so a module repository is
    not blocked; a root its own declarations establish keeps the Major."""
    needed = lock_needed(closure)
    if needed is None:
        return
    if lock_rel is None:
        lock_command = (f"run `terraform providers lock` in {osv.safe_path(root['id'])} (it downloads every provider "
                        "from its registry to record its checksums) and commit the .terraform.lock.hcl it writes")
        remedy = (f"if this directory is deployed as a root module, commit its lock file: {lock_command}; a reusable "
                  "module does not need one") if inferred else lock_command
        keep(root, finding("IAC-DEP-01", {
            "file": needed[0], "line": needed[1], "subject": "root module", "scope": "root module",
            "coordinate": f"terraform:lock:{osv.safe_path(posixpath.join(root['dir'], LOCK_FILE))}",
            "version": "missing"}, key=("lock",), cls="Minor" if inferred else None, remedy=remedy), budget)
        return
    seen = set()
    for address, constraint, local, rel, line in (r for decls in closure for r in provider_requirements(decls)):
        if budget is not None:
            budget.check_time()  # every root times every requirement of its closure: no read bounds this loop
        node = {"file": rel, "line": line, "subject": f"provider {shown_name(local)}", "scope": "provider requirement",
                "coordinate": f"terraform:provider:{shown_address(address)}"}
        if address not in lock:
            if address not in seen:
                seen.add(address)
                keep(root, finding("IAC-DEP-02", dict(node, version=(
                    f"version {shown_constraint(constraint)}" if constraint else "no version")), key=("absent", address),
                    remedy=(f"run `terraform providers lock` in {osv.safe_path(root['id'])} (it downloads the provider "
                            "from its registry to record its checksums) and commit the lock file")), budget)
            continue
        locked, hashed = lock[address]
        if not hashed and address not in seen:
            # IAC-DEP-02's class and id: a version pin with no checksum locks no content, which is what the rule's
            # missing entry fails to do too
            seen.add(address)
            keep(root, finding("IAC-DEP-02", dict(node, version="locked without checksums"),
                               key=("unhashed", address), remedy=(
                f"run `terraform providers lock` in {osv.safe_path(root['id'])} (it downloads the provider from its "
                "registry to record its h1: checksums) and commit the lock file: an entry with no checksum lets "
                "Terraform install whatever the registry serves for that version")), budget)
        if not constraint:
            continue
        met = satisfies(locked, constraint)
        if met is None:
            problems.add("version constraint not read",
                         f"{osv.safe_path(rel)} declares a constraint for provider {shown_name(local)} that this audit "
                         "cannot read: write it as comma-separated conditions such as \">= 5.0, < 6.0\", then run the "
                         "audit again", f"{osv.safe_path(rel)}: provider {shown_name(local)}: version constraint not "
                                        "compared with the lock file")
            root["complete"] = False
        elif not met:
            keep(root, finding("IAC-DEP-03", dict(node, version=f"locked {shown_constraint(locked)}"),
                               key=("outside", address, locked, constraint), remedy=(
                f"the configuration requires {shown_constraint(constraint)}: change the constraint, or run `terraform "
                f"init -upgrade` in {osv.safe_path(root['id'])} (it downloads a provider version that meets the "
                "constraints and records it) and commit the lock file")), budget)


# ---------------------------------------------------------------- the inventory of one side
def config_dirs(source) -> dict:
    """{directory: [configuration files]} of every directory of the side's files that holds one."""
    found: dict = {}
    for rel in sorted(source.paths):
        if is_config(rel):
            found.setdefault(posixpath.dirname(rel), []).append(rel)
    return found


def test_files(source, dirs: dict) -> tuple:
    """({configuration directory: [test and query files]}, [test and query files no configuration directory reads]):
    a test file belongs to the configuration directory that holds it or, in a `tests` directory, to the
    configuration directory above it (internal/configs/parser_file_matcher.go, read 2026-11-27: test files are read
    from the directory and from `path.Join(dir, opts.testDirectory)`), which is where `terraform test` and
    `terraform init` run; a query file belongs to the directory that holds it (its matcher reads no other)."""
    owned: dict = {}
    unowned = []
    for rel in sorted(p for p in source.paths if is_test(p) or is_query(p)):
        here = posixpath.dirname(rel)
        parent = posixpath.dirname(here) if posixpath.basename(here) == TEST_DIR and is_test(rel) else None
        owner = parent if parent is not None and parent in dirs else here if here in dirs else None
        if owner is None:
            unowned.append(rel)
        else:
            owned.setdefault(owner, []).append(rel)
    return owned, unowned


def root_identity(decls_of: dict, edges: dict, paths, unresolved) -> tuple:
    """(roots, uncertain) among the directories of decls_of (directory: declarations, None when not read). A root
    declares a provider configuration, a backend or a cloud block, or holds a lock file; or no directory of edges
    (directory: the directories its local module calls name) calls it, so it can only be run on its own: Terraform's
    default local backend and a provider configured from the environment declare nothing of the first kind. A root of
    that last kind is uncertain when a directory of `unresolved`, whose module calls were not all read, could call
    it. A directory whose declarations were not read is no root (it is partial already)."""
    called = {target for here, targets in edges.items() for target in targets if target != here}
    roots, uncertain = [], []
    for directory in sorted(decls_of):
        decls = decls_of[directory]
        if decls is None:
            continue
        lock_rel = posixpath.join(directory, LOCK_FILE) if directory else LOCK_FILE
        if decls["root"] or lock_rel in paths:
            roots.append(directory)
        elif directory not in called:
            roots.append(directory)
            if set(unresolved) - {directory}:
                uncertain.append(directory)
    return roots, uncertain


def cache_findings(source, project: str, records: dict, budget: Budget) -> None:
    """One IAC-DEP-10 entry per committed cache (cache_root) of a directory of the project directory, added to that
    directory's record (one is made for a directory that holds no configuration file). The cache's files are never
    read: what matters is that Terraform uses them, whatever they hold."""
    caches: dict = {}
    for rel in sorted(source.paths):
        found = cache_root(rel)
        if found is not None and in_project(found[0], project):
            caches.setdefault(found, rel)
    for (directory, name), first in sorted(caches.items()):
        record = records.setdefault(directory, {"id": directory or ".", "dir": directory, "nodes": [],
                                                "complete": True, "declarations": 0, "calls_known": True})
        where = posixpath.join(directory, name)
        keep(record, finding("IAC-DEP-10", {
            "file": first, "line": 0, "subject": f"committed {name}", "scope": "working directory",
            "coordinate": f"terraform:cache:{osv.safe_path(where)}", "version": "committed"}, key=("cache", name),
            remedy=(f"remove {osv.safe_path(where)} from the repository and ignore it (.gitignore): Terraform runs the "
                    "modules and providers it holds instead of the releases the configuration and lock file pin, and "
                    "a reviewer's or CI's terraform validate runs them too; until it is gone, run no Terraform command "
                    "in that directory")), budget)


def inventory(source, project: str, project_shown: str, budget: Budget | None = None) -> dict:
    """The Terraform inventory of one side (a working tree or a revision, through `source`), in the shape the other
    ecosystems give: modules (one per module directory, each with its findings as nodes and whether it was read
    whole), complete, notes, problem, and the selection text. NotRun when the project holds no configuration file,
    past the budget's file limits or past the deadline. Every configuration directory of the repository is read for
    its module calls, as root identity needs (a caller outside the project directory makes a module a child)."""
    budget = Budget() if budget is None else budget
    dirs = config_dirs(source)
    start = sorted(d for d in dirs if in_project(d, project))
    if not start:
        raise osv.NotRun("no Terraform file", f"no .tf or .tf.json file in {project_shown}: name the directory that "
                                              "holds the configuration with --project-dir")
    tests, unowned = test_files(source, dirs)
    problems = Problems()
    for rel in unowned:
        if not in_project(posixpath.dirname(rel), project):
            continue
        if is_test(rel):
            problems.add("test file not read", f"{osv.safe_path(rel)} is a Terraform test file with no configuration "
                                               "beside it or above its tests directory, so the audit cannot tell which "
                                               "configuration runs it: move it beside the configuration it tests, "
                                               "then run the audit again",
                         f"{osv.safe_path(rel)}: test file not read (no configuration directory runs it)")
        else:
            problems.add("query file not read", f"{osv.safe_path(rel)} is a Terraform query file in a directory with "
                                                "no configuration file, so the audit did not read its provider blocks: "
                                                "move it beside the configuration it queries, then run the audit again",
                         f"{osv.safe_path(rel)}: query file not read (no configuration beside it)")
    records, decls_of, edges = {}, {}, {}
    queue = list(start)
    while queue:
        directory = queue.pop(0)
        if directory in records:
            continue
        module, decls, children = read_module(source, directory, dirs[directory] + tests.get(directory, []), budget,
                                              problems)
        module["dir"] = directory
        records[directory] = module
        decls_of[directory] = decls
        edges[directory] = []
        for target, call in children:
            if target in dirs:
                edges[directory].append(target)
                queue.append(target)
                continue
            subject = call_subject(call)
            why = "is a link or a file, not a directory" if target in source.paths else \
                "holds no .tf or .tf.json file the audit can read"
            problems.add("local module not read", f"{osv.safe_path(call['file'])} calls {subject} from "
                                                  f"{osv.safe_path(target or '.')}, which {why}: commit the module's "
                                                  "files there, then run the audit again",
                         f"{osv.safe_path(call['file'])}: {subject}: local module not read ({why})")
            module["complete"] = False
    for directory in sorted(records):  # what each directory itself declares, within the side's MAX_ENTRIES
        module = records[directory]
        nodes, module["nodes"] = module["nodes"], []
        for node in nodes:
            keep(module, node, budget)
    # The callers outside what was read: their own problems are not this project's, only whether they call it.
    callers, unresolved = dict(decls_of), {d for d in records if not records[d]["calls_known"]}
    caller_edges = {d: list(targets) for d, targets in edges.items()}
    for directory in sorted(d for d in dirs if d not in records):
        module, decls, children = read_module(source, directory, dirs[directory] + tests.get(directory, []), budget,
                                              Problems())
        callers[directory] = decls
        caller_edges[directory] = [target for target, _call in children]
        if not module["calls_known"]:
            unresolved.add(directory)
    found, uncertain = root_identity(callers, caller_edges, source.paths, unresolved)
    roots = 0
    for directory in (d for d in found if d in records):
        root = records[directory]
        lock_rel = posixpath.join(directory, LOCK_FILE) if directory else LOCK_FILE
        has_lock = lock_rel in source.paths
        closure, seen, pending = [], set(), [directory]
        while pending:
            here = pending.pop(0)
            if here in seen:
                continue
            seen.add(here)
            if decls_of.get(here) is None:
                root["complete"] = False  # a module of the closure not read: its providers are unknown
            else:
                closure.append(decls_of[here])
            pending += edges.get(here, [])
        if directory in uncertain:
            if lock_needed(closure) is not None:
                problems.add("root module not established",
                             f"{osv.safe_path(root['id'])} is called by no module call the audit read, and a module "
                             "call it could not read may name it, so whether it is a root module that needs a lock "
                             "file is unknown: make the unread declarations literal, then run the audit again",
                             f"{osv.safe_path(root['id'])}: root module not established")
                root["complete"] = False
            continue
        roots += 1
        lock = None
        if has_lock:
            text = read_text(source, lock_rel, budget, problems, "lock file")
            if text is None:
                root["complete"] = False
                continue
            try:
                lock = lock_entries(text, budget)
            except (SyntaxProblem, Unread) as exc:
                not_read(problems, lock_rel, exc, what="lock")
                root["complete"] = False
                continue
        inferred = not has_lock and not (decls_of[directory] or {}).get("root")
        lock_findings(root, lock_rel if has_lock else None, lock or {}, closure, problems, inferred, budget)
    cache_findings(source, project, records, budget)
    if budget.entries_dropped:
        problems.add("too many entries", f"more than {MAX_ENTRIES} entries: audit a smaller project directory with "
                                         "--project-dir, or fix the declarations the listed entries name and run the "
                                         "audit again", f"entries past {MAX_ENTRIES} not listed")
    modules = [records[d] for d in sorted(records)]
    files = sum(len(dirs[d]) + len(tests.get(d, [])) for d in records)
    selection = (f"{plural(files, 'Terraform file')} in {plural(len(modules), 'module directory', 'module directories')}"
                 f" ({plural(roots, 'root module')}) read as data (no Terraform command runs)")
    return {"modules": modules, "complete": problems.first is None and all(m["complete"] for m in modules),
            "notes": problems.rendered(), "problem": problems.first or (
                None if all(m["complete"] for m in modules) else ("declarations not read", "see Could not be evaluated")),
            "unparsed": [], "tools": [], "selection": selection,
            "declarations": sum(m["declarations"] for m in modules)}


def plural(count: int, one: str, many: str = "") -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


def inputs(source, budget: Budget) -> dict:
    """{path: sha256} of every file of the side that can change the Terraform inventory (is_input), one that cannot
    be read recorded by what it is; each read charged to the budget."""
    found = {}
    for rel in sorted(p for p in source.paths if is_input(p)):
        budget.check_time()
        data, _reason = source.read(rel)
        if data is not None:
            budget.charge(rel, len(data))
        found[rel] = osv.sha256(data) if data is not None else "not a readable regular file"
    return found


# ---------------------------------------------------------------- attribution and the blocks
def compared(node: dict) -> tuple:
    """What attribution compares a finding by: its rule, its match when it has one (IAC-DEP-09: its key and the
    digest of the value) else its key, and its class. The class is in it because one key can carry two classes
    (IAC-DEP-01 is Minor for a root known only because nothing calls it, Major once a provider, backend or cloud
    block establishes it): a change that raises the class introduces the finding at its new class, never leaves it
    pre-existing at the old one. The occurrence id leaves the class out, so an acceptance stays stable."""
    return node["rule"], node.get("match", node["key"]), node["class"]


def base_occurrences(modules: list) -> dict:
    """{module: set of compared findings} of a base, a module not read whole mapped to None: its candidate findings
    are then attribution unknown, and the modules read whole still attribute theirs."""
    return {m["id"]: (None if not m["complete"] else {compared(n) for n in m["nodes"]}) for m in modules}


def attribution(module: dict, node: dict, base) -> str:
    """unknown with no base or a base module not read whole; introduced when the base lacks the module or that
    finding of it (a declaration the change added or changed); else pre_existing."""
    if base is None:
        return "unknown"
    if module["id"] not in base:
        return "introduced"
    known = base[module["id"]]
    if known is None:
        return "unknown"
    return "pre_existing" if compared(node) in known else "introduced"


def evaluate(modules: list, base, accept: list, deadline=None) -> dict:
    """The four blocks of the Terraform findings: an entry whose rule id or occurrence id the user accepted goes to
    accepted, every other to introduced, unknown or pre_existing. Returns the blocks, the declarations counted and
    the accepted ids it used."""
    wanted = {a.lower() for a in accept}
    used: set = set()
    blocks: dict = {key: [] for key, _title in osv.BLOCKS}
    budget = Budget(deadline)
    for module in modules:
        budget.check_time()
        for node in module["nodes"]:
            entry = occurrence(module, node)
            names = {entry["rule"].lower(), *(a.lower() for a in entry["advisories"][0]["aliases"])} & wanted
            used |= names
            blocks["accepted" if names else attribution(module, node, base)].append(entry)
    return {"blocks": blocks, "dependencies": sum(m.get("declarations", 0) for m in modules), "used": used}


# ---------------------------------------------------------------- the plan-time form
def readable_constraint(text: str) -> bool:
    """Whether a text is a version constraint this audit reads: comma-separated conditions, each an operator and a
    version (satisfies' grammar)."""
    if not CONSTRAINT_RE.match(text):
        return False
    for condition in text.split(","):
        m = CONDITION_RE.match(condition)
        if not m or parse_version(m.group(2)) is None:
            return False
    return True


def parse_check(text: str):
    """(kind, value, version or None) of a check argument terraform:provider:<address>[@<constraint>] or
    terraform:module:<source>[@<version>], None when it is not one. The version follows the last @ when what
    follows it is a version constraint (readable_constraint) and, for a module, that @ is not inside the source's
    authority (source_authority): there an @ ends user information, so "https://alice:TOKEN@1.2.3" is a source
    whose host is 1.2.3, never a source "https://alice:TOKEN" at version 1.2.3, whose truncated form would carry
    the token past shown_source. A provider address holds no @, so its last @ is always the version's."""
    if not isinstance(text, str) or not text.lower().startswith("terraform:"):
        return None
    kind, sep, rest = text[len("terraform:"):].partition(":")
    if not sep or kind not in ("provider", "module") or not rest:
        return None
    value, at, version = rest.rpartition("@")
    start, end = source_authority(rest)
    if not at or not value or not readable_constraint(version) or (kind == "module" and start <= len(value) < end):
        value, version = rest, None
    return kind, value, version


def source_authority(source: str) -> tuple:
    """(start, end) of the part of a module source an @ can end user information in, as shown_source reads it:
    after a forced getter's prefix, the URL authority (after ://, up to the next /), or with no scheme the first
    path segment (git's scp-like user@host:path)."""
    forced = re.match(r"[A-Za-z0-9]+::", source)
    start = forced.end() if forced else 0
    scheme = source.find("://", start)
    if scheme >= 0 and "/" not in source[start:scheme]:
        start = scheme + 3
    slash = source.find("/", start)
    return start, len(source) if slash < 0 else slash


def shown_check(text) -> str:
    """A check argument for a report line or a usage error, never as typed: a module source through shown_source
    (user information and query values withheld), a provider address as typed only when it is one, a version
    through its grammar, and an argument that is no check form replaced by its digest. The raw argument can carry
    a token (a source copied from a repository), which escaping alone does not hide."""
    parsed = parse_check(text)
    if parsed is None:
        return osv.withheld("check argument", text)
    kind, value, version = parsed
    if kind == "module":
        shown = shown_source(value)
    else:
        shown = value if normalise_address(value) is not None else osv.withheld("provider address", value)
    return f"terraform:{kind}:{shown}" + (f"@{shown_constraint(version)}" if version else "")


def check_findings(kind: str, value: str, version) -> list:
    """The rules a named provider or module breaks on its own (no repository: no lock file, no local path); None
    when it is not judged here."""
    if kind == "provider":
        if normalise_address(value) is None:
            return None
        if "/" not in value:
            return [implied_finding(value, {"file": "check", "line": 0}, "provider requirement")]
        return []
    if source_kind(value) == "local":
        return None
    problems = Problems()
    found = module_call_findings({"name": "check", "source": value, "version": version, "file": "check", "line": 0},
                                 "", problems, [])
    return None if problems.first else found


def check_line(text: str) -> tuple:
    """(whether it broke a rule, its line) for one check argument. Every path names the argument through
    shown_check, judged or not."""
    kind, value, version = parse_check(text)
    found = check_findings(kind, value, version)
    shown = shown_check(text)
    if found is None:
        return False, (f"{shown}: not judged here (a local path or an unrecognised form is judged by `audit` on the "
                       "repository)")
    if not found:
        return False, f"{shown}: no IAC-DEP rule broken ({COVERAGE})"
    rules = ", ".join(f"{n['rule']} {n['class']}: {RULES[n['rule']][1]}; remedy: {n['remedy']}" for n in found)
    return True, f"{shown}: {rules}"
