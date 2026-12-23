"""Every number the stroke-order step decides with, in one place.

STARTING VALUES. None of them has been measured on real handwriting yet: they were chosen by reasoning, tried on made-up
strokes and looked at on a few real words (2026-12-23), without a record of how those words were really written. Lengths are
shares of the word's long side (the longer side of the box around its strokes).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Thresholds:
    # --- how finely the strokes are compared
    sample_step: float = 0.01        # distance between two compared points of a sketch stroke
    # --- does InkSight's drawing match this word at all? If not, the word keeps its order
    max_median_distance: float = 0.04
    near: float = 0.06               # a sketch point has ink "near" it within this distance
    min_covered: float = 0.85        # share of the word's points that must have ink near them
    min_stroke_covered: float = 0.5  # below this share, that one stroke has no counterpart in the ink
    # --- which way is a stroke written? It is laid along the ink both ways round; prices per point, 1 = one "near" distance
    jump_price: float = 1.0          # going on somewhere else in the ink
    stay_price: float = 0.05         # staying at the same place
    direction_margin: float = 0.05   # the two ways round must differ by this much, else the stroke keeps its direction
    max_mixed: float = 0.15          # the better way's share of the extra cost of both; more = part of the stroke runs each way
    min_direction_length: float = 0.03    # a shorter stroke (a dot) has no direction worth changing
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
IMAGE_SIZE = 224                     # fixed by InkSight
MARGIN = 0.08                        # white border around the word, share of its long side
LINE_PX = 3.0                        # line width in the 224 x 224 picture
