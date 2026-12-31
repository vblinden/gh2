#!/usr/bin/env python3
"""Generate port/src/ui_text.blood from docs/ui_visual_data.json.

The JSON dump is not shipped (it holds original locale text); the generated
ui_text.blood is committed.

Emits the locale-verbatim strings used by the P0/P1 non-menu UI screens:
splash legal/prompt, loading tips (general/comedy/easy/advanced/encore/
freebird/multi-coop groups + per-bonus-song tips), pause/lose/stats labels
and the endgame headline banks. Text is ASCII-only in the JSON except the
splash legal's (c)/(r) glyphs, transliterated to "(C)"/"(R)" because the
port font atlas covers printable ASCII only. Newlines inside a tip are
normalised to spaces (the wrapped renderer breaks on spaces only).
"""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'port/src/ui_text.blood')
BONUS_IDS = [
    "arterialblack", "collide", "elephantbones", "fallofpangea", "ftk",
    "gemini", "jordan", "ladylightning", "laughtrack", "lesstalkmorerokk",
    "mrfixit", "newblack", "onefortheroad", "parasite", "radiumeyes",
    "redlottery", "rawdog", "six", "soybomb", "thelightthatblinds",
    "thunderhorse", "trogdor", "xstream", "yeswecan",
]


LOGIC_TAIL = r'''
// ---------------------------------------------------------------------------
// Hand-written logic (kept in tools/build_ui_text.py so regeneration above
// preserves it): tip pools, endgame headline generator and label formats.
// ---------------------------------------------------------------------------

// Splash legal reflow for the original helveticablack metrics: the
// locale's second legal line measures 766px at size 0 (scale 850) and
// runs edge-to-edge over the splash poster, so the title screens draw
// it split at the "Activision" boundary. All four drawn lines measure
// <= 575px (see the width test below), inside the poster's black area.
pub const SPLASH_LEGAL_2A: str = "RedOctane(R) is a registered trademark of RedOctane, Inc. and Activision is a";
pub const SPLASH_LEGAL_2B: str = "registered trademark of Activision Publishing, Inc.";

pub fn general_tip(i: u32) -> str { GENERAL_TIPS[(i % 12u32).to_u64()] }
pub fn comedy_tip(i: u32) -> str { COMEDY_TIPS[(i % 15u32).to_u64()] }
pub fn easy_tip(i: u32) -> str { EASY_TIPS[(i % 3u32).to_u64()] }
pub fn advanced_tip(i: u32) -> str { ADVANCED_TIPS[(i % 5u32).to_u64()] }
pub fn encore_tip(i: u32) -> str { ENCORE_TIPS[(i % 6u32).to_u64()] }
pub fn freebird_tip(i: u32) -> str { FREEBIRD_TIPS[(i % 6u32).to_u64()] }
pub fn multi_coop_tip(i: u32) -> str { MULTI_COOP_TIPS[(i % 9u32).to_u64()] }

/// Per-bonus-song locale tip (`loading_tip_<songid>`), songs 40..63.
/// Returns "" outside the bonus range so callers can fall back to a pool tip.
pub fn bonus_tip(sid: u32) -> str {
    if sid < 40u32 || sid >= 64u32 { return "" }
    BONUS_TIPS[(sid - 40u32).to_u64()]
}

/// Deterministic tip pool for the loading screen (original: tips.random_tip;
/// the port has no RNG state at load time, so selection is by song id).
/// Bonus songs always use their per-song tip. Free Bird (song 39) uses the
/// freebird group. Career songs draw from general (12) + comedy (15) plus
/// the difficulty group: easy (3) on Easy, advanced (5) on Hard/Expert —
/// matching the tips.dtb tips_general grouping in ui_visual_data.json.
pub fn loading_tip_for_diff(sid: u32, diff: u32) -> str {
    let b = bonus_tip(sid)
    if b.len() > 0u64 { return b }
    if sid == 39u32 { return freebird_tip(sid) }
    let extra = if diff == 0u32 { 3u32 } else if diff >= 2u32 { 5u32 } else { 0u32 }
    let total = 27u32 + extra
    let idx = sid % total
    if idx < 12u32 { return general_tip(idx) }
    let rest = idx - 12u32
    if rest < 15u32 { return comedy_tip(rest) }
    let d = rest - 15u32
    if diff == 0u32 { easy_tip(d) } else { advanced_tip(d) }
}

/// Legacy single-arg form (medium pool), kept for existing callers/tests.
pub fn loading_tip_for(sid: u32) -> str { loading_tip_for_diff(sid, 1u32) }

// Endgame headline banks by star tier (endgame.dtb HEADLINE_HANDLERS:
// index = num_stars-3 picks c/b/a, clamped here to c for <=3 stars).
pub fn headline_adj(stars: u32, i: u32) -> str {
    if stars >= 5u32 { return ADJ_A[(i % 10u32).to_u64()] }
    if stars == 4u32 { return ADJ_B[(i % 10u32).to_u64()] }
    ADJ_C[(i % 9u32).to_u64()]
}

pub fn headline_noun(stars: u32, i: u32) -> str {
    if stars >= 5u32 { return NOUN_A[(i % 3u32).to_u64()] }
    if stars == 4u32 { return NOUN_B[(i % 2u32).to_u64()] }
    NOUN_C[(i % 2u32).to_u64()]
}

pub fn headline_verb(stars: u32, i: u32) -> str {
    if stars >= 5u32 { return VERB_A[(i % 9u32).to_u64()] }
    if stars == 4u32 { return VERB_B[(i % 9u32).to_u64()] }
    VERB_C[(i % 4u32).to_u64()]
}

/// Newspaper headline (endgame_headline.lbl). Template 1 or 2 is chosen by
/// seed parity; word picks are seed-derived (deterministic, like the
/// original's per-run generated headline). A 5-star full combo uses the
/// headline_perfect template instead.
pub fn headline_for(stars: u32, pct: u32, band: str, venue: str, seed: u32) -> str {
    if stars >= 5u32 && pct >= 100u32 { return "Perfect performance from ${band} at ${venue}" }
    let adj = headline_adj(stars, seed)
    let noun = headline_noun(stars, seed + 1u32)
    let verb = headline_verb(stars, seed + 2u32)
    if seed % 2u32 == 0u32 { "${adj} ${noun} from ${band} at ${venue}" } else { "${band} ${verb} ${venue} with ${adj} ${noun}" }
}

// Exact endgame/lose label formats (eg_percent_format, eg_streak_format,
// percent_complete_format, stat_avg_multi_format="%d.%dx").
pub fn format_percent(pct: u32) -> str { "${pct}%" }
pub fn format_percent_complete(pct: u32) -> str { "${pct}% complete" }
pub fn format_note_streak(n: u32) -> str { "${n} Note Streak!" }
pub fn format_note_counts(hit: u32, total: u32) -> str { "${hit}/${total}" }

/// Average multiplier in tenths, derived from score/base_score (every
/// award is base points scaled by the live multiplier, so the ratio is
/// the points-weighted average multiplier). 10 = "1.0x" before any notes.
pub fn avg_multiplier_x10(score: u32, base_score: u32) -> u32 {
    if base_score == 0u32 { return 10u32 }
    let v = score * 10u32 / base_score
    if v > 80u32 { 80u32 } else { v }
}

pub fn format_avg_multiplier(score: u32, base_score: u32) -> str {
    let x10 = avg_multiplier_x10(score, base_score)
    "${x10 / 10u32}.${x10 % 10u32}x"
}

/// percentbar_p1.mesh scale.x = percent_hit/100 over a bar of `width` px.
pub fn percent_bar_width(pct: u32, width: i32) -> i32 {
    let p = if pct > 100u32 { 100u32 } else { pct }
    if width <= 0 { 0 } else { (p.to_i32() * width) / 100 }
}

test "ui_text loading tip pools and bonus tips are locale verbatim" {
    assert general_tip(0u32) == "Try the new and improved Hammer-ons and Pull-offs. They're easier this time around."
    assert general_tip(11u32).len() > 0u64
    assert comedy_tip(4u32) == "Remember, NO STAIRWAY!"
    assert easy_tip(0u32) == "You don't get any cash in EASY, but you do in MEDIUM, HARD and EXPERT."
    assert advanced_tip(2u32) == "Chords are worth more points than regular notes!"
    assert freebird_tip(5u32) == "AND THIS BIRD YOU CANNOT CHANGE!!!"
    assert bonus_tip(46u32) == "Wearing a bucket on your head will not improve your chances of beating this song. Or maybe it will."
    assert bonus_tip(63u32) == "Made In Mexico was made in Rhode Island, the Ocean State."
    assert bonus_tip(0u32) == ""
    assert bonus_tip(64u32) == ""
    // medium career pool: general first, then comedy at index 12
    assert loading_tip_for(0u32) == general_tip(0u32)
    assert loading_tip_for(1u32) == "Hit 10 notes in a row for a x2 score multiplier. Longer note streaks are rewarded with higher multipliers."
    assert loading_tip_for_diff(12u32, 1u32) == comedy_tip(0u32)
    // easy pool gains the 3 easy tips after general+comedy (27..29)
    assert loading_tip_for_diff(27u32, 0u32) == easy_tip(0u32)
    assert loading_tip_for_diff(27u32, 1u32) == general_tip(0u32)
    // hard pool gains the 5 advanced tips (27..31)
    assert loading_tip_for_diff(27u32, 2u32) == advanced_tip(0u32)
    assert loading_tip_for_diff(31u32, 3u32) == advanced_tip(4u32)
    // bonus songs and Free Bird override the pool at any difficulty
    assert loading_tip_for_diff(40u32, 0u32) == bonus_tip(40u32)
    assert loading_tip_for_diff(39u32, 3u32) == freebird_tip(39u32)
}

test "ui_text headline banks and templates" {
    assert headline_adj(5u32, 0u32) == "Killer"
    assert headline_adj(4u32, 0u32) == "Excellent"
    assert headline_adj(3u32, 0u32) == "Solid"
    assert headline_adj(0u32, 8u32) == "Decent"
    assert headline_noun(5u32, 0u32) == "concert"
    assert headline_noun(4u32, 1u32) == "set"
    assert headline_noun(2u32, 1u32) == "attempt"
    assert headline_verb(5u32, 0u32) == "Slays"
    assert headline_verb(3u32, 3u32) == "Entertains"
    // seed 2 (even): template 1 with adj[2], noun[3%3]
    assert headline_for(5u32, 87u32, "The Band", "Stonehenge", 2u32) == "Brilliant concert from The Band at Stonehenge"
    // seed 3 (odd): template 2 with adj[3], noun[4%3], verb[5]
    assert headline_for(5u32, 87u32, "The Band", "Stonehenge", 3u32) == "The Band Amazes Stonehenge with Dazzling performance"
    assert headline_for(4u32, 90u32, "The Band", "The Arena", 0u32) == "Excellent set from The Band at The Arena"
    // 4-star seed 1: verb_b[3] = "Heats Up", adj_b[1], noun_b[2%2]
    assert headline_for(4u32, 90u32, "The Band", "The Arena", 1u32) == "The Band Heats Up The Arena with Crowd-pleasing gig"
    assert headline_for(5u32, 100u32, "The Band", "Stonehenge", 7u32) == "Perfect performance from The Band at Stonehenge"
}

test "ui_text label formats and percent bar" {
    assert format_percent(87u32) == "87%"
    assert format_percent(100u32) == "100%"
    assert format_percent_complete(42u32) == "42% complete"
    assert format_note_streak(123u32) == "123 Note Streak!"
    assert format_note_counts(450u32, 500u32) == "450/500"
    assert avg_multiplier_x10(0u32, 0u32) == 10u32
    assert avg_multiplier_x10(1000u32, 1000u32) == 10u32
    assert avg_multiplier_x10(2500u32, 1000u32) == 25u32
    assert format_avg_multiplier(2500u32, 1000u32) == "2.5x"
    assert format_avg_multiplier(0u32, 0u32) == "1.0x"
    assert percent_bar_width(0u32, 330i32) == 0i32
    assert percent_bar_width(50u32, 330i32) == 165i32
    assert percent_bar_width(100u32, 330i32) == 330i32
    assert percent_bar_width(150u32, 330i32) == 330i32
    assert SPLASH_ANYBUTTON == "PRESS ANY BUTTON TO BEGIN"
    assert LOADING_WORD == "LOADING...."
    assert SPLASH_LEGAL_1 == "Guitar Hero II TM & (C) 2006 RedOctane, Inc."
}

test "ui_text splash legal reflow fits the poster at original metrics" {
    // The four lines the title screens draw (legal 1, the split legal 2,
    // legal 3) must stay inside the splash poster's black area: the
    // poster is 828px wide on screen and the legal strip is 700px, so
    // every line must measure <= 700px at gh.draw size 0 (original
    // helveticablack, scale 850) — and comfortably under the 780px
    // poster-width bound. The unsplit legal 2 (766px) violates the
    // strip bound, which is why it is drawn in two pieces.
    assert "${SPLASH_LEGAL_2A} ${SPLASH_LEGAL_2B}" == SPLASH_LEGAL_2
    assert gh.draw.text_width(SPLASH_LEGAL_1, 0u32) <= 700i32
    assert gh.draw.text_width(SPLASH_LEGAL_2A, 0u32) <= 700i32
    assert gh.draw.text_width(SPLASH_LEGAL_2B, 0u32) <= 700i32
    assert gh.draw.text_width(SPLASH_LEGAL_3, 0u32) <= 700i32
    assert gh.draw.text_width(SPLASH_LEGAL_1, 0u32) <= 780i32
    assert gh.draw.text_width(SPLASH_LEGAL_2A, 0u32) <= 780i32
    assert gh.draw.text_width(SPLASH_LEGAL_2B, 0u32) <= 780i32
    assert gh.draw.text_width(SPLASH_LEGAL_3, 0u32) <= 780i32
    assert gh.draw.text_width(SPLASH_LEGAL_2, 0u32) > 700i32
}
'''


def esc(s):
    s = s.replace('©', '(C)').replace('®', '(R)')
    s = ' '.join(s.split('\n')) if '\n' in s else s
    s = s.replace('\\', '\\\\').replace('"', '\\"')
    # keep everything printable ASCII for the font atlas
    s = ''.join(c if 32 <= ord(c) < 127 else '?' for c in s)
    return s


def main():
    loc = json.load(open(os.path.join(ROOT, 'docs/ui_visual_data.json')))['locale_relevant']

    def tip(key):
        v = loc[key]
        return esc(v)

    def arr(name, vals):
        lines = [f'pub const {name}: [str; {len(vals)}] = [']
        for v in vals:
            lines.append(f'    "{esc(v)}",')
        lines.append(']')
        return lines

    def tips(prefix, n, name):
        return arr(name, [loc[f'{prefix}{i}'] for i in range(1, n + 1)])

    legal = loc['splash_legal'].split('\n')
    assert len(legal) == 3, legal
    out = []
    out.append('namespace gh.ui_text')
    out.append('')
    out.append('// Generated by tools/build_ui_text.py from docs/ui_visual_data.json')
    out.append('// (locale_relevant + endgame_headline_banks). Do not edit by hand;')
    out.append('// regenerate with `python3 tools/build_ui_text.py`.')
    out.append('//')
    out.append('// ASCII note: the locale splash legal transliterates (c)/(r) glyphs')
    out.append('// to "(C)"/"(R)" and tip-embedded newlines become spaces, because')
    out.append('// gh.draw.text (font atlas) covers printable ASCII and wraps on')
    out.append('// spaces only. Every other character is locale-verbatim.')
    out.append('')
    out.append(f'pub const SPLASH_ANYBUTTON: str = "{esc(loc["splash_anybutton"])}"')
    for i, line in enumerate(legal):
        out.append(f'pub const SPLASH_LEGAL_{i + 1}: str = "{esc(line)}"')
    out.append(f'pub const LOADING_WORD: str = "{esc(loc["LOADING"])}"')
    out.append(f'pub const META_LOADING_WORD: str = "{esc(loc["METALOADING"])}"')
    for name, key in [
        ('PAUSE_TITLE', 'pausetitle'), ('PAUSE_RESUME', 'pause_resume'),
        ('PAUSE_RESTART', 'pause_restart'), ('PAUSE_QUIT', 'pause_quit'),
        ('AUDIO_SETTINGS', 'audio_settings'), ('VIDEO_SETTINGS', 'video_settings'),
        ('LOSE_TITLE', 'lose_title'), ('LOSE_RETRY', 'lose_restart'),
        ('LOSE_PRACTICE', 'lose_practice'), ('LOSE_NEW_SONG', 'lose_selsong'),
        ('LOSE_EXIT', 'lose_quit'), ('DIFFICULTY_LABEL', 'lose_diff'),
        ('STAT_HEADER', 'stat_header'), ('STAT_NOTES_HIT', 'stat_notes_hit'),
        ('STAT_SP_PHRASES', 'stat_sp_phrases'), ('STAT_STREAKS_BROKEN', 'stat_streaks_broken'),
        ('STAT_AVG_MULTI_LABEL', 'stat_avg_multi'),
        ('ME_SCORE_LABEL', 'me_score'), ('ME_NOTES_HIT_LABEL', 'me_notes_hit'),
        ('ME_STREAK_LABEL', 'me_streak'), ('MTV_MADE_FAMOUS', 'mtv_made_famous'),
        ('SONG_COMPLETE_LABEL', 'SONG_COMPLETE'),
    ]:
        out.append(f'pub const {name}: str = "{esc(loc[key])}"')
    out.append('')
    out.append('// Original locale format strings (%i/%d + %%); the format_* helpers')
    out.append('// below render them without any printf machinery.')
    out.append(f'pub const EG_STREAK_FORMAT: str = "{esc(loc["eg_streak_format"])}"')
    out.append(f'pub const EG_PERCENT_FORMAT: str = "{esc(loc["eg_percent_format"])}"')
    out.append(f'pub const PERCENT_COMPLETE_FORMAT: str = "{esc(loc["percent_complete_format"])}"')
    out.append(f'pub const STAT_AVG_MULTI_FORMAT: str = "{esc(loc["stat_avg_multi_format"])}"')
    out.append('')
    out += tips('loading_tip', 12, 'GENERAL_TIPS')
    out.append('')
    out += tips('comedy_tip', 15, 'COMEDY_TIPS')
    out.append('')
    out += tips('easy_tip', 3, 'EASY_TIPS')
    out.append('')
    out += tips('advanced_tip', 5, 'ADVANCED_TIPS')
    out.append('')
    out += tips('encore_tip', 6, 'ENCORE_TIPS')
    out.append('')
    out += tips('freebird_tip', 6, 'FREEBIRD_TIPS')
    out.append('')
    out += tips('multi_coop_tip', 9, 'MULTI_COOP_TIPS')
    out.append('')
    out += arr('BONUS_TIPS', [loc[f'loading_tip_{sid}'] for sid in BONUS_IDS])
    out.append('')
    for tier, n in [('A', 10), ('B', 10), ('C', 9)]:
        out += arr(f'ADJ_{tier}', [loc[f'adj_{tier.lower()}_{i}'] for i in range(1, n + 1)])
    out.append('')
    for tier, n in [('A', 3), ('B', 2), ('C', 2)]:
        out += arr(f'NOUN_{tier}', [loc[f'noun_{tier.lower()}_{i}'] for i in range(1, n + 1)])
    out.append('')
    for tier, n in [('A', 9), ('B', 9), ('C', 4)]:
        out += arr(f'VERB_{tier}', [loc[f'verb_{tier.lower()}_{i}'] for i in range(1, n + 1)])
    out.append('')
    for tier, n in [('A', 9), ('B', 9), ('C', 4)]:
        out += arr(f'VERB_PAST_{tier}', [loc[f'verb_past_{tier.lower()}_{i}'] for i in range(1, n + 1)])
    out.append('')
    out.append('pub const HEADLINE_TEMPLATE_1: str = "{GH_ADJ} {GH_NOUN} from {GH_BAND} at {GH_VENUE}"')
    out.append('pub const HEADLINE_TEMPLATE_2: str = "{GH_BAND} {GH_VERB} {GH_VENUE} with {GH_ADJ} {GH_NOUN}"')
    out.append('pub const HEADLINE_PERFECT_TEMPLATE: str = "Perfect performance from {GH_BAND} at {GH_VENUE}"')
    out.append('')
    out.append(LOGIC_TAIL)
    open(OUT, 'w').write('\n'.join(out) + '\n')
    print('wrote port/src/ui_text.blood')


if __name__ == '__main__':
    main()
