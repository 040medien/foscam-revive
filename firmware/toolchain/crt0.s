@ crt0 for FI8910W flat binaries (uClinux 2.4.20, ARMv4, no-MMU, OABI).
@ binfmt_flat sets up the stack as [argc][argv0..][NULL][envp..][NULL] and enters here.
@ Read argc/argv, call main(argc, argv), then exit(main's return).
    .text
    .arm
    .global _start
_start:
    ldr     r0, [sp]            @ argc
    add     r1, sp, #4          @ argv
    bl      main
    swi     #0x900001           @ exit(r0)  (OABI: nr 1)
1:  b       1b
