"""OT-1 recovery steered by what an AI said about the photo (2026-12-19, owner QuangLee: "Gemini reads, analyses the words
and the picture, and steers the pipeline").

The AI NEVER draws. When the customer agreed to send the photo to the AI provider (the box above the upload area,
`services/photo_ai.py`), the one call made at the upload answers a few questions about the photo (`analysis`) and reads
its words (`transcript`). Here, without any network call:

  * `score`: the words of the reading are laid over the word regions of a recovery (`htr_align.match`): `coverage` is the
    share of the words that found ink, `misfit` how badly the words sit on the ink they were given (the matching cost
    per word: letters cut off at the edge of a wrongly found sheet leave every word some ink, of the wrong width),
    `stray` the share of ink that found no word. A reading with far more words than there is ink is not laid over it
    (`htr_align` refuses: invented text looks like that), but it is the plainest sign of lost writing: `short`, its
    coverage the ink there is for the words read. A reading too short judges nothing (None): the recovery stands.
  * `expected_pieces`: how many separate pieces of ink the words read can take at most when every letter is written on its own
    (letters, tone and vowel marks, the dots of i and j, punctuation: Vietnamese writing, counted from the reading).
    `excess` = pieces of ink traced / that number: a recovery that breaks the letters into pieces, or takes paper texture
    and ruling for ink, has many more pieces than the words can hold. It only COMPARES two results of the same photo.
  * `plan`: the recovery's own stages to switch off when the first result lost words, in the order the analysis suggests
    (`recovery_v2.Options`: the whole photo as the sheet, colour not used, ruling / creases not removed).
  * `engine.generate_ot1` runs the recovery as measured first; only when its coverage is under `GOOD` does it try the
    plan, and it keeps the result that covers the reading best (the first one on a tie). Every stroke of every result
    comes from the ink of the photo ("what the customer sees is what the robot writes").

No consent, the switch `ot1_ai_guide_enabled` off, the AI not answering: no Guide, and nothing here runs.
Honest limits: the reading can be wrong (diacritics, calligraphy) and the alignment slides on pages with a missing
middle (htr_align, E2a: 3.9 % wrong regions). `GOOD`, `GAIN`, `FIT_OK`, `FIT_GAIN` and the plan come from drawn test pages
only: they have NOT been measured on real photos with a real reading (`scripts/try_ot1_guide.py` is how to).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from app.services.stroke_ai import htr_align
from app.services.stroke_ai.recovery_v2 import DEFAULT, Options

PAPERS = ("WHITE", "COLOURED", "AGED")
SHEETS = ("FILLS_PHOTO", "ON_BACKGROUND", "CUT_OFF")
DAMAGES = ("NONE", "FOLDED", "TORN")
GOOD = 0.92             # the reading's words that found ink: from here on the recovery is kept as it is
GAIN = 0.03             # another setting replaces the first only when it covers this much more of the reading,
FIT_OK = 0.42           # the matching cost per word up to which the words sit well on their ink (printed test page 0.18,
                        # its outer letters cut off by a wrong outline 0.48; three real photos, all words there: 0.27-0.40),
FIT_GAIN = 0.7          # ... or, covering as much, when its cost per word is at most this share of the first's,
FIT_SAME = 1.05         # a PREFERRED setting (`always`) is kept when it is no worse: its cost per word at most this many
PIECES_SAME = 1.25      # times the first's, and its drawing in at most this many times as many pieces
MIN_WORDS = 3           # a reading shorter than this judges nothing
MAX_TRIES = 2           # other settings tried after the first (each is a whole recovery: seconds, and memory, on Render)
MAX_MISSING = 20        # words listed as missing, at most
NOISE_PER_LETTER = 5.0  # strokes per letter read from which a page is mostly noise (owner 2026-12-22). Real pages take 2 to 3
NOISE_MIN = 100         # ... (order 20816, the grain of the paper traced: over 30); a page with fewer strokes is not judged


@dataclass(frozen=True)
class Guide:
    """What the AI said about one photo. A key missing from `analysis` was not answered: the recovery decides by itself."""
    transcript: str
    analysis: dict[str, Any] = field(default_factory=dict)
    ink: bytes | None = None    # the AI's clean picture of the writing (`ai/ink_image.py`), a map for `ink_hint.py`


@dataclass(frozen=True)
class Coverage:
    words: int                  # words of the reading (the reader's "[?]" left out)
    missing: tuple[str, ...]    # those given no ink
    stray: float                # share of the units of ink given no word
    cost: float                 # the page's matching cost (lower = the words sit better on the ink)
    short: int = 0              # > 0: far more words than ink, nothing matched; the words the ink is short of (estimate)
    excess: float = 0.0         # ink pieces traced / the most the words read can take (`expected_pieces`); 0 = not counted

    @property
    def coverage(self) -> float:
        return round(1.0 - (self.short or len(self.missing)) / max(self.words, 1), 3)

    @property
    def lost(self) -> int:
        return self.short or len(self.missing)

    @property
    def misfit(self) -> float:
        return round(self.cost / max(self.words, 1), 3)

    @property
    def good(self) -> bool:
        return self.coverage >= GOOD and self.misfit <= FIT_OK


def clean_analysis(raw: Any) -> dict[str, Any]:
    """The AI's `analysis` object with only the keys and values asked for; anything else is dropped."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key, allowed in (("paper", PAPERS), ("sheet", SHEETS), ("damage", DAMAGES)):
        v = str(raw.get(key) or "").strip().upper()
        if v in allowed:
            out[key] = v
    if isinstance(raw.get("ruled"), bool):
        out["ruled"] = raw["ruled"]
    lines = raw.get("lines")
    if isinstance(lines, int) and not isinstance(lines, bool) and 0 < lines <= 200:
        out["lines"] = lines
    return out


def ai_state(quality: dict[str, Any] | None) -> str:
    """What the AI did for this photo, as the customer is told (owner 2026-12-20): NONE (not asked: no consent, or
    switched off), UNAVAILABLE (asked, but it was not allowed to answer: the daily cap, the budget), FAILED (asked, no
    usable answer: network, time-out, a refusal, a broken answer), PICTURE_FAILED (it read the photo but its clean
    picture did not come), OK."""
    q = quality or {}
    ai = q.get("ai")
    if not q.get("ai_consent") or not isinstance(ai, dict):
        return "NONE"
    if ai.get("status") == "SKIPPED":
        return "UNAVAILABLE"
    if ai.get("status") != "CHECKED":
        return "FAILED"
    ink = ai.get("ink")
    if isinstance(ink, dict) and ink.get("status") != "DRAWN":
        return "PICTURE_FAILED"
    return "OK"


def restored(state: str, rec: dict[str, Any] | None) -> dict[str, str]:
    """How one page was restored: {"by": SYSTEM | SYSTEM_AI, "ai": ...} for the customer's screen.
    `ai`: PICTURE (the strokes are traced from the AI's clean picture), READING (the AI's reading of the photo changed
    the settings of the recovery), CHECKED (the AI read the photo; the system's own result was kept), PICTURE_UNFIT
    (its picture did not lie on the photo, so it was not used), or the `ai_state` when the AI gave nothing."""
    if rec is None:
        return {"by": "SYSTEM", "ai": state if state != "OK" else "ERROR"}
    ink_map = rec.get("ink_map") or {}
    if ink_map.get("status") == "USED":
        return {"by": "SYSTEM_AI", "ai": "PICTURE"}
    if rec.get("chosen"):
        return {"by": "SYSTEM_AI", "ai": "READING"}
    if "ink_map" in rec:
        return {"by": "SYSTEM", "ai": "PICTURE_UNFIT"}
    return {"by": "SYSTEM", "ai": "PICTURE_FAILED" if state == "PICTURE_FAILED" else "CHECKED"}


def ink_uri(quality: dict[str, Any] | None) -> str | None:
    """Where the AI's clean picture of this photo is kept, when one was made for the photo as it is now."""
    q = quality or {}
    ink = (q.get("ai") or {}).get("ink") or {}
    return ink.get("uri") if q.get("ai_consent") and ink.get("status") == "DRAWN" else None


def from_quality(quality: dict[str, Any] | None, ink: bytes | None = None) -> Guide | None:
    """The Guide of a photo from its stored `quality_result`: only with the customer's consent and a usable answer.
    `ink`: the bytes kept at `ink_uri(quality)`, when the caller read them."""
    q = quality or {}
    ai = q.get("ai") or {}
    if not q.get("ai_consent") or ai.get("status") != "CHECKED":
        return None
    text = (ai.get("transcript") or "").strip()
    if not text:
        return None
    return Guide(text, clean_analysis(ai.get("analysis")), ink)


_DOTTED = set("ijIJ")
_HORN_BREVE = {"\u031b"}      # the horn of ơ / ư is drawn with its letter


def expected_pieces(transcript: str) -> int:
    """The most separate pieces the words can take, every letter on its own: letters and digits, the marks written apart
    (tone marks, circumflex, breve; the horn belongs to its letter), the dots of i / j (not under a tone mark, which
    replaces the dot), the bar of đ and t, punctuation."""
    import unicodedata
    n = 0
    for word in htr_align.words_of(transcript or ""):
        if htr_align.placeholder(word):
            continue
        for ch in unicodedata.normalize("NFC", word):
            parts = unicodedata.normalize("NFD", ch)
            base, marks = parts[0], [m for m in parts[1:] if unicodedata.combining(m) and m not in _HORN_BREVE]
            if base.isalnum():
                n += 1 + len(marks)
                if base in _DOTTED and not marks:
                    n += 1
                if base in "đĐtT":
                    n += 1
            elif not base.isspace():
                n += 1
    return n


PIECE_LINE_MM = 0.4     # `pieces`: strokes drawn this thick; those that touch are one piece (a pen line is 0.3-0.5 mm)
PIECE_MM_PER_PX = 0.1


def pieces(page) -> int:
    """How many separate pieces the DRAWING of a page falls into: its strokes drawn as pen lines, those that touch counted
    once. A word written in one go is one piece however many strokes it was traced as; the same word with its joins lost,
    or with strokes cut short, is several."""
    import cv2
    import numpy as np
    paths = [np.asarray(s.points, np.float64) for s in page.strokes if len(s.points)]
    if not paths:
        return 0
    lo = np.min([p.min(axis=0) for p in paths], axis=0) - 1.0
    hi = np.max([p.max(axis=0) for p in paths], axis=0) + 1.0
    w, h = (int(v) for v in np.ceil((hi - lo) / PIECE_MM_PER_PX))
    canvas = np.zeros((max(h, 1), max(w, 1)), np.uint8)
    for p in paths:
        q = np.round((p - lo) / PIECE_MM_PER_PX).astype(np.int32)
        cv2.polylines(canvas, [q.reshape(-1, 1, 2)], False, 255, max(1, int(round(PIECE_LINE_MM / PIECE_MM_PER_PX))))
    return int(cv2.connectedComponents(canvas, connectivity=8)[0]) - 1


def score(regions, transcript: str, pieces: int = 0) -> Coverage | None:
    """`regions`: the word regions of one page (`region_no`, `bbox`); `pieces`: the separate pieces its
    drawing falls into (`pieces`). None when the
    reading cannot judge this page."""
    regs = [SimpleNamespace(region_no=r.region_no, bbox=tuple(r.bbox)) for r in regions]
    res = htr_align.match(regs, transcript)
    words = [w for w in res["words"] if not htr_align.placeholder(w)]
    if len(words) < MIN_WORDS or not regs:
        return None
    units = len(htr_align.units_of(regs))
    excess = round(pieces / max(expected_pieces(transcript), 1), 3)
    if res["refused"]:
        return Coverage(len(words), (), 0.0, 0.0, short=max(len(words) - units, 1), excess=excess)
    return Coverage(len(words), tuple(res["words"][j] for j in res["skipped"]), round(res["stray"] / max(units, 1), 3),
                    float(res["cost"] if res["cost"] is not None else 0.0), excess=excess)


def mostly_noise(strokes: int, transcript: str) -> bool:
    """The drawing has far more strokes than the letters read on the photo can take: it holds the paper, not only the
    writing. False when nothing was read."""
    letters = sum(c.isalnum() for c in transcript.replace("[?]", ""))
    return letters > 0 and strokes >= NOISE_MIN and strokes > NOISE_PER_LETTER * letters


def plan(guide: Guide, tone_used: bool = False) -> list[Options]:
    """Other settings worth a try, most likely first, at most MAX_TRIES. `tone_used`: the first recovery told the ink by
    the pen's colour (coloured paper): the ink by the pen's darkness is then tried FIRST and ALWAYS (`always`), even when
    no word is missing, because what it mends (letters in pieces, dots, lost hairlines) does not show as a missing word."""
    a = guide.analysis
    out: list[Options] = []
    dark = tone_used and a.get("paper") != "WHITE"
    if guide.ink:                                               # the AI's map first: it is what finds the faint strokes
        out.append(Options(tone="dark" if dark else "auto", ink="ai"))
    if dark:
        out.append(Options(tone="dark"))
    sheet = a.get("sheet")
    if sheet in ("FILLS_PHOTO", "CUT_OFF"):
        out.append(Options(sheet="full"))                       # the outline found may run between the words
    if a.get("ruled") is False:
        out.append(Options(ruling=False, folds=a.get("damage") in ("FOLDED", "TORN")))
    if a.get("paper") == "WHITE":
        out.append(Options(tone="off"))
    if sheet != "ON_BACKGROUND" and Options(sheet="full") not in out:
        out.append(Options(sheet="full"))                       # nothing said about the sheet: still the likeliest loss
    if a.get("ruled") is not False and a.get("damage") == "NONE":
        out.append(Options(folds=False))
    seen, uniq = {DEFAULT}, []
    for o in out:
        if o not in seen:
            seen.add(o)
            uniq.append(o)
    return uniq[:MAX_TRIES]


def better(new: Coverage | None, old: Coverage | None, preferred: bool = False) -> bool:
    """Does `new` cover the reading clearly better than `old`? Never on less ink explained (more stray pieces).
    `preferred` (`always`): the setting is the right one for this kind of paper, and what it mends (wobbly, cut-short
    strokes, joins lost on a ruled line) shows neither as a missing word nor in a count of pieces (measured on the owner's
    kraft letter, 2026-12-19); it is kept when the reading says it is NO WORSE."""
    if new is None or old is None:
        return False
    if new.stray > old.stray + 0.10:
        return False
    if new.coverage >= old.coverage + GAIN:
        return True
    if new.short or old.short or new.coverage < old.coverage:
        return False
    if old.misfit > 0 and new.misfit <= FIT_GAIN * old.misfit:
        return True
    return preferred and new.misfit <= FIT_SAME * old.misfit and new.excess <= PIECES_SAME * max(old.excess, 1e-9)


def always(options: Options) -> bool:
    """Tried even when the first result covers the reading well, and kept when no worse (see `plan`, `better`)."""
    return rank(options) > 0


def rank(options: Options) -> int:
    """How much a setting is preferred on a tie: the AI's map (it alone finds what the photo barely shows) over the ink
    by darkness over anything else. A setting is kept "when no worse" only over one of a LOWER rank."""
    return 2 if options.ink == "ai" else 1 if options.tone == "dark" else 0


def record(guide: Guide, tried: list[tuple[Options, Coverage | None]], chosen: int) -> dict[str, Any]:
    """For the engine record of the page: what was said, what was tried, what was kept, which words are still missing."""
    cov = tried[chosen][1]
    return {"analysis": guide.analysis,
            "tried": [{"options": o.summary(), "coverage": c.coverage if c else None, "misfit": c.misfit if c else None,
                       "stray": c.stray if c else None, "excess": c.excess if c else None}
                      for o, c in tried],
            "chosen": chosen,
            "words_expected": cov.words if cov else None,
            "words_missing": cov.lost if cov else None,
            "missing": list(cov.missing[:MAX_MISSING]) if cov else []}
