# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_win32.py: every ctypes binding of the platform layer, and nothing else does Win32 calls.

Owner: the implement-from-spec plugin; this file lives in the plugin's core/platform/ directory. Standard library
only. The module imports on every host: the structures are defined with fixed-width types (DWORD is c_uint32 here,
not ctypes.wintypes.DWORD, which is c_ulong and eight bytes wide on 64-bit macOS and Linux), so their layout is the
Windows x64 layout everywhere and the contract tests check sizes and offsets on macOS and Linux. The DLLs are
loaded, and every function's argtypes and restype declared, on the first call (_api), which happens only on Windows.

Every function that receives a buffer from Windows frees it before returning (LocalFree for GetSecurityInfo, the
SID string and ConvertStringSecurityDescriptorToSecurityDescriptorW; CoTaskMemFree for SHGetKnownFolderPath), and
every handle opened here is closed by the caller through close() or a context it returns. A failed call raises
OSError with the Win32 error code (ctypes.WinError), which the callers turn into a refusal (fail closed).

Struct layouts and constants were checked against Microsoft Learn (read 2026-12-02): FILE_RENAME_INFO
(api/winbase/ns-winbase-file_rename_info), FILE_INFO_BY_HANDLE_CLASS (api/minwinbase/ne-minwinbase-
file_info_by_handle_class), JOBOBJECT_BASIC_LIMIT_INFORMATION (api/winnt/ns-winnt-jobobject_basic_limit_information),
JOBOBJECT_BASIC_ACCOUNTING_INFORMATION (api/winnt/ns-winnt-jobobject_basic_accounting_information, read 2026-12-07),
JOBOBJECT_BASIC_PROCESS_ID_LIST (api/winnt/ns-winnt-jobobject_basic_process_id_list, read 2026-12-08), IsProcessInJob
(api/jobapi/nf-jobapi-isprocessinjob, read 2026-12-08),
File Access Rights Constants (fileio/file-access-rights-constants).

    current_user_sid()                  the SID string of the process token's user
    private_security(sid, directory, deny_execute=False)
                                        context: a SECURITY_ATTRIBUTES pointer whose descriptor is the private
                                        policy (owner sid, protected DACL, one ACE: full control for sid,
                                        inherited by children for a directory; deny_execute adds a deny entry for
                                        execute), handle not inheritable
    read_only_sddl(sid, directory)      the descriptor of a read-only tree (read, and traverse for a directory)
    set_dacl(handle, sddl)              SetSecurityInfo: the DACL of sddl, protected, on the open object
    create_file(path, access, share, disposition, flags, security=None) -> handle
    create_directory(path, security)
    close(handle)
    attribute_tag(handle)               (file attributes, reparse tag)
    file_identity(handle)               (volume serial, 64-bit file index, number of links, attributes)
    case_sensitive(handle)              whether a directory has per-directory case sensitivity enabled
    final_path(handle)                  GetFinalPathNameByHandleW, normalised, DOS volume name
    security(handle)                    (owner SID, DACL protected, [Ace] or None for a null DACL)
    rename(handle, target, replace)     SetFileInformationByHandle(FileRenameInfo) to the full path target,
                                        RootDirectory NULL; rename_info(target, replace) builds the buffer
    delete_on_close(handle)             SetFileInformationByHandle(FileDispositionInfo)
    flush(handle)                       FlushFileBuffers
    known_folder(guid)                  SHGetKnownFolderPath (no environment variable is read)
    system_directory(), windows_directory(), native_architecture()
    Job(limits)                         a job object: assign(pid), terminate() (raises when TerminateJobObject
                                        fails), active_processes(), process_ids(), terminate_member(pid) (ends a
                                        listed process only after IsProcessInJob confirms it on the same handle),
                                        close(); kill on close, no breakaway
    resume_process(pid)                 resume every thread of a process created suspended (Toolhelp snapshot)
    terminate_process(pid) -> bool      TerminateProcess; whether the process was opened and the call succeeded
"""

import contextlib
import ctypes
import os

from ._acl import Ace

# Fixed-width Win32 types (see the module docstring).
BYTE = ctypes.c_ubyte
WORD = ctypes.c_uint16
DWORD = ctypes.c_uint32
LONG = ctypes.c_int32
BOOL = ctypes.c_int32
BOOLEAN = ctypes.c_ubyte
HANDLE = ctypes.c_void_p
LPVOID = ctypes.c_void_p
SIZE_T = ctypes.c_size_t
ULONG_PTR = ctypes.c_size_t
LARGE_INTEGER = ctypes.c_int64
ULONGLONG = ctypes.c_uint64
LPWSTR = ctypes.c_wchar_p

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

# CreateFileW
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
DELETE = 0x00010000
READ_CONTROL = 0x00020000
WRITE_DAC = 0x00040000
SYNCHRONIZE = 0x00100000
FILE_EXECUTE = 0x0020  # FILE_TRAVERSE on a directory
FILE_READ_ATTRIBUTES = 0x0080
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
CREATE_NEW = 1
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
FILE_ATTRIBUTE_DIRECTORY = 0x10
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
# FILE_INFO_BY_HANDLE_CLASS (an enum counted from FileBasicInfo = 0)
FileRenameInfo = 3
FileDispositionInfo = 4
FileAttributeTagInfo = 9
FileCaseSensitiveInfo = 23
FILE_CS_FLAG_CASE_SENSITIVE_DIR = 0x1
# Errors the callers distinguish.
ERROR_FILE_NOT_FOUND = 2
ERROR_PATH_NOT_FOUND = 3
ERROR_ACCESS_DENIED = 5
ERROR_SHARING_VIOLATION = 32
ERROR_INVALID_FUNCTION = 1
ERROR_NOT_SUPPORTED = 50
ERROR_INVALID_PARAMETER = 87
ERROR_FILE_EXISTS = 80
ERROR_ALREADY_EXISTS = 183
ERROR_MORE_DATA = 234
# GetSecurityInfo, SetSecurityInfo
SE_FILE_OBJECT = 1
OWNER_SECURITY_INFORMATION = 0x1
DACL_SECURITY_INFORMATION = 0x4
PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
SE_DACL_PRESENT = 0x0004
SE_DACL_PROTECTED = 0x1000
SDDL_REVISION_1 = 1
# Tokens and processes
TOKEN_QUERY = 0x0008
TokenUser = 1
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
THREAD_SUSPEND_RESUME = 0x0002
TH32CS_SNAPTHREAD = 0x00000004
CREATE_SUSPENDED = 0x00000004
CREATE_NEW_PROCESS_GROUP = 0x00000200
# Job objects
JobObjectBasicAccountingInformation = 1
JobObjectBasicProcessIdList = 3
JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
JOB_OBJECT_LIMIT_JOB_TIME = 0x00000004
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x00000800
JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK = 0x00001000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
# GetNativeSystemInfo wProcessorArchitecture
ARCHITECTURES = {0: "x86", 5: "arm", 9: "x64", 12: "arm64"}
# The reparse tag of an App Execution Alias (the python3.exe stubs under WindowsApps).
IO_REPARSE_TAG_APPEXECLINK = 0x8000001B


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", DWORD), ("lpSecurityDescriptor", LPVOID), ("bInheritHandle", BOOL)]


class FILE_ATTRIBUTE_TAG_INFO(ctypes.Structure):
    _fields_ = [("FileAttributes", DWORD), ("ReparseTag", DWORD)]


class FILE_CASE_SENSITIVE_INFO(ctypes.Structure):
    _fields_ = [("Flags", DWORD)]


class FILE_DISPOSITION_INFO(ctypes.Structure):
    _fields_ = [("DeleteFile", BOOLEAN)]


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", DWORD), ("dwHighDateTime", DWORD)]


class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_ = [("dwFileAttributes", DWORD), ("ftCreationTime", FILETIME), ("ftLastAccessTime", FILETIME),
                ("ftLastWriteTime", FILETIME), ("dwVolumeSerialNumber", DWORD), ("nFileSizeHigh", DWORD),
                ("nFileSizeLow", DWORD), ("nNumberOfLinks", DWORD), ("nFileIndexHigh", DWORD),
                ("nFileIndexLow", DWORD)]


class FILE_RENAME_INFO(ctypes.Structure):
    """FILE_RENAME_INFO with its variable-length name declared as FileName[1]: a union of BOOLEAN ReplaceIfExists and
    DWORD Flags, RootDirectory, FileNameLength, then FileName (WCHAR, UTF-16LE; WORD here, since ctypes' c_wchar is
    four bytes wide on macOS and Linux). Why the field is declared: the name's offset and the structure's size come
    from ctypes for the running interpreter's pointer width (offset 20 and size 24 on x64 and ARM64, 12 and 16 on a
    32-bit Python), never from a constant written for one of them; a constant x64 offset made rename_info write six
    bytes past its buffer on 32-bit Python."""
    _fields_ = [("ReplaceIfExists", DWORD), ("RootDirectory", HANDLE), ("FileNameLength", DWORD),
                ("FileName", WORD * 1)]


RENAME_NAME_OFFSET = FILE_RENAME_INFO.FileName.offset  # offsetof(FILE_RENAME_INFO, FileName)


class ACL(ctypes.Structure):
    _fields_ = [("AclRevision", BYTE), ("Sbz1", BYTE), ("AclSize", WORD), ("AceCount", WORD), ("Sbz2", WORD)]


class ACE_HEADER(ctypes.Structure):
    _fields_ = [("AceType", BYTE), ("AceFlags", BYTE), ("AceSize", WORD)]


class ACCESS_ALLOWED_ACE(ctypes.Structure):
    """Also the layout of ACCESS_DENIED_ACE: the header, the mask, then the SID from SidStart on."""
    _fields_ = [("Header", ACE_HEADER), ("Mask", DWORD), ("SidStart", DWORD)]


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", LPVOID), ("Attributes", DWORD)]


class TOKEN_USER(ctypes.Structure):
    _fields_ = [("User", SID_AND_ATTRIBUTES)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", DWORD), ("Data2", WORD), ("Data3", WORD), ("Data4", BYTE * 8)]


def guid(text):
    """A GUID structure from its "{xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx}" form."""
    hexdigits = text.strip("{}").replace("-", "")
    raw = bytes.fromhex(hexdigits)
    out = GUID(int.from_bytes(raw[0:4], "big"), int.from_bytes(raw[4:6], "big"), int.from_bytes(raw[6:8], "big"))
    for i in range(8):
        out.Data4[i] = raw[8 + i]
    return out


# Known folders (learn.microsoft.com/en-us/windows/win32/shell/knownfolderid, read 2026-12-02; ProgramFilesX86 and
# System read 2026-12-08).
FOLDERID_LocalAppData = "{F1B32785-6FBA-4FCF-9D55-7B8E7F157091}"
FOLDERID_ProgramFiles = "{905e63b6-c1bf-494e-b29c-65b732d3d21a}"
FOLDERID_ProgramFilesX86 = "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}"
FOLDERID_Profile = "{5E6C858F-0E22-4760-9AFE-EA3317B67173}"
FOLDERID_System = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}"


class SYSTEM_INFO(ctypes.Structure):
    _fields_ = [("wProcessorArchitecture", WORD), ("wReserved", WORD), ("dwPageSize", DWORD),
                ("lpMinimumApplicationAddress", LPVOID), ("lpMaximumApplicationAddress", LPVOID),
                ("dwActiveProcessorMask", ULONG_PTR), ("dwNumberOfProcessors", DWORD), ("dwProcessorType", DWORD),
                ("dwAllocationGranularity", DWORD), ("wProcessorLevel", WORD), ("wProcessorRevision", WORD)]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", LARGE_INTEGER), ("PerJobUserTimeLimit", LARGE_INTEGER),
                ("LimitFlags", DWORD), ("MinimumWorkingSetSize", SIZE_T), ("MaximumWorkingSetSize", SIZE_T),
                ("ActiveProcessLimit", DWORD), ("Affinity", ULONG_PTR), ("PriorityClass", DWORD),
                ("SchedulingClass", DWORD)]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(name, ULONGLONG) for name in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                               "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", SIZE_T), ("JobMemoryLimit", SIZE_T), ("PeakProcessMemoryUsed", SIZE_T),
                ("PeakJobMemoryUsed", SIZE_T)]


class JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
    _fields_ = [("TotalUserTime", LARGE_INTEGER), ("TotalKernelTime", LARGE_INTEGER),
                ("ThisPeriodTotalUserTime", LARGE_INTEGER), ("ThisPeriodTotalKernelTime", LARGE_INTEGER),
                ("TotalPageFaultCount", DWORD), ("TotalProcesses", DWORD), ("ActiveProcesses", DWORD),
                ("TotalTerminatedProcesses", DWORD)]


# How many process identifiers one JobObjectBasicProcessIdList query asks for. A plugin job runs one tool and what
# it starts; a job holding more is reported with the count Windows gives, and the identifiers past this many are
# not listed (process_ids).
PROCESS_ID_LIST_CAPACITY = 1024


class JOBOBJECT_BASIC_PROCESS_ID_LIST(ctypes.Structure):
    _fields_ = [("NumberOfAssignedProcesses", DWORD), ("NumberOfProcessIdsInList", DWORD),
                ("ProcessIdList", ULONG_PTR * PROCESS_ID_LIST_CAPACITY)]


class THREADENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", DWORD), ("cntUsage", DWORD), ("th32ThreadID", DWORD), ("th32OwnerProcessID", DWORD),
                ("tpBasePri", LONG), ("tpDeltaPri", LONG), ("dwFlags", DWORD)]


# ------------------------------------------------------------------------------------- binding, on first use
_API = {}

# name: (dll, argtypes, restype). Declared once so no call goes out with ctypes' default int conversion, which
# truncates handles and pointers to 32 bits.
_SIGNATURES = {
    "CreateFileW": ("kernel32", [LPWSTR, DWORD, DWORD, LPVOID, DWORD, DWORD, HANDLE], HANDLE),
    "CreateDirectoryW": ("kernel32", [LPWSTR, LPVOID], BOOL),
    "CloseHandle": ("kernel32", [HANDLE], BOOL),
    "GetFileInformationByHandle": ("kernel32", [HANDLE, ctypes.POINTER(BY_HANDLE_FILE_INFORMATION)], BOOL),
    "GetFileInformationByHandleEx": ("kernel32", [HANDLE, ctypes.c_int, LPVOID, DWORD], BOOL),
    "SetFileInformationByHandle": ("kernel32", [HANDLE, ctypes.c_int, LPVOID, DWORD], BOOL),
    "GetFinalPathNameByHandleW": ("kernel32", [HANDLE, LPWSTR, DWORD, DWORD], DWORD),
    "FlushFileBuffers": ("kernel32", [HANDLE], BOOL),
    "GetSystemDirectoryW": ("kernel32", [LPWSTR, DWORD], DWORD),
    "GetSystemWindowsDirectoryW": ("kernel32", [LPWSTR, DWORD], DWORD),
    "GetNativeSystemInfo": ("kernel32", [ctypes.POINTER(SYSTEM_INFO)], None),
    "GetCurrentProcess": ("kernel32", [], HANDLE),
    "LocalFree": ("kernel32", [LPVOID], LPVOID),
    "CreateJobObjectW": ("kernel32", [LPVOID, LPWSTR], HANDLE),
    "SetInformationJobObject": ("kernel32", [HANDLE, ctypes.c_int, LPVOID, DWORD], BOOL),
    "AssignProcessToJobObject": ("kernel32", [HANDLE, HANDLE], BOOL),
    "QueryInformationJobObject": ("kernel32", [HANDLE, ctypes.c_int, LPVOID, DWORD, ctypes.POINTER(DWORD)], BOOL),
    "TerminateJobObject": ("kernel32", [HANDLE, ctypes.c_uint], BOOL),
    "OpenProcess": ("kernel32", [DWORD, BOOL, DWORD], HANDLE),
    "IsProcessInJob": ("kernel32", [HANDLE, HANDLE, ctypes.POINTER(BOOL)], BOOL),
    "TerminateProcess": ("kernel32", [HANDLE, ctypes.c_uint], BOOL),
    "OpenThread": ("kernel32", [DWORD, BOOL, DWORD], HANDLE),
    "ResumeThread": ("kernel32", [HANDLE], DWORD),
    "CreateToolhelp32Snapshot": ("kernel32", [DWORD, DWORD], HANDLE),
    "Thread32First": ("kernel32", [HANDLE, ctypes.POINTER(THREADENTRY32)], BOOL),
    "Thread32Next": ("kernel32", [HANDLE, ctypes.POINTER(THREADENTRY32)], BOOL),
    "OpenProcessToken": ("advapi32", [HANDLE, DWORD, ctypes.POINTER(HANDLE)], BOOL),
    "GetTokenInformation": ("advapi32", [HANDLE, ctypes.c_int, LPVOID, DWORD, ctypes.POINTER(DWORD)], BOOL),
    "ConvertSidToStringSidW": ("advapi32", [LPVOID, ctypes.POINTER(LPVOID)], BOOL),
    "ConvertStringSecurityDescriptorToSecurityDescriptorW": (
        "advapi32", [LPWSTR, DWORD, ctypes.POINTER(LPVOID), ctypes.POINTER(DWORD)], BOOL),
    "GetSecurityInfo": ("advapi32", [HANDLE, ctypes.c_int, DWORD, ctypes.POINTER(LPVOID), ctypes.POINTER(LPVOID),
                                     ctypes.POINTER(LPVOID), ctypes.POINTER(LPVOID), ctypes.POINTER(LPVOID)], DWORD),
    "SetSecurityInfo": ("advapi32", [HANDLE, ctypes.c_int, DWORD, LPVOID, LPVOID, LPVOID, LPVOID], DWORD),
    "GetSecurityDescriptorDacl": ("advapi32", [LPVOID, ctypes.POINTER(BOOL), ctypes.POINTER(LPVOID),
                                               ctypes.POINTER(BOOL)], BOOL),
    "GetSecurityDescriptorControl": ("advapi32", [LPVOID, ctypes.POINTER(WORD), ctypes.POINTER(DWORD)], BOOL),
    "GetAce": ("advapi32", [LPVOID, DWORD, ctypes.POINTER(LPVOID)], BOOL),
    "SHGetKnownFolderPath": ("shell32", [ctypes.POINTER(GUID), DWORD, HANDLE, ctypes.POINTER(LPVOID)], ctypes.c_long),
    "CoTaskMemFree": ("ole32", [LPVOID], None),
}


def _api(name):
    fn = _API.get(name)
    if fn is None:
        dll, argtypes, restype = _SIGNATURES[name]
        fn = getattr(ctypes.WinDLL(dll, use_last_error=True), name)
        fn.argtypes, fn.restype = argtypes, restype
        _API[name] = fn
    return fn


def _fail(what):
    err = ctypes.get_last_error()
    exc = ctypes.WinError(err)
    exc.strerror = f"{what}: {exc.strerror}"
    return exc


def _check(ok, what):
    if not ok:
        raise _fail(what)
    return ok


def close(handle):
    if handle not in (None, 0, INVALID_HANDLE_VALUE):
        _api("CloseHandle")(handle)


# ------------------------------------------------------------------------------------------- identity and SDDL
def _sid_string(psid):
    out = LPVOID()
    _check(_api("ConvertSidToStringSidW")(psid, ctypes.byref(out)), "ConvertSidToStringSidW")
    try:
        return ctypes.wstring_at(out.value)
    finally:
        _api("LocalFree")(out)


_ME = []


def current_user_sid():
    """The SID string of the user of this process's token (cached for the process)."""
    if _ME:
        return _ME[0]
    token = HANDLE()
    _check(_api("OpenProcessToken")(_api("GetCurrentProcess")(), TOKEN_QUERY, ctypes.byref(token)),
           "OpenProcessToken")
    try:
        size = DWORD()
        _api("GetTokenInformation")(token, TokenUser, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        _check(_api("GetTokenInformation")(token, TokenUser, buf, size, ctypes.byref(size)), "GetTokenInformation")
        user = ctypes.cast(buf, ctypes.POINTER(TOKEN_USER)).contents
        _ME.append(_sid_string(user.User.Sid))
    finally:
        close(token)
    return _ME[0]


def private_sddl(sid, directory, deny_execute=False):
    """The SDDL of the private-state descriptor: owner sid, a protected DACL ("P") holding one allow ACE with full
    file access ("FA") for sid; on a directory the ACE is also inherited by files and subdirectories ("OICI"), so
    what a tool creates inside a private directory is private too. deny_execute (files only) puts a deny ACE for
    FILE_EXECUTE alone first (deny entries come first in a DACL's canonical order): the file can be read and
    written but not started as a program, which on Windows no mode bit expresses. The right is given as a number,
    not as "FX", because FILE_GENERIC_EXECUTE also holds READ_CONTROL, FILE_READ_ATTRIBUTES and SYNCHRONIZE, whose
    denial would break reading the file and checking its descriptor."""
    if deny_execute and directory:
        raise ValueError("deny_execute applies to files only (on a directory it would deny traverse)")
    inherit = "OICI" if directory else ""
    deny = f"(D;;{FILE_EXECUTE:#x};;;{sid})" if deny_execute else ""
    return f"O:{sid}D:P{deny}(A;{inherit};FA;;;{sid})"


def read_only_sddl(sid, directory):
    """The SDDL of an object of a read-only tree: owner sid, a protected DACL with one allow ACE for sid, file read
    ("FR") for a file, file read and execute ("FRFX": list and traverse) for a directory, inherited by what would be
    created below it ("OICI"). No write, delete, delete-child or attribute right remains; the owner keeps the
    implicit READ_CONTROL and WRITE_DAC every owner has, which is how the tree is made writable again before it is
    removed (as the owner of a POSIX tree can chmod it)."""
    return f"O:{sid}D:P(A;OICI;FRFX;;;{sid})" if directory else f"O:{sid}D:P(A;;FR;;;{sid})"


@contextlib.contextmanager
def _descriptor(sddl):
    """A self-relative security descriptor built from sddl, freed on exit."""
    psd, size = LPVOID(), DWORD()
    _check(_api("ConvertStringSecurityDescriptorToSecurityDescriptorW")(
        sddl, SDDL_REVISION_1, ctypes.byref(psd), ctypes.byref(size)),
        "ConvertStringSecurityDescriptorToSecurityDescriptorW")
    try:
        yield psd
    finally:
        _api("LocalFree")(psd)


@contextlib.contextmanager
def private_security(sid, directory, deny_execute=False):
    """A pointer to a SECURITY_ATTRIBUTES whose descriptor is private_sddl(sid, directory, deny_execute) and whose
    handle is not inheritable; the descriptor is freed on exit."""
    with _descriptor(private_sddl(sid, directory, deny_execute)) as psd:
        sa = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), psd, False)
        yield ctypes.byref(sa)


def set_dacl(handle, sddl):
    """Replaces the DACL of the object open as handle (opened with WRITE_DAC) by the DACL of sddl, protected, so it
    inherits nothing from its parent (SetSecurityInfo with PROTECTED_DACL_SECURITY_INFORMATION). The owner is not
    changed."""
    with _descriptor(sddl) as psd:
        present, defaulted, dacl = BOOL(), BOOL(), LPVOID()
        _check(_api("GetSecurityDescriptorDacl")(psd, ctypes.byref(present), ctypes.byref(dacl),
                                                 ctypes.byref(defaulted)), "GetSecurityDescriptorDacl")
        if not present.value or not dacl.value:
            raise OSError(f"{sddl} holds no DACL")  # a null DACL would grant everyone everything
        err = _api("SetSecurityInfo")(handle, SE_FILE_OBJECT,
                                      DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                                      None, None, dacl, None)
        if err:
            raise ctypes.WinError(err)


# ------------------------------------------------------------------------------------------------- files
def create_file(path, access, share, disposition, flags, security=None):
    """CreateFileW; the handle, or OSError (winerror set)."""
    handle = _api("CreateFileW")(path, access, share, security, disposition, flags, None)
    if handle in (None, INVALID_HANDLE_VALUE):
        raise _fail(f"CreateFileW {path}")
    return handle


def create_directory(path, security):
    _check(_api("CreateDirectoryW")(path, security), f"CreateDirectoryW {path}")


def attribute_tag(handle):
    info = FILE_ATTRIBUTE_TAG_INFO()
    _check(_api("GetFileInformationByHandleEx")(handle, FileAttributeTagInfo, ctypes.byref(info),
                                                ctypes.sizeof(info)), "GetFileInformationByHandleEx")
    return info.FileAttributes, info.ReparseTag


def file_identity(handle):
    """(volume serial, file index, number of links, attributes) of the open object."""
    info = BY_HANDLE_FILE_INFORMATION()
    _check(_api("GetFileInformationByHandle")(handle, ctypes.byref(info)), "GetFileInformationByHandle")
    return (info.dwVolumeSerialNumber, (info.nFileIndexHigh << 32) | info.nFileIndexLow, info.nNumberOfLinks,
            info.dwFileAttributes)


def case_sensitive(handle):
    """Whether the directory has per-directory case sensitivity enabled. A file system without the information class
    (FAT, older releases) answers with one of the "not supported" errors: there no directory is case-sensitive."""
    info = FILE_CASE_SENSITIVE_INFO()
    if _api("GetFileInformationByHandleEx")(handle, FileCaseSensitiveInfo, ctypes.byref(info), ctypes.sizeof(info)):
        return bool(info.Flags & FILE_CS_FLAG_CASE_SENSITIVE_DIR)
    err = ctypes.get_last_error()
    if err in (ERROR_INVALID_PARAMETER, ERROR_NOT_SUPPORTED, ERROR_INVALID_FUNCTION):
        return False
    raise ctypes.WinError(err)


def final_path(handle):
    """GetFinalPathNameByHandleW with FILE_NAME_NORMALIZED and VOLUME_NAME_DOS (both 0)."""
    size = 1024
    while True:
        buf = ctypes.create_unicode_buffer(size)
        n = _api("GetFinalPathNameByHandleW")(handle, buf, size, 0)
        if n == 0:
            raise _fail("GetFinalPathNameByHandleW")
        if n < size:
            return buf.value
        size = n + 1


def flush(handle):
    _check(_api("FlushFileBuffers")(handle), "FlushFileBuffers")


def rename_info(target, replace):
    """The FILE_RENAME_INFO buffer that renames to `target`, a full path: RootDirectory NULL, FileNameLength the
    name's size in bytes, the UTF-16LE name at offsetof(FileName) followed by a terminator. The buffer is
    sizeof(FILE_RENAME_INFO) (FileName[1] included, padded: 24 on x64, 16 on 32-bit Python) plus the name and the
    terminator, and the name is written at FileName's offset, both read from the structure's layout
    (FILE_RENAME_INFO): since that offset is below the size, the name and terminator always lie inside it.

    Why NULL and a full path: SetFileInformationByHandle resolves FileName as a Win32 path, "An absolute path
    (drive, directory, and filename)" or "A path relative to the process's current directory" (FILE_RENAME_INFO,
    learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_rename_info, read 2026-12-03); a bare name
    with a directory handle in RootDirectory fails with ERROR_INVALID_PARAMETER, while the
    kernel structure takes a RootDirectory only with "a simple file name" relative to it (FILE_RENAME_INFORMATION,
    learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/ns-ntifs-_file_rename_information, read
    2026-12-03). The class is FileRenameInfo with ReplaceIfExists, not
    FileRenameInfoEx: its POSIX-semantics flag only helps when the replaced file is open with delete sharing,
    which the layer's readers never grant, and it is not available on every file system."""
    encoded = target.encode("utf-16-le")
    offset = FILE_RENAME_INFO.FileName.offset
    buf = ctypes.create_string_buffer(ctypes.sizeof(FILE_RENAME_INFO) + len(encoded) + 2)
    header = FILE_RENAME_INFO.from_buffer(buf)
    header.ReplaceIfExists = 1 if replace else 0
    header.RootDirectory = 0  # NULL
    header.FileNameLength = len(encoded)
    ctypes.memmove(ctypes.addressof(buf) + offset, encoded, len(encoded))
    return buf


def rename(handle, target, replace):
    """Renames the open file (opened with DELETE access) to the full path `target` (rename_info). replace=True
    replaces an existing entry of that name. The caller holds the directories of target open without delete
    sharing, so none of them can be renamed or replaced while the name is resolved, and checks the final path of
    the handle afterwards."""
    buf = rename_info(target, replace)
    _check(_api("SetFileInformationByHandle")(handle, FileRenameInfo, buf, len(buf)), "SetFileInformationByHandle")


def delete_on_close(handle):
    info = FILE_DISPOSITION_INFO(1)
    _check(_api("SetFileInformationByHandle")(handle, FileDispositionInfo, ctypes.byref(info), ctypes.sizeof(info)),
           "SetFileInformationByHandle")


def security(handle):
    """(owner SID, DACL protected, [Ace] or None for a null DACL), read from the open handle (READ_CONTROL access).
    An ACE whose type is not ACCESS_ALLOWED or ACCESS_DENIED is returned with sid None and mask 0, so the policy
    refuses it (_acl)."""
    owner, dacl, psd = LPVOID(), LPVOID(), LPVOID()
    err = _api("GetSecurityInfo")(handle, SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                                  ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(psd))
    if err:
        raise ctypes.WinError(err)
    try:
        control, revision = WORD(), DWORD()
        _check(_api("GetSecurityDescriptorControl")(psd, ctypes.byref(control), ctypes.byref(revision)),
               "GetSecurityDescriptorControl")
        owner_sid = _sid_string(owner) if owner.value else None
        protected = bool(control.value & SE_DACL_PROTECTED)
        if not control.value & SE_DACL_PRESENT or not dacl.value:
            return owner_sid, protected, None
        acl = ACL.from_address(dacl.value)
        aces = []
        for i in range(acl.AceCount):
            pace = LPVOID()
            _check(_api("GetAce")(dacl, i, ctypes.byref(pace)), "GetAce")
            header = ACE_HEADER.from_address(pace.value)
            if header.AceType in (0, 1):
                ace = ACCESS_ALLOWED_ACE.from_address(pace.value)
                sid = _sid_string(pace.value + ACCESS_ALLOWED_ACE.SidStart.offset)
                aces.append(Ace(header.AceType, header.AceFlags, ace.Mask, sid))
            else:
                aces.append(Ace(header.AceType, header.AceFlags, 0, None))
        return owner_sid, protected, aces
    finally:
        _api("LocalFree")(psd)


# --------------------------------------------------------------------------------------------- the system
def known_folder_error(guid_text, hr):
    """The OSError for a failed SHGetKnownFolderPath, its HRESULT and, for one that wraps a Win32 error
    (FACILITY_WIN32, 0x8007xxxx, as HRESULT_FROM_WIN32 builds it), that error's message."""
    code = hr & 0xFFFFFFFF
    detail = f"HRESULT {code:#010x}"
    if code >> 16 == 0x8007 and hasattr(ctypes, "FormatError"):
        detail += ": " + ctypes.FormatError(code & 0xFFFF).strip()
    return OSError(f"SHGetKnownFolderPath {guid_text} failed ({detail})")


def known_folder(guid_text):
    out = LPVOID()
    hr = _api("SHGetKnownFolderPath")(ctypes.byref(guid(guid_text)), 0, None, ctypes.byref(out))
    try:
        if hr != 0:
            raise known_folder_error(guid_text, hr)
        return ctypes.wstring_at(out.value)
    finally:
        if out.value:
            _api("CoTaskMemFree")(out)


def _directory(name):
    buf = ctypes.create_unicode_buffer(1024)
    n = _api(name)(buf, 1024)
    if n == 0 or n >= 1024:
        raise _fail(name)
    return buf.value


def system_directory():
    """GetSystemDirectoryW (C:\\Windows\\System32 on a default install); no environment variable is read."""
    return _directory("GetSystemDirectoryW")


def windows_directory():
    """GetSystemWindowsDirectoryW, the value SystemRoot holds; no environment variable is read."""
    return _directory("GetSystemWindowsDirectoryW")


def native_architecture():
    info = SYSTEM_INFO()
    _api("GetNativeSystemInfo")(ctypes.byref(info))
    return ARCHITECTURES.get(info.wProcessorArchitecture, f"unknown-{info.wProcessorArchitecture}")


# --------------------------------------------------------------------------------------------- processes
def job_limits(cpu_seconds=None, memory_bytes=None, max_processes=None):
    """The JOBOBJECT_EXTENDED_LIMIT_INFORMATION of a plugin job: kill on job close and no unhandled-exception
    dialog always; breakaway never allowed (neither BREAKAWAY_OK nor SILENT_BREAKAWAY_OK); CPU time as both the
    per-process and the per-job user-mode limit (100-nanosecond ticks); memory as both the per-process and the job
    commit limit; the process count as the active-process limit."""
    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
    if cpu_seconds is not None:
        ticks = int(cpu_seconds * 10_000_000)
        info.BasicLimitInformation.PerProcessUserTimeLimit = ticks
        info.BasicLimitInformation.PerJobUserTimeLimit = ticks
        flags |= JOB_OBJECT_LIMIT_PROCESS_TIME | JOB_OBJECT_LIMIT_JOB_TIME
    if memory_bytes is not None:
        info.ProcessMemoryLimit = int(memory_bytes)
        info.JobMemoryLimit = int(memory_bytes)
        flags |= JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_JOB_MEMORY
    if max_processes is not None:
        info.BasicLimitInformation.ActiveProcessLimit = int(max_processes)
        flags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS
    info.BasicLimitInformation.LimitFlags = flags
    return info


class Job:
    """An anonymous job object whose handle is not inheritable (no SECURITY_ATTRIBUTES, so bInheritHandle is
    false) and is held only by this process: when the process ends, the last handle closes and Windows ends every
    process in the job (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)."""

    def __init__(self, limits):
        self.handle = _api("CreateJobObjectW")(None, None)
        if not self.handle:
            raise _fail("CreateJobObjectW")
        try:
            _check(_api("SetInformationJobObject")(self.handle, JobObjectExtendedLimitInformation,
                                                   ctypes.byref(limits), ctypes.sizeof(limits)),
                   "SetInformationJobObject")
        except BaseException:
            self.close()
            raise

    def assign(self, pid):
        """Assigns the process; a process already in a job nests (Windows 8 and Server 2012 or later), and a
        failure raises."""
        proc = _api("OpenProcess")(PROCESS_SET_QUOTA | PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION,
                                   False, pid)
        if not proc:
            raise _fail("OpenProcess")
        try:
            _check(_api("AssignProcessToJobObject")(self.handle, proc), "AssignProcessToJobObject")
        finally:
            close(proc)

    def terminate(self, code=1):
        """TerminateJobObject; a failure raises OSError with the Win32 error, so the caller can end the processes
        one by one instead (_windows_process.end_job). A closed job raises too: there is nothing left to end through
        it."""
        if not self.handle:
            raise OSError("the job is closed")
        _check(_api("TerminateJobObject")(self.handle, code), "TerminateJobObject")

    def active_processes(self):
        """The number of processes still in the job (JOBOBJECT_BASIC_ACCOUNTING_INFORMATION.ActiveProcesses): a
        terminated job's processes leave it only as they finish ending, and until then they hold their files."""
        if not self.handle:  # a NULL handle would query the job this process itself runs in
            raise OSError("the job is closed")
        info = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
        _check(_api("QueryInformationJobObject")(self.handle, JobObjectBasicAccountingInformation,
                                                 ctypes.byref(info), ctypes.sizeof(info), None),
               "QueryInformationJobObject")
        return info.ActiveProcesses

    def process_ids(self):
        """(number of processes in the job, [their identifiers]) from JobObjectBasicProcessIdList: at most
        PROCESS_ID_LIST_CAPACITY identifiers; the count may be larger. A list that does not fit has fewer
        identifiers in it than the count (the structure's documentation); a call that fails with ERROR_MORE_DATA,
        which the documentation does not promise or rule out, is read the same way, as the part the buffer holds."""
        if not self.handle:
            raise OSError("the job is closed")
        info = JOBOBJECT_BASIC_PROCESS_ID_LIST()
        if not _api("QueryInformationJobObject")(self.handle, JobObjectBasicProcessIdList, ctypes.byref(info),
                                                 ctypes.sizeof(info), None):
            if ctypes.get_last_error() != ERROR_MORE_DATA:
                raise _fail("QueryInformationJobObject")
        listed = min(info.NumberOfProcessIdsInList, PROCESS_ID_LIST_CAPACITY)
        return info.NumberOfAssignedProcesses, [int(info.ProcessIdList[i]) for i in range(listed)]

    def terminate_member(self, pid, code=1):
        """Ends `pid` only if it is still a process of this job; None when it was ended or is not in the job (its
        identifier was reused by another process after the job's own one ended), else why it could not be ended.

        Why one handle for both steps: a process identifier is reused once its process object is released, so the
        process named by a JobObjectBasicProcessIdList entry can be gone and another process hold its identifier by
        the time it is opened. The process is opened once, with PROCESS_TERMINATE and
        PROCESS_QUERY_LIMITED_INFORMATION (which IsProcessInJob needs: "The handle must have the
        PROCESS_QUERY_INFORMATION or PROCESS_QUERY_LIMITED_INFORMATION access right", IsProcessInJob,
        learn.microsoft.com/en-us/windows/win32/api/jobapi/nf-jobapi-isprocessinjob, read 2026-12-08), its membership
        in this job is checked on that handle, and the same handle is terminated: while the handle is open the
        process object, and so its identifier, cannot be reused. A membership that cannot be checked is not
        terminated (it is reported)."""
        if not self.handle:
            raise OSError("the job is closed")
        proc = _api("OpenProcess")(PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not proc:
            return f"process {pid} could not be opened ({_fail('OpenProcess').strerror})"
        try:
            member = BOOL()
            if not _api("IsProcessInJob")(proc, self.handle, ctypes.byref(member)):
                return f"whether process {pid} is in the job could not be checked ({_fail('IsProcessInJob').strerror})"
            if not member.value:
                return None
            if not _api("TerminateProcess")(proc, code):
                return f"TerminateProcess did not succeed for process {pid} ({_fail('TerminateProcess').strerror})"
            return None
        finally:
            close(proc)

    def close(self):
        handle, self.handle = self.handle, None
        close(handle)


def terminate_process(pid, code=1):
    """Whether `pid` was opened and TerminateProcess succeeded. A process that has already ended cannot be opened
    and reads False here; the caller counts what is still running instead of trusting this answer alone. Only for
    a child whose process handle the caller still holds (subprocess.Popen keeps it until the object is collected),
    so its identifier cannot have been reused; a process listed by a job is ended through Job.terminate_member."""
    proc = _api("OpenProcess")(PROCESS_TERMINATE, False, pid)
    if not proc:
        return False
    try:
        return bool(_api("TerminateProcess")(proc, code))
    finally:
        close(proc)


def resume_process(pid):
    """Resumes every thread of `pid` (a process created with CREATE_SUSPENDED has exactly one); the number of
    threads resumed. Python's subprocess closes the primary thread's handle, so the threads are found through a
    Toolhelp snapshot."""
    snap = _api("CreateToolhelp32Snapshot")(TH32CS_SNAPTHREAD, 0)
    if snap in (None, INVALID_HANDLE_VALUE):
        raise _fail("CreateToolhelp32Snapshot")
    resumed = 0
    try:
        entry = THREADENTRY32()
        entry.dwSize = ctypes.sizeof(THREADENTRY32)
        more = _api("Thread32First")(snap, ctypes.byref(entry))
        while more:
            if entry.th32OwnerProcessID == pid:
                thread = _api("OpenThread")(THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                if not thread:
                    raise _fail("OpenThread")
                try:
                    if _api("ResumeThread")(thread) == 0xFFFFFFFF:
                        raise _fail("ResumeThread")
                    resumed += 1
                finally:
                    close(thread)
            more = _api("Thread32Next")(snap, ctypes.byref(entry))
    finally:
        close(snap)
    return resumed


def open_flags_for(mode):
    """The msvcrt.open_osfhandle flags for a file mode of the layer ("rb", "xb", "r+b"). Always just O_NOINHERIT:
    read/write access comes from the rights the Win32 handle was opened with (open_handle's desired access), not
    from these CRT flags, so mode does not otherwise vary the result — os.O_RDONLY is 0 and would be a no-op
    either way."""
    return getattr(os, "O_NOINHERIT", 0)
