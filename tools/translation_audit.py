#!/usr/bin/env python3
"""Static audit of translation depth for port/src/orig/*.blood.

This is a *triage* tool, not a proof of correctness. It:
  1. Parses every top-level Blood function and its associated comment block(s).
  2. Maps each decompiled FUN_<addr> from decomp/out3/functions.tsv to the
     implementation function(s) that name/document it.
  3. Classifies implementation functions as:
       FULL    - no modeling abstraction signals detected
       MODELED - modeling abstractions present (supplied results, call counters,
                 virtual-call substitutes, word/field models, approximations)
                 but with substantive retained control flow/data logic
       STUB    - dominated by counter/supplied-result bookkeeping, or no
                 standalone implementation was found
  4. Measures reachability from the playable game path (game/state/draw.blood)
     through translated gh.orig calls so gameplay-critical modeled/stub functions
     can be reviewed first.
  5. Parses original decompiled.c sizes/line counts for prioritization.

Outputs:
  decomp/translation_audit.json
  decomp/translation_audit.md
"""
from __future__ import annotations

import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIG_DIR = os.path.join(ROOT, "port/src/orig")
ORIGINAL_GLOB = os.path.join(ORIG_DIR, "*.blood")


def original_source_paths():
    import glob
    paths = sorted(glob.glob(ORIGINAL_GLOB))
    if not paths:
        paths = [os.path.join(ROOT, "port/src/original.blood")]
    return paths


def load_original_text():
    parts = []
    for path in original_source_paths():
        parts.append("// ==== ORIG FILE: " + os.path.basename(path) + " ====\n" + open(path, encoding="utf-8").read())
    return "\n\n__ORIG_FILE_BOUNDARY__\n\n".join(parts)
FUNCTIONS_TSV = os.path.join(ROOT, "decomp/out3/functions.tsv")
DECOMPILED_C = os.path.join(ROOT, "decomp/full3/decompiled.c")
OUT_JSON = os.path.join(ROOT, "decomp/translation_audit.json")
OUT_MD = os.path.join(ROOT, "decomp/translation_audit.md")

PREFIX_RE = re.compile(r"^(sub[0-9]+[a-z]?)")
HEX_TOKEN_RE = re.compile(r"(?:^|_)([0-9a-fA-F]{4,8})(?=_|$)")


def prefix_group(name: str) -> str:
    m = PREFIX_RE.match(name)
    return m.group(1) if m else "early"


def strip_line_comments(text: str) -> str:
    """Remove // comments while respecting simple string/char literals."""
    out = []
    for line in text.splitlines():
        i = 0
        in_str = False
        in_chr = False
        esc = False
        cut = len(line)
        while i < len(line):
            c = line[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif in_chr:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == "'":
                    in_chr = False
            else:
                if c == '"':
                    in_str = True
                elif c == "'":
                    in_chr = True
                elif c == "/" and i + 1 < len(line) and line[i + 1] == "/":
                    cut = i
                    break
            i += 1
        out.append(line[:cut])
    return "\n".join(out)


def code_only(text: str) -> str:
    text = strip_line_comments(text)
    text = re.sub(r'"(?:\\.|[^"\\])*"', '""', text)
    text = re.sub(r"'(?:\\.|[^'\\])'", "''", text)
    return text


def parse_blood_functions(text: str, keep_pos: bool = True):
    """Return list of top-level fn dicts with brace-matched body spans."""
    lines = text.splitlines()
    funcs = []
    i = 0
    while i < len(lines):
        m = re.match(r"^(pub )?fn (\w+)", lines[i])
        if m:
            start = i
            depth = 0
            seen = False
            j = i
            while j < len(lines):
                code = code_only(lines[j])
                for ch in code:
                    if ch == "{":
                        depth += 1
                        seen = True
                    elif ch == "}":
                        depth -= 1
                if seen and depth == 0:
                    end = j
                    break
                j += 1
            else:
                end = len(lines) - 1
            # Join multi-line signature header until '{'
            sig_end = i
            while sig_end <= end and "{" not in lines[sig_end]:
                sig_end += 1
            sig = " ".join(lines[i : min(sig_end, i + 8) + 1])
            funcs.append(
                {
                    "name": m.group(2),
                    "start": start,
                    "end": end,
                    "sig_line": sig,
                    "body": "\n".join(lines[start : end + 1]),
                    "doc": "",
                    "blocks": [],
                }
            )
            i = end + 1
        else:
            i += 1
    return funcs, lines


def find_comment_blocks(lines):
    blocks = []
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("//"):
            a = i
            while i < len(lines) and lines[i].lstrip().startswith("//"):
                i += 1
            blocks.append((a, i - 1))
        else:
            i += 1
    return blocks


def next_top_func_after_block(lines, ce, func_start_set):
    """Find the first top-level fn after a comment block, allowing attributes,
    constants, and struct/enum declarations to intervene, but requiring the
    block to be directly adjacent to the following declaration (section
    headers have a blank line after and are rejected)."""
    if ce + 1 >= len(lines) or not lines[ce + 1].strip():
        return None
    i = ce + 1
    while i < len(lines):
        s = lines[i].strip()
        if not s or s.startswith("@") or s.startswith("//"):
            i += 1
            continue
        if re.match(r"^(pub )?(struct|enum) \w+", s):
            depth = 0
            seen = False
            while i < len(lines):
                code = code_only(lines[i])
                for ch in code:
                    if ch == "{":
                        depth += 1
                        seen = True
                    elif ch == "}":
                        depth -= 1
                if seen and depth == 0:
                    i += 1
                    break
                i += 1
            continue
        if re.match(r"^(pub )?(const|type) ", s):
            i += 1
            continue
        if re.match(r"^test ", s):
            return None
        if i in func_start_set:
            return i
        return None
    return None


def associate_docs(funcs, lines, blocks):
    by_start = {f["start"]: i for i, f in enumerate(funcs)}
    for a, b in blocks:
        ns = next_top_func_after_block(lines, b, by_start)
        if ns is None:
            continue
        idx = by_start[ns]
        funcs[idx]["blocks"].append((a, b))
    for f in funcs:
        f["doc"] = "\n".join(
            "\n".join(lines[a : b + 1]) for a, b in f["blocks"]
        )


def block_plain_lines(lines, a, b):
    return [
        re.sub(r"^/+", "", lines[q]).strip()
        for q in range(a, b + 1)
        if lines[q].strip()
    ]


# --- modeling-signal heuristics -------------------------------------------------
DOC_MODEL_RE = re.compile(
    r"\b("
    r"modell?ed|modelling|modeling|"
    r"supplied\s+(?:results?|here|by|as|ext|lookup|input|value|out)|"
    r"supplied[- ]result\w*|"
    r"call[- ]count(?:er)?s?|counted\s+(?:here|as)|"
    r"stub|placeholder|approximat\w*|simplified|shallow|synthetic|fake"
    r")\b",
    re.I,
)
SUPPLIED_PARAM_RE = re.compile(
    r"\b(?:supplied\w*|\w+_res\d*|\w+_result|\w+_given|result_\w+|res_\w+)\s*:",
    re.I,
)
COUNTER_FIELD_WRITE_RE = re.compile(
    r"\.\w*(?:calls\w*|call_count|last_(?:arg|code|helper|detach_id|vt|call)\w*|result\d*)"
    r"\s*(?:\+=|=)",
    re.I,
)
VCALL_CALL_RE = re.compile(r"\b\w*vcall\w*\s*\(", re.I)
EXPLICIT_STUB_DOC_RE = re.compile(
    r"\b(stub|placeholder|counter[- ]only|counter only)\b", re.I
)


def classify_function(f: dict, addr_owner=None):
    raw_doc = f["doc"]
    body_raw = f["body"]
    body = code_only(body_raw)
    body_lines = [l.strip() for l in body.splitlines()[1:-1] if l.strip()]
    nlines = max(1, len(body_lines))
    doc_and_comments = raw_doc + "\n" + "\n".join(
        re.findall(r"//.*", body_raw)
    )

    doc_model = bool(DOC_MODEL_RE.search(doc_and_comments))
    supplied_param = bool(SUPPLIED_PARAM_RE.search(f["sig_line"]))
    counter_write = bool(COUNTER_FIELD_WRITE_RE.search(body))
    vcall_call = bool(VCALL_CALL_RE.search(body))

    model_lines = sum(
        1
        for l in body_lines
        if COUNTER_FIELD_WRITE_RE.search(l) or VCALL_CALL_RE.search(l)
    )
    branches = len(re.findall(r"\b(if|while|for|match)\b", body))
    loops = len(re.findall(r"\b(while|for)\b", body))
    arith = len(
        re.findall(
            r"(?<![A-Za-z0-9_])(?:<<|>>|\+|-|\*|/|%|&|\||\^|==|!=|<=|>=)(?![A-Za-z0-9_])",
            body,
        )
    )
    marked = doc_model or supplied_param or counter_write or vcall_call

    explicit_stub_doc = bool(EXPLICIT_STUB_DOC_RE.search(doc_and_comments))
    ratio = model_lines / nlines
    stub = False
    if marked:
        if ratio >= 0.5 and loops == 0 and branches <= 3 and arith <= nlines + 2:
            stub = True
        elif nlines <= 2 and (supplied_param or counter_write or vcall_call) and branches <= 1:
            stub = True
        elif explicit_stub_doc and nlines <= 4:
            stub = True
        elif vcall_call and nlines <= 6 and loops == 0 and branches <= 1 and arith <= 4:
            stub = True

    if not marked:
        category = "FULL"
    elif stub:
        category = "STUB"
    else:
        category = "MODELED"

    signals = []
    if doc_model:
        signals.append("model_doc")
    if supplied_param:
        signals.append("supplied_result_param")
    if counter_write:
        signals.append("call_counter_fields")
    if vcall_call:
        signals.append("vcall_substitute")
    if explicit_stub_doc:
        signals.append("explicit_stub_doc")

    # Port-side complexity metrics
    return {
        "category": category,
        "signals": signals,
        "marked": marked,
        "doc_model": doc_model,
        "supplied_param": supplied_param,
        "counter_write": counter_write,
        "vcall_call": vcall_call,
        "explicit_stub_doc": explicit_stub_doc,
        "model_lines": model_lines,
        "model_line_ratio": round(ratio, 3),
        "body_nlines": nlines,
        "branches": branches,
        "loops": loops,
        "arith_ops": arith,
        "has_model_words_array": bool(
            re.search(r"\.(?:words|fwords|outw|ids|vals|keys|links|present)\b", body)
        ),
    }


# --- original decompiled.c metrics ----------------------------------------------
def parse_decompiled_metrics():
    metrics = {}
    cur = None
    buf = []
    marker = re.compile(
        r"^//===== FUN_([0-9a-fA-F]{8}) @ ([0-9a-fA-F]{8}) size=(\d+) ====="
    )
    with open(DECOMPILED_C, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = marker.match(line)
            if m:
                if cur:
                    metrics[cur] = summarize_c(buf)
                cur = m.group(1).lower()
                buf = []
            elif cur:
                buf.append(line)
    if cur:
        metrics[cur] = summarize_c(buf)
    return metrics


def summarize_c(buf):
    body = "".join(buf)
    code = code_only(body)
    nonblank = [l for l in body.splitlines() if l.strip()]
    calls = len(re.findall(r"\bFUN_[0-9a-fA-F]{8}\s*\(", body))
    control = len(
        re.findall(
            r"\b(if|else|for|while|do|switch|goto|case)\b", code
        )
    )
    assigned = len(
        re.findall(r"(?<![=!<>])=(?!=)", code)
    )
    return {
        "c_lines": len(nonblank),
        "c_calls": calls,
        "c_control": control,
        "c_assigns": assigned,
    }


# --- main parse/mapping ---------------------------------------------------------
def build_audit():
    with open(FUNCTIONS_TSV, encoding="utf-8") as fh:
        rows = [l.rstrip("\n").split("\t") for l in fh if l.strip()]
    total_rows = rows[1:]
    all_addrs = {r[0].lower() for r in total_rows}
    decomp = parse_decompiled_metrics()

    raw = load_original_text()
    funcs, lines = parse_blood_functions(raw)
    blocks = find_comment_blocks(lines)
    associate_docs(funcs, lines, blocks)

    for f in funcs:
        f["metrics"] = classify_function(f)

    # Function lookup
    name_to_indices = collections.defaultdict(list)
    for i, f in enumerate(funcs):
        name_to_indices[f["name"]].append(i)

    # --- ownership mapping -----------------------------------------------------
    owned = collections.defaultdict(set)

    # 1) Address embedded in function name (full 8 hex, or 4-6 hex suffix).
    for i, f in enumerate(funcs):
        name_toks = HEX_TOKEN_RE.findall(f["name"])
        for ti, tok in enumerate(name_toks):
            tok = tok.lower()
            if not re.search(r"[0-9]", tok):
                continue
            if len(tok) == 8 and tok in all_addrs:
                owned[tok].add(i)
                continue
            # Short address suffixes are only reliable when they are the
            # trailing token of a wrapper name (e.g. `..._on_3860`).
            if ti != len(name_toks) - 1:
                continue
            near = "\n".join(lines[max(0, f["start"] - 25) : f["start"]])
            mentioned = {
                x.lower()
                for x in re.findall(r"FUN_([0-9a-fA-F]{8})", near)
            }
            matches = {a for a in all_addrs if a.endswith(tok)}
            hinted = matches & mentioned
            if len(hinted) == 1:
                owned[next(iter(hinted))].add(i)
            elif len(matches) == 1:
                owned[next(iter(matches))].add(i)

    # 2) Doc headings and shared-body prose docs.
    for i, f in enumerate(funcs):
        for a, b in f["blocks"]:
            plain = block_plain_lines(lines, a, b)
            if not plain:
                continue
            first = plain[0]
            first_no_paren = re.sub(r"\([^)]*\)", "", first)
            if re.match(r"^FUN_", first_no_paren):
                # Heading: only leading FUN addresses before ':' own the function.
                heading = first_no_paren.split(":", 1)[0]
                for x in re.findall(r"FUN_([0-9a-fA-F]{8})", heading):
                    if x.lower() in all_addrs:
                        owned[x.lower()].add(i)
            else:
                # Shared-body / prose description: own addresses in the block
                # unless the line clearly names them as a callee.
                for q in range(a, b + 1):
                    l = lines[q]
                    for m in re.finditer(r"FUN_([0-9a-fA-F]{8})", l):
                        a2 = m.group(1).lower()
                        if a2 not in all_addrs:
                            continue
                        pre = l[: m.start()].lower()
                        if re.search(
                            r"(calling|calls?|via|through|using|from|helper|delegates?|wrapper|invokes?|runs?|returns?|produces?)\s*\(?\s*$|->\s*$|=>\s*$",
                            pre,
                        ):
                            continue
                        owned[a2].add(i)

    # Manual mappings for early hand-written representations. The song and
    # character providers now have dedicated owners in translated_00
    # (song_provider_rebuild_00117448 and character_provider_ctor_0011a4f8),
    # so no manual entries remain.
    MANUAL_MAP = {}

    addr_records = {}
    for a in all_addrs:
        owners = sorted(owned.get(a, set()))
        manual = None
        if not owners and a in MANUAL_MAP:
            names, cat, note = MANUAL_MAP[a]
            manual = {"category": cat, "functions": names, "note": note}
            owner_records = []
        else:
            owner_records = [
                {
                    "name": funcs[i]["name"],
                    "category": funcs[i]["metrics"]["category"],
                    "signals": funcs[i]["metrics"]["signals"],
                    "body_nlines": funcs[i]["metrics"]["body_nlines"],
                    "model_line_ratio": funcs[i]["metrics"]["model_line_ratio"],
                }
                for i in owners
            ]
        if manual:
            category = manual["category"]
            primary_functions = manual["functions"]
            standalone = True
            note = manual["note"]
        elif owners:
            # If several functions cover one address (shared wrapper/helper
            # grouping), classify by the most substantive implementation
            # (largest non-comment body). Keep all coverers in the record.
            rank = {"FULL": 0, "MODELED": 1, "STUB": 2}
            primary = max(
                owner_records,
                key=lambda r: (r["body_nlines"], -rank[r["category"]]),
            )
            category = primary["category"]
            primary_functions = [r["name"] for r in owner_records]
            standalone = True
            note = "" if len(owner_records) == 1 else f"primary={primary['name']}"
        else:
            category = "STUB"
            primary_functions = []
            standalone = False
            note = "no dedicated function found (callee/comment-only or modeled inline)"

        info = decomp.get(a, {"c_lines": 0, "c_calls": 0, "c_control": 0, "c_assigns": 0})
        addr_records[a] = {
            "address": a,
            "category": category,
            "standalone_impl": standalone,
            "functions": primary_functions,
            "owners": owner_records,
            "note": note,
            "orig_lines": info["c_lines"],
            "orig_calls": info["c_calls"],
            "orig_control": info["c_control"],
        }

    # --- active gameplay call graph -------------------------------------------
    non_original = []
    for fn in ("game.blood", "state.blood", "draw.blood", "font_meta.blood", "songs_meta.blood"):
        p = os.path.join(ROOT, "port/src", fn)
        if os.path.exists(p):
            non_original.append(open(p, encoding="utf-8").read())

    # Calls in original.blood are bare names; calls from other files use gh.orig.<name>
    file_funcs = {}
    other_blood_files = ["game.blood", "state.blood", "draw.blood"]
    for fn in other_blood_files:
        p = os.path.join(ROOT, "port/src", fn)
        if os.path.exists(p):
            fns, _ = parse_blood_functions(open(p, encoding="utf-8").read())
            file_funcs[fn] = fns

    orig_names = set(name_to_indices)
    edges = collections.defaultdict(set)
    for f in funcs:
        body = code_only(f["body"])
        # strip signature before finding calls
        if "{" in body:
            body = body.split("{", 1)[1]
        calls = set(re.findall(r"(?<![\w.])([A-Za-z_]\w*)\s*\(", body))
        calls |= set(re.findall(r"gh\.orig\.([A-Za-z_]\w*)", body))
        for c in calls:
            if c in orig_names and c != f["name"]:
                edges[f["name"]].add(c)

    roots = set()
    for text in non_original:
        roots |= set(re.findall(r"gh\.orig\.([A-Za-z_]\w*)", text))
    roots = {r for r in roots if r in orig_names}

    active_names = set(roots)
    q = collections.deque(roots)
    while q:
        n = q.popleft()
        for nxt in edges.get(n, ()):
            if nxt not in active_names:
                active_names.add(nxt)
                q.append(nxt)

    active_addr = set()
    for a, rec in addr_records.items():
        if any(fn in active_names for fn in rec["functions"]):
            active_addr.add(a)

    # --- summaries -------------------------------------------------------------
    priority_label = {
        ("FULL", True): "GREEN - full/no modeling signals",
        ("MODELED", True): "AMBER - modeled/simplified; review if gameplay-critical",
        ("STUB", True): "RED - counter/supplied-result stub",
        ("STUB", False): "RED - no standalone implementation found",
    }

    # Review queues
    def score_addr(a):
        rec = addr_records[a]
        return (rec["orig_lines"] * 2 + rec["orig_calls"] * 5 + rec["orig_control"],
                rec["orig_lines"], rec["orig_calls"])

    top_active_flagged = sorted(
        [a for a in active_addr if addr_records[a]["category"] in ("MODELED", "STUB")],
        key=score_addr,
        reverse=True,
    )[:40]
    top_overall_stub = sorted(
        [a for a, r in addr_records.items() if r["category"] == "STUB" and r["standalone_impl"]],
        key=score_addr,
        reverse=True,
    )[:40]
    top_no_standalone = sorted(
        [a for a, r in addr_records.items() if not r["standalone_impl"]],
        key=score_addr,
        reverse=True,
    )[:40]

    category_counts = collections.Counter(r["category"] for r in addr_records.values())
    standalone_counts = collections.Counter(
        (r["category"], r["standalone_impl"]) for r in addr_records.values()
    )
    active_category_counts = collections.Counter(
        addr_records[a]["category"] for a in active_addr
    )

    range_groups = collections.defaultdict(collections.Counter)
    for a, r in addr_records.items():
        range_groups[int(a, 16) // 0x20000 * 0x20000][r["category"]] += 1

    wave_groups = collections.defaultdict(collections.Counter)
    for f in funcs:
        wave_groups[prefix_group(f["name"])][f["metrics"]["category"]] += 1

    result = {
        "summary": {
            "total_functions": len(all_addrs),
            "dedicated_implementation_addresses": sum(
                1 for r in addr_records.values() if r["standalone_impl"]
            ),
            "no_standalone_addresses": sum(
                1 for r in addr_records.values() if not r["standalone_impl"]
            ),
            "categories": dict(category_counts),
            "standalone_breakdown": {
                "FULL": standalone_counts[("FULL", True)],
                "MODELED": standalone_counts[("MODELED", True)],
                "STUB_standalone": standalone_counts[("STUB", True)],
                "STUB_no_standalone": standalone_counts[("STUB", False)],
            },
            "active_gameplay_addresses": len(active_addr),
            "active_categories": dict(active_category_counts),
            "blood_functions_parsed": len(funcs),
            "active_blood_functions": len(active_names),
            "method": "static heuristic triage; see decomp/translation_audit.md",
        },
        "range_groups": {
            hex(k): dict(v) for k, v in sorted(range_groups.items())
        },
        "wave_groups": {
            k: dict(v) for k, v in sorted(wave_groups.items())
        },
        "addresses": addr_records,
        "review_queues": {
            "active_flagged": top_active_flagged,
            "overall_stub_standalone": top_overall_stub,
            "no_standalone": top_no_standalone,
        },
    }
    return result, funcs, lines, active_names


def fmt_row(a, rec, extra=""):
    fns = ", ".join(rec["functions"][:4]) or "-"
    note = rec["note"] or ""
    if rec["category"] == "MODELED":
        note = "modeled"
    elif rec["category"] == "STUB":
        note = "stub" if rec["standalone_impl"] else "no standalone impl"
    return (
        f"| `FUN_{a}` | {rec['category']} | {rec['orig_lines']} | {rec['orig_calls']} | "
        f"{rec['orig_control']} | `{fns}` | {extra or note} |"
    )


def write_markdown(result, funcs, active_names):
    s = result["summary"]
    addrs = result["addresses"]
    lines = []
    lines.append("# Translation depth audit")
    lines.append("")
    lines.append("Generated by `tools/translation_audit.py` from `port/src/orig/*.blood`")
    lines.append("and `decomp/full3/decompiled.c`. This is a **static heuristic triage**,")
    lines.append("not a proof of functional equivalence.")
    lines.append("")
    lines.append("## Key findings")
    lines.append("")
    total = s["total_functions"]
    cats = s["categories"]
    sb = s["standalone_breakdown"]
    lines.append(f"- **FULL (no modeling signals detected): {cats.get('FULL',0)} / {total} ({100.0*cats.get('FULL',0)/total:.2f}%)**")
    lines.append(f"- **MODELED: {cats.get('MODELED',0)} / {total} ({100.0*cats.get('MODELED',0)/total:.2f}%)**")
    lines.append(f"- **STUB: {cats.get('STUB',0)} / {total} ({100.0*cats.get('STUB',0)/total:.2f}%)** — of these, {sb['STUB_no_standalone']} have no standalone implementation function detected and are conservatively flagged STUB.")
    lines.append(f"- **No standalone implementation detected for {s['no_standalone_addresses']} addresses ({100.0*s['no_standalone_addresses']/total:.2f}%)**. These are references in comments/callee lists or inline counter models; several are very large original functions (see table below). The reference-based 100% coverage metric does **not** imply 11,489 standalone translated bodies.")
    lines.append(f"- **Active gameplay path is narrow and mostly FULL:** {s['active_gameplay_addresses']} addresses reachable from game/state/draw calls — FULL {s['active_categories'].get('FULL',0)}, MODELED {s['active_categories'].get('MODELED',0)}, STUB {s['active_categories'].get('STUB',0)}.")
    lines.append("- **Risk concentrates in wave 6 helper batches** (sub6a–sub6l are overwhelmingly MODELED/STUB) and in the large modeled helper blocks from sub4/sub5. Early hand-written gameplay helpers are mostly classified FULL.")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- Total decompiled functions in `functions.tsv`: **{s['total_functions']}**")
    lines.append(f"- Addresses with a dedicated implementation function detected: **{s['dedicated_implementation_addresses']}**")
    lines.append(f"- Addresses with **no dedicated implementation found** (callee/comment-only or modeled inline): **{s['no_standalone_addresses']}**")
    lines.append("")
    lines.append("### Address classification")
    lines.append("")
    lines.append("| Category | Count | Share |")
    lines.append("|---|---:|---:|")
    for cat in ("FULL", "MODELED", "STUB"):
        n = s["categories"].get(cat, 0)
        lines.append(f"| {cat} | {n} | {100.0*n/s['total_functions']:.2f}% |")
    lines.append("")
    lines.append("Breakdown of STUB and standalone coverage:")
    lines.append("")
    sb = s["standalone_breakdown"]
    lines.append(f"- FULL: **{sb['FULL']}**")
    lines.append(f"- MODELED: **{sb['MODELED']}**")
    lines.append(f"- STUB with standalone function: **{sb['STUB_standalone']}**")
    lines.append(f"- STUB/no standalone implementation: **{sb['STUB_no_standalone']}**")
    lines.append("")
    lines.append("> Note: the `no standalone implementation` bucket is conservatively counted as STUB at address level because the only evidence is a comment/callee reference inside another function, often as a counter/supplied-result call model. A few may be represented by shared/grouped helpers or hand-written early port code without a `FUN_<addr>` heading; those should be triaged manually.")
    lines.append("")
    lines.append("### Active gameplay path")
    lines.append("")
    lines.append(f"- Addresses reachable from `game.blood`/`state.blood`/`draw.blood` calls (transitive through translated `gh.orig` modules): **{s['active_gameplay_addresses']}**")
    lines.append(f"- Active Blood functions: **{s['active_blood_functions']}**")
    lines.append("")
    lines.append("| Active category | Count |")
    lines.append("|---|---:|")
    for cat in ("FULL", "MODELED", "STUB"):
        lines.append(f"| {cat} | {s['active_categories'].get(cat, 0)} |")
    lines.append("")

    lines.append("## Classification rules")
    lines.append("")
    lines.append("- **FULL** — no modeling-abstraction signals found in the implementation. This means *no evidence of a model abstraction in static text*, not independently verified equivalence.")
    lines.append("- **MODELED** — explicit modeling abstractions are present (supplied-result arguments, call counters, virtual-call substitutes, documented `modelled`/`approximated` behavior) but the body retains substantive control flow/arithmetic/data logic.")
    lines.append("- **STUB** — body is dominated by counter/supplied-result bookkeeping, or no dedicated implementation function is found.")
    lines.append("")
    lines.append("Strong model signals detected:")
    lines.append("- Docs/comments mentioning `modelled`, `supplied-result`, call counters, approximations, stubs, etc.")
    lines.append("- Signature parameters named like `supplied_*`, `*_res`, `*_result`, `*_given`.")
    lines.append("- Writes to model counters (`calls*`, `*_calls`, `last_arg*`, `last_code*`, `last_helper*`, `result*`).")
    lines.append("- Calls to `*vcall*` dispatch substitutes.")
    lines.append("")
    lines.append("## Breakdown by address range")
    lines.append("")
    lines.append("| Range | FULL | MODELED | STUB | Total |")
    lines.append("|---|---:|---:|---:|---:|")
    for rng, counts in result["range_groups"].items():
        tot = sum(counts.values())
        lines.append(f"| `{rng}` | {counts.get('FULL',0)} | {counts.get('MODELED',0)} | {counts.get('STUB',0)} | {tot} |")
    lines.append("")
    lines.append("## Breakdown by translation wave / function prefix")
    lines.append("")
    lines.append("| Prefix | FULL | MODELED | STUB | Total |")
    lines.append("|---|---:|---:|---:|---:|")
    for w, counts in result["wave_groups"].items():
        tot = sum(counts.values())
        lines.append(f"| {w} | {counts.get('FULL',0)} | {counts.get('MODELED',0)} | {counts.get('STUB',0)} | {tot} |")
    lines.append("")
    lines.append("Wave prefix is based on the Blood function name; `early` covers the hand-written port sections. Prefix assignment is per implementation function, not per address.")
    lines.append("")

    lines.append("## Top active gameplay-path review queue")
    lines.append("")
    lines.append("Ranked by original decompiled C complexity (lines, calls, branches) among addresses reachable from the game loop and classified MODELED/STUB.")
    lines.append("")
    lines.append("| Address | Category | Orig lines | Orig calls | Orig control | Implementation | Note |")
    lines.append("|---|---|---:|---:|---:|---|---|")
    for a in result["review_queues"]["active_flagged"][:30]:
        lines.append(fmt_row(a, addrs[a]))
    lines.append("")

    lines.append("## Top standalone STUB review queue (all ranges)")
    lines.append("")
    lines.append("| Address | Category | Orig lines | Orig calls | Orig control | Implementation | Note |")
    lines.append("|---|---|---:|---:|---:|---|---|")
    for a in result["review_queues"]["overall_stub_standalone"][:30]:
        lines.append(fmt_row(a, addrs[a]))
    lines.append("")

    lines.append("## Largest addresses with no standalone implementation detected")
    lines.append("")
    lines.append("| Address | Category | Orig lines | Orig calls | Orig control | Implementation | Note |")
    lines.append("|---|---|---:|---:|---:|---|---|")
    for a in result["review_queues"]["no_standalone"][:30]:
        lines.append(fmt_row(a, addrs[a]))
    lines.append("")

    # Write full unowned list maybe in appendix compact
    no_stand = sorted(a for a, r in addrs.items() if not r["standalone_impl"])
    lines.append("## Appendix: all addresses with no standalone implementation detected")
    lines.append("")
    lines.append(", ".join("FUN_" + a for a in no_stand))
    lines.append("")
    lines.append("## Limitations")
    lines.append("")
    lines.append("- Static heuristics cannot distinguish a faithful high-level rewrite from a lossy one; FULL means only that none of the model-abstracting signals fired.")
    lines.append("- Several early/legacy helper functions are combined or shared under one Blood function; address ownership and category are best-effort.")
    lines.append("- Translated module functions can mention callees in comments; the ownership logic avoids counting obvious `calling`/`via`/`calls` mentions as implementations, but shared-body grouping remains approximate.")
    lines.append("- Original C metrics come from Ghidra decompiled text (not original MIPS cycle counts), and include decompiler artifacts.")
    lines.append("")

    with open(OUT_MD, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main():
    result, funcs, lines, active_names = build_audit()
    with open(OUT_JSON, "w", encoding="utf-8") as fh:
        json.dump(result, fh, separators=(",", ":"), sort_keys=False)
    write_markdown(result, funcs, active_names)
    print(json.dumps(result["summary"], indent=2))
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")


if __name__ == "__main__":
    main()
