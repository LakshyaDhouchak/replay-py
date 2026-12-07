"""Seccomp-BPF filter built in pure Python (classic BPF via ctypes).

The filter is a *denylist layered on top of* namespaces, a pivoted read-only
root, dropped capabilities and cgroup limits; it removes kernel attack surface
and escape primitives a sandboxed command has no business using.

Only x86-64 is supported. Syscall numbers are architecture specific, so on any
other architecture ``supported()`` is false and the Linux backend refuses to
run (fail closed) instead of installing a filter it cannot vouch for.
"""

from __future__ import annotations

import ctypes
import errno
import platform

AUDIT_ARCH_X86_64 = 0xC000003E
X32_SYSCALL_BIT = 0x40000000

PR_SET_NO_NEW_PRIVS = 38
PR_SET_SECCOMP = 22
SECCOMP_MODE_FILTER = 2

_BPF_LD, _BPF_JMP, _BPF_RET = 0x00, 0x05, 0x06
_BPF_W, _BPF_ABS = 0x00, 0x20
_BPF_JEQ, _BPF_JGE, _BPF_JSET = 0x10, 0x30, 0x40
_BPF_K = 0x00

SECCOMP_RET_KILL_PROCESS = 0x80000000
SECCOMP_RET_ERRNO = 0x00050000
SECCOMP_RET_ALLOW = 0x7FFF0000

_OFF_NR, _OFF_ARCH, _OFF_ARG0 = 0, 4, 16

#: Calls denied with EPERM. Names follow the kernel's x86-64 table.
X86_64_DENY: dict[str, int] = {
    "ptrace": 101,
    "mount": 165,
    "umount2": 166,
    "pivot_root": 155,
    "chroot": 161,
    "swapon": 167,
    "swapoff": 168,
    "reboot": 169,
    "kexec_load": 246,
    "kexec_file_load": 320,
    "init_module": 175,
    "finit_module": 313,
    "delete_module": 176,
    "bpf": 321,
    "perf_event_open": 298,
    "userfaultfd": 323,
    "keyctl": 250,
    "add_key": 248,
    "request_key": 249,
    "unshare": 272,
    "setns": 308,
    "open_by_handle_at": 304,
    "name_to_handle_at": 303,
    "process_vm_readv": 310,
    "process_vm_writev": 311,
    "kcmp": 312,
    "pidfd_getfd": 438,
    "iopl": 172,
    "ioperm": 173,
    "acct": 163,
    "settimeofday": 164,
    "clock_settime": 227,
    "clock_adjtime": 305,
    "adjtimex": 159,
    "sethostname": 170,
    "setdomainname": 171,
    "mount_setattr": 442,
    "move_mount": 429,
    "open_tree": 428,
    "fsopen": 430,
    "fsconfig": 431,
    "fsmount": 432,
    "fspick": 433,
    "io_uring_setup": 425,
    "io_uring_enter": 426,
    "io_uring_register": 427,
    "syslog": 103,
    "vhangup": 153,
    "modify_ldt": 154,
    "uselib": 134,
    "ustat": 136,
    "sysfs": 139,
    "_sysctl": 156,
    "lookup_dcookie": 212,
    "quotactl": 179,
    "personality": 135,
    "move_pages": 279,
    "migrate_pages": 256,
    "mbind": 237,
    "set_mempolicy": 238,
    "get_mempolicy": 239,
}
#: clone3 cannot be inspected (flags live behind a pointer), so it is made to
#: look unimplemented; libc then falls back to clone(2), which is filtered.
_NR_CLONE3 = 435
_NR_CLONE = 56
_NR_SOCKET = 41
_NR_SOCKETPAIR = 53
_AF_UNIX = 1
#: Every CLONE_NEW* flag (CLONE_NEWCGROUP..CLONE_NEWNET and CLONE_NEWNS).
_CLONE_NEW_MASK = 0x7E020000


class _Insn(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_ushort),
        ("jt", ctypes.c_ubyte),
        ("jf", ctypes.c_ubyte),
        ("k", ctypes.c_uint),
    ]


class _Prog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(_Insn))]


def supported() -> tuple[bool, str]:
    if platform.machine() not in ("x86_64", "AMD64"):
        return False, f"seccomp filter tables exist only for x86-64, not {platform.machine()}"
    return True, ""


def _stmt(code: int, k: int) -> tuple[int, int, int, int]:
    return (code, 0, 0, k)


def _ret(value: int) -> tuple[int, int, int, int]:
    return _stmt(_BPF_RET | _BPF_K, value)


def _errno(code: int) -> int:
    return SECCOMP_RET_ERRNO | code


def build_program() -> list[tuple[int, int, int, int]]:
    """Assemble the filter as (code, jt, jf, k) tuples."""
    load_nr = _stmt(_BPF_LD | _BPF_W | _BPF_ABS, _OFF_NR)
    prog: list[tuple[int, int, int, int]] = [
        _stmt(_BPF_LD | _BPF_W | _BPF_ABS, _OFF_ARCH),
        (_BPF_JMP | _BPF_JEQ | _BPF_K, 1, 0, AUDIT_ARCH_X86_64),
        _ret(SECCOMP_RET_KILL_PROCESS),
        load_nr,
        # x32 ABI calls reuse numbers with this bit set: never allowed.
        (_BPF_JMP | _BPF_JGE | _BPF_K, 0, 1, X32_SYSCALL_BIT),
        _ret(SECCOMP_RET_KILL_PROCESS),
    ]

    for nr in sorted(X86_64_DENY.values()):
        prog += [(_BPF_JMP | _BPF_JEQ | _BPF_K, 0, 1, nr), _ret(_errno(errno.EPERM))]

    prog += [
        (_BPF_JMP | _BPF_JEQ | _BPF_K, 0, 1, _NR_CLONE3),
        _ret(_errno(errno.ENOSYS)),
    ]
    # clone(2): refuse any CLONE_NEW* flag (arg0 low 32 bits).
    prog += [
        (_BPF_JMP | _BPF_JEQ | _BPF_K, 0, 4, _NR_CLONE),
        _stmt(_BPF_LD | _BPF_W | _BPF_ABS, _OFF_ARG0),
        (_BPF_JMP | _BPF_JSET | _BPF_K, 0, 1, _CLONE_NEW_MASK),
        _ret(_errno(errno.EPERM)),
        load_nr,
    ]
    # socket()/socketpair(): AF_UNIX only. (The empty network namespace already
    # has no routes; this removes netlink/packet/raw surface as well.)
    for nr in (_NR_SOCKET, _NR_SOCKETPAIR):
        prog += [
            (_BPF_JMP | _BPF_JEQ | _BPF_K, 0, 4, nr),
            _stmt(_BPF_LD | _BPF_W | _BPF_ABS, _OFF_ARG0),
            (_BPF_JMP | _BPF_JEQ | _BPF_K, 1, 0, _AF_UNIX),
            _ret(_errno(errno.EACCES)),
            load_nr,
        ]
    prog.append(_ret(SECCOMP_RET_ALLOW))
    return prog


def _libc() -> ctypes.CDLL:
    return ctypes.CDLL(None, use_errno=True)


def install() -> None:
    """Set no_new_privs and load the filter. Raises ``OSError`` on failure."""
    ok, reason = supported()
    if not ok:
        raise OSError(errno.ENOSYS, reason)
    prog = build_program()
    array = (_Insn * len(prog))(*[_Insn(*insn) for insn in prog])
    fprog = _Prog(len(prog), array)
    libc = _libc()
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"PR_SET_NO_NEW_PRIVS failed: {errno.errorcode.get(err, err)}")
    if libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(fprog), 0, 0) != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"loading the seccomp filter failed: {errno.errorcode.get(err, err)}")
