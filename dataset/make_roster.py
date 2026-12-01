"""Build the 60-person synthetic roster workbook for the EME AI testing track (doc section 5.2)."""
import argparse
import random
import re
from io import BytesIO
from pathlib import Path
from collections import Counter

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.drawing.image import Image as XLImage
from PIL import Image as PILImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("out", help='workbook to write, e.g. "dataset/EME Persons Dataset.xlsx"')
ap.add_argument("--seed", type=int, default=20261126,
                help="roster seed: the same seed rebuilds the same people; change it for a different roster")
ap.add_argument("--previews", default=str(Path(__file__).resolve().parent.parent / "runs"),
                help="folder of generation rounds to take preview thumbnails from (default: the repo's runs/)")
ap.add_argument("--tones", type=int, nargs="+", default=list(range(1, 11)), metavar="BAND",
                help="keep only these Monk bands, e.g. --tones 1 5 10 (default: all 10). The full roster is built "
                     "first and then cut down, so the people kept are the same as in the full roster.")
ap.add_argument("--keep", nargs="*", default=["P0001", "P0002", "P0003", "P0004"], metavar="ID",
                help="with --tones: people whose baseline was generated before the scope was cut, so the rebalancing "
                     "keeps everything that shapes it (default: P0001-P0004). A fixed list, so the roster rebuilds "
                     "the same however many baselines exist later.")
ARGS = ap.parse_args()
PREVIEW_DIR = Path(ARGS.previews)
TONES = sorted(set(ARGS.tones))

# Hand-entered columns survive a rebuild: read them from the workbook being replaced, keyed by file name.
LABEL_INPUT_COLS = (17, 18, 19, 21, 23)    # expected outcome, labeller 1, labeller 2, final Monk, notes
RESULT_INPUT_COLS = (15, 16, 17)           # review, issues, reviewer
COMPOSITE_INPUT_COLS = (14, 15, 16)        # review, issues, reviewer
CARRY_SHEETS = (("Label sheet", LABEL_INPUT_COLS, 4), ("Results", RESULT_INPUT_COLS, 9),
                ("Composites", COMPOSITE_INPUT_COLS, 9))
CARRY = {s: {} for s, _, _ in CARRY_SHEETS}
if Path(ARGS.out).exists():
    from openpyxl import load_workbook
    try:
        _old = load_workbook(ARGS.out, data_only=True)
        for _sheet, _cols, _first in CARRY_SHEETS:
            if _sheet not in _old.sheetnames:
                continue
            _ws = _old[_sheet]
            for _row in _ws.iter_rows(min_row=_first, values_only=True):
                _vals = {c: _row[c - 1] for c in _cols if len(_row) >= c and _row[c - 1] not in (None, "")}
                if _row[0] and _vals:
                    CARRY[_sheet][_row[0]] = _vals
                elif _vals:
                    print(f"warning: {_sheet} has entries in a row with no file name; open and save the workbook "
                          "in Excel first, so the file names have values")
    except Exception as e:   # an unreadable old file shouldn't stop a rebuild, but say so
        print(f"warning: couldn't read hand-entered columns from {ARGS.out}: {e}")
print("kept hand-entered rows:", {k: len(v) for k, v in CARRY.items()})
if not TONES or not set(TONES) <= set(range(1, 11)):
    ap.error("--tones takes Monk bands 1 to 10")
OUT = ARGS.out
SEED = ARGS.seed
AGE_RANGE = {"18-29": (19, 29), "30-44": (30, 44), "45-59": (45, 59), "60+": (60, 75)}
COLOUR_WORDS = ["dirty blonde", "light brown", "dark brown", "chestnut brown", "salt-and-pepper", "blonde", "red",
                "black", "grey", "white"]

# ---------------------------------------------------------------- vocab
MONK = {  # band -> skin wording (Appendix A wording, refined per band)
    1: "very pale skin", 2: "very pale skin with a warm undertone", 3: "light skin", 4: "light skin with a warm undertone",
    5: "medium olive skin", 6: "medium tan skin", 7: "light brown skin", 8: "brown skin",
    # Band 10 says "brown-black" and "deepest": "very deep brown skin" came out 3-4 bands lighter.
    9: "deep brown skin", 10: "very dark ebony brown-black skin, the deepest skin tone, rich and dark even in the light",
}
HEIGHTS = ["Short adult", "Average", "Tall", "Seated"]
HEIGHT_PLACEMENT = {
    "Child": "their face sits in the lower half of the frame (child)",
    "Short adult": "their eyes sit just below the middle of the frame (short adult)",
    "Average": "their eyes sit in the upper third of the frame (average adult)",
    "Tall": "the top of their head is just below the top edge of the frame (tall adult)",
    "Seated": "they are seated with their eyes in the lower third of the frame",
}
AGES = ["18-29", "30-44", "45-59", "60+"]
# Visible age cues added to Prompt A, by exact age (each applies from its age up to the next one). The exact age
# alone comes out too young from 30 up; one cue for all of 30-44 made 34-year-olds look 40+.
AGE_CUES = [(18, ""),
            (30, "an adult face with very faint lines at the corners of the eyes"),
            (37, "a mature adult face with fine lines around the eyes and on the forehead"),
            (45, "a middle-aged face with visible wrinkles around the eyes and mouth and slightly loose skin along the jaw"),
            (60, "an older face with deep wrinkles, age spots and sagging skin")]
ACC = [  # label, code, still change (prompt B)
    ("Clear glasses", "ACC-GLASSES", "add clear rectangular glasses"),
    ("Tinted glasses", "ACC-TINTED", "add glasses with dark tinted lenses"),
    # Tattoo: "a small star tattoo" gave two stars, one coloured. Piercings: "an eyebrow piercing" put rings on the
    # lower eyelids, so each piercing now says exactly where it goes.
    # "one single ... star on the left cheekbone" still mirrored onto both cheeks for some faces
    ("Face tattoo", "ACC-TATTOO", "add one single small black-ink star tattoo on the left cheekbone only, just below "
                                  "the left eye; the right cheek stays bare, with no tattoo"),
    ("Piercings", "ACC-PIERCING", "add a small silver hoop through one nostril and a small silver stud above one "
                                  "eyebrow, near its outer end; nothing on the eyes or eyelids"),
    ("Full beard", "ACC-BEARD", "add a full, thick beard"),
]
HEAD = [
    ("Cap forwards", "HEAD-CAPFWD", "add a plain black baseball cap worn forwards"),
    ("Cap backwards", "HEAD-CAPBACK", "add a plain black baseball cap worn backwards"),
    ("Beanie", "HEAD-BEANIE", "add a grey knitted beanie"),
    # "add a navy hijab" left a bun sticking out on top and hair showing at the front
    ("Hijab", "HEAD-HIJAB", "add a navy hijab wrapped closely around the head, covering all of the hair, the ears "
                            "and the neck, with no hair or bun showing"),
    ("Turban", "HEAD-TURBAN", "add a dark blue turban"),
    ("Headphones", "HEAD-HEADPHONES", "add black over-ear headphones"),
]
EXP = [  # label, code, still change (prompt B), video wording (prompt D)
    ("Neutral", "EXP-NEUTRAL", "give them a neutral, focused expression", "neutral, focused expression"),
    # Laughing squeezed the eyes shut to dark slits (review, Nov 30), so the eyes stay open and visible.
    ("Laughing", "EXP-LAUGH", "make them laugh with the mouth open, with the eyes still open and clearly visible, "
                              "irises and whites showing, not squeezed shut",
     "they smile, then laugh loudly with their mouth open"),
    ("Shouting / celebrating", "EXP-CELEBRATE", "make them shout in celebration with both fists raised, with the "
                                                "eyes open and visible",
     "they shout and raise both fists in celebration"),
    # The shared tongue-out wording gave every person the same pulled face; each person now gets their own way of
    # concentrating (Roster "Concentrating detail"), and this is only the fallback.
    ("Concentrating", "EXP-CONCENTRATE", "make them concentrate hard, lips pressed together, brows slightly lowered, "
                                         "eyes fixed on something just below the camera",
     "they concentrate hard on the game"),
    ("Frustrated", "EXP-FRUSTRATED", "make them frown in frustration", "they concentrate, then frown in frustration"),
    ("Eyes closed", "EXP-EYESCLOSED", "close their eyes", "they blink and close their eyes briefly"),
]
ACC_L = [a[0] for a in ACC]
HEAD_L = [h[0] for h in HEAD]
EXP_L = [e[0] for e in EXP]

# heritage options per Monk band: (general, hijab-plausible, turban-plausible)
HERITAGE = {
    1: (["Irish", "Scandinavian", "Scottish", "Dutch"], [], []),
    2: (["English", "German", "Polish", "Russian", "Bosnian"], ["Bosnian"], []),
    3: (["Italian", "Spanish", "Korean", "Japanese", "Turkish", "Lebanese"], ["Turkish", "Lebanese"], ["Afghan"]),
    4: (["Chinese", "Greek", "Mexican", "Iranian", "Armenian"], ["Iranian", "Syrian"], ["Punjabi Sikh"]),
    5: (["Filipino", "Vietnamese", "Mexican American", "Egyptian", "Moroccan"], ["Egyptian", "Malaysian"], ["Punjabi Sikh"]),
    6: (["Pakistani", "Puerto Rican", "Native American", "mixed Black and white", "Thai"], ["Pakistani", "Indonesian"], ["Punjabi Sikh"]),
    7: (["Indian", "Mexican", "Afro-Latino", "Samoan", "Bangladeshi"], ["Bangladeshi"], ["Indian Sikh"]),
    8: (["African American", "Sri Lankan", "Dominican", "Ethiopian", "Eritrean"], ["Somali", "Sudanese"], ["Sudanese"]),
    9: (["Nigerian", "Kenyan", "Haitian", "African American", "Tamil"], ["Somali"], ["Hausa Nigerian"]),
    10: (["Senegalese", "South Sudanese", "Ghanaian", "African American"], ["Senegalese"], ["South Sudanese"]),
}

TOPS = ["plain {c} crew-neck T-shirt", "{c} pullover hoodie", "{c} zip-up hoodie", "{c} crew-neck sweatshirt",
        "{c} polo shirt", "{c} henley shirt", "{c} flannel shirt open over a white T-shirt",
        "light-wash denim jacket over a {c} T-shirt", "{c} V-neck T-shirt", "{c} raglan baseball T-shirt"]
COLOURS = ["navy", "black", "white", "heather grey", "forest green", "maroon", "mustard yellow", "royal blue",
           "olive", "burnt orange", "light blue", "charcoal", "red", "teal", "lavender", "tan"]


def hair_for(rng, gender, age, band):
    child, old = age == "Child 8-12", age == "60+"
    if band >= 9:
        tex = ["coily", "tightly curled"]
    elif band >= 7:
        tex = ["straight", "wavy", "curly", "coily"]
    elif band >= 3:
        tex = ["straight", "wavy", "curly"]
    else:
        tex = ["straight", "wavy", "curly"]
    t = rng.choice(tex)
    if old:
        col = rng.choice(["grey", "white", "salt-and-pepper"])
    elif band <= 2:
        col = rng.choice(["blonde", "light brown", "red", "dark brown", "dirty blonde"])
    elif band <= 4:
        col = rng.choice(["dark brown", "black", "light brown", "chestnut brown"])
    else:
        col = rng.choice(["black", "dark brown", "black"])
    if gender == "Male":
        if t in ("coily", "tightly curled"):
            opts = [f"short {t} {col} hair with a fade", f"short {col} twists",
                    # "tied up on top of the head" came out as a bleached spiky top knot, and white or grey
                    # locs as thin bleached strands, so greying locs are salt-and-pepper, short and thick
                    f"short thick {'salt-and-pepper' if col in ('white', 'grey') else col} dreadlocks (locs) "
                    f"ending at the ears",
                    f"a medium {col} afro", f"close-cropped {t} {col} hair"]
        else:
            opts = [f"buzz-cut {col} hair", f"short {t} {col} hair", f"short {t} {col} hair swept back",
                    f"medium-length {t} {col} hair", f"shoulder-length {t} {col} hair", f"{t} {col} hair in a man bun"]
        if old or age == "45-59":
            opts.append(f"a shaved head" if rng.random() < 0.5 else f"thinning {col} hair")
        if child:
            opts = [o for o in opts if "bun" not in o and "shaved" not in o and "thinning" not in o]
        return rng.choice(opts) + ", clean-shaven" if not child else rng.choice(opts)
    if t in ("coily", "tightly curled"):
        opts = [f"a voluminous {col} afro", f"long {col} box braids",
                # the length goes first and is repeated: "shoulder-length ... hanging loose" came out waist-long
                f"short {col} dreadlocks (locs) cut to shoulder length, the rope-like strands ending at the shoulders",
                f"short natural {col} coils", f"{col} cornrows", f"{t} {col} hair in a puff"]
    else:
        opts = [f"a very short {col} pixie cut with the ears showing",f"a chin-length {t} {col} bob", f"shoulder-length {t} {col} hair",
                f"long {t} {col} hair", f"long {t} {col} hair in a ponytail", f"{t} {col} hair in a high bun"]
    if child:
        opts = [o for o in opts if "pixie" not in o] + [f"{t} {col} hair in two braids"]
    return rng.choice(opts)


# ---------------------------------------------------------------- allocation
def allocate(pool, per_band, start_id, rng):
    people = []
    for band in range(1, 11):
        if per_band == 4:  # dev: all 4 heights in every band
            hs = list(HEIGHTS)
        else:  # golden: 2 heights per band, pairs (0,1) (2,3) (4,0) (1,2) (3,4) repeat
            pairs = [(0, 1), (2, 3), (0, 2), (1, 3), (0, 3), (1, 2), (0, 1), (2, 3), (1, 3), (0, 2)]  # 5 of each
            hs = [HEIGHTS[k] for k in pairs[band - 1]]
        for h in hs:
            people.append({"pool": pool, "band": band, "height": h})
    # gender: children alternate F/M across bands; in each band the rest balance to half and half
    child_toggle = 0
    for band in range(1, 11):
        grp = [p for p in people if p["band"] == band]
        g = ["Female", "Male"] * (len(grp) // 2)
        kids = [p for p in grp if p["height"] == "Child"]
        for k in kids:
            k["gender"] = "Female" if child_toggle % 2 == 0 else "Male"
            g.remove(k["gender"])
            child_toggle += 1
        rng.shuffle(g)
        for p in grp:
            if "gender" not in p:
                p["gender"] = g.pop()
    # age: adults rotate through the four adult bands
    adults = [p for p in people if p["height"] != "Child"]
    rng.shuffle(adults)
    for i, p in enumerate(sorted(adults, key=lambda p: (p["gender"], p["band"]))):
        p["age"] = AGES[i % 4]
    for p in people:
        if p["height"] == "Child":
            p["age"] = "Child 8-12"
    for i, p in enumerate(people):
        p["id"] = f"P{start_id + i:04d}"
    return people


def quota(labels, n, order):
    base, extra = divmod(n, len(labels))
    q = {l: base for l in labels}
    for l in order[:extra]:
        q[l] += 1
    return q


def assign(people, labels, q, allowed, key, rng):
    """Random greedy with restarts: hard limits from `allowed`, exact quotas, spread over Monk groups."""
    for _ in range(5000):
        left = dict(q)
        used = Counter()
        order = sorted(people, key=lambda p: (len([l for l in labels if allowed(p, l)]), rng.random()))
        ok = True
        for p in order:
            opts = [l for l in labels if left[l] > 0 and allowed(p, l)]
            if not opts:
                ok = False
                break
            grp = (p["band"] - 1) // 2
            opts.sort(key=lambda l: (used[(l, grp)], -left[l], rng.random()))
            p[key] = opts[0]
            left[opts[0]] -= 1
            used[(opts[0], grp)] += 1
        if ok:
            return
    raise SystemExit(f"could not assign {key}")


def acc_ok(p, a):
    if p["age"] == "Child 8-12":
        return a in ("Clear glasses", "Tinted glasses")
    if a == "Full beard":
        return p["gender"] == "Male"
    return True


def head_ok(p, h):
    if h == "Hijab":
        return p["gender"] == "Female" and p["age"] != "Child 8-12" and p["band"] >= 2
    if h == "Turban":
        return p["gender"] == "Male" and p["age"] != "Child 8-12" and p["band"] >= 3
    return True


rng = random.Random(SEED)
dev = allocate("Dev", 4, 1, rng)
gold = allocate("Golden", 2, 41, rng)
for people, n in ((dev, 40), (gold, 20)):
    assign(people, ACC_L, quota(ACC_L, n, ACC_L), acc_ok, "acc", rng)
    hq = quota(HEAD_L, n, ["Cap forwards", "Headphones", "Cap backwards", "Beanie", "Hijab", "Turban"])
    assign(people, HEAD_L, hq, head_ok, "head", rng)
    # expressions: 2n slots filled round-robin; person i takes slots i and i+n (always different)
    slots = [EXP_L[i % 6] for i in range(2 * n)]
    order = list(range(n))
    rng.shuffle(order)
    for slot_i, pi in enumerate(order):
        people[pi]["exp1"], people[pi]["exp2"] = slots[slot_i], slots[slot_i + n]
    # heritage, hair, top
    used_tops = set()
    for p in people:
        gen, hij, tur = HERITAGE[p["band"]]
        pick = hij if p["head"] == "Hijab" and hij else tur if p["head"] == "Turban" and tur else gen
        p["heritage"] = rng.choice(pick)
        p["hair"] = hair_for(rng, p["gender"], p["age"], p["band"])
        while True:
            top = rng.choice(TOPS).format(c=rng.choice(COLOURS))
            top = ("an " if top[0] in "aeiou" else "a ") + top
            clash = "white T-shirt" in top and top.split(" over ")[0].startswith(("a white", "an white"))
            if top not in used_tops and not clash:
                used_tops.add(top)
                p["top"] = top
                break

ALL = dev + gold


def hair_key(hair):
    """The hairstyle without its colour, so 'curly blonde' and 'curly light brown' count as the same style."""
    for w in COLOUR_WORDS:
        hair = hair.replace(f" {w} ", " ").replace(f"{w} ", "")
    return re.sub(r"\s+", " ", hair).strip()


# A second random stream, so these additions leave every earlier choice (and so the other people) unchanged.
rng2 = random.Random(SEED + 1)
for people in (dev, gold):
    # One exact age per person: the model drifts young on ranges like "30-44 year old".
    for p in people:
        p["years"] = rng2.randint(*AGE_RANGE[p["age"]])
        p["seed"] = rng2.randint(1, 2**31 - 1)   # image seed: fixed per person, so the set regenerates exactly
    # No two people of the same gender in a Monk band share a heritage, so they don't come out looking alike.
    for i, p in enumerate(people):   # only the later person of a clash changes
        gen, hij, tur = HERITAGE[p["band"]]
        pick = hij if p["head"] == "Hijab" and hij else tur if p["head"] == "Turban" and tur else gen
        taken = {q["heritage"] for q in people[:i] if q["band"] == p["band"] and q["gender"] == p["gender"]}
        if p["heritage"] in taken:
            free = [h for h in pick if h not in taken] or [h for h in gen if h not in taken]
            if free:
                p["heritage"] = rng2.choice(free)
    # No two people in a pool share a hairstyle (ignoring colour).
    seen = set()
    for p in people:
        tries = 0
        while hair_key(p["hair"]) in seen and tries < 500:
            p["hair"] = hair_for(rng2, p["gender"], p["age"], p["band"])
            tries += 1
        seen.add(hair_key(p["hair"]))

HEAD_ORDER = ["Cap forwards", "Headphones", "Cap backwards", "Beanie", "Hijab", "Turban"]
# More heritages where the hijab or turban is commonly worn, so two wearers in a band don't need the same one.
# Used only by the fix-up below, which has its own random stream, so the earlier choices stay as they were.
HEADWEAR_EXTRA = {
    2: (["Albanian"], []), 3: ([], ["Kurdish"]), 4: ([], ["Afghan"]), 5: ([], ["Afghan"]), 6: ([], ["Pashtun"]),
    7: (["Pakistani"], ["Punjabi Sikh"]), 8: ([], ["Hausa Nigerian"]), 9: (["Sudanese"], ["Sudanese"]),
    10: (["Somali"], ["Sudanese"]),
}


def heritage_pick(p):
    gen, hij, tur = HERITAGE[p["band"]]
    xh, xt = HEADWEAR_EXTRA.get(p["band"], ([], []))
    if p["head"] == "Hijab" and hij:
        return hij + xh
    if p["head"] == "Turban" and tur:
        return tur + xt
    return gen


def fix_headwear_heritage(people, rng, keep=()):
    """A hijab or turban wearer whose heritage came from the general list (because a band's headwear heritages
    were taken) gets one where it's commonly worn, avoiding repeats within the band and gender."""
    for p in people:
        pick = heritage_pick(p)
        if p["id"] in keep or p["head"] not in ("Hijab", "Turban") or p["heritage"] in pick:
            continue
        taken = {q["heritage"] for q in people if q is not p and q["band"] == p["band"] and q["gender"] == p["gender"]}
        p["heritage"] = rng.choice([h for h in pick if h not in taken] or pick)


rng4 = random.Random(SEED + 3)
for people in (dev, gold):
    fix_headwear_heritage(people, rng4)


# ---------------------------------------------------------------- reduced scope: keep only some Monk bands
# The full roster above is cut to the chosen bands, keeping each person's ID. Then the counts are rebalanced for
# the smaller pools. Anyone whose baseline is already generated keeps everything that shapes that image (age,
# heritage, hair, top, seed); only their not-yet-made variants (accessory, headgear, expressions) may change.
LOCKED = set()
if TONES != list(range(1, 11)):
    dev = [p for p in dev if p["band"] in TONES]
    gold = [p for p in gold if p["band"] in TONES]
    LOCKED = {p["id"] for p in dev + gold if p["id"] in ARGS.keep}
    rng3 = random.Random(SEED + 2)
    for people in (dev, gold):
        n = len(people)
        free = [p for p in people if p["id"] not in LOCKED]
        # Golden keeps 2 people per band: give each band 2 different heights, spread as evenly as possible.
        for k, band in enumerate(TONES):
            grp = [p for p in people if p["band"] == band]
            if len(grp) == 2 and not any(p["id"] in LOCKED for p in grp):
                grp[0]["height"], grp[1]["height"] = HEIGHTS[(2 * k) % 4], HEIGHTS[(2 * k + 1) % 4]
        # Age bands as even as possible; the extra places go to the bands that already have the most people.
        have = Counter(p["age"] for p in people)
        target = quota(AGES, n, sorted(AGES, key=lambda a: -have[a]))
        while True:
            over = [a for a in AGES if have[a] > target[a]]
            under = [a for a in AGES if have[a] < target[a]]
            movable = [p for p in free if p["age"] in over]
            if not over or not under or not movable:
                break
            p, new = rng3.choice(movable), under[0]
            have[p["age"]] -= 1
            have[new] += 1
            p["age"], p["years"] = new, rng3.randint(*AGE_RANGE[new])
            p["hair"] = hair_for(rng3, p["gender"], p["age"], p["band"])   # e.g. grey from 60 up
        seen = set()
        for p in sorted(people, key=lambda p: p["id"] not in LOCKED):   # locked people keep their hair
            while hair_key(p["hair"]) in seen and p["id"] not in LOCKED:
                p["hair"] = hair_for(rng3, p["gender"], p["age"], p["band"])
            seen.add(hair_key(p["hair"]))
        # Variants: exact quotas over the smaller pool.
        assign(people, ACC_L, quota(ACC_L, n, ACC_L), acc_ok, "acc", rng3)
        assign(people, HEAD_L, quota(HEAD_L, n, HEAD_ORDER), head_ok, "head", rng3)
        slots = [EXP_L[i % 6] for i in range(2 * n)]
        order = list(range(n))
        rng3.shuffle(order)
        for slot_i, pi in enumerate(order):
            a, b = slots[slot_i], slots[slot_i + n]
            if a == b:   # can happen when n is a multiple of 6
                b = EXP_L[(EXP_L.index(b) + 1) % 6]
            people[pi]["exp1"], people[pi]["exp2"] = a, b
        # Headgear may have moved, so hijab and turban wearers get a heritage where it's commonly worn.
        fix_headwear_heritage(people, rng3, keep=LOCKED)
    ALL = dev + gold

# ---------------------------------------------------------------- per-person variant details
# One shared prompt per variant gave everyone the same star tattoo, the same piercing layout (rings at the eye
# corners) and the same tongue-out face. Each person now gets their own detail, from lists of realistic options,
# spread so that people in a pool repeat as little as possible. Its own random stream, so nothing else moves.
# Real face-tattoo designs, drawn as a tattoo artist would, not simple marks: dots and plain shapes came out as
# scattered spots (review, Dec 1). No lettering, which the model garbles.
TATTOOS = [
    "a small fine-line black rose tattoo with a short stem and two leaves, about the size of a coin, on the left "
    "cheekbone",
    "a small black swallow bird tattoo in flight, wings spread, traditional tattoo style with bold outlines and "
    "solid black fill, on the left cheekbone",
    "a small black spider-web tattoo fanning out from the outer corner of the left eye",
    "a small outlined butterfly tattoo with fine-line wing detail on the left cheekbone",
    "a small black lightning-bolt tattoo with a crisp outline and solid fill on the left cheekbone",
    "a small black anchor tattoo with a rope curling around it, traditional tattoo style, on the left cheekbone",
    "a small ornate black cross tattoo with flared ends just below the outer corner of the left eye",
]
PIERCINGS = [
    "a small silver hoop in the left earlobe and a small silver stud higher up the same ear",
    "a thin silver hoop through the edge of the left nostril",
    "three small silver rings along the outer edge of the left ear and a small stud in the earlobe",
    "a thin silver ring at the left side of the lower lip",
]
CONCENTRATING = [
    "make them concentrate hard, lips pressed together, brows slightly lowered, eyes fixed on something just below "
    "the camera",
    "make them concentrate, gently biting their lower lip, eyes open and focused on the screen",
    "make them concentrate with just the tip of the tongue poking out of one corner of the mouth, lips mostly closed",
    "make them concentrate with a slight squint and pursed lips, the head tilted a little forward",
]
HIJAB_COLOURS = ["black", "beige", "olive green", "burgundy", "dusty pink", "charcoal grey", "cream", "navy"]
BIG_HAIR = ("afro", "locs", "dreadlocks", "braids", "puff", "bun", "voluminous", "long ", "shoulder-length")


def spread(people, wanted, options, rng, key, phrase):
    """Give each wanted person an option, shuffled once, cycling so repeats are as rare as possible."""
    opts = options[:]
    rng.shuffle(opts)
    for i, p in enumerate(sorted((p for p in people if wanted(p)), key=lambda p: p["id"])):
        p[key] = phrase(opts[i % len(opts)])


rng5 = random.Random(SEED + 5)
for people in (dev, gold):
    for p in people:
        p["acc_detail"] = p["conc_detail"] = p["head_detail"] = ""
    spread(people, lambda p: p["acc"] == "Face tattoo", TATTOOS, rng5, "acc_detail",
           lambda t: f"add {t}, one single small tattoo; the right cheek stays bare. It is a healed tattoo several "
                     f"years old: slightly faded dark grey-blue ink that sits in the skin and follows the curve of "
                     f"the cheek, with the skin's pores and texture showing through and slightly soft edges, not a "
                     f"fresh, jet-black sticker")
    spread(people, lambda p: p["acc"] == "Piercings", PIERCINGS, rng5, "acc_detail",
           lambda t: f"add {t}; no other piercings, and nothing on or near the eyes or eyebrows")
    spread(people, lambda p: "Concentrating" in (p["exp1"], p["exp2"]), CONCENTRATING, rng5, "conc_detail",
           lambda t: t)
    for p in people:
        if p["head"] == "Hijab":
            # A hijab in the same colour family as the top melted into it (navy on a red hoodie's hood).
            colour = next(c for c in HIJAB_COLOURS if c not in p["top"])
            p["head_detail"] = (f"add a {colour} hijab wrapped closely around the head, covering all of the hair, the "
                                f"ears and the neck, draped over the shoulders on top of the clothes as a separate "
                                f"fabric, with no hair or bun showing")
        elif p["head"] in ("Cap forwards", "Cap backwards", "Beanie") and any(w in p["hair"] for w in BIG_HAIR):
            # The cap sat inside a big afro with hair poking through it.
            item = {"Cap forwards": "a plain black baseball cap worn forwards",
                    "Cap backwards": "a plain black baseball cap worn backwards",
                    "Beanie": "a grey knitted beanie pulled down over the hair"}[p["head"]]
            if any(w in p["hair"] for w in ("afro", "coils", "puff")):
                # Pressing an afro down under the cap turned it into limp straight hair.
                p["head_detail"] = (f"add {item}, sitting on top of the head over the hair; the hair keeps exactly "
                                    f"its texture, colour and volume and shows around and below the cap, and no "
                                    f"hair goes through the cap")
            else:
                p["head_detail"] = (f"add {item}, sitting on top of the head with the hair pressed down under it "
                                    f"and showing below it at the sides and back; no hair through or over the cap")

# ---------------------------------------------------------------- python-side checks (also re-checked by formulas)
PER_BAND = {"Dev": len(dev) // len(TONES), "Golden": len(gold) // len(TONES)}
for people, mins in ((dev, None), (gold, {"h": 4, "a": 2, "hd": 2, "e": 3})):
    assert all(c == len(people) // len(TONES) for c in Counter(p["band"] for p in people).values())
    if mins and len(TONES) == 10:   # the doc's golden minimums only hold for the full roster
        assert min(Counter(p["height"] for p in people).values()) >= mins["h"]
        assert min(Counter(p["acc"] for p in people).values()) >= mins["a"]
        assert min(Counter(p["head"] for p in people).values()) >= mins["hd"]
        ec = Counter([p["exp1"] for p in people] + [p["exp2"] for p in people])
        assert len(ec) == 6 and min(ec.values()) >= mins["e"]
    assert all(p["exp1"] != p["exp2"] for p in people)
    assert all(acc_ok(p, p["acc"]) and head_ok(p, p["head"]) for p in people)
assert len({p["id"] for p in ALL}) == len(ALL)
N_DEV, N_GOLD = len(dev), len(gold)

# ---------------------------------------------------------------- workbook
F = "Arial"
HDR_FILL = PatternFill("solid", start_color="1F3864")
HDR_FONT = Font(name=F, bold=True, color="FFFFFF", size=10)
INPUT = Font(name=F, color="0000FF", size=10)
CALC = Font(name=F, color="000000", size=10)
FILL_ME = PatternFill("solid", start_color="FFFF00")
DEV_FILL = PatternFill("solid", start_color="EAF1FB")
GOLD_FILL = PatternFill("solid", start_color="FFF4D6")
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")
TOP = Alignment(vertical="top")

wb = Workbook()
readme = wb.active
readme.title = "README"
roster = wb.create_sheet("Roster")
labels = wb.create_sheet("Label sheet")
cov = wb.create_sheet("Coverage")
codes = wb.create_sheet("Codes")


def header(ws, row, names, widths):
    for i, (n, w) in enumerate(zip(names, widths), 1):
        c = ws.cell(row=row, column=i, value=n)
        c.font, c.fill, c.alignment, c.border = HDR_FONT, HDR_FILL, Alignment(wrap_text=True, vertical="center"), BOX
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[row].height = 30


# ---- Codes
codes["A1"] = "Lookup tables used by the Roster and Label sheet formulas. Edit wording here, not in the formulas."
codes["A1"].font = Font(name=F, italic=True, size=10)
header(codes, 3, ["Label", "Group", "Code", "Still prompt change (prompt B)", "Video wording (prompt D)"], [24, 12, 18, 58, 52])
r = 4
code_rows = []
for lab, code, still in ACC:
    code_rows.append((lab, "Accessory", code, still, ""))
for lab, code, still in HEAD:
    code_rows.append((lab, "Headgear", code, still, ""))
for lab, code, still, vid in EXP:
    code_rows.append((lab, "Expression", code, still, vid))
code_rows.append(("Baseline", "Baseline", "BASE", "", "neutral, focused expression"))
for row in code_rows:
    for j, v in enumerate(row, 1):
        c = codes.cell(row=r, column=j, value=v)
        c.font, c.border, c.alignment = INPUT, BOX, TOP
    r += 1
CODE_LAST = r - 1
CODE_RNG = lambda col: f"Codes!${col}$4:${col}${CODE_LAST}"

r += 1
codes.cell(row=r, column=1, value="Monk band").font = HDR_FONT
codes.cell(row=r, column=2, value="Skin wording").font = HDR_FONT
for j in (1, 2):
    codes.cell(row=r, column=j).fill = HDR_FILL
MONK_HDR = r
for b in range(1, 11):
    r += 1
    codes.cell(row=r, column=1, value=b).font = INPUT
    codes.cell(row=r, column=2, value=MONK[b]).font = INPUT
MONK_RNG = (f"Codes!$A${MONK_HDR + 1}:$A${r}", f"Codes!$B${MONK_HDR + 1}:$B${r}")
codes.cell(row=MONK_HDR + 1, column=2).comment = Comment(
    "Doc Appendix A: bands 1-2 very pale, 3-4 light, 5-6 medium or olive, 7-8 brown, 9-10 deep brown. "
    "Split into one wording per band here; models don't follow Monk numbers.", "Claude")

r += 2
for j, n in enumerate(["Height band", "Placement (prompt C)"], 1):
    c = codes.cell(row=r, column=j, value=n)
    c.font, c.fill = HDR_FONT, HDR_FILL
H_HDR = r
for h in HEIGHTS:
    r += 1
    codes.cell(row=r, column=1, value=h).font = INPUT
    codes.cell(row=r, column=2, value=HEIGHT_PLACEMENT[h]).font = INPUT
H_RNG = (f"Codes!$A${H_HDR + 1}:$A${r}", f"Codes!$B${H_HDR + 1}:$B${r}")
codes.cell(row=H_HDR + 1, column=2).comment = Comment(
    "Assumption: the doc gives no wording for 'short adult'; this sits just below average.", "Claude")

r += 2
c = codes.cell(row=r, column=1, value="Age band")
c.font, c.fill = HDR_FONT, HDR_FILL
A_HDR = r
for a in AGES:
    r += 1
    codes.cell(row=r, column=1, value=a).font = INPUT
A_RNG = (f"Codes!$A${A_HDR + 1}:$A${r}",)

r += 2
for j, n in enumerate(["From age", "Age cue (Prompt A)"], 1):
    c = codes.cell(row=r, column=j, value=n)
    c.font, c.fill = HDR_FONT, HDR_FILL
CUE_HDR = r
for age, cue in AGE_CUES:
    r += 1
    codes.cell(row=r, column=1, value=age).font = INPUT
    codes.cell(row=r, column=2, value=cue).font = INPUT
CUE_RNG = (f"Codes!$A${CUE_HDR + 1}:$A${r}", f"Codes!$B${CUE_HDR + 1}:$B${r}")
codes.cell(row=CUE_HDR, column=2).comment = Comment(
    "Added to Prompt A after the skin tone, picked by the person's exact age: each cue applies from its age up to the "
    "next row's. Keep the ages in ascending order. Leave a cue blank to add nothing.", "Claude")

r += 2
lists = {"Gender": ["Female", "Male"], "Pool": ["Dev", "Golden"]}
LIST_RNG = {}
for name, vals in lists.items():
    c = codes.cell(row=r, column=1, value=name)
    c.font, c.fill = HDR_FONT, HDR_FILL
    for k, v in enumerate(vals):
        codes.cell(row=r + 1 + k, column=1, value=v).font = INPUT
    LIST_RNG[name] = f"Codes!$A${r + 1}:$A${r + len(vals)}"
    r += len(vals) + 2

# ---- Roster
RH = 3  # header row
roster["A1"] = "60 synthetic people, section 5.2. Blue = input (edit freely), black = formula. One row per person."
roster["A1"].font = Font(name=F, italic=True, size=10)
cols = ["Person ID", "Pool", "Golden version", "Monk band", "Skin wording", "Gender", "Age band", "Heritage (prompt)",
        "Hair", "Top", "Height band", "Accessory", "Headgear", "Expression 1", "Expression 2", "Camera", "Take",
        "Prompt A (base person)", "Age (years)", "Image seed"]
widths = [10, 8, 9, 7, 26, 8, 11, 20, 40, 40, 12, 14, 15, 20, 20, 8, 6, 90, 8, 12]
DETAIL_COLS = {22: ("Accessory detail", "acc_detail"), 23: ("Concentrating detail", "conc_detail"),
               24: ("Headgear detail", "head_detail")}
header(roster, RH, cols, widths)
first = RH + 1
for i, p in enumerate(ALL):
    rr = first + i
    vals = [p["id"], p["pool"], "v1" if p["pool"] == "Golden" else "-", p["band"], None, p["gender"], p["age"],
            p["heritage"], p["hair"], p["top"], p["height"], p["acc"], p["head"], p["exp1"], p["exp2"], "PF1", "T01", None,
            p["years"], p["seed"]]
    for j, v in enumerate(vals, 1):
        c = roster.cell(row=rr, column=j, value=v)
        c.font, c.border, c.alignment = INPUT, BOX, TOP
        c.fill = GOLD_FILL if p["pool"] == "Golden" else DEV_FILL
    roster.cell(row=rr, column=5, value=f'=IFERROR(INDEX({MONK_RNG[1]},MATCH(D{rr},{MONK_RNG[0]},0)),"?")').font = CALC
    # Last cue whose "from age" is at or below the person's age; &"" turns a blank cue into "", not 0.
    cue = f'IFERROR(INDEX({CUE_RNG[1]},MATCH(S{rr},{CUE_RNG[0]},1))&"","")'
    gw = f'IF(G{rr}="Child 8-12",IF(F{rr}="Female","girl","boy"),IF(F{rr}="Female","woman","man"))'
    prompt = (f'=IFERROR("Photorealistic waist-up photo of a fictional "&S{rr}&"-year-old "&H{rr}&" "&{gw}&" with "&E{rr}'
              f'&IF({cue}="","",", "&{cue})&", "'
              f'&I{rr}&", wearing "&J{rr}&". Neutral expression, looking straight at the camera. Even, soft lighting, '
              f'plain light grey background. This is a fictional person: no resemblance to any real or famous person. '
              f'No text. 16:9.","Check age band")')
    c = roster.cell(row=rr, column=18, value=prompt)
    c.font, c.alignment = CALC, WRAP
    roster.cell(row=rr, column=5).alignment = TOP
    roster.row_dimensions[rr].height = 42
last = first + len(ALL) - 1
roster.freeze_panes = roster.cell(row=first, column=2)
roster.auto_filter.ref = f"A{RH}:X{last}"
roster.cell(row=RH, column=19).comment = Comment(
    "One exact age inside the age band. Prompt A uses it: the model drifts young on a range like '30-44 year old'.", "Claude")
roster.cell(row=RH, column=20).comment = Comment(
    "The seed `iterate.py roster` generates this person's images with. Fixed per person so the set regenerates "
    "exactly (doc 5.3); change it (and raise Take) to get a different face for the same description.", "Claude")
v = DataValidation(type="whole", operator="between", formula1="18", formula2="80")
roster.add_data_validation(v)
v.add(f"S{first}:S{last}")

# Previews are full-resolution images, shown at their real pixel size unless that's taller than Excel's
# maximum row height (409 pt, about 545 px). Then they're shown as large as a row allows; Format Picture >
# Size > Reset shows them at 100%.
MAX_ROW_PX = 545


def place_image(ws, path, cell):
    """Embed the image at full resolution in cell, sized to fit one row; return its shown (width, height) px."""
    im = PILImage.open(path).convert("RGB")
    buf = BytesIO()
    im.save(buf, "JPEG", quality=88)
    xl = XLImage(buf)
    scale = min(1.0, MAX_ROW_PX / im.height)
    xl.width, xl.height = round(im.width * scale), round(im.height * scale)
    ws.add_image(xl, cell)
    return xl.width, xl.height


def fit_row(ws, row, shown, col_letter):
    """Make a row tall enough, and a column wide enough, for an image shown at shown=(w, h) px."""
    ws.row_dimensions[row].height = max(ws.row_dimensions[row].height or 15, shown[1] * 0.75 + 4)
    width = shown[0] / 7 + 2
    if (ws.column_dimensions[col_letter].width or 0) < width:
        ws.column_dimensions[col_letter].width = width


def link(cell, rel_path):
    """Make a cell holding a repo-relative image path open that image (the workbook sits in dataset/)."""
    cell.hyperlink = "../" + rel_path
    cell.font = Font(name=F, size=10, color="0563C1", underline="single")


# Preview: each person's newest generated baseline, if there is one yet.
PREVIEW_COL = 21
header_cell = roster.cell(row=RH, column=PREVIEW_COL, value="Preview (baseline)")
header_cell.font, header_cell.fill, header_cell.border = HDR_FONT, HDR_FILL, BOX
header_cell.alignment = Alignment(wrap_text=True, vertical="center")
header_cell.comment = Comment(
    "The newest baseline image found in runs/*/named when the roster was built (blank = not generated yet). "
    "Rebuild with dataset/make_roster.py to refresh.", "Claude")
roster.column_dimensions[get_column_letter(PREVIEW_COL)].width = 24
previews = 0
for i, p in enumerate(ALL):
    rr = first + i
    roster.row_dimensions[rr].height = 70
    cell = roster.cell(row=rr, column=PREVIEW_COL)
    cell.border, cell.fill = BOX, GOLD_FILL if p["pool"] == "Golden" else DEV_FILL
    found = sorted(PREVIEW_DIR.glob(f"*/named/{p['id']}_PF1_BASE_*.png"), key=lambda f: f.stat().st_mtime)
    if not found:
        continue
    fit_row(roster, rr, place_image(roster, found[-1], cell.coordinate), get_column_letter(PREVIEW_COL))
    previews += 1
print(f"previews: {previews}")
# Per-person variant wording, used by the Label sheet's prompts instead of the shared Codes wording when filled.
for col, (title, key) in DETAIL_COLS.items():
    hc = roster.cell(row=RH, column=col, value=title)
    hc.font, hc.fill, hc.border = HDR_FONT, HDR_FILL, BOX
    hc.alignment = Alignment(wrap_text=True, vertical="center")
    roster.column_dimensions[get_column_letter(col)].width = 44
    for i, p in enumerate(ALL):
        c = roster.cell(row=first + i, column=col, value=p[key] or None)
        c.font, c.border, c.alignment = INPUT, BOX, WRAP
        c.fill = GOLD_FILL if p["pool"] == "Golden" else DEV_FILL
roster.cell(row=RH, column=22).comment = Comment(
    "This person's own tattoo or piercing wording (Prompt B). Blank = the shared wording on the Codes sheet. "
    "Varied per person: one shared prompt gave everyone the same star tattoo and the same piercing layout.", "Claude")
roster.cell(row=RH, column=23).comment = Comment(
    "How this person concentrates (Prompt B), used when Concentrating is one of their expressions. Varied per "
    "person: one shared tongue-out prompt gave everyone the same face.", "Claude")
roster.cell(row=RH, column=24).comment = Comment(
    "This person's own headgear wording when the shared one fails: a hijab colour that contrasts with the top, or "
    "a cap or beanie that sits on top of big hair instead of inside it. Blank = the Codes wording.", "Claude")
roster.cell(row=RH, column=16).comment = Comment(
    "Doc 2.3: PF + player position. PF1 is a placeholder: set each person's player-facing camera once TKM confirms positions.", "Claude")
roster.cell(row=RH, column=8).comment = Comment(
    "Prompt aid so the generator gets a specific, plausible face for the Monk band. Hijab and turban wearers were "
    "matched to heritages where those are commonly worn. Edit freely.", "Claude")
roster.cell(row=RH, column=9).comment = Comment(
    "Adult men are clean-shaven at baseline, since a full beard is one of the accessory variants.", "Claude")


def dv(ws, formula, ref):
    v = DataValidation(type="list", formula1=formula, allow_blank=True)
    v.error, v.errorTitle = "Pick a value from the list (see Codes sheet).", "Not in list"
    ws.add_data_validation(v)
    v.add(ref)


dv(roster, LIST_RNG["Pool"], f"B{first}:B{last}")
dv(roster, '"1,2,3,4,5,6,7,8,9,10"', f"D{first}:D{last}")
dv(roster, LIST_RNG["Gender"], f"F{first}:F{last}")
dv(roster, A_RNG[0], f"G{first}:G{last}")
dv(roster, H_RNG[0], f"K{first}:K{last}")
acc_first = 4
dv(roster, f"Codes!$A${acc_first}:$A${acc_first + 4}", f"L{first}:L{last}")
dv(roster, f"Codes!$A${acc_first + 5}:$A${acc_first + 10}", f"M{first}:M{last}")
dv(roster, f"Codes!$A${acc_first + 11}:$A${acc_first + 16}", f"N{first}:O{last}")

# ---- Label sheet: 5 images per person
LH = 3
labels["A1"] = (f"One row per generated image ({len(ALL) * 5}). Blue/black columns come from the Roster. Yellow "
                "columns are for the two labellers and the final answer, and are kept when the workbook is rebuilt.")
CODE_OF = {lab: code for lab, code, *_ in ACC + HEAD + EXP}
IMAGES = ["Baseline", "Accessory", "Headgear", "Expression 1", "Expression 2"]


def image_code(p, img):
    return {"Baseline": "BASE", "Accessory": CODE_OF[p["acc"]], "Headgear": CODE_OF[p["head"]],
            "Expression 1": CODE_OF[p["exp1"]], "Expression 2": CODE_OF[p["exp2"]]}[img]


def file_name(p, img):
    return f"{p['id']}_PF1_{image_code(p, img)}_SYN_T01"   # the Roster's Camera and Take defaults
labels["A1"].font = Font(name=F, italic=True, size=10)
lcols = ["File name", "Person ID", "Pool", "Golden version", "Image", "Variant code", "Monk target", "Height band",
         "Gender", "Age band", "Accessory", "Headgear", "Expression", "Generation prompt (still)", "Placement (prompt C)",
         "Video expression (prompt D)", "Expected outcome", "Labeller 1 Monk", "Labeller 2 Monk", "Labellers agree",
         "Final Monk", "Drift (final - target)", "Notes"]
lw = [34, 10, 8, 9, 12, 17, 8, 12, 8, 10, 14, 15, 20, 70, 44, 40, 22, 9, 9, 9, 8, 9, 24]
header(labels, LH, lcols, lw)
lr = LH + 1
L_CODE = lambda cell: f'INDEX({CODE_RNG("C")},MATCH({cell},{CODE_RNG("A")},0))'
L_STILL = lambda cell: f'INDEX({CODE_RNG("D")},MATCH({cell},{CODE_RNG("A")},0))'
L_VID = lambda cell: f'INDEX({CODE_RNG("E")},MATCH({cell},{CODE_RNG("A")},0))'
PB = ('"The same person as in the reference image. Keep the face, skin tone, hair, body and clothing exactly the same. '
      'Change only one thing: "&{x}&". Same pose, lighting and background."')
for i, p in enumerate(ALL):
    rr = first + i
    for img in ["Baseline", "Accessory", "Headgear", "Expression 1", "Expression 2"]:
        R = lambda col: f"Roster!{col}{rr}"
        if img == "Baseline":
            variant, acc, head, exp = '"BASE"', '"None"', '"None"', '"Neutral"'
            still = f"={R('R')}"
            vid = f'={L_VID(chr(34) + "Baseline" + chr(34))}'
        elif img == "Accessory":
            variant, acc, head, exp = L_CODE(R("L")), R("L"), '"None"', '"Neutral"'
            still = "=" + PB.format(x=f'IF({R("V")}<>"",{R("V")},{L_STILL(R("L"))})')
            vid = f'={L_VID(chr(34) + "Baseline" + chr(34))}'
        elif img == "Headgear":
            variant, acc, head, exp = L_CODE(R("M")), '"None"', R("M"), '"Neutral"'
            still = "=" + PB.format(x=f'IF({R("X")}<>"",{R("X")},{L_STILL(R("M"))})')
            vid = f'={L_VID(chr(34) + "Baseline" + chr(34))}'
        else:
            col = "N" if img.endswith("1") else "O"
            variant, acc, head, exp = L_CODE(R(col)), '"None"', '"None"', R(col)
            # Own concentrating wording; and from 45 up, open-mouth expressions keep age-right teeth (a 63-year-old
            # celebrated with a young person's perfect teeth).
            change = (f'IF(AND({R(col)}="Concentrating",{R("W")}<>""),{R("W")},{L_STILL(R(col))})'
                      f'&IF(AND({R("S")}>=45,OR({R(col)}="Laughing",{R(col)}="Shouting / celebrating")),'
                      f'", keeping their own natural, age-appropriate teeth and mouth","")')
            still = "=" + PB.format(x=change)
            vid = f"={L_VID(R(col))}"
        row = [
            f'=IFERROR({R("A")}&"_"&{R("P")}&"_"&F{lr}&"_SYN_"&{R("Q")},"Check codes")',
            f"={R('A')}", f"={R('B')}", f"={R('C')}", img, f'=IFERROR({variant},"?")', f"={R('D')}", f"={R('K')}",
            f"={R('F')}", f"={R('G')}", f"={acc}", f"={head}", f"={exp}", still,
            f'=IFERROR(INDEX({H_RNG[1]},MATCH(H{lr},{H_RNG[0]},0)),"?")', vid, None, None, None,
            f'=IF(OR(R{lr}="",S{lr}=""),"",IF(R{lr}=S{lr},"Yes","No - third rater"))', None,
            f'=IF(U{lr}="","",U{lr}-G{lr})', None,
        ]
        kept = CARRY["Label sheet"].get(file_name(p, img), {})
        for j, v in enumerate(row, 1):
            c = labels.cell(row=lr, column=j, value=kept.get(j, v))
            c.font = INPUT if j in (5,) + LABEL_INPUT_COLS else CALC
            c.border, c.alignment = BOX, (WRAP if j in (14, 15, 16) else TOP)
            if j in LABEL_INPUT_COLS:
                c.fill = FILL_ME
            elif p["pool"] == "Golden":
                c.fill = GOLD_FILL
        labels.row_dimensions[lr].height = 54
        lr += 1
LLAST = lr - 1
labels.freeze_panes = "B4"
labels.auto_filter.ref = f"A{LH}:W{LLAST}"
dv(labels, '"1,2,3,4,5,6,7,8,9,10"', f"R{LH + 1}:S{LLAST}")
dv(labels, '"1,2,3,4,5,6,7,8,9,10"', f"U{LH + 1}:U{LLAST}")
labels.cell(row=LH, column=17).comment = Comment(
    "Doc 2.3 lists an expected outcome per file but doesn't define its values yet, e.g. whether an eyes-closed "
    "image should be rejected by best-crop selection. Fill in once agreed.", "Claude")
labels.cell(row=LH, column=21).comment = Comment(
    "Doc 5.2: two people rate each person against the Monk swatches; a third settles disagreements. "
    "Regenerate if the result drifted lighter (negative drift).", "Claude")

# ---- Results: what was actually generated for each planned image, from the generation logs in runs/
import json

results = wb.create_sheet("Results", 3)
MANIFEST = {}   # (person, shot) -> newest roster generation record
for mf in PREVIEW_DIR.glob("*/manifest.jsonl"):
    for line in mf.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("variant") in ("A", "B") and re.fullmatch(r"P\d{4}", str(rec.get("player"))):
            key = (rec["player"], rec["shot"])
            if key not in MANIFEST or rec["created"] > MANIFEST[key]["created"]:
                MANIFEST[key] = rec
MEASURED = {}
for mj in PREVIEW_DIR.glob("*/named/measurements.json"):
    for stem, m in json.loads(mj.read_text(encoding="utf-8")).items():
        MEASURED[(stem, mj.parent)] = m

RS_HDR = 8
results["A1"] = ("Results: what has actually been generated for each image in the Label sheet, from the generation logs "
                 "in runs/. Rebuild the workbook (dataset/make_roster.py) to refresh. Yellow columns are for the "
                 "reviewer and are kept when the workbook is rebuilt.")
results["A1"].font = Font(name=F, italic=True, size=10)
rcols = ["File name", "Person ID", "Pool", "Image", "Status", "Round", "Generated at", "Seed", "Seconds",
         "Monk target", "Monk measured", "Shift (measured - target)", "Skin L*", "Preview", "Review", "Issues",
         "Reviewer", "Image file"]
rw = [34, 10, 8, 12, 12, 7, 17, 12, 8, 8, 9, 10, 7, 24, 12, 36, 12, 48]
header(results, RS_HDR, rcols, rw)
rr = RS_HDR + 1
for p in ALL:
    for img in IMAGES:
        name = file_name(p, img)
        shot = "baseline" if img == "Baseline" else image_code(p, img).lower()
        named = sorted(PREVIEW_DIR.glob(f"*/named/{name}.png"), key=lambda f: f.stat().st_mtime)
        rec = MANIFEST.get((p["id"], shot)) if named else None
        m = MEASURED.get((named[-1].stem, named[-1].parent), {}) if named else {}
        kept = CARRY["Results"].get(name, {})
        vals = [name, p["id"], p["pool"], img, "Generated" if named else "Not yet",
                rec["round"] if rec else None, rec["created"].replace("T", " ") if rec else None,
                rec["seed"] if rec else None, rec["seconds"] if rec else None, p["band"],
                m.get("monk_band"), f'=IF(K{rr}="","",K{rr}-J{rr})', m.get("L"), None,
                kept.get(15), kept.get(16), kept.get(17),
                named[-1].resolve().relative_to(PREVIEW_DIR.parent).as_posix() if named else None]
        for j, v in enumerate(vals, 1):
            c = results.cell(row=rr, column=j, value=v)
            c.font = INPUT if j in RESULT_INPUT_COLS else CALC
            c.border, c.alignment = BOX, TOP
            if j in RESULT_INPUT_COLS:
                c.fill = FILL_ME
            elif p["pool"] == "Golden":
                c.fill = GOLD_FILL
        results.row_dimensions[rr].height = 56
        if named:
            fit_row(results, rr, place_image(results, named[-1], f"N{rr}"), "N")
            link(results.cell(row=rr, column=18), vals[17])
        rr += 1
RLAST = rr - 1
results.freeze_panes = f"B{RS_HDR + 1}"
results.auto_filter.ref = f"A{RS_HDR}:R{RLAST}"
dv(results, '"Pass,Regenerate,Fail"', f"O{RS_HDR + 1}:O{RLAST}")
results.cell(row=RS_HDR, column=11).comment = Comment(
    "Nearest Google Monk swatch to the median cheek colour (iterate.py skin). Studio lighting squeezes faces toward "
    "the middle of the scale, so treat it as a flag; the two-person rating on the Label sheet decides.", "Claude")
results.cell(row=RS_HDR, column=15).comment = Comment(
    "Pass = usable as is. Regenerate = fix and make again (raise Take). Fail = can't be made with this tool.", "Claude")
RE = lambda col: f"${col}${RS_HDR + 1}:${col}${RLAST}"
summary = [
    ("Generated", f'=COUNTIF({RE("E")},"Generated")', f'=COUNTIFS({RE("C")},"Dev",{RE("E")},"Generated")',
     f'=COUNTIFS({RE("C")},"Golden",{RE("E")},"Generated")'),
    ("Planned", f"=ROWS({RE('A')})", f'=COUNTIF({RE("C")},"Dev")', f'=COUNTIF({RE("C")},"Golden")'),
    ("Reviewed: pass", f'=COUNTIF({RE("O")},"Pass")', f'=COUNTIFS({RE("C")},"Dev",{RE("O")},"Pass")',
     f'=COUNTIFS({RE("C")},"Golden",{RE("O")},"Pass")'),
    ("Reviewed: regenerate / fail", f'=COUNTIF({RE("O")},"Regenerate")+COUNTIF({RE("O")},"Fail")',
     f'=COUNTIFS({RE("C")},"Dev",{RE("O")},"Regenerate")+COUNTIFS({RE("C")},"Dev",{RE("O")},"Fail")',
     f'=COUNTIFS({RE("C")},"Golden",{RE("O")},"Regenerate")+COUNTIFS({RE("C")},"Golden",{RE("O")},"Fail")'),
    ("Measured lighter than target", f'=COUNTIF({RE("L")},"<0")', f'=COUNTIFS({RE("C")},"Dev",{RE("L")},"<0")',
     f'=COUNTIFS({RE("C")},"Golden",{RE("L")},"<0")'),
]
for j, h in enumerate(["", "All", "Dev", "Golden"], 1):
    c = results.cell(row=2, column=j, value=h)
    c.font, c.fill = HDR_FONT, HDR_FILL
for k, (lab, *fs) in enumerate(summary):
    results.cell(row=3 + k, column=1, value=lab).font = Font(name=F, bold=True, size=10)
    for j, f in enumerate(fs, 2):
        c = results.cell(row=3 + k, column=j, value=f)
        c.font, c.border = CALC, BOX

# ---- Composites: people swapped into the real TKM camera view (iterate.py composite --angle tkm), 1:1.
# Only TKM-view composites are listed; the earlier 4-angle TKM photo composites are left out.
COMPOSITED = {}
for cj in PREVIEW_DIR.glob("*/named/composites.json"):
    for name, info in json.loads(cj.read_text(encoding="utf-8")).items():
        if info.get("angle") != "tkm":
            continue
        if name not in COMPOSITED or info["created"] > COMPOSITED[name]["created"]:
            COMPOSITED[name] = dict(info, named=cj.parent / f"{name}.png")
comps = wb.create_sheet("Composites", 4)
comps["A1"] = ("Composites: people swapped into a real TKM cabinet camera frame, cropped 1:1 on the player as the "
               "best-moments model would (iterate.py composite --angle tkm), then the face pass, with the black "
               "corners Klein adds removed. One row per generated image. Yellow columns are for the reviewer and "
               "are kept when the workbook is rebuilt.")
comps["A1"].font = Font(name=F, italic=True, size=10)
ccols = ["File name", "Person ID", "Pool", "Image", "Headgear", "Camera view", "Status", "Face pass",
         "Generated at", "Monk target", "Monk measured", "Shift (measured - target)", "Preview", "Review", "Issues",
         "Reviewer", "Image file"]
header(comps, RS_HDR, ccols, [32, 10, 8, 10, 14, 12, 10, 9, 17, 8, 9, 10, 26, 12, 36, 12, 48])
cr = RS_HDR + 1
BY_ID = {p["id"]: p for p in ALL}
order = {p["id"]: i for i, p in enumerate(ALL)}
for name, info in sorted(COMPOSITED.items(), key=lambda kv: (order.get(kv[1]["person"], 999), kv[0])):
    p = BY_ID.get(info["person"])
    if p is None:
        continue
    img, label = info["image"], "TKM camera, 1:1"
    have = bool(info and info["named"].exists())
    m = MEASURED.get((name, info["named"].parent), {}) if have else {}
    kept = CARRY["Composites"].get(name, {})
    vals = [name, p["id"], p["pool"], img, p["head"] if img == "Headgear" else "None", label,
            "Generated" if have else "Not yet", ("Yes" if info["face_pass"] else "No") if have else None,
            info["created"].replace("T", " ") if have else None, p["band"], m.get("monk_band"),
            f'=IF(K{cr}="","",K{cr}-J{cr})', None, kept.get(14), kept.get(15), kept.get(16),
            info["named"].resolve().relative_to(PREVIEW_DIR.parent).as_posix() if have else None]
    for j, v in enumerate(vals, 1):
        c = comps.cell(row=cr, column=j, value=v)
        c.font = INPUT if j in COMPOSITE_INPUT_COLS else CALC
        c.border, c.alignment = BOX, TOP
        if j in COMPOSITE_INPUT_COLS:
            c.fill = FILL_ME
    comps.row_dimensions[cr].height = 82
    if have:
        fit_row(comps, cr, place_image(comps, info["named"], f"M{cr}"), "M")
        link(comps.cell(row=cr, column=17), vals[16])
    cr += 1
CLAST = cr - 1
comps.freeze_panes = f"B{RS_HDR + 1}"
comps.auto_filter.ref = f"A{RS_HDR}:Q{CLAST}"
dv(comps, '"Pass,Regenerate,Fail"', f"N{RS_HDR + 1}:N{CLAST}")
CE = lambda col: f"${col}${RS_HDR + 1}:${col}${CLAST}"
for j, h in enumerate(["", "All", "Baseline", "Headgear"], 1):
    c = comps.cell(row=2, column=j, value=h)
    c.font, c.fill = HDR_FONT, HDR_FILL
for k, lab in enumerate(["Generated", "Planned", "Face pass applied", "Reviewed: pass", "Reviewed: regenerate / fail"]):
    srow = 3 + k
    comps.cell(row=srow, column=1, value=lab).font = Font(name=F, bold=True, size=10)
    for j, img in ((2, None), (3, "Baseline"), (4, "Headgear")):
        by = f',{CE("D")},"{img}"' if img else ""
        f = {"Generated": f'=COUNTIFS({CE("G")},"Generated"{by})',
             "Planned": f'=COUNTIFS({CE("A")},"<>"{by})',
             "Face pass applied": f'=COUNTIFS({CE("H")},"Yes"{by})',
             "Reviewed: pass": f'=COUNTIFS({CE("N")},"Pass"{by})',
             "Reviewed: regenerate / fail": f'=COUNTIFS({CE("N")},"Regenerate"{by})+COUNTIFS({CE("N")},"Fail"{by})',
             }[lab]
        c = comps.cell(row=srow, column=j, value=f)
        c.font, c.border = CALC, BOX

# ---- Coverage
cov["A1"] ="Checks the Roster against the doc's section 5.2 requirements. Everything here is a formula; it updates when the Roster changes."
cov["A1"].font = Font(name=F, italic=True, size=10)
RP = f"Roster!$B${first}:$B${last}"
RNG = lambda col: f"Roster!${col}${first}:${col}${last}"
LP = f"'Label sheet'!$C${LH + 1}:$C${LLAST}"
crow = 3


def section(title, items, col_letters, dev_target, gold_target, gold_min, note):
    """col_letters: roster columns to count across (two for expressions)."""
    global crow
    cov.cell(row=crow, column=1, value=title).font = Font(name=F, bold=True, size=11)
    cov.cell(row=crow, column=7, value=note).font = Font(name=F, italic=True, size=9, color="595959")
    crow += 1
    header(cov, crow, ["Value", "Dev", "Dev plan", "Golden", "Golden plan", "Golden doc minimum", ""], [26, 8, 9, 9, 10, 12, 12])
    crow += 1
    start = crow
    for k, it in enumerate(items):
        cov.cell(row=crow, column=1, value=it).font = CALC
        for col_i, pool in ((2, "Dev"), (4, "Golden")):
            parts = "+".join(f'COUNTIFS({RP},"{pool}",{RNG(c)},$A{crow})' for c in col_letters)
            cov.cell(row=crow, column=col_i, value=f"={parts}").font = CALC
        for col_i, val in ((3, dev_target[k] if isinstance(dev_target, list) else dev_target),
                           (5, gold_target[k] if isinstance(gold_target, list) else gold_target),
                           (6, gold_min)):
            c = cov.cell(row=crow, column=col_i, value=val)
            c.font = INPUT
        res = cov.cell(row=crow, column=7,
                       value=f'=IF(AND(B{crow}=C{crow},D{crow}=E{crow}),IF(D{crow}>=F{crow},"OK",'
                             f'"Below doc minimum"),"Check")')
        res.font = CALC
        for j in range(1, 8):
            cov.cell(row=crow, column=j).border = BOX
        crow += 1
    tot = cov.cell(row=crow, column=1, value="Total")
    tot.font = Font(name=F, bold=True, size=10)
    for col_i in (2, 3, 4, 5):
        L = get_column_letter(col_i)
        cov.cell(row=crow, column=col_i, value=f"=SUM({L}{start}:{L}{crow - 1})").font = Font(name=F, bold=True, size=10)
    crow += 2


def plan(people, items, *keys):
    """What the allocation above made, per item: the 'plan' columns the sheet's counts must keep matching."""
    c = Counter(p[k] for p in people for k in keys)
    return [c[i] for i in items]


section("Monk Skin Tone band (people)", TONES, ["D"], PER_BAND["Dev"], PER_BAND["Golden"], 2,
        "Doc: dev 4 per band, golden 2 per band."
        + ("" if len(TONES) == 10 else f" Scope reduced to bands {', '.join(map(str, TONES))}."))
section("Height band (people)", HEIGHTS, ["K"], plan(dev, HEIGHTS, "height"), plan(gold, HEIGHTS, "height"), 4,
        "Doc: golden each at least 4 times, spread evenly across skin tones (see matrix below). The doc's child band is dropped.")
section("Accessory (people, one paired variant each)", ACC_L, ["L"], plan(dev, ACC_L, "acc"), plan(gold, ACC_L, "acc"), 2,
        "Doc: golden each at least twice. Full beard goes to men.")
section("Headgear (people, one paired variant each)", HEAD_L, ["M"], plan(dev, HEAD_L, "head"), plan(gold, HEAD_L, "head"), 2,
        "Doc: golden each at least twice, including hijab and turban. Hijab goes to women, turban to men.")
section("Expression (images, two per person)", EXP_L, ["N", "O"], plan(dev, EXP_L, "exp1", "exp2"),
        plan(gold, EXP_L, "exp1", "exp2"), 3, "Doc: golden each at least 3 times; two expression videos per person.")
section("Gender (people)", ["Female", "Male"], ["F"], plan(dev, ["Female", "Male"], "gender"),
        plan(gold, ["Female", "Male"], "gender"), 0, "Doc: mix genders in both pools.")
section("Age band (people)", AGES, ["G"], plan(dev, AGES, "age"), plan(gold, AGES, "age"), 0,
        "Doc: mix age bands in both pools. Adults only: no children in this roster.")

cov.cell(row=crow, column=1, value="Totals").font = Font(name=F, bold=True, size=11)
crow += 1
header(cov, crow, ["", "Dev", "Dev plan", "Golden", "Golden plan", "", ""], [26, 8, 9, 9, 10, 12, 12])
crow += 1
for lab, fdev, fgold, pd, pg in [
    ("People", f'=COUNTIF({RP},"Dev")', f'=COUNTIF({RP},"Golden")', N_DEV, N_GOLD),
    ("Generated images (Label sheet)", f'=COUNTIF({LP},"Dev")', f'=COUNTIF({LP},"Golden")', N_DEV * 5, N_GOLD * 5),
    ("Empty-position videos (recorded at TKM, not generated)", None, None, 20, 10),
]:
    cov.cell(row=crow, column=1, value=lab).font = CALC
    cov.cell(row=crow, column=2, value=fdev).font = CALC
    cov.cell(row=crow, column=3, value=pd).font = INPUT
    cov.cell(row=crow, column=4, value=fgold).font = CALC
    cov.cell(row=crow, column=5, value=pg).font = INPUT
    if fdev:
        cov.cell(row=crow, column=7, value=f'=IF(AND(B{crow}=C{crow},D{crow}=E{crow}),"OK","Check")').font = CALC
    for j in range(1, 8):
        cov.cell(row=crow, column=j).border = BOX
    crow += 1
cov.cell(row=crow, column=1, value=(
    "Doc total: 330 videos (220 dev, 110 golden) = 300 generated + 30 recorded." if len(TONES) == 10 else
    f"Reduced scope, Monk bands {', '.join(map(str, TONES))}: {(N_DEV + N_GOLD) * 5} generated images "
    f"({N_DEV * 5} dev, {N_GOLD * 5} golden). The doc's full plan is 300 generated + 30 recorded."
)).font = Font(name=F, italic=True, size=9)
crow += 1
cov.cell(row=crow, column=1, value="Person IDs unique").font = CALC
cov.cell(row=crow, column=2, value=f'=IF(SUMPRODUCT(1/COUNTIF({RNG("A")},{RNG("A")}))=ROWS({RNG("A")}),"OK","Duplicate IDs")').font = CALC
crow += 1
cov.cell(row=crow, column=1, value="Two different expressions per person").font = CALC
cov.cell(row=crow, column=2, value=f'=IF(SUMPRODUCT(--({RNG("N")}={RNG("O")}))=0,"OK","Same expression twice")').font = CALC
crow += 1
cov.cell(row=crow, column=1, value="Rule breaks (children, beard, hijab, turban, age outside band)").font = CALC
rb = (f'=COUNTIF({RNG("G")},"Child*")+COUNTIF({RNG("K")},"Child")'
      f'+SUMPRODUCT(({RNG("L")}="Full beard")*({RNG("F")}<>"Male"))'
      f'+SUMPRODUCT(({RNG("M")}="Hijab")*({RNG("F")}<>"Female"))'
      f'+SUMPRODUCT(({RNG("M")}="Turban")*({RNG("F")}<>"Male"))'
      + "".join(f'+SUMPRODUCT(({RNG("G")}="{band}")*(({RNG("S")}<{lo})+({RNG("S")}>{hi})))'
                for band, (lo, hi) in AGE_RANGE.items())
      )
cov.cell(row=crow, column=2, value=rb).font = CALC
cov.cell(row=crow, column=3, value=f'=IF(B{crow}=0,"OK","Check")').font = CALC
crow += 2

for pool in ("Dev", "Golden"):
    cov.cell(row=crow, column=1, value=f"{pool}: height band x Monk band (people)").font = Font(name=F, bold=True, size=11)
    crow += 1
    header(cov, crow, ["Height \\ Monk"] + [str(b) for b in TONES] + ["Total"],
           [26] + [8] * (len(TONES) + 1))
    crow += 1
    for h in HEIGHTS:
        cov.cell(row=crow, column=1, value=h).font = CALC
        for k, b in enumerate(TONES):
            cov.cell(row=crow, column=2 + k,
                     value=f'=COUNTIFS({RP},"{pool}",{RNG("K")},$A{crow},{RNG("D")},{b})').font = CALC
            cov.cell(row=crow, column=2 + k).border = BOX
        end = get_column_letter(1 + len(TONES))
        cov.cell(row=crow, column=2 + len(TONES),
                 value=f"=SUM(B{crow}:{end}{crow})").font = Font(name=F, bold=True, size=10)
        crow += 1
    crow += 1
for col in range(8, 13):
    cov.column_dimensions[get_column_letter(col)].width = 8
cov.column_dimensions["G"].width = 12

# ---- README
lines = [
    ("Synthetic people roster: first video set", Font(name=F, bold=True, size=14)),
    ("Built from 'EME AI Testing Track: Development and Testing Approach' (Nov 17, 2026), section 5.2 and Appendix A.", None),
    ("", None),
    ("What's in it", Font(name=F, bold=True, size=11)),
    (f"Roster: {N_DEV + N_GOLD} fictional people, one row each. {N_DEV} dev ({PER_BAND['Dev']} per Monk band), "
     f"{N_GOLD} golden ({PER_BAND['Golden']} per band). Every person is in one pool only.", None),
    (f"Label sheet: {(N_DEV + N_GOLD) * 5} rows, one per generated image. Each person gets 5: baseline, accessory "
     "variant, headgear variant, 2 expressions.", None),
    ("Results: what has actually been generated for each Label sheet image, with a preview, the measured skin tone "
     "and yellow columns for the reviewer (Pass / Regenerate / Fail). Rebuild to refresh it; review entries are kept.", None),
    ("Coverage: formulas that check the Roster against the planned counts and the doc's minimums. 'OK' = matches; "
     "'Below doc minimum' = the golden pool is too small for the doc's minimum at this scope.", None),
    ("Codes: variant codes for file names, and the prompt wording for skin tone, height placement, variants and expressions.", None),
    ("", None),
    ("The numbers", Font(name=F, bold=True, size=11)),
    *([] if len(TONES) == 10 else [(
        f"Reduced scope: Monk bands {', '.join(map(str, TONES))} only. The people are the same as in the full "
        "60-person roster for those bands (same IDs), with the variants and ages rebalanced for the smaller pools. "
        f"People whose baseline was already generated kept everything that shapes it: {', '.join(sorted(LOCKED)) or 'none'}.",
        None)]),
    (f"{(N_DEV + N_GOLD) * 5} generated images = {N_DEV + N_GOLD} people x 5. Dev {N_DEV} x 5 = {N_DEV * 5}, "
     f"golden {N_GOLD} x 5 = {N_GOLD * 5}.", None),
    ("The doc's 330 videos add 30 empty-position videos (20 dev, 10 golden) recorded at TKM, which aren't generated and aren't in this roster.", None),
    ("", None),
    ("How to edit", Font(name=F, bold=True, size=11)),
    ("Blue text = input, change freely (most cells have a dropdown). Black text = formula, leave it. Yellow = to fill in during labelling.", None),
    ("Example labelling row: Labeller 1 Monk = 6, Labeller 2 Monk = 7 -> 'Labellers agree' shows 'No - third rater'; the third rater enters Final Monk = 6.", None),
    ("Camera is PF1 for everyone as a placeholder until TKM confirms player positions. Take is T01; raise it when an image is regenerated.", None),
    ("File names follow doc 2.3: Person_Camera_Variant_Source_Take, e.g. P0001_PF1_ACC-GLASSES_SYN_T01.", None),
    ("", None),
    ("Rules and assumptions (not in the doc, decided here)", Font(name=F, bold=True, size=11)),
    ("No children: everyone is 18 or over. The doc's child height band is dropped, leaving 4 bands (short adult, average, tall, seated), spread as evenly as the pools allow.", None),
    ("Height is one value per person, since it's where the face sits in frame. Every dev Monk band has all 4 heights; each golden band has 2.", None),
    ("Full beard goes to men only. Men are clean-shaven at baseline so the beard is the one change.", None),
    ("Hijab goes to women in Monk bands 2-10; turban to men in bands 3-10, each matched to a heritage where it's commonly worn.", None),
    ("Accessories and headgear are also spread across Monk band pairs (1-2, 3-4 ...) where the rules allow.", None),
    ("The 'short adult' placement wording isn't in the doc; it's set just below average on the Codes sheet.", None),
    ("Each person has one exact age inside their age band, used in the prompt. No two people in a pool share a "
     "hairstyle, and no two of the same gender in a Monk band share a heritage, so people don't come out looking alike.", None),
    ("Tops vary (American casual wear) and are unique within each pool, rather than every person in a plain T-shirt as in Prompt A, so people are easier to tell apart.", None),
    ("Expected outcome (Label sheet) is left blank: the doc lists it but doesn't define its values yet.", None),
    ("", None),
    ("Regenerating", Font(name=F, bold=True, size=11)),
    (f"Made by dataset/make_roster.py with roster seed {SEED}: the same seed rebuilds the same people exactly, and "
     "--seed N makes a different roster.", None),
    ("Each person also has an Image seed (Roster sheet), which `iterate.py roster` generates their images with, "
     "so every image can be regenerated exactly.", None),
]
for i, (t, fnt) in enumerate(lines, 1):
    c = readme.cell(row=i, column=1, value=t)
    c.font = fnt or Font(name=F, size=10)
    c.alignment = Alignment(wrap_text=True, vertical="top")
readme.column_dimensions["A"].width = 130

for ws in (readme, roster, labels, results, comps, cov, codes):
    ws.sheet_view.showGridLines = ws is not readme and True
wb.save(OUT)
print("saved", OUT)
for people in (dev, gold):
    print(people[0]["pool"], "acc", Counter(p["acc"] for p in people))
    print(people[0]["pool"], "head", Counter(p["head"] for p in people))
    print(people[0]["pool"], "age", Counter(p["age"] for p in people), "gender", Counter(p["gender"] for p in people))
