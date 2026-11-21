# OpenIPC compatibility evaluation — FI8910W

**Verdict: NO-GO.** OpenIPC cannot run on the Foscam FI8910W.

## Why

OpenIPC is a modern Linux + Buildroot firmware targeting SoCs with MMU and 3.x+ kernels. The full supported-SoC list (per [openipc.org/supported-hardware/full-list](https://openipc.org/supported-hardware/full-list)) covers:

> Allwinner V831 · Ambarella S2L/S3L · Anyka AK39xx · Fullhan FH8x · Goke GK7x · GrainMedia GM8135/8136 · HiSilicon Hi35xx · Ingenic T10/T2x/T3x/T4x · MStar MSC31xx · Novatek NT98x · Rockchip RV11xx · SigmaStar SSCxxx · TI DM365 · Xiongmai XM5xx

The FI8910W is built around:

| Layer | What we have | What OpenIPC expects |
| --- | --- | --- |
| CPU | ARM Faraday core (FA5xx/FA6xx family), **no MMU** | ARM with MMU (Cortex-A or ARM11) |
| Kernel | uClinux 2.4.20 (2002 vintage) | Linux 3.x or newer |
| Userland | BFLT flat binaries, gcc 3.0 | ELF, modern toolchain (Buildroot/Yocto) |
| SoC | Winbond W90Nxx-class | None of the supported families |
| WiFi | Ralink (USB or memory-mapped) | Typically built into the SoC |

These mismatches are not surmountable by patching — uClinux/no-MMU support would require a wholly different kernel branch than what OpenIPC builds. OpenIPC's build system (Buildroot recipes per SoC) has no hooks for MMU-less ARM.

## What this means for our project

We continue on the existing path:
- **No firmware swap.** Boa stays.
- **Web-UI replacement** via `/upgrade_htmls.cgi` is still the right approach (Task #4).
- **Home Assistant integration** is done HA-native (`rest:` / `rest_command:` in `ha-config/`), talking to the camera directly — no sidecar.
- Ghidra-based exploration of `/bin/camera` remains valuable if we want deeper control (e.g., neutering the credential leak in `get_params.cgi`).

## When OpenIPC would be relevant

If a future camera in the household is HiSilicon Hi35xx, SigmaStar SSCxxx, or Ingenic T-series (very common in cheap modern IP cams from AliExpress), it's worth re-evaluating. The OpenIPC flashing path then is well-documented; see [installation guide](https://github.com/OpenIPC/wiki/blob/master/en/installation.md).
