/* nsd — nshell supervisor for the FI8910W (uClinux 2.4.20, ARMv4, no-MMU, OABI).
 *
 * Polls the ramfs sentinel /tmp/run/nsh.on every ~2 s and runs exactly one /bin/nshell:
 *   - sentinel present & no child  -> spawn /bin/nshell (vfork+execve)
 *   - sentinel absent  & child up  -> kill(child, SIGTERM) and reap it
 *   - child exited on its own       -> reaped (WNOHANG) so the next toggle respawns it
 *
 * /tmp is ramfs, so the sentinel is absent at every boot => the shell is OFF by default and
 * every reboot disables it. nsd is launched from /bin/init (`/bin/nsd &`) in place of the old
 * direct `/bin/nshell &`. The admin UI toggle (set_msn.cgi handler, separate patch) creates /
 * unlinks the sentinel; nsd is the only thing that ever execs the shell.
 *
 * no-MMU => no fork(); the spawn primitive is vfork()+execve(), the same path sh/init use to
 * launch camera. Built freestanding with firmware/toolchain/fltcc.py: -fropi + stack-only locals
 * => zero relocations, so it wraps with the proven gzip-BFLT path (like nshell/ctest).
 *
 * OABI syscalls via swi #(0x900000+nr):
 *   exit=1 read=3 write=4 open=5 close=6 waitpid=7 execve=11 kill=37 mkdir=39 nanosleep=162 vfork=190
 */

#define O_RDONLY 0
#define WNOHANG 1
#define SIGTERM 15
#define POLL_SECS 2

static int _open(const char *p, int flags) {
    register long r0 asm("r0") = (long)p, r1 asm("r1") = flags, r2 asm("r2") = 0;
    asm volatile("swi #0x900005" : "+r"(r0) : "r"(r1), "r"(r2) : "memory");
    return (int)r0;
}
static void _close(int fd) {
    register long r0 asm("r0") = fd;
    asm volatile("swi #0x900006" : "+r"(r0) :: "memory");
}
static int _waitpid(int pid, int *status, int options) {
    register long r0 asm("r0") = pid, r1 asm("r1") = (long)status, r2 asm("r2") = options;
    asm volatile("swi #0x900007" : "+r"(r0) : "r"(r1), "r"(r2) : "memory");
    return (int)r0;
}
static int _kill(int pid, int sig) {
    register long r0 asm("r0") = pid, r1 asm("r1") = sig;
    asm volatile("swi #0x900025" : "+r"(r0) : "r"(r1) : "memory");
    return (int)r0;
}
static int _mkdir(const char *p, int mode) {
    register long r0 asm("r0") = (long)p, r1 asm("r1") = mode;
    asm volatile("swi #0x900027" : "+r"(r0) : "r"(r1) : "memory");
    return (int)r0;
}
static void _nanosleep(int secs) {
    long ts[2]; ts[0] = secs; ts[1] = 0;           /* {tv_sec, tv_nsec} on the stack */
    register long r0 asm("r0") = (long)ts, r1 asm("r1") = 0;
    asm volatile("swi #0x9000a2" : "+r"(r0) : "r"(r1) : "memory");
}

/* vfork()+execve(path, argv, NULL) in one asm block. On the child side (vfork -> r0==0) we
 * never return to C: we exec, and on failure exit(127). So the compiler never sees vfork's
 * double-return across the (shared, no-MMU) C stack. Returns the child pid to the parent. */
__attribute__((noinline))
static int spawn(const char *path, char **argv) {
    register long ret asm("r0");
    register const char *p asm("r4") = path;
    register char **a asm("r5") = argv;
    asm volatile(
        "swi   #0x9000be      \n"   /* vfork -> r0 = child pid (parent) or 0 (child) */
        "cmp   r0, #0          \n"
        "bne   1f              \n"   /* parent: pid already in r0 */
        "mov   r0, r4          \n"   /* child: path */
        "mov   r1, r5          \n"   /*        argv */
        "mov   r2, #0          \n"   /*        envp = NULL */
        "swi   #0x90000b       \n"   /* execve */
        "mov   r0, #127        \n"   /* exec failed -> exit(127) */
        "swi   #0x900001       \n"
        "1:                    \n"
        : "=r"(ret)
        : "r"(p), "r"(a)
        : "r1", "r2", "memory", "cc");
    return (int)ret;
}

static int sentinel_present(void) {
    int fd = _open("/tmp/run/nsh.on", O_RDONLY);
    if (fd < 0) return 0;
    _close(fd);
    return 1;
}

int main(int argc, char **argv) {
    (void)argc; (void)argv;
    char *child_argv[2];
    int child = 0;                 /* 0 == no shell running */
    int status;

    _mkdir("/tmp/run", 0755);      /* the sentinel dir; harmless if it already exists */

    for (;;) {
        if (child) {               /* reap a shell that exited on its own (one conn/boot) */
            if (_waitpid(child, &status, WNOHANG) == child) child = 0;
        }
        int on = sentinel_present();
        if (on && child == 0) {
            child_argv[0] = "/bin/nshell";
            child_argv[1] = 0;
            child = spawn("/bin/nshell", child_argv);
            if (child < 0) child = 0;          /* vfork failed; retry next tick */
        } else if (!on && child != 0) {
            _kill(child, SIGTERM);
            _waitpid(child, &status, 0);       /* blocking reap */
            child = 0;
        }
        _nanosleep(POLL_SECS);
    }
    return 0;
}
