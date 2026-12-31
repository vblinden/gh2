#!/usr/bin/env python3
"""Click every menu item at its drawn centre and check what it selects.

Drives native/capture_menu.c (needs the built assets):

    python3 native/test_menu_mouse.py [CAPTURE_BINARY]

Without an argument the static library and the capture tool are built into
a temporary directory first. The coordinates are the centres the draw code
uses, so a control that moves must move here too.
"""
import os
import subprocess
import sys
import tempfile

PORT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# gh_stat registers.
SCREEN, DETAIL, TEXT_MODE, FOCUS, PHASE, CURSOR = 174, 175, 160, 178, 179, 180
PANEL, KIND, IFOCUS, CAT, ITEM, STORE = 182, 183, 184, 185, 186, 187
SUB, OPT, DIFF, PAUSE, STATS, MSEL = 188, 189, 191, 192, 193, 195
KB, BAND_PANEL, BAND_FOCUS, PRACT_PAUSE, TUT, BAND_VOL, MODE = 196, 197, 198, 200, 162, 34, 46
GUITAR, READY1, READY2 = 199, 201, 202
LOOPS, FIRST, LAST, OVER = 100, 99, 203, 204


def build(tmp):
    lib, exe = os.path.join(tmp, "libgh2.a"), os.path.join(tmp, "capture")
    blood = os.path.expanduser("~/.blood/bin/blood")
    subprocess.run([blood, "build", "gh2", "--target", "macos-arm64", "--emit", "staticlib", "-o", lib], cwd=PORT, check=True)
    subprocess.run(["clang", "-O2", "-o", exe, "native/capture_menu.c", lib, "-lm", "-lpthread"], cwd=PORT, check=True)
    return exe


steps = []


def do(*s):
    steps.extend(s)


def click(name, x, y, **want):
    """Click (x, y) from the state in slot 1 and check registers."""
    do("back:1", "#[%s @ %d,%d]" % (name, x, y), "click:%d,%d" % (x, y))
    for reg, value in want.items():
        do("is:%d:%d" % (globals()[reg], value))


def screen(name, *nav, **at):
    """Reach a screen from the main menu (slot 0) and keep it in slot 1."""
    do("back:0", "#(%s)" % name, *nav)
    for reg, value in at.items():
        do("is:%d:%d" % (globals()[reg], value))
    do("keep:1")


def key(k, ms=900):
    return ("k:" + k, "w:%d" % ms)


def panel(kind, arg=0):
    return ("panel:%d:%d" % (kind, arg), "w:100")


do("w:500", "k:enter", "w:2000", "k:enter", "w:1500", "k:enter", "w:1500", "is:%d:0" % SCREEN, "keep:0")

# ---- main menu, career ------------------------------------------------------
screen("main menu")
for i, (x, y, to) in enumerate([(484, 251, 1), (482, 285, 4), (478, 319, 10), (479, 353, 9), (482, 388, 7)]):
    click("main item %d" % i, x, y, SCREEN=to)

career = key("up", 300) + key("enter", 1500)
screen("career difficulty", *career, SCREEN=1)
for i, x in enumerate([446, 433, 439, 411]):
    click("tour %d" % i, x, 78 + i * 49, SCREEN=2, DIFF=i)

hub = career + key("down", 300) + key("enter", 1500)  # Medium
screen("career hub", *hub, SCREEN=2)
for i, (x, y, to) in enumerate([(623, 352, 3), (633, 386, 14), (642, 420, 15), (644, 454, 11)]):
    click("hub item %d" % i, x, y, SCREEN=to)

screen("venue posters", *(hub + key("enter", 1500)), SCREEN=3)
click("poster", 480, 240, SCREEN=4)

setlist = hub + key("enter", 1500) + key("enter", 1500)
screen("career setlist", *setlist, SCREEN=4, CURSOR=0)
for i, y in enumerate([346, 390, 434]):
    click("song %d" % (i + 1), 420, y, CURSOR=i + 1, SCREEN=4)
click("focused song", 420, 302, PHASE=5)
click("row behind the helpbar", 420, 500, CURSOR=0, SCREEN=4)

# ---- hero and guitar --------------------------------------------------------
hero = hub + key("down", 200) + key("enter", 1500)
screen("hero select", *hero, SCREEN=14, BAND_PANEL=0)
for i in range(11):
    click("portrait %d" % i, 408 + (i // 6) * 62, 125 + (i % 6) * 64, BAND_PANEL=1, BAND_FOCUS=i)

screen("outfits", *(hero + key("enter", 600)), SCREEN=14, BAND_PANEL=1)
click("outfit 1", 210, 154, BAND_PANEL=2)
screen("skins", *(hero + key("enter", 600) + key("enter", 600)), BAND_PANEL=2)
for i in range(4):
    click("skin %d" % (i + 1), 210, 154 + i * 32, SCREEN=14, BAND_PANEL=2)
guitar = hub + key("down", 200) + key("down", 200) + key("enter", 1500)
screen("guitar select", *guitar, SCREEN=15)
click("stock guitar", 236, 172, SCREEN=15, GUITAR=0)

# ---- quick play -------------------------------------------------------------
quick = key("enter", 1500)
screen("quick play setlist", *quick, SCREEN=4)
click("focused song", 420, 302, SCREEN=5)
screen("song difficulty", *(quick + key("enter", 1500)), SCREEN=5)
for i, (x, y) in enumerate([(446, 92), (433, 125), (439, 162), (411, 196)]):
    click("difficulty %d" % i, x, y, PHASE=5, DIFF=i)
click("practice hint", 900, 516, SCREEN=8)

practice = quick + key("enter", 1500) + key("p", 1500)
screen("practice difficulty", *practice, SCREEN=8, FOCUS=0)
for i, (x, y) in enumerate([(282, 220), (283, 253), (284, 286), (285, 320)]):
    click("practice difficulty %d" % i, x, y, FOCUS=2, DIFF=i)


def row(i):
    """Visible row i of the section list."""
    return (470, 166 + i * 32)


def tap(x, y):
    return ("click:%d,%d" % (x, y), "w:400")


UP, DOWN = (690, 166), (690, 390)
sections = practice + key("enter")
screen("practice start section", *sections, SCREEN=8, FOCUS=2)
click("full song has no end choice", *row(0), FOCUS=4)
click("start at section 1", *row(1), FOCUS=3, FIRST=0)
click("start at section 3", *row(3), FOCUS=3, FIRST=2)
# Two pages down: the list scrolls, its top row is Section 4.
screen("start list scrolled", *(sections + tap(*DOWN) + tap(*DOWN)), FOCUS=2)
click("top row after scrolling", *row(0), FOCUS=3, FIRST=3)
screen("start list scrolled back", *(sections + tap(*DOWN) + tap(*DOWN) + tap(*UP) + tap(*UP)), FOCUS=2)
click("top row after scrolling back", *row(0), FOCUS=4, FIRST=0)

# The end choice, from section 2.
ends = sections + tap(*row(2))
screen("practice end section", *ends, FOCUS=3, FIRST=1)
click("full song cannot end", *row(0), FOCUS=3)
click("end before the start", *row(1), FOCUS=3)
click("end on the start", *row(2), FOCUS=4, FIRST=1, LAST=1)
click("end two sections on", *row(4), FOCUS=4, FIRST=1, LAST=3)
screen("end list scrolled", *(ends + tap(*DOWN) + tap(*DOWN)), FOCUS=3)
click("end row after scrolling", *row(7), FOCUS=4, FIRST=1, LAST=11)

speed = ends + tap(*row(4))
screen("practice speed", *speed, SCREEN=8, FOCUS=4)
for i, y in enumerate([351, 385, 419, 452]):
    click("speed %d" % i, 484, y, PHASE=5)

# One section, played to its end.
done = sections + tap(*row(1)) + tap(*row(1)) + ("click:484,351", "w:4000", "play:40000")
screen("practice end panel", *done, PHASE=3, OVER=1)


def end_row(i):
    return (480, 249 + i * 42)


click("restart the range", *end_row(0), PHASE=2, OVER=0, LOOPS=1)
click("change speed", *end_row(1), PHASE=3, OVER=2)
click("change section", *end_row(2), PHASE=1, SCREEN=8, FOCUS=2, OVER=0)
click("new song", *end_row(3), PHASE=1, SCREEN=8, FOCUS=0)
click("exit", *end_row(4), PHASE=1, SCREEN=0)
screen("end speed", *(done + tap(*end_row(1))), OVER=2)
click("new speed restarts", 484, 385, PHASE=2, OVER=0, LOOPS=1)
click("back to the end panel", 320, 500, PHASE=3, OVER=1)

# ---- options ----------------------------------------------------------------
options = key("down", 100) * 3 + key("enter", 1500)
screen("options", *options, SCREEN=7, SUB=0)
roots = [(479, 239), (420, 255), (453, 293), (417, 329), (444, 359), (396, 397)]
for i, (x, y) in enumerate(roots):
    click("option %d" % i, x, y, SUB=i + 1)


def root(i):
    return options + ("click:%d,%d" % roots[i], "w:900")


# The helpbar's second box is BACK on every options screen.
BACK = (0, 0)
screen("audio", *root(0), SUB=1)
click("band volume down", 653, 302, SUB=1, BAND_VOL=10)  # from 11, the maximum
screen("video", *root(1), SUB=2)
for r in range(4):
    click("video row %d" % r, 500, 144 + r * 34, OPT=r, SUB=2)
click("calibrate lag", 472, 292, SUB=7)
lag = root(1) + ("click:472,292", "w:900")
screen("lag calibration", *lag, SUB=7)
click("calibrate", 313, 360, SUB=7, OPT=0)
click("reset", 313, 388, SUB=7, OPT=1)

screen("manage band", *root(2), SUB=3)
click("empty slot", 512, 181, TEXT_MODE=1)
naming = root(2) + ("click:512,181", "w:300")
screen("band name keyboard", *naming, TEXT_MODE=1)
for n in (1, 13, 29, 35):
    click("key %d" % n, 300 + (n % 10) * 40, 399 + (n // 10) * 22, KB=n)
# Type "A", press DONE (cell 38), then pick the new slot again.
named = naming + ("click:300,399", "w:200", "click:620,465", "w:900", "click:453,293", "w:900")
screen("data after naming", *named, TEXT_MODE=0)
click("the new band", 512, 181, SUB=9)
manage = named + ("click:512,181", "w:900")
screen("manage one band", *manage, SUB=9)
click("rename", 512, 230, TEXT_MODE=1)
click("delete the only band", 512, 300, SUB=9)
screen("bonus videos", *root(4), SUB=5)
for r, y in enumerate([94, 147, 200]):
    click("video %d" % r, 602, y, OPT=r, SUB=5)
screen("data settings", *root(3), SUB=4)
for r, (x, y) in enumerate([(572, 96), (624, 157), (614, 209), (614, 258)]):
    click("data row %d" % r, x, y, OPT=r)

# ---- training and multiplayer -----------------------------------------------
training = key("down", 100) * 2 + key("enter", 1500)
screen("training", *training, SCREEN=9, DETAIL=0)
click("tutorials", 553, 242, DETAIL=3)
click("practice mode", 553, 270, SCREEN=8)
tutorials = training + ("click:553,242", "w:900")
screen("tutorial groups", *tutorials, DETAIL=3)
click("first group", 323, 293, DETAIL=1)
lessons = tutorials + ("click:323,293", "w:900")
screen("lessons", *lessons, DETAIL=1)
for i in range(6):
    click("lesson %d" % (i + 1), 323, 262 + i * 34, DETAIL=2)
screen("lesson detail", *(lessons + ("click:323,262", "w:900")), DETAIL=2)
click("start lesson", 716, 448, TUT=1)

multi = key("down", 100) + key("enter", 1500)
screen("multiplayer modes", *multi, SCREEN=10)
for i, mode in enumerate([7, 5, 6]):
    click("mode %d" % i, 655, 132 + i * 33, MODE=mode)
select = multi + key("enter", 1500) + key("enter", 1500) + key("enter", 1500)
screen("multiplayer hero", *(multi + key("enter", 1500) + key("enter", 1500)), SCREEN=12, MSEL=0)
for p, x in enumerate([270, 690]):
    click("player %d outfit" % (p + 1), x, 364, MSEL=p * 16 + 1)
    click("player %d skin" % (p + 1), x, 420, MSEL=p * 16 + 2)
    click("player %d portrait" % (p + 1), x, 215, MSEL=p * 16)
    click("player %d ready" % (p + 1), x, 452, READY1=int(p == 0), READY2=int(p == 1))
guitars = multi + key("enter", 1500) + key("enter", 1500) + ("click:270,452", "w:300", "click:690,452", "w:900")
screen("multiplayer guitar", *guitars, SCREEN=12, MSEL=3)
for p, x in enumerate([270, 690]):
    click("player %d next guitar" % (p + 1), x + 60, 280, MSEL=p * 16 + 3)
    click("player %d previous guitar" % (p + 1), x - 60, 280, MSEL=p * 16 + 3)
skill = guitars + ("click:270,452", "w:300", "click:690,452", "w:900")
screen("multiplayer difficulty", *skill, SCREEN=12, MSEL=4)
for i, (x, y) in enumerate([(248, 337), (241, 375), (256, 409), (277, 439)]):
    click("player 1 difficulty %d" % i, x, y, MSEL=4)
for i, (x, y) in enumerate([(706, 331), (714, 368), (720, 407), (710, 440)]):
    click("player 2 difficulty %d" % i, x, y, MSEL=16 + 4)

# Both players ready on each of the three screens reaches the song list.
both = ("click:270,452", "w:300", "click:690,452", "w:900")
screen("multiplayer ready", *(skill + ("click:329,461", "w:300")), SCREEN=12, MSEL=16 * 0 + 4)
click("second player ready", 642, 461, SCREEN=4)

# ---- the helpbar's BACK box -------------------------------------------------
helpbar = (320, 500)
for name, nav, want in [
    ("options", options, dict(SCREEN=0)),
    ("audio", root(0), dict(SUB=0)),
    ("video", root(1), dict(SUB=0)),
    ("manage band", root(2), dict(SUB=0)),
    ("data settings", root(3), dict(SUB=0)),
    ("bonus videos", root(4), dict(SUB=0)),
    ("multiplayer modes", multi, dict(SCREEN=0)),
    ("multiplayer guitar", guitars, dict(MSEL=0)),
    ("multiplayer difficulty", skill, dict(MSEL=3)),
    ("tutorial groups", tutorials, dict(DETAIL=0)),
    ("lessons", lessons, dict(DETAIL=3)),
    ("training", training, dict(SCREEN=0)),
    ("practice section", sections, dict(FOCUS=1)),
    ("practice end section", ends, dict(FOCUS=2)),
    ("practice speed", speed, dict(FOCUS=2)),
    ("quick play setlist", quick, dict(SCREEN=0)),
]:
    screen(name + " for back", *nav)
    # A screen with no CONTINUE box has BACK at the left.
    click("helpbar back on " + name, *((190, 500) if name == "audio" else helpbar), **want)

# ---- store ------------------------------------------------------------------
store = hub + key("down", 100) * 3 + key("enter", 1500)
screen("store front", *store, SCREEN=11, STORE=0)
for c, y in enumerate([140, 193, 261, 321, 392, 461]):
    click("category %d" % c, 660, y, CAT=c, STORE=2)
screen("store item", *(store + key("enter", 500)), STORE=2, ITEM=0)
click("next item", 660, 388, ITEM=1)
click("previous item", 660, 140, ITEM=23)
click("buy without the money", 660, 428, STORE=2, ITEM=0)
click("back to the categories", 660, 464, STORE=0, SCREEN=11)

# ---- pause, failure, results ------------------------------------------------
screen("pause", *panel(24), PHASE=3)
click("resume", 480, 242, PHASE=2)
click("restart", 480, 276, PHASE=5)
click("audio settings", 480, 309, PAUSE=2, PHASE=3, SUB=1)
click("video settings", 480, 343, PAUSE=3, PHASE=3, SUB=2)
click("quit", 480, 377, PHASE=1)
for name, y in [("audio", 309), ("video", 343)]:
    screen("pause " + name, *(panel(24) + ("click:480,%d" % y, "w:600")), PHASE=3)
    click("helpbar back from pause " + name, 190 if name == "audio" else 320, 500, SUB=0, PHASE=3)
# A lefty flip change asks for a restart (lefty_restart.milo) instead of leaving.
lefty = ("click:480,343", "w:600", "click:500,144", "w:100", "click:320,500", "w:600")
screen("lefty restart prompt", *(panel(24) + lefty), PHASE=3, SUB=0)
click("no pause buttons behind the prompt", 480, 242, PHASE=3)
click("cancel", 480, 377, PHASE=3, SUB=2)
do("click:320,500", "w:600", "click:480,242", "is:%d:2" % PHASE)  # reverted: no second prompt
click("ok", 480, 338, PHASE=5)
screen("practice pause", *panel(25), PHASE=3)
click("resume section", 480, 207, PHASE=2)
for i in range(1, 6):
    do("back:1", "#[practice pause row %d]" % i, "click:480,%d" % (207 + i * 42), "is:%d:%d" % (PRACT_PAUSE, i))
screen("tutorial pause", *panel(26), PHASE=3)
click("resume lesson", 480, 207, PHASE=2)
click("quit lesson", 480, 291, SCREEN=9)

screen("song failed", *(key("enter", 1500) * 3), "w:8000", "fail", "w:6000", PHASE=4)
click("retry", 480, 326, PHASE=5)
click("new song", 480, 360, PHASE=1, SCREEN=4)
click("exit", 480, 394, PHASE=1, SCREEN=0)
screen("results", *panel(20), PHASE=4)
click("continue", 696, 432, PHASE=1)  # no career panel queued
click("more stats", 694, 459, STATS=1)
screen("more stats", *panel(21), STATS=1)
click("back", 696, 432, STATS=0)
screen("two-player results", *panel(22, 5), PHASE=4)
click("more stats", 694, 459, STATS=1)

# ---- after the show ---------------------------------------------------------
screen("poster", *panel(7, 255), PANEL=1, KIND=7)  # no new venue
click("continue", 480, 294, PANEL=0, SCREEN=4)
click("replay", 480, 349, PHASE=5)
click("exit", 480, 404, SCREEN=0)
screen("encore", *panel(6, 2), KIND=6, IFOCUS=0)
click("yes", 456, 396, PANEL=0, PHASE=5)
click("no", 484, 442, PANEL=0)
# Free Bird asks three more times.
freebird = panel(6, 35)
screen("free bird encore", *freebird, KIND=6, IFOCUS=0)
click("yes", 456, 396, IFOCUS=2, PANEL=1)
click("no", 484, 442, PANEL=0)
asks = [((482, 298), (495, 343)), ((475, 317), (466, 363)), ((481, 304), (496, 351))]
reach = ("click:456,396", "w:100")
for step, ((yx, yy), (nx, ny)) in enumerate(asks, 1):
    screen("encore ask %d" % step, *(freebird + reach), IFOCUS=step * 2)
    if step < 3:
        click("yes", yx, yy, IFOCUS=step * 2 + 2, PANEL=1)
    else:
        click("yes", yx, yy, PANEL=0, PHASE=5)
    click("no", nx, ny, PANEL=0)
    reach += ("click:%d,%d" % (yx, yy), "w:100")
screen("top rockers keyboard", *panel(5), KIND=5)
for n in (1, 13, 29, 35):
    click("key %d" % n, 346 + (n % 10) * 44, 410 + (n // 10) * 18, KB=n, PANEL=1)
for kind, name in [(1, "sponsorship"), (2, "venue map"), (3, "gig money"), (4, "new guitar"), (8, "win letter")]:
    screen(name, *panel(kind, 1), PANEL=1)
    click("anywhere", 480, 300, PANEL=0)

with tempfile.TemporaryDirectory() as tmp:
    exe = sys.argv[1] if len(sys.argv) > 1 else build(tmp)
    sys.exit(subprocess.run([exe, "-o", os.path.join(tmp, "frames")] + steps, cwd=PORT).returncode)
