#!/usr/bin/env python3
"""Pack the band members and guitars that change per song into band.bin.

port/assets/band.bin holds everything the stage loads for one song at a
time, so that Game only needs room for one of each:

  front   the person at the microphone: metal_singer, female_singer or
          metal_keyboard (songs.dtb `band`), each with its own clips
  guitar  one pack per guitar finish (config guitars.dtb: model + material)
  lips    per song, the singer's jaw angle at LIP_FPS, from the song's
          FaceFX file (songs/<id>/<id>.voc) and the singer's viseme clip

Front and guitar packs use the char_art section layout
(docs/char_clip_format.md).  File layout, little-endian:

  "GHBD", u32 version, u32 front count, u32 guitar count, u32 lips count,
  then (u32 offset, u32 length) for each front, guitar and lips entry.

Also writes port/src/band_meta.blood: slot sizes and which entry each song,
store guitar and store finish uses.  Song order comes from songs_meta.blood,
so run this after tools/build_data.py.
"""
import concurrent.futures
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_char_art as bca  # noqa: E402
import build_ui_assets as bui  # noqa: E402
import dtb  # noqa: E402

PORT = bui.PORT
VERSION = 1
LIP_FPS = 30
LIP_RANGE = 0.4  # radians at byte value 255

# name -> (clip file, viseme clip file, clips in FRONT_* order)
FRONT_CLIPS = ["idle", "active", "medium", "bad", "win", "lose"]
FRONTS = [
    ("metal_singer", "singer_main", "metal_viseme",
     ["singer_idle_fast_01", "singer_active_fast_01",
      "singer_active_medium_01", "singer_idle_medium_01", "singer_win",
      "singer_lose"]),
    ("female_singer", "singer_main", "female_viseme",
     ["singer_idle", "singer_active_fast", "singer_active_medium_01",
      "singer_active_medium_02", "singer_win", "singer_lose"]),
    ("metal_keyboard", "keyboard_main", None,
     ["keyboard_idle", "keyboard_active_fast", "keyboard_active_medium",
      "keyboard_active_medium", "keyboard_win", "keyboard_lose"]),
]
# visemes.dta VISEMES_LIST = sample order of the viseme clips
VISEMES = ("Neutral Eat Earth If Ox Oat Wet Size Church Fave Though Told "
           "Bump New Roar Cage").split()
# Guitars a player has from the start; the store sells the other types.
STOCK_TYPES = ["lespaul", "sg", "flying_v"]
GUITAR_TEX_CAP = 256


def read_dtb(expanded, name):
    with open(os.path.join(expanded, "config/gen", name + ".dtb"), "rb") as fh:
        return dtb.parse(fh.read())


def field(node, key):
    for x in node:
        if x[0] == "parent" and x[1] and x[1][0] == ("str", key):
            return x[1][1:]
    return []


def guitar_catalog(expanded):
    """{type: [(skin name, outfit, material)]} in guitars.dtb order."""
    out = {}
    for it in read_dtb(expanded, "guitars"):
        gtype = it[1][0][1]
        out[gtype] = [
            (sk[1][0][1], field(sk[1][1:], "outfit")[0][1],
             field(sk[1][1:], "mat")[0][1])
            for sk in field(it[1][1:], "skins")]
    return out


def store_items(expanded, category):
    for it in read_dtb(expanded, "store"):
        if it[1][0][1] == category:
            return [e[1][0][1] for e in it[1][1:]]
    raise RuntimeError(f"no store category {category}")


def song_table(expanded):
    """[(front index or -1, guitar type)] in songs_meta order."""
    meta = open(os.path.join(PORT, "src/songs_meta.blood")).read()
    ids = re.search(r"pub const IDS: [^=]*= \[(.*?)\n\]", meta, re.S)[1]
    ids = re.findall(r'"([^"]+)"', ids)
    songs = {it[1][0][1]: it[1][1:] for it in read_dtb(expanded, "songs")
             if it[0] == "parent"}

    def words(node):
        if isinstance(node, (list, tuple)):
            if len(node) == 2 and node[0] == "str":
                return [node[1]]
            return [w for n in node for w in words(n)]
        return []

    names = [f[0] for f in FRONTS]
    out = []
    for sid in ids:
        band = words(field(songs[sid], "band")) or ["metal_singer"]
        front = [names.index(w) for w in band if w in names]
        qp = words(field(field(songs[sid], "quickplay"), "guitar"))
        out.append((sid, front[0] if front else -1, qp[0] if qp else "lespaul"))
    return out


# ------------------------------------------------------------------ packs
def front_pack(expanded, name, clip_file, clips):
    packer = bca.Packer()
    bca.build_rig(packer, expanded, bca.ROLE_SINGER, 0, name,
                  f"char/{name}/og/gen/{name}.milo_ps2", "lod0.grp")  # its jaw moves
    rel = f"char/{name}/anims/gen/{clip_file}.milo_ps2"
    specs = [(f"front_{cid}", rel, clip)
             for cid, clip in zip(FRONT_CLIPS, clips)]
    bca.add_clips(packer, expanded, specs,
                  {bca.ROLE_SINGER: range(len(specs))})
    return bca.pack_section(packer)[0], packer.stats["notes"]


def guitar_pack(expanded, outfit, mat):
    """Bones of the guitar file under bone_pos_guitar (bone 0), and its
    meshes attached to that bone."""
    char = bca.load_character(
        expanded, f"char/og/guitars/gen/{outfit}.milo_ps2", skin=False)
    trans = char["trans"]
    worlds = bca.bind_worlds(trans)
    root = "bone_pos_guitar.mesh"
    inv = bca.m4_inv(worlds[root])
    packer = bca.Packer()
    packer.stats.update(clips=[], tracks=[])
    names = [root] + bca.GUITAR_BONES
    for i, bn in enumerate(names):
        parent = trans[bn]["parent"]
        packer.bones.append({
            "parent": names.index(parent) if i else -1,
            "name_idx": packer.name_id(bn),
            "local": list(trans[bn]["local"])})
    body = char["meshes"]["guitar.mesh"]["obj"].get("material")
    if mat not in char["mats"]:
        raise RuntimeError(f"{outfit}: no material {mat}")
    for mn, info in char["meshes"].items():
        mo = info["obj"]
        if not mo["_verts"] or "shadow" in mn or "fire" in mn:
            continue
        if mo.get("material") == body:
            mo = dict(mo, material=mat)
        W = bca.rigid_world(char, trans, worlds, mn)
        uv_scale, rgba, env = bca.surface(char, mo)
        verts = bca.env_uvs(mo["_verts"], W) if env else mo["_verts"]
        packer.add_mesh({root: 0}, [root],
                        [bca.cols_from_m4(bca.m4_mul(inv, W))], verts,
                        mo["_indices_full"],
                        [(1.0, 0.0, 0.0, 0.0)] * len(verts), None, rgba,
                        uv_scale, bca.HAND_NONE, mn, GUITAR_TEX_CAP)
    packer.rigs.append({
        "role": bca.ROLE_GUITARIST, "variant": 0, "name": outfit,
        "bone_start": 0, "bone_count": len(names), "mesh_start": 0,
        "mesh_count": len(packer.meshes), "height": 0.0, "min_z": 0.0,
        "bone_names": names, "strand_start": 0, "strand_count": 0})
    return bca.pack_section(packer)[0], packer.stats["notes"]


def voc_curves(data):
    """{viseme: [(seconds, weight)]} from a FaceFX file: a name, 8 zero
    bytes, a key count, then per key a u16 and four floats (time, value and
    two slopes, which are zero throughout these files)."""
    out = {}
    for name in VISEMES[1:]:
        mark = struct.pack("<I", len(name)) + name.encode() + bytes(8)
        at = data.find(mark)
        if at < 0:
            raise RuntimeError(f"no {name} curve")
        at += len(mark)
        count, = struct.unpack_from("<I", data, at)
        out[name] = [struct.unpack_from("<2f", data, at + 6 + 18 * i)
                     for i in range(count)]
    return out


def curve_samples(keys, count):
    """Weight at each LIP_FPS step: flat keys, eased in between."""
    out = [0.0] * count
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        for i in range(max(0, int(t0 * LIP_FPS)),
                       min(count, int(t1 * LIP_FPS) + 2)):
            x = i / LIP_FPS
            if t0 <= x < t1:
                u = (x - t0) / (t1 - t0)
                out[i] = v0 + (v1 - v0) * u * u * (3.0 - 2.0 * u)
    return out


def lips_track(expanded, sid, viseme_rel):
    """Jaw opening per 1/LIP_FPS s, or b"" for a song without vocals."""
    path = os.path.join(expanded, "songs", sid, sid + ".voc")
    if viseme_rel is None or not os.path.isfile(path):
        return b""
    clip = bca.load_clip(expanded, viseme_rel, "visemes")["full"]
    if clip["names"] != ["bone_jaw.quat"] or clip["count"] != len(VISEMES):
        raise RuntimeError(f"{viseme_rel}: unexpected viseme clip")
    # The samples turn the jaw around its z axis only.
    angle = {n: 2.0 * s[0][2] for n, s in zip(VISEMES, clip["samples"])}
    with open(path, "rb") as fh:
        curves = voc_curves(fh.read())
    end = max(k[-1][0] for k in curves.values() if k)
    count = int(end * LIP_FPS) + 2
    jaw = [0.0] * count
    for name, keys in curves.items():
        for i, w in enumerate(curve_samples(keys, count)):
            jaw[i] += w * angle[name]
    return bytes(max(0, min(255, round(-a / LIP_RANGE * 255))) for a in jaw)


def build(expanded):
    catalog = guitar_catalog(expanded)
    store = store_items(expanded, "guitar")
    skins = store_items(expanded, "skin")
    types = STOCK_TYPES + store
    # Reward guitars carry their own name as the only finish.
    finishes = []

    def finish(skin):
        key = skin[1:]
        if key not in finishes:
            finishes.append(key)
        return finishes.index(key)

    type_guitar = [finish(catalog[t][0]) for t in types]
    by_skin = {s[0]: (types.index(t), s) for t, lst in catalog.items()
               if t in types for s in lst}
    skin_type = [by_skin[n][0] for n in skins]
    skin_guitar = [finish(by_skin[n][1]) for n in skins]

    # The two-player guitar select lists guitars by name (multi_meta).
    def named(const):
        meta = open(os.path.join(PORT, "src/multi_meta.blood")).read()
        body = re.search(rf"pub const {const}: [^=]*= \[(.*?)\]", meta, re.S)[1]
        return [finish(catalog[t][0]) for t in re.findall(r'"([^"]+)"', body)]

    multi_guitar = named("GUITARS")
    bass_guitar = named("BASS_GUITARS")

    songs = song_table(expanded)
    with concurrent.futures.ProcessPoolExecutor(
            max_workers=min(4, os.cpu_count() or 1)) as pool:
        fronts = [pool.submit(front_pack, expanded, n, cf, cl)
                  for n, cf, _v, cl in FRONTS]
        guitars = [pool.submit(guitar_pack, expanded, *f) for f in finishes]
        lips = [pool.submit(
            lips_track, expanded, sid,
            f"char/{FRONTS[fr][0]}/anims/gen/{FRONTS[fr][2]}.milo_ps2"
            if fr >= 0 and FRONTS[fr][2] else None)
            for sid, fr, _g in songs]
        fronts = [f.result() for f in fronts]
        guitars = [f.result() for f in guitars]
        lips = [f.result() for f in lips]
    for (name, *_), (_d, notes) in zip(FRONTS + finishes, fronts + guitars):
        for note in notes:
            print(" note:", name, note)
    groups = [[d for d, _n in fronts], [d for d, _n in guitars], lips]
    meta = {
        "SONG_FRONT": [255 if fr < 0 else fr for _s, fr, _g in songs],
        "SONG_GUITAR": [type_guitar[types.index(g)] for _s, _f, g in songs],
        "TYPE_GUITAR": type_guitar, "SKIN_TYPE": skin_type,
        "SKIN_GUITAR": skin_guitar,
        "MULTI_GUITAR": multi_guitar, "BASS_GUITAR": bass_guitar,
    }
    return groups, finishes, meta


def pack(groups):
    head = struct.pack("<4s4I", b"GHBD", VERSION, *map(len, groups))
    entries = [e for g in groups for e in g]
    at = len(head) + 8 * len(entries)
    table, blob = bytearray(), bytearray()
    for e in entries:
        table += struct.pack("<II", at + len(blob), len(e))
        blob += e + bytes(-len(e) % 4)
    return head + bytes(table) + bytes(blob)


def write_meta(groups, finishes, meta):
    fronts, guitars, lips = groups
    out = ["namespace band_meta", "",
           "// Generated by tools/build_band.py. Do not edit by hand.", "",
           f"pub const VERSION: u32 = {VERSION}u32",
           f"pub const FRONT_COUNT: u64 = {len(fronts)}u64",
           f"pub const GUITAR_COUNT: u64 = {len(guitars)}u64",
           f"pub const LIPS_COUNT: u64 = {len(lips)}u64",
           f"pub const LIP_FPS: u32 = {LIP_FPS}u32",
           "/// Jaw angle (radians) at lip value 255.",
           f"pub const LIP_RANGE: f32 = {LIP_RANGE}",
           "/// Front entry without a jaw or microphone.",
           f"pub const FRONT_KEYBOARD: u32 = "
           f"{[f[0] for f in FRONTS].index('metal_keyboard')}u32"]
    for i, cid in enumerate(FRONT_CLIPS):
        out.append(f"pub const CLIP_FRONT_{cid.upper()}: u32 = {i}u32")
    docs = {
        "SONG_FRONT": "Front entry per song, 255 = nobody.",
        "SONG_GUITAR": "Guitar entry per song (songs.dtb quickplay guitar).",
        "TYPE_GUITAR": "Guitar entry per type: Les Paul, SG, Flying V, "
                       "then the store guitars.",
        "SKIN_TYPE": "Guitar type each store finish belongs to.",
        "SKIN_GUITAR": "Guitar entry with that finish.",
        "MULTI_GUITAR": "Guitar entry per multi_meta.GUITARS name.",
        "BASS_GUITAR": "Guitar entry per multi_meta.BASS_GUITARS name.",
    }
    for key, vals in meta.items():
        out.append(f"/// {docs[key]}")
        out.append(f"pub const {key}: [u8; {len(vals)}] = ["
                   + ", ".join(f"{v}u8" for v in vals) + "]")
    out.append(f"pub const GUITAR_NAMES: [str; {len(finishes)}] = [")
    out += [f'    "{m[:-4]}"' for _o, m in finishes] + ["]"]
    with open(os.path.join(PORT, "src/band_meta.blood"), "w") as fh:
        fh.write("\n".join(out) + "\n")


def check_slots(groups):
    """Every entry must fit its slot in Game."""
    state = open(os.path.join(PORT, "src/state.blood")).read()
    for field_name, group in zip(("front_art", "guitar_art", "lips"), groups):
        slot = int(re.search(rf"pub {field_name}: \[u8; (\d+)\]", state)[1])
        need = max(map(len, group))
        if need > slot:
            raise RuntimeError(f"Game.{field_name} holds {slot} bytes, "
                               f"but an entry needs {need}")


def main():
    groups, finishes, meta = build(bui.find_expanded())
    check_slots(groups)
    data = pack(groups)
    write_meta(groups, finishes, meta)
    for rel in ("assets/band.bin", "web/data/band.bin"):
        dest = os.path.join(PORT, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(data)
    print("band.bin", len(data), "bytes;",
          ", ".join(f"{len(g)} {n} (largest {max(map(len, g))})"
                    for n, g in zip(("fronts", "guitars", "lips"), groups)))


if __name__ == "__main__":
    main()
