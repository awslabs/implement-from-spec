# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_acl.py: the Windows access-control decisions, made on security descriptors already read and parsed (by
_win32.security from the open handle). Pure logic, no operating-system call, so it is tested on every host.

A parsed descriptor is (owner SID string, DACL-protected flag, ACEs), the ACEs a list of Ace(type, flags, mask,
sid) in DACL order, sid None where the ACE type carries no plain SID; ACEs None means a null DACL (no DACL at all,
which grants everyone everything).

    private_problem(owner, protected, aces, me)   None when the object meets the private-state policy, else why
    trusted_problem(owner, aces, me)              None when the object meets the trusted-resource policy, else why
    parent_problem(owner, aces, me)               None when no other SID may replace an entry of the directory
    ancestor_problem(owner, aces, me)             None when no other SID may move a directory above a trusted
                                                  file's directory away, or replace an entry in it
    effective_mask(mask)                          an access mask with generic rights mapped to file rights

Private state (gate state, locks, review records, caches the plugin writes): owned by the current user; the DACL
is protected (no inherited ACEs); every allow ACE names the current user, and at least one grants full control.
SYSTEM and Administrators get no ACE: a policy choice, not a Windows requirement; an administrator can still take
ownership through privilege, as root can on POSIX. Deny ACEs are accepted (they only take rights away).

Trusted system resources (tool binaries, an interpreter under Program Files): owned by the current user, SYSTEM,
Administrators or TrustedInstaller, and no allow ACE that applies to the object grants a write-class right to any
other SID.

Two SIDs stand for the owner rather than for a principal of their own, so an ACE carrying one is judged as an ACE for
the object's owner: OWNER RIGHTS (S-1-3-4), "a group that represents the current owner of the object", and CREATOR
OWNER (S-1-3-0), "a placeholder in an inheritable access control entry (ACE). When the ACE is inherited, the system
replaces this SID with the SID for the object's creator" ([MS-DTYP] Well-Known SID Structures,
learn.microsoft.com/en-us/openspecs/windows_protocols/ms-dtyp/81d92bba-d22b-4a8c-908a-554ab29148ab, read 2026-12-03).
Python's os.mkdir with mode 0o700 on Windows, and so tempfile.mkdtemp, grants full control to SYSTEM, Administrators
and OWNER RIGHTS: such a directory owned by the current user is the user's own, while the same entries on a directory
owned by another user give that user its entries. Where an owner is not the current user or a trusted owner, these
entries count as that owner's. CREATOR GROUP and the server placeholders stay ordinary SIDs: the creator's primary
group can hold other users. Inherited entries are judged as explicit ones: an inherited entry grants the same access.

Directories above a trusted file's directory (ancestor_problem): the trusted owners as above, and no allow ACE that
applies to the directory grants another SID a right that moves the directory or an entry in it out of the way, so
that another could take its name: delete (the directory itself, then renamed elsewhere), delete child, write DAC
and write owner (either grants the others), ACCESS_SYSTEM_SECURITY and MAXIMUM_ALLOWED. Adding a file or a
subdirectory is not refused there: it creates a new name and replaces none on the way down (the default
descriptor of a volume root lets authenticated users create folders in it).

All four reject a null DACL and any ACE they cannot classify: object ACEs, callback ACEs, compound ACEs and unknown
types. Generic rights are mapped to the specific file rights before comparison (File Security and Access Rights,
learn.microsoft.com/en-us/windows/win32/fileio/file-security-and-access-rights, read 2026-12-02). Write-class
rights: write data (add file), append data (add subdirectory), write extended attributes, delete child, write
attributes, delete, write DAC and write owner (File Access Rights Constants,
learn.microsoft.com/en-us/windows/win32/fileio/file-access-rights-constants, read 2026-12-02), plus
ACCESS_SYSTEM_SECURITY and MAXIMUM_ALLOWED, which are refused because they cannot be bounded.
"""

import collections

Ace = collections.namedtuple("Ace", "type flags mask sid")

# ACE types (winnt.h). Only the two plain types are classified; everything else is refused.
ACCESS_ALLOWED_ACE_TYPE = 0x0
ACCESS_DENIED_ACE_TYPE = 0x1
PLAIN_TYPES = (ACCESS_ALLOWED_ACE_TYPE, ACCESS_DENIED_ACE_TYPE)
# ACE flags.
OBJECT_INHERIT_ACE = 0x01
CONTAINER_INHERIT_ACE = 0x02
INHERIT_ONLY_ACE = 0x08
INHERITED_ACE = 0x10

# Specific file and directory rights.
FILE_READ_DATA = 0x0001
FILE_WRITE_DATA = 0x0002        # FILE_ADD_FILE on a directory
FILE_APPEND_DATA = 0x0004       # FILE_ADD_SUBDIRECTORY on a directory
FILE_READ_EA = 0x0008
FILE_WRITE_EA = 0x0010
FILE_EXECUTE = 0x0020           # FILE_TRAVERSE on a directory
FILE_DELETE_CHILD = 0x0040
FILE_READ_ATTRIBUTES = 0x0080
FILE_WRITE_ATTRIBUTES = 0x0100
# Standard rights.
DELETE = 0x00010000
READ_CONTROL = 0x00020000
WRITE_DAC = 0x00040000
WRITE_OWNER = 0x00080000
SYNCHRONIZE = 0x00100000
STANDARD_RIGHTS_REQUIRED = 0x000F0000
FILE_ALL_ACCESS = STANDARD_RIGHTS_REQUIRED | SYNCHRONIZE | 0x1FF
# Rights that cannot be bounded to the object.
ACCESS_SYSTEM_SECURITY = 0x01000000
MAXIMUM_ALLOWED = 0x02000000
# Generic rights and their file mapping.
GENERIC_ALL = 0x10000000
GENERIC_EXECUTE = 0x20000000
GENERIC_WRITE = 0x40000000
GENERIC_READ = 0x80000000
FILE_GENERIC_READ = READ_CONTROL | FILE_READ_DATA | FILE_READ_ATTRIBUTES | FILE_READ_EA | SYNCHRONIZE
FILE_GENERIC_WRITE = READ_CONTROL | FILE_WRITE_DATA | FILE_WRITE_ATTRIBUTES | FILE_WRITE_EA | FILE_APPEND_DATA | \
    SYNCHRONIZE
FILE_GENERIC_EXECUTE = READ_CONTROL | FILE_READ_ATTRIBUTES | FILE_EXECUTE | SYNCHRONIZE
GENERIC_MAP = ((GENERIC_READ, FILE_GENERIC_READ), (GENERIC_WRITE, FILE_GENERIC_WRITE),
               (GENERIC_EXECUTE, FILE_GENERIC_EXECUTE), (GENERIC_ALL, FILE_ALL_ACCESS))
WRITE_CLASS = FILE_WRITE_DATA | FILE_APPEND_DATA | FILE_WRITE_EA | FILE_DELETE_CHILD | FILE_WRITE_ATTRIBUTES | \
    DELETE | WRITE_DAC | WRITE_OWNER | ACCESS_SYSTEM_SECURITY | MAXIMUM_ALLOWED
REPLACE_CLASS = FILE_DELETE_CHILD | WRITE_DAC | WRITE_OWNER | ACCESS_SYSTEM_SECURITY | MAXIMUM_ALLOWED
ANCESTOR_CLASS = REPLACE_CLASS | DELETE

# Well-known SIDs (learn.microsoft.com/en-us/windows/win32/secauthz/well-known-sids, read 2026-12-02).
SYSTEM = "S-1-5-18"
ADMINISTRATORS = "S-1-5-32-544"
TRUSTED_INSTALLER = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"
TRUSTED_OWNERS = frozenset({SYSTEM, ADMINISTRATORS, TRUSTED_INSTALLER})
CREATOR_OWNER = "S-1-3-0"
OWNER_RIGHTS = "S-1-3-4"
OWNER_PLACEHOLDERS = frozenset({CREATOR_OWNER, OWNER_RIGHTS})


def effective_mask(mask):
    """mask with every generic right replaced by the file rights it maps to."""
    out = mask
    for generic, specific in GENERIC_MAP:
        if mask & generic:
            out = (out & ~generic) | specific
    return out


def _principal(ace, owner):
    """The SID the ACE grants or denies to: the object's owner for OWNER RIGHTS and CREATOR OWNER (module
    docstring), else the ACE's own SID."""
    return owner if ace.sid in OWNER_PLACEHOLDERS else ace.sid


def _who(ace, owner):
    """How a refusal names the principal of the ACE."""
    return f"its owner {owner} (through {ace.sid})" if ace.sid in OWNER_PLACEHOLDERS else ace.sid


def _foreign(sid, me):
    """Whether sid is someone other than the current user and the trusted system owners (None, an unknown owner,
    counts as foreign)."""
    return sid != me and sid not in TRUSTED_OWNERS


def _applies(ace):
    """Whether the ACE applies to the object itself (an inherit-only ACE applies only to its children)."""
    return not ace.flags & INHERIT_ONLY_ACE


def _unclassifiable(aces):
    for ace in aces:
        if ace.type not in PLAIN_TYPES or not isinstance(ace.sid, str) or not ace.sid.startswith("S-"):
            return f"an access-control entry of type {ace.type:#x} that cannot be classified"
    return None


def private_problem(owner, protected, aces, me):
    """None when the descriptor meets the private-state policy (module docstring), else the reason it does not."""
    if aces is None:
        return "it has a null DACL, which grants everyone full access"
    why = _unclassifiable(aces)
    if why:
        return why
    if owner != me:
        return f"it is owned by {owner}, not by the current user"
    if not protected:
        return "its DACL is not protected, so it inherits access-control entries from its parent"
    allows = [ace for ace in aces if ace.type == ACCESS_ALLOWED_ACE_TYPE]
    for ace in allows:
        if _principal(ace, owner) != me:
            return f"an access-control entry allows {ace.sid} access"
    if not any(_applies(ace) and effective_mask(ace.mask) & FILE_ALL_ACCESS == FILE_ALL_ACCESS for ace in allows):
        return "no access-control entry gives the current user full control"
    return None


def _mask_class_problem(owner, aces, me, mask_class, null_dacl_message, unclassifiable_message,
                        foreign_owner_message, ace_message):
    """Shared skeleton of trusted_problem, parent_problem and ancestor_problem: null DACL, an ACE this module
    cannot classify, a foreign owner, then an ACE loop testing effective_mask(ace.mask) against mask_class
    (WRITE_CLASS, REPLACE_CLASS or ANCESTOR_CLASS). The three callers differ only in which mask_class they test
    and in their wording: each supplies its own null_dacl_message (str), unclassifiable_message(why) and
    foreign_owner_message(owner) (callables building the "its directory"/"it" phrasing the caller already uses),
    and ace_message(ace, owner) for the ACE-loop line. The owner-branch wording is deliberately not shared between
    trusted_problem (names the trusted owners) and parent_problem/ancestor_problem (name what the owner can still
    do) — each caller keeps the exact string it had before this helper existed."""
    if aces is None:
        return null_dacl_message
    why = _unclassifiable(aces)
    if why:
        return unclassifiable_message(why)
    if _foreign(owner, me):
        return foreign_owner_message(owner)
    for ace in aces:
        if ace.type == ACCESS_ALLOWED_ACE_TYPE and _applies(ace) and _foreign(_principal(ace, owner), me) and \
                effective_mask(ace.mask) & mask_class:
            return ace_message(ace, owner)
    return None


def trusted_problem(owner, aces, me):
    """None when the descriptor meets the trusted-resource policy (module docstring), else the reason it does not."""
    return _mask_class_problem(
        owner, aces, me, WRITE_CLASS,
        "it has a null DACL, which grants everyone full access",
        lambda why: why,
        lambda owner: f"it is owned by {owner}, neither the current user nor SYSTEM, Administrators or "
                      "TrustedInstaller",
        lambda ace, owner: f"an access-control entry lets {_who(ace, owner)} change or replace it")


def parent_problem(owner, aces, me):
    """None when no SID other than the current user, SYSTEM, Administrators and TrustedInstaller holds a right on
    the directory that lets it replace an entry (delete child, write DAC, write owner): a private object in a
    directory someone else can empty is not private. owner is the directory's owner, whom OWNER RIGHTS and CREATOR
    OWNER entries stand for."""
    # An owner holds WRITE_DAC implicitly (unless an OWNER RIGHTS entry narrows it), so it can grant itself the
    # right to empty the directory whatever the entries say now.
    return _mask_class_problem(
        owner, aces, me, REPLACE_CLASS,
        "its directory has a null DACL, which grants everyone full access",
        lambda why: "its directory has " + why,
        lambda owner: f"its directory is owned by {owner}, who can change its access-control entries",
        lambda ace, owner: f"its directory lets {_who(ace, owner)} delete or replace its entries")


def ancestor_problem(owner, aces, me):
    """None when the descriptor of a directory above a trusted file's directory meets the ancestor policy (module
    docstring), else the reason it does not."""
    return _mask_class_problem(
        owner, aces, me, ANCESTOR_CLASS,
        "it has a null DACL, which grants everyone full access",
        lambda why: "it has " + why,
        lambda owner: f"it is owned by {owner}, who can change its access-control entries",
        lambda ace, owner: f"an access-control entry lets {_who(ace, owner)} move it or an entry in it out of the "
                            "way")
