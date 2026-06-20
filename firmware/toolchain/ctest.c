/* ctest — validates the C -> BFLT toolchain on the FI8910W.
 * Compiled -fropi (PC-relative rodata) with no writable globals => zero relocations,
 * so it wraps with the same simple gzip-BFLT path as nshell. Prints a banner and the
 * kernel version (read from /proc/version) to its stdout (the connecting shell).
 *
 * OABI syscalls via inline swi #(0x900000+nr): write=4 read=3 open=5 close=6.
 */

static long _write(int fd, const char *b, int n) {
    register long r0 asm("r0") = fd, r1 asm("r1") = (long)b, r2 asm("r2") = n;
    asm volatile("swi #0x900004" : "+r"(r0) : "r"(r1), "r"(r2) : "memory");
    return r0;
}
static int _open(const char *p, int flags) {
    register long r0 asm("r0") = (long)p, r1 asm("r1") = flags, r2 asm("r2") = 0;
    asm volatile("swi #0x900005" : "+r"(r0) : "r"(r1), "r"(r2) : "memory");
    return r0;
}
static long _read(int fd, char *b, int n) {
    register long r0 asm("r0") = fd, r1 asm("r1") = (long)b, r2 asm("r2") = n;
    asm volatile("swi #0x900003" : "+r"(r0) : "r"(r1), "r"(r2) : "memory");
    return r0;
}
static void _close(int fd) {
    register long r0 asm("r0") = fd;
    asm volatile("swi #0x900006" : "+r"(r0) :: "memory");
}
static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }
static void puts_(const char *s) { _write(1, s, slen(s)); }

int main(int argc, char **argv) {
    puts_("ctest: hello from C, compiled to BFLT for the camera\n");
    int fd = _open("/proc/version", 0);
    if (fd >= 0) {
        char buf[256];
        long n = _read(fd, buf, sizeof(buf) - 1);
        if (n > 0) _write(1, buf, n);
        _close(fd);
    } else {
        puts_("ctest: could not open /proc/version\n");
    }
    return 0;
}
