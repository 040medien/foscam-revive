@ nshell — sentinel-gated bind shell for FI8910W (uClinux 2.4.20, ARMv4, no-MMU). DEBUG.
@ Launched directly by /bin/init (the proven-reliable launch path — no nsd, no vfork).
@
@ OFF BY DEFAULT, reliable OFF: it only binds TCP *:9999 while the ramfs sentinel
@ /tmp/run/nsh.on exists (created/removed by the admin toggle, set_msn.cgi?enable=1/0).
@   - sentinel absent  -> sleep 2 s, do NOT listen (=> :9999 closed).
@   - sentinel present -> socket/bind/listen, then NON-BLOCKING accept that re-checks the
@     sentinel every ~1 s; if it disappears (enable=0) we close the listener within ~1-2 s and
@     go back to idle. So enable=0 reliably closes :9999 without a reboot; and /tmp being ramfs
@     means every reboot starts off.
@   - on a connection -> dup2 + execve(/bin/sh) (single session per spawn; no fork on no-MMU).
@
@ OABI swi #(0x900000+nr). socketcall(102): SOCKET=1 BIND=2 LISTEN=4 ACCEPT=5.
@ open=5 close=6 fcntl=55 dup2=63 nanosleep=162 execve=11 exit=1. No relocations (the sentinel
@ path and "/bin/sh" are built on the stack from literal-pool constants; everything else is
@ PC-relative or register-passed).
@
@ frame (sub sp,#96): [0..15] sockaddr/timespec/"/bin/sh"  [16..27] socketcall args / argv
@                     [32..47] accept peeraddr  [48..51] addrlen  [64..79] "/tmp/run/nsh.on"

    .text
    .arm
    .global _start
_start:
    sub     sp, sp, #96
    @ build "/tmp/run/nsh.on\0" once at [sp+64]
    ldr     r2, =0x706d742f         @ "/tmp"
    str     r2, [sp, #64]
    ldr     r2, =0x6e75722f         @ "/run"
    str     r2, [sp, #68]
    ldr     r2, =0x68736e2f         @ "/nsh"
    str     r2, [sp, #72]
    ldr     r2, =0x006e6f2e         @ ".on\0"
    str     r2, [sp, #76]

outer:                              @ ---- idle: wait for the sentinel before binding ----
    add     r0, sp, #64
    mov     r1, #0                  @ O_RDONLY
    mov     r2, #0
    swi     #0x900005               @ open(sentinel)
    cmp     r0, #0
    bmi     sleep2                   @ absent -> stay off
    swi     #0x900006               @ close(fd)
    b       do_bind

sleep2:
    mov     r2, #2
    str     r2, [sp, #0]            @ tv_sec = 2
    mov     r2, #0
    str     r2, [sp, #4]            @ tv_nsec = 0
    add     r0, sp, #0
    mov     r1, #0
    swi     #0x9000a2               @ nanosleep
    b       outer

do_bind:                            @ ---- sentinel present: bind :9999 ----
    mov     r0, #1                  @ socket(AF_INET, SOCK_STREAM, 0)
    add     r1, sp, #16
    mov     r2, #2
    str     r2, [r1, #0]
    mov     r2, #1
    str     r2, [r1, #4]
    mov     r2, #0
    str     r2, [r1, #8]
    swi     #0x900066
    cmp     r0, #0
    bmi     sleep2                   @ socket failed -> retry from idle
    mov     r4, r0                  @ r4 = listen fd

    ldr     r2, =0x0F270002         @ sockaddr_in: AF_INET, port 9999 (BE), INADDR_ANY
    str     r2, [sp, #0]
    mov     r2, #0
    str     r2, [sp, #4]
    str     r2, [sp, #8]
    str     r2, [sp, #12]

    mov     r0, #2                  @ bind(fd, &sockaddr, 16)
    add     r1, sp, #16
    str     r4, [r1, #0]
    add     r2, sp, #0
    str     r2, [r1, #4]
    mov     r2, #16
    str     r2, [r1, #8]
    swi     #0x900066
    cmp     r0, #0
    bne     bind_fail

    mov     r0, #4                  @ listen(fd, 1)
    add     r1, sp, #16
    str     r4, [r1, #0]
    mov     r2, #1
    str     r2, [r1, #4]
    swi     #0x900066
    cmp     r0, #0
    bne     bind_fail

    mov     r0, r4                  @ fcntl(fd, F_SETFL, O_NONBLOCK)
    mov     r1, #4
    mov     r2, #0x800
    swi     #0x900037
    b       accept_loop

bind_fail:
    mov     r0, r4
    swi     #0x900006               @ close(fd)
    b       sleep2

accept_loop:                        @ ---- listening: poll sentinel + non-blocking accept ----
    add     r0, sp, #64
    mov     r1, #0
    mov     r2, #0
    swi     #0x900005               @ open(sentinel)
    cmp     r0, #0
    bmi     stop_listen             @ gone (enable=0) -> stop listening
    swi     #0x900006

    mov     r2, #16                 @ accept(fd, &peer[sp+32], &addrlen[sp+48]=16)
    str     r2, [sp, #48]
    mov     r0, #5
    add     r1, sp, #16
    str     r4, [r1, #0]
    add     r2, sp, #32
    str     r2, [r1, #4]
    add     r2, sp, #48
    str     r2, [r1, #8]
    swi     #0x900066
    cmp     r0, #0
    bpl     serve                   @ r0 >= 0: got a connection

    mov     r2, #1                  @ no connection yet -> sleep 1 s, re-check
    str     r2, [sp, #0]
    mov     r2, #0
    str     r2, [sp, #4]
    add     r0, sp, #0
    mov     r1, #0
    swi     #0x9000a2
    b       accept_loop

stop_listen:
    mov     r0, r4
    swi     #0x900006               @ close(listen fd)
    b       outer

serve:
    mov     r4, r0                  @ r4 = connfd
    mov     r0, r4
    mov     r1, #0
    swi     #0x90003f               @ dup2(connfd, 0)
    mov     r0, r4
    mov     r1, #1
    swi     #0x90003f
    mov     r0, r4
    mov     r1, #2
    swi     #0x90003f
    ldr     r2, =0x6e69622f         @ execve("/bin/sh", {"/bin/sh",0}, 0)
    str     r2, [sp, #0]
    ldr     r2, =0x0068732f
    str     r2, [sp, #4]
    add     r0, sp, #0
    str     r0, [sp, #16]
    mov     r2, #0
    str     r2, [sp, #20]
    add     r1, sp, #16
    mov     r2, #0
    swi     #0x90000b               @ execve
    mov     r0, #0
    swi     #0x900001               @ exit
    .ltorg
