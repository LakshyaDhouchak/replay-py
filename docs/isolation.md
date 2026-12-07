# Isolation

## What runs where

| Action | Where it runs |
| --- | --- |
| Capture, redaction | Inside your app process (in-process middleware) |
| `generate`, `review`, `approve`, `reject`, `report`, `list`, `show` | Replay CLI; executes no captured or generated code |
| `run` (approved tests) | A **child pytest process in your own environment**, not sandboxed |
| `reproduce --execute` | **A sandbox you choose**: `--sandbox docker` (default) or `--sandbox linux` |

Approved tests are not run in a sandbox on purpose: the sandbox does not
contain pytest or your app's dependencies, and a regression test is only
meaningful against your real environment. Protection for `run` comes from
review, the manifest hash check, environment scrubbing, timeouts and output
limits ([runner](runner.md)).

`--sandbox` never falls back. If the backend you asked for cannot provide its
isolation, the command exits non-zero and **nothing runs**.

Both backends share these guarantees: no network, a read-only workspace
mounted at `/workspace`, a writable size-limited `/tmp` that cannot execute
files, no capabilities, `no_new_privs`, uid/gid 65532, limits on processes,
memory and CPU, a time limit and a combined output cap from `[execution]`.
You choose the command; Replay never derives one from captured data.

## The Docker sandbox (`--sandbox docker`)

- Image pinned by digest (`python@sha256:...`); a tag is rejected, and so is
  `None`. The image is never pulled automatically (`--pull=never`).
- `--network=none`, read-only root filesystem, read-only workspace mount,
  `--cap-drop=ALL`, `no-new-privileges`, `--pids-limit`, `--memory`, `--cpus`,
  and a `/tmp` tmpfs (`noexec,nosuid,nodev`, 16 MiB, mode 1777).
- `REPLAY_SANDBOX_IMAGE` may point at a mirrored or locally built image for
  air-gapped hosts. It must still be a `python@sha256:<64 hex>` reference.
  `scripts/build_test_sandbox_image.py` builds such an image from the host
  interpreter; it is a test aid, not a release image.
- The container user is uid 65532, so the workspace directory must be
  readable by "others". A `0700` workspace fails with *Permission denied*
  inside the container; it is not silently read.

## The native Linux sandbox (`--sandbox linux`)

Needs Linux on x86-64, user namespaces, and a cgroup hierarchy it may create
children in (typically: run as root, or inside a delegated cgroup). No Docker.

Layers, outermost first:

1. **cgroup** (v1 or v2): `memory` (swap disabled), `pids` (64), `cpu` (1
   CPU). Every limit is written *and read back*; a limit that does not stick
   makes the backend unavailable.
2. **Process group and session**, so the whole tree can be signalled.
3. **Namespaces**: user, mount, pid, network, ipc, uts and cgroup. The network
   namespace has no interfaces. Inside, the command is pid 1 and sees no host
   processes.
4. **Mounts**: a fresh read-only tmpfs root containing only read-only binds of
   `/usr`, `/lib`, `/lib64`, `/bin`, `/sbin` (and the Python prefix if it lives
   elsewhere), a synthetic `/etc/passwd`, a minimal `/dev`, a new `/proc`, a
   writable `/tmp`, and the workspace. `pivot_root` then detaches the old
   root: no host path (home, `/etc`, `/var`, `/sys`) is reachable. Mount flags
   locked by the source (`nosuid`, `nodev`, `noexec`) are preserved.
5. **Identity**: root hosts first drop to uid 65532 and then create the user
   namespace, so the sandbox holds no host privilege and sees only what
   "others" may read. Unprivileged hosts map their own id to 65532. Every
   capability (bounding, ambient, effective, permitted) is dropped and the
   process is made non-dumpable.
6. **seccomp** (`no_new_privs` + BPF filter): denies about 60 syscalls that
   are escape or kernel-attack primitives (`mount`, `pivot_root`, `chroot`,
   `unshare`, `setns`, `ptrace`, `bpf`, `perf_event_open`, `io_uring_*`,
   `keyctl`, `kexec_*`, module loading, the new mount API, ...), makes `clone3`
   report `ENOSYS`, refuses `clone` with any `CLONE_NEW*` flag, allows only
   `AF_UNIX` sockets, and kills the process on a foreign architecture or the
   x32 ABI. The table is checked against the kernel header in the tests.
7. **Environment**: nothing is inherited from the host. The command gets
   `PATH`, `HOME=/tmp`, `LANG` and a few Python settings only.
8. **Tree kill**: on timeout or output overflow the process group is
   `SIGKILL`ed, the pid namespace is torn down, and every process left in the
   cgroup is killed; the backend reports an error if any survives. The
   command's `pdeathsig` also covers the launcher dying first.

### Failing closed

`check_availability()` runs the real pipeline once (create and verify a
cgroup, enter every namespace, pivot, drop capabilities, load seccomp, exec a
probe) and only then reports all four capabilities. Not Linux, not x86-64, no
user namespaces, cgroups that cannot be written or do not enforce limits, or
any launcher failure all produce *unavailable* with a reason, and
`execute_result` raises before starting the command. A failure after the
launcher starts (a mount, the capability drop, seccomp) is reported through a
status pipe and the command is never executed.

### Limits of the native backend

- **x86-64 only.** Syscall numbers are architecture specific; on aarch64 the
  backend reports itself unavailable rather than ship an unchecked table.
- **seccomp is a denylist** on top of the other layers, not an allowlist, so
  it is defence in depth rather than the boundary.
- It shares the host **kernel** like any container. A kernel vulnerability in
  an allowed syscall is out of scope; use Docker with gVisor/Kata if that
  matters to you.
- It is as strong as the host's namespace and cgroup support. The cgroup v2
  code path is covered by a fake-tree unit test, but has not been exercised
  against a real v2 hierarchy by the project's own test run.
- Subprocesses and threads are allowed up to the 64-process limit, as in
  Docker.
- Unprivileged hosts need a cgroup subtree they may write to (for example a
  systemd user service with `Delegate=yes`); otherwise the backend is
  unavailable.
