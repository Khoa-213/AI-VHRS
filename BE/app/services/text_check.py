"""Comparing what an AI read on a photo with the text it should hold (owner 2026-12-03). Plain code, no AI here.

* `missing_in_sample`: an OT-2 handwriting sample against the text the customer wants written. The OT-2 composer builds
  each accented letter from the writer's base letter plus the writer's own marks (`stroke_ai/style_source.py`), so what
  matters is which base letters (`đ` is its own letter) and which marks (breve, circumflex, horn, the five tones) the text
  needs and the sample never shows. Capitals are reported apart: a writer's capital is not their small letter.
* `differences`: a written sheet against the text the robot was to write, word by word (`difflib`), each difference
  labelled MISSING / EXTRA / CHANGED, and a CHANGED word whose letters are the same but whose marks differ as DIACRITIC.
  Words the AI could not read (`[?]`) are counted, never reported as mistakes.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any

MARKS = {"̆": "breve", "̂": "circumflex", "̛": "horn", "́": "acute", "̀": "grave", "̉": "hook", "̃": "tilde",
         "̣": "dot_below"}
MARK_VI = {"breve": "dấu trăng (ă)", "circumflex": "dấu mũ (â ê ô)", "horn": "dấu móc (ơ ư)", "acute": "dấu sắc",
           "grave": "dấu huyền", "hook": "dấu hỏi", "tilde": "dấu ngã", "dot_below": "dấu nặng"}
UNREAD = "[?]"
_WORD = re.compile(r"\[\?\]|[^\W_]+", re.UNICODE)


def _parts(text: str) -> tuple[set[str], set[str], set[str]]:
    """(small base letters and digits, capital base letters, marks) a text uses."""
    small, caps, marks = set(), set(), set()
    for ch in unicodedata.normalize("NFD", text.replace(UNREAD, " ")):
        if ch in MARKS:
            marks.add(MARKS[ch])
        elif ch.isalnum():
            (caps if ch.isupper() else small).add(ch)
    return small, caps, marks


def missing_in_sample(sample: str, wanted: str) -> dict[str, Any]:
    have_small, have_caps, have_marks = _parts(sample)
    need_small, need_caps, need_marks = _parts(wanted)
    marks = sorted(need_marks - have_marks, key=list(MARK_VI).index)
    return {"letters": sorted(need_small - have_small), "capitals": sorted(need_caps - have_caps), "marks": marks,
            "mark_texts": [MARK_VI[m] for m in marks],
            "complete": not (need_small - have_small or need_caps - have_caps or need_marks - have_marks)}


def _words(text: str) -> list[str]:
    return [unicodedata.normalize("NFC", w) for w in _WORD.findall(text)]


def _base(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", word.lower()) if c not in MARKS).replace("đ", "d")


def differences(expected: str, read: str) -> dict[str, Any]:
    want, got = _words(expected), _words(read)
    unread = sum(1 for w in got if w == UNREAD)
    sm = difflib.SequenceMatcher(a=[w.lower() for w in want], b=[w.lower() for w in got], autojunk=False)
    diffs: list[dict[str, Any]] = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        a, b = want[i1:i2], got[j1:j2]
        if all(w == UNREAD for w in b) and b:         # the AI could not read these: not a mistake of the sheet
            continue
        if op == "replace" and len(a) == len(b):
            for k, (x, y) in enumerate(zip(a, b)):
                if y == UNREAD:
                    continue
                kind = "DIACRITIC" if _base(x) == _base(y) else "CHANGED"
                diffs.append({"kind": kind, "at_word": i1 + k + 1, "expected": x, "read": y})
            continue
        if a:
            diffs.append({"kind": "MISSING" if op == "delete" else "CHANGED", "at_word": i1 + 1, "expected": " ".join(a),
                          "read": " ".join(b) if b else None})
        else:
            diffs.append({"kind": "EXTRA", "at_word": i1 + 1, "expected": None, "read": " ".join(b)})
    return {"words_expected": len(want), "words_read": len(got) - unread, "words_unread": unread, "differences": diffs,
            "matches": not diffs}
