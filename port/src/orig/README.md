# Translated decompiled functions (`gh.orig`)

This directory contains the translated Guitar Hero II PS2 function bodies. It was split out of the former monolithic `port/src/original.blood` so that translations can be reviewed, tested, and extended without one 10 MB file.

## Rules for new work

- Every file declares `namespace gh.orig` at the top and is compiled by the Blood package automatically.
- **New agent/wave work must go into a new file** such as `wave15_a.blood` (one file per agent/task). Do not append to an existing file unless you are deliberately fixing that file; this keeps parallel branches conflict-free.
- Give each translated original function an address-owning doc heading (`/// FUN_<addr>: ...`) or an address-suffixed name (`..._<addr>`), and add Blood `test "..."` blocks near the implementation.
- Run `tools/verify_port.sh` before committing. Do not commit generated assets/binaries or `decomp/translation_audit.*` from agent worktrees; the master merge refresh updates the audit.

## Files in this directory

| File | Lines | Functions | Tests | FUN range |
|---|---:|---:|---:|---|
| `translated_00.blood` | 14999 | 771 | 118 | `FUN_00100e98` .. `FUN_003171a0` |
| `translated_01.blood` | 15012 | 1046 | 125 | `FUN_00100af0` .. `FUN_003d5510` |
| `translated_02.blood` | 15010 | 2369 | 65 | `FUN_00101130` .. `FUN_003d7220` |
| `translated_03.blood` | 15012 | 1002 | 143 | `FUN_00100000` .. `FUN_003d82c8` |
| `translated_04.blood` | 15109 | 1672 | 92 | `FUN_00101ec0` .. `FUN_003d7220` |
| `translated_05.blood` | 15002 | 681 | 60 | `FUN_00101ec0` .. `FUN_003d7220` |
| `translated_06.blood` | 15006 | 841 | 287 | `FUN_00101258` .. `FUN_003dfad8` |
| `translated_07.blood` | 15065 | 611 | 50 | `FUN_00101130` .. `FUN_003d7220` |
| `translated_08.blood` | 15009 | 350 | 17 | `FUN_00101ec0` .. `FUN_003d7220` |
| `translated_09.blood` | 15091 | 319 | 10 | `FUN_00076460` .. `FUN_003e0010` |
| `translated_10.blood` | 15183 | 253 | 11 | `FUN_00101ec0` .. `FUN_003d7220` |
| `translated_11.blood` | 15005 | 346 | 26 | `FUN_00101ec0` .. `FUN_003d7220` |
| `translated_12.blood` | 15004 | 389 | 11 | `FUN_00101068` .. `FUN_003d7220` |
| `translated_13.blood` | 15126 | 389 | 29 | `FUN_00101068` .. `FUN_003d7220` |
| `translated_14.blood` | 15046 | 231 | 78 | `FUN_00101218` .. `FUN_003d7220` |
| `translated_15.blood` | 15051 | 162 | 134 | `FUN_00101ec0` .. `FUN_003d7220` |
| `translated_16.blood` | 12938 | 159 | 116 | `FUN_00101130` .. `FUN_003d7220` |

The split is intentionally by stable line-order chunks (the original early hand-written helpers first, followed by the append-only wave translations). `tools/port_status.py` and `tools/translation_audit.py` scan `port/src/orig/*.blood` automatically.
