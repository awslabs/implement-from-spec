# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""locking.py: an exclusive lock on a named, permanent lock file.

    with exclusive(path, timeout=None):   holds the lock for the block. A number of seconds raises LockTimeout
                                          when the lock is not acquired by then. timeout None waits as long as it
                                          takes on POSIX (a blocking flock) and at most
                                          _windows_locking.MAX_WAIT_SECONDS (30) on Windows, where an access-denied
                                          error cannot be told from a held lock. LockTimeout names the lock file.
                                          Refused when the lock file is a link, not a regular file, or not the
                                          current user's private file

The lock file is created on first use with owner-only protection and is never deleted or replaced while the plugin
is installed: a participant that deleted it could let a second one lock a new file while the first still holds the
old. Every read-modify-write of state, and every read whose result decides approval, takes the lock; no reader
relies on an unlocked snapshot (Windows does not document atomic publication for a replace). POSIX: flock(2)
(_posix_locking); Windows: msvcrt.locking on one byte at offset 0 (_windows_locking).
"""

from . import implementation

exclusive = implementation("locking").exclusive
