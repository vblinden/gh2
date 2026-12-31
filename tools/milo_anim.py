#!/usr/bin/env python3
"""Evaluate Harmonix PS2 ``.milo_ps2`` animations and render frames.

Parsers live in ``tools/milo_scene.py`` (``parse_transanim`` /
``parse_matanim`` / ``parse_animfilter`` / ``parse_uilist``, wired into
``parse_scene``); this tool adds evaluation and rendering:

* TransAnim pose at a frame: linear interpolation for position/scale,
  slerp for quaternions (sign-aligned).  Duplicate/snear-duplicate key
  times (e.g. 4.9999 / 5.0) therefore produce near-instant steps, exactly
  as authored.  Keys are absolute local poses (proven against rest
  locals in the files).
* MatAnim at a frame: color/alpha/tex-offset/tex-scale linear, texture
  swap stepped.
* AnimFilter mapping: filtered = offset + group_frame*scale, then
  wrapped (type 1), clamped (type 0) or shuttled (type 2) into
  [start, end] using the filter's hdr_c [inferred ANIM_ENUM].
* Direct TransAnim/MatAnim evaluation clamps to the key range by
  default (script ``animate`` calls in .dtb supply range/period/units;
  see docs/milo_animation_format.md for the unresolved hdr_b / hdr_c
  semantics and counter-examples).

Usage:
    milo_anim.py FILE --list-anims
    milo_anim.py FILE --dump anims.json
    milo_anim.py FILE --eval-target loading_word.mesh --frame 12
    milo_anim.py FILE --render-out /tmp/loading --frames 0,5,10,25
    milo_anim.py FILE --render-out /tmp/venue --frames 1,4,7 --bounds auto

External textures are resolved through milo_scene's existing search
(image/**/gen milos next to the scene file).
"""
import argparse
import copy
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import milo_scene  # noqa: E402


# ------------------------------------------------------------------ quats

def _q_norm(q):
    n = math.sqrt(sum(x * x for x in q)) or 1.0
    return [x / n for x in q]


def _slerp(q0, q1, t):
    q0 = _q_norm(q0); q1 = _q_norm(q1)
    d = sum(a * b for a, b in zip(q0, q1))
    if d < 0:
        q1 = [-x for x in q1]; d = -d
    if d > 0.9995:
        return _q_norm([a + t * (b - a) for a, b in zip(q0, q1)])
    th = math.acos(max(-1.0, min(1.0, d)))
    s = math.sin(th)
    w0 = math.sin((1 - t) * th) / s
    w1 = math.sin(t * th) / s
    return [w0 * a + w1 * b for a, b in zip(q0, q1)]


def _quat_to_cols(q):
    x, y, z, w = _q_norm(q)
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
        [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
        [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)],
    ]  # columns X,Y,Z as row-major triplets per column (see _cols_to_matrix)


def _cols_to_quat(cols):
    """cols = [X,Y,Z,T] scaled axes -> quat from normalized rotation."""
    n = []
    for c in cols[:3]:
        L = math.sqrt(sum(float(x) ** 2 for x in c)) or 1.0
        n.append([float(x) / L for x in c])
    # rotation matrix rows: r[row][col] = n[col][row]
    r = [[n[c][row] for c in range(3)] for row in range(3)]
    tr = r[0][0] + r[1][1] + r[2][2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = [(r[2][1] - r[1][2]) / s, (r[0][2] - r[2][0]) / s,
             (r[1][0] - r[0][1]) / s, 0.25 * s]
    elif r[0][0] > r[1][1] and r[0][0] > r[2][2]:
        s = math.sqrt(1.0 + r[0][0] - r[1][1] - r[2][2]) * 2
        q = [0.25 * s, (r[0][1] + r[1][0]) / s, (r[0][2] + r[2][0]) / s,
             (r[2][1] - r[1][2]) / s]
    elif r[1][1] > r[2][2]:
        s = math.sqrt(1.0 + r[1][1] - r[0][0] - r[2][2]) * 2
        q = [(r[0][1] + r[1][0]) / s, 0.25 * s, (r[1][2] + r[2][1]) / s,
             (r[0][2] - r[2][0]) / s]
    else:
        s = math.sqrt(1.0 + r[2][2] - r[0][0] - r[1][1]) * 2
        q = [(r[0][2] + r[2][0]) / s, (r[1][2] + r[2][1]) / s, 0.25 * s,
             (r[1][0] - r[0][1]) / s]
    return _q_norm(q)


def _compose_cols(pos, quat, scale):
    R = _quat_to_cols(quat)  # R[c] is image of basis c (column c)
    cols = []
    for c in range(3):
        cols.append([R[c][r] * scale[c] for r in range(3)])
    cols.append(list(pos))
    return cols


def _mat_apply(cols, v):
    return tuple(sum(cols[c][r] * v[c] for c in range(3)) + cols[3][r] for r in range(3))


def _mat_compose(A, B):
    """A o B for [X,Y,Z,T] column matrices."""
    out = []
    for c in range(3):
        out.append([sum(A[k][r] * B[c][k] for k in range(3)) for r in range(3)])
    out.append([sum(A[k][r] * B[3][k] for k in range(3)) + A[3][r] for r in range(3)])
    return out


# -------------------------------------------------------------- evaluation

def _eval_keys(keys, frame, quat=False):
    """Interpolated value (without time) of a key channel at frame."""
    if not keys:
        return None
    if frame <= keys[0][-1]:
        return list(keys[0][:-1])
    if frame >= keys[-1][-1]:
        return list(keys[-1][:-1])
    for i in range(len(keys) - 1):
        t0, t1 = keys[i][-1], keys[i + 1][-1]
        if t0 <= frame < t1:
            if t1 == t0:
                return list(keys[i + 1][:-1])
            f = (frame - t0) / (t1 - t0)
            if quat:
                return _slerp(keys[i][:-1], keys[i + 1][:-1], f)
            return [a + f * (b - a) for a, b in zip(keys[i][:-1], keys[i + 1][:-1])]
    return list(keys[-1][:-1])


def wrap_range(frame, typ, start, end):
    """Apply kAnimRange(0)/kAnimLoop(1)/kAnimShuttle(2) to a frame.

    At exactly ``end`` the end pose is kept (loop wrap only above end);
    see docs/milo_animation_format.md for why (venue frame 8, slide-in
    frame 480 counter-examples to naive modulo)."""
    if end <= start:
        return max(start, frame)
    if frame < start:
        frame = start + (frame - start) % (end - start) if typ == 1 and frame != start else start
        if typ == 2:
            p = (start - frame) % (2 * (end - start))
            frame = start + (p if p <= end - start else 2 * (end - start) - p)
        return frame
    if frame > end:
        if typ == 1:
            return start + (frame - start) % (end - start)
        if typ == 2:
            p = (frame - start) % (2 * (end - start))
            return start + (p if p <= end - start else 2 * (end - start) - p)
    return frame


def filt_frame(filt, group_frame):
    if filt is None:
        return group_frame
    tf = float(filt.get("offset") or 0) + group_frame * float(filt.get("scale") or 1)
    return wrap_range(tf, filt.get("hdr_c") or 0,
                      float(filt.get("start") or 0), float(filt.get("end") or 0))


def eval_transanim(anim, frame):
    """Pose dict {pos, quat, scale} at frame; channels None if absent."""
    return {
        "pos": _eval_keys(anim.get("trans_keys") or [], frame),
        "quat": _eval_keys(anim.get("rot_keys") or [], frame, quat=True),
        "scale": _eval_keys(anim.get("scale_keys") or [], frame),
    }


def eval_matanim(anim, frame):
    ch = anim.get("channels") or {}
    out = {
        "color": _eval_keys(ch.get("color_rgba") or [], frame),
        "alpha": _eval_keys(ch.get("alpha") or [], frame),
        "tex_offset": _eval_keys(ch.get("tex_offset") or [], frame),
        "tex_scale": _eval_keys(ch.get("tex_scale") or [], frame),
        "tex_rotation": _eval_keys(ch.get("tex_rotation") or [], frame),
        "tex": None,
    }
    tk = anim.get("tex_keys") or []
    if tk:
        chosen = tk[0][0]
        for name, t in tk:
            if frame >= t:
                chosen = name
        out["tex"] = chosen
    return out


def anim_max_time(anim):
    times = [k[-1] for k in (anim.get("rot_keys") or []) + (anim.get("trans_keys") or []) + (anim.get("scale_keys") or [])]
    return max(times) if times else 0.0


# ---------------------------------------------------------------- applying

def _local_cols(obj):
    tf = obj.get("transform") or {}
    cols = ((tf.get("local") or {}).get("columns"))
    if cols:
        return [[float(x) for x in c] for c in cols]
    return [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]]


def _set_cols(tf_dict, cols):
    names = ["x_axis", "y_axis", "z_axis", "translation"]
    for i in range(4):
        tf_dict[names[i]] = [round(float(x), 6) for x in cols[i]]
    tf_dict["columns"] = [[round(float(x), 6) for x in c] for c in cols]


def apply_frame(scene, frame, use_filts=True, only=None):
    """Return a deep-copied scene posed at ``frame`` (anim timeline units).

    Every TransAnim is evaluated at ``frame`` (through its AnimFilter
    mapping when one targets it and use_filts); targets with an empty
    name are skipped (owner semantics unresolved).  MatAnim colour /
    alpha / texture / UV-scale / UV-offset effects are applied to the
    target Mat (UV rotation is recorded in the dump only).
    """
    sc = copy.deepcopy(scene)
    objs = {o["name"]: o for o in sc["objects"]}
    warnings = []
    filts = {}
    for o in sc["objects"]:
        if o["type"] == "AnimFilter" and o.get("target_anim"):
            filts[o["target_anim"]] = o

    def eff_frame(anim_name):
        if use_filts and anim_name in filts:
            return filt_frame(filts[anim_name], frame)
        return frame

    # --- MatAnim effects on Mats
    mats = {o["name"]: o for o in sc["objects"] if o["type"] == "Mat"}
    uv_offsets = {}  # mat name -> (du,dv)
    for o in sc["objects"]:
        if o["type"] != "MatAnim":
            continue
        if only is not None and o["name"] not in only:
            continue
        tgt = o.get("target") or ""
        if not tgt or tgt not in mats:
            warnings.append(f"{o['name']}: MatAnim target {tgt!r} unresolved, skipped")
            continue
        ev = eval_matanim(o, eff_frame(o["name"]))
        mat = mats[tgt]
        if ev["color"]:
            c = [min(1.0, max(0.0, float(x))) for x in ev["color"]]
            if len(c) == 4:
                mat["color_a_f32_17_32"] = c
        if ev["alpha"]:
            ca = list(mat.get("color_a_f32_17_32") or [1, 1, 1, 1])
            while len(ca) < 4:
                ca.append(1.0)
            ca[3] = min(1.0, max(0.0, float(ev["alpha"][0])))
            mat["color_a_f32_17_32"] = ca
        if ev["tex"]:
            mat["texture"] = ev["tex"]
        if ev["tex_scale"]:
            mat["uv_scale_inferred"] = [float(ev["tex_scale"][0]), float(ev["tex_scale"][1])]
        if ev["tex_offset"]:
            uv_offsets[tgt] = (float(ev["tex_offset"][0]), float(ev["tex_offset"][1]))
    if uv_offsets:
        for o in sc["objects"]:
            if o["type"] != "Mesh":
                continue
            duv = uv_offsets.get(o.get("material") or "")
            if duv and o.get("_verts"):
                for v in o["_verts"]:
                    v[10] += duv[0]; v[11] += duv[1]

    # --- TransAnim local overrides
    overrides = {}
    for o in sc["objects"]:
        if o["type"] != "TransAnim":
            continue
        if only is not None and o["name"] not in only:
            continue
        tgt = o.get("target") or ""
        if not tgt:
            continue
        if tgt not in objs:
            warnings.append(f"{o['name']}: target {tgt!r} not in file, skipped")
            continue
        overrides[tgt] = (o, eval_transanim(o, eff_frame(o["name"])))
    for tgt, (anim, pose) in overrides.items():
        obj = objs[tgt]
        tf = obj.get("transform")
        if not tf:
            warnings.append(f"{anim['name']}: target {tgt!r} has no transform, skipped")
            continue
        cols = _local_cols(obj)
        pos = pose["pos"] if pose["pos"] is not None else cols[3]
        quat = pose["quat"] if pose["quat"] is not None else _cols_to_quat(cols)
        if pose["scale"] is not None:
            scale = pose["scale"]
        else:
            scale = [math.sqrt(sum(x * x for x in cols[c])) or 1.0 for c in range(3)]
        new_local = _compose_cols(pos, quat, scale)
        _set_cols(tf["local"], new_local)
        obj["_anim_local_cols"] = new_local

    # --- hierarchy world recompute (affected subtrees only: in some
    # files saved world matrices are not parent*local for every object,
    # e.g. track.milo, so untouched objects keep their saved world)
    parent_of = {}
    children_of = {}
    for o in sc["objects"]:
        if o["type"] == "Group":
            children_of[o["name"]] = list(o.get("children") or [])
            for ch in o.get("children") or []:
                parent_of.setdefault(ch, o["name"])
    affected = set()
    stack = list(overrides.keys())
    while stack:
        n = stack.pop()
        if n in affected:
            continue
        affected.add(n)
        stack.extend(children_of.get(n) or [])

    def saved_world(obj):
        cols = ((obj.get("transform") or {}).get("world") or {}).get("columns")
        if cols:
            return [[float(x) for x in c] for c in cols]
        return _local_cols(obj)

    world_by_name = {}

    def world_of(name, seen):
        if name in world_by_name:
            return world_by_name[name]
        if name in seen or name not in objs:
            return [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]]
        seen = seen | {name}
        obj = objs[name]
        if name not in affected:
            w = saved_world(obj)
            world_by_name[name] = w
            return w
        local = obj.get("_anim_local_cols") or _local_cols(obj)
        par = parent_of.get(name)
        if par and par != name:
            w = _mat_compose(world_of(par, seen), local)
        else:
            w = local
        world_by_name[name] = w
        return w

    for o in sc["objects"]:
        if o.get("transform") and o["name"] in affected:
            w = world_of(o["name"], set())
            _set_cols(o["transform"]["world"], w)
            if o["type"] == "Mesh" and o.get("_verts"):
                o["_world_pts"] = [_mat_apply(w, tuple(v[0:3])) for v in o["_verts"]]
    sc["_anim_warnings"] = warnings
    return sc


# --------------------------------------------------------------------- CLI

def _anim_objects(scene):
    return [o for o in scene["objects"]
            if o["type"] in ("TransAnim", "MatAnim", "AnimFilter", "UIList")]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file")
    ap.add_argument("--list-anims", action="store_true")
    ap.add_argument("--dump", help="write anim objects JSON to this path")
    ap.add_argument("--eval-target", help="target object name to evaluate at --frame")
    ap.add_argument("--frame", type=float, default=0.0)
    ap.add_argument("--render-out", help="render prefix; writes PREFIX_f<frame>.png")
    ap.add_argument("--frames", help="comma-separated frames for --render-out")
    ap.add_argument("--bounds", default="default", choices=["default", "auto", "cam"])
    ap.add_argument("--project", default="ortho", choices=["ortho", "perspective"])
    ap.add_argument("--size", default="1280x960")
    ap.add_argument("--no-import-recalc", action="store_true", help="(unused; kept for compat)")
    ap.add_argument("--no-filt", action="store_true", help="ignore AnimFilter mapping")
    ap.add_argument("--anims", help="comma-separated anim names to apply (default: all)")
    args = ap.parse_args(argv)
    width, height = (int(x) for x in args.size.lower().split("x"))
    scene = milo_scene.parse_scene(args.file)

    if args.list_anims:
        for o in _anim_objects(scene):
            if o["type"] == "TransAnim":
                print(f"TransAnim  {o['name']:40s} target={o.get('target')!r:30s} "
                      f"hdr_b={o.get('hdr_b_f32')} hdr_c={o.get('hdr_c')} "
                      f"rot={len(o.get('rot_keys') or [])} trans={len(o.get('trans_keys') or [])} "
                      f"scale={len(o.get('scale_keys') or [])} max_t={o.get('max_key_time')}")
            elif o["type"] == "MatAnim":
                ch = o.get("channels") or {}
                counts = {k: len(v) for k, v in ch.items()}
                print(f"MatAnim    {o['name']:40s} target={o.get('target')!r:30s} "
                      f"hdr_b={o.get('hdr_b_f32')} hdr_c={o.get('hdr_c')} channels={counts} tex={o.get('tex_keys')}")
            elif o["type"] == "AnimFilter":
                print(f"AnimFilter {o['name']:40s} target={o.get('target_anim')!r:30s} "
                      f"scale={o.get('scale')} start={o.get('start')} offset={o.get('offset')} "
                      f"end={o.get('end')} hdr_b={o.get('hdr_b_f32')} hdr_c={o.get('hdr_c')}")
            else:
                print(f"UIList     {o['name']:40s} type={o.get('type_name')!r} target_view={o.get('target_view')!r} "
                      f"tail_u32s={o.get('tail_u32s')}")
        return 0

    if args.dump:
        data = []
        for o in _anim_objects(scene):
            data.append({k: v for k, v in o.items() if not k.startswith("_")})
        with open(args.dump, "w") as fh:
            json.dump({"file": args.file, "anims": data}, fh, indent=1)
        print(f"wrote {args.dump} ({len(data)} anim objects)")
        return 0

    if args.eval_target:
        filts = {o.get("target_anim"): o for o in scene["objects"] if o["type"] == "AnimFilter"}
        hit = False
        for o in scene["objects"]:
            if o["type"] == "TransAnim" and o.get("target") == args.eval_target:
                f = filt_frame(filts[o["name"]], args.frame) if o["name"] in filts else args.frame
                print(f"{o['name']} (filt frame {f}) pose: {eval_transanim(o, f)}")
                hit = True
            if o["type"] == "MatAnim" and o.get("target") == args.eval_target:
                f = filt_frame(filts[o["name"]], args.frame) if o["name"] in filts else args.frame
                print(f"{o['name']} (filt frame {f}) mat: {eval_matanim(o, f)}")
                hit = True
        if not hit:
            print(f"no TransAnim/MatAnim targets {args.eval_target!r}")
            return 1
        return 0

    if args.render_out:
        frames = [float(x) for x in (args.frames or str(args.frame)).split(",") if x.strip()]
        for fr in frames:
            only = {x.strip() for x in args.anims.split(",")} if args.anims else None
            posed = apply_frame(scene, fr, use_filts=not args.no_filt, only=only)
            for w in posed.get("_anim_warnings") or []:
                print("warn:", w)
            tag = str(int(fr)) if fr == int(fr) else str(fr).replace(".", "p")
            out = f"{args.render_out}_f{tag}.png"
            warns = milo_scene.render_scene(posed, out, width=width, height=height,
                                            bounds=args.bounds, project=args.project)
            for w in warns:
                print("warn:", w)
            print(f"wrote {out}")
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
