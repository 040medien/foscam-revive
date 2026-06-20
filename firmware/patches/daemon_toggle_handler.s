@ daemon_toggle handler — injected into /bin/camera's dead MSN-SOAP code cave at 0x3c914.
@
@ Reached via the one-word BL retarget at camera.raw:0x27468 (formerly the set_msn.cgi handler
@ at 0x2e550 — MSN is dead since 2014 and set_msn is the only way to enable it, so repurposing
@ the CGI also makes the MSN client thread permanently unreachable). The dispatcher calls us as
@ `bl <handler>` with r0=conn, r1=priv, then falls through to `b 0x27928` (its "return 0"); so we
@ are entered with lr = 0x2746c and return with `pop {..,pc}`.
@
@ AUTH (mirrors the stock set_msn/upgrade handlers exactly — verified live: the dispatcher's
@ connection `priv` is NOT the user's account level (admin requests arrive with priv <= 2), so a
@ priv>2 fast-path is rare; real admin gating is a re-auth of the cam_user/cam_pwd query params):
@   cmp priv,#2; bgt work                         (connection already elevated -> proceed)
@   else: cam_user = get_query_param("cam_user"); cam_pwd = get_query_param("cam_pwd")
@         if either NULL -> not_authorized
@         priv = authenticate(cam_user, cam_pwd, conn_info(conn))   ; 0x138cc, admin -> >2
@         if priv <= 2 -> not_authorized
@ The dispatcher already 401s bad/no base creds before we run, so the cam_user/cam_pwd pair is the
@ admin confirmation (same CSRF-style double-check the stock UI uses for write CGIs).
@
@ WORK: enable = get_query_param("enable"); enable[0]=='1' -> creat else -> unlink the ramfs
@ sentinel /tmp/run/nsh.on that nsd polls; emit a 200 "ok." page. Sentinel I/O is direct OABI
@ syscalls (creat=8/close=6/unlink=10). Strings are PC-relative (adr) and thunk addresses are
@ absolute symbols resolved at link (--defsym), so the assembled .text has zero data relocations.
@ Linked at 0x3c914 so every BL/ADR offset is final.
@   get_query_param 0x25ec8  status_responder 0x26218  not_authorized 0x26078
@   conn_info 0x1497c        authenticate 0x138cc

    .text
    .arm
    .global _hstart
_hstart:
    push    {r4, r5, r6, r7, lr}
    mov     r7, r0                @ r7 = conn (survives the BL calls; camera fns save r4-r7)
    cmp     r1, #2
    bgt     work                  @ connection priv already >2 -> already admin

    adr     r0, s_camuser
    bl      get_query_param       @ cam_user
    movs    r6, r0
    beq     reject                @ missing -> not authorized
    adr     r0, s_campwd
    bl      get_query_param       @ cam_pwd
    movs    r5, r0
    beq     reject
    mov     r0, r7
    bl      conn_info             @ 0x1497c(conn) -> client/info ptr (r2 for authenticate)
    mov     r2, r0
    mov     r0, r6                @ cam_user
    mov     r1, r5                @ cam_pwd
    bl      authenticate          @ 0x138cc -> priv (admin > 2)
    cmp     r0, #2
    ble     reject                @ not admin

work:
    adr     r0, s_enable
    bl      get_query_param       @ value of ?enable= , or 0 if absent
    movs    r5, r0
    beq     ok                    @ no enable param -> ack without changing state
    ldrb    r5, [r5]              @ first char of the value
    cmp     r5, #0x31             @ '1' ?
    bne     off
    adr     r0, s_path
    mov     r1, #0x1a4            @ 0644
    swi     #0x900008             @ creat("/tmp/run/nsh.on", 0644) -> fd  (turn shell ON)
    cmp     r0, #0
    bmi     ok
    swi     #0x900006             @ close(fd)
    b       ok
off:
    adr     r0, s_path
    swi     #0x90000a             @ unlink("/tmp/run/nsh.on")            (turn shell OFF)
ok:
    mov     r0, r7                @ conn
    mov     r1, #0xc8             @ 200
    adr     r2, s_ok              @ "OK"
    adr     r3, s_body            @ "ok."
    bl      status_responder
    b       epi
reject:
    mov     r0, r7                @ conn
    bl      not_authorized
epi:
    pop     {r4, r5, r6, r7, pc}  @ return into 0x2746c -> b 0x27928

s_camuser:  .asciz "cam_user"
s_campwd:   .asciz "cam_pwd"
s_enable:   .asciz "enable"
s_path:     .asciz "/tmp/run/nsh.on"
s_ok:       .asciz "OK"
s_body:     .asciz "ok."
    .align  2
