"""Every number the stroke-order step decides with, in one place.

STARTING VALUES. None of them has been measured on real handwriting yet: they were chosen by reasoning, tried on made-up
strokes and looked at on a few real words (2026-12-23), without a record of how those words were really written. Lengths are
shares of the size of the writing (`picture.scale_of`), which goes with the height of the letters: measured by the length of a
line, "near" would be as large as a letter and any letters would pass for these ones.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Thresholds:
    # --- a long line is shown to the model in pieces (pieces.py)
    piece_width: float = 2.5         # widest piece, in heights of the word
    free_gap: float = 0.3            # a gap this wide (in heights) is as good as the end of a word
    # --- how finely the strokes are compared
    sample_step: float = 0.01        # distance between two compared points of a sketch stroke
    # --- does InkSight's drawing match this word at all? If not, the word keeps its order
    max_median_distance: float = 0.04
    near: float = 0.06               # a sketch point has ink "near" it within this distance
    min_covered: float = 0.85        # share of the word's points that must have ink near them
    min_stroke_covered: float = 0.5  # below this share, that one stroke has no counterpart in the ink
    min_ink_covered: float = 0.9     # share of the ink that must have the word near it: else it wrote something else
    max_length_ratio: float = 1.6    # ink this much longer than the word goes over it again
    # --- which way is a stroke written? It is laid along the ink both ways round; prices per point, 1 = one "near" distance
    jump_price: float = 1.0          # going on somewhere else in the ink
    stay_price: float = 0.05         # staying at the same place
    direction_margin: float = 0.05   # the two ways round must differ by this much, else the stroke keeps its direction
    max_mixed: float = 0.15          # the better way's share of the extra cost of both; more = part of the stroke runs each way
    min_direction_length: float = 0.03    # a shorter stroke (a dot) has no direction worth changing
    # --- the sketch written the way the ink went (trace.py)
    touch_mm: float = 0.45           # strokes this close meet; about the width of a pen line
    turn_price: float = 0.2          # going from one stroke to another where they meet
    go_price: float = 0.02           # one step on; standing still costs nothing, so the pen does not shake
    lift_price: float = 25.0         # going on somewhere else: the ink runs where the sketch has no line
    spur: float = 0.04               # going back and forth over less than this is shaking, not writing
    detour: float = 0.15             # a left-out bit this short is taken along on the way, there and back
    join: float = 0.15               # the pen stays down if the next line starts this close along the sketch ...
    go_on: float = 0.5               # ... and goes on in about the same direction (cosine)
    corner_reach: float = 0.05       # length over which a direction is taken
    letter_gap: float = 0.03         # a letter this far to the left of another one is written before it
    small: float = 0.35              # a comma is not larger than this
    max_retraced: float = 1.5        # a way of the pen this much longer than the strokes is not used (the backend's limit is 1.6)
    # --- the model stuck on one spot: such an ink stroke is left out
    loop_length: float = 8.0         # its length against the width + height of its box
    loop_points: int = 30
    # --- InkSight's strokes made into pen lines (redraw.py)
    smooth_step: float = 0.01        # distance between two points while smoothing (about two steps of the model's grid)
    smooth_rounds: int = 3
    thin: float = 0.002              # points closer than this to the line between their neighbours are dropped
    dot_mm: float = 0.3
    # --- too small to be drawn for the model
    min_word_mm: float = 0.5


DEFAULT = Thresholds()

# The picture shown to the model
BATCH = 1                            # pictures per call (`--batch`); more was slower on an RTX 4060 Laptop and an RTX 4070 Ti
IMAGE_SIZE = 224                     # fixed by InkSight
MARGIN = 0.08                        # white border around the word, share of its long side
LINE_PX = 3.0                        # line width in the 224 x 224 picture
