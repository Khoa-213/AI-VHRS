import 'dart:convert';
import 'dart:math' as math;

/// Saved paper positions (migrations 0036 and 0037, FE_API_GUIDE §7z-7): for one robot and one paper SIZE (A4, A5, A6), the
/// four corners measured once, reused by every job on a paper of that size instead of measuring again.

/// A point in the robot's frame, in millimetres.
typedef Mm3 = ({double x, double y, double z});

Mm3 _point(Object? p) {
  final m = p as Map<String, dynamic>;
  double n(String k) => (m[k] as num).toDouble();
  return (x: n('x'), y: n('y'), z: n('z'));
}

DateTime? _time(Object? v) => v is String ? DateTime.tryParse(v) : null;

/// One measured position (`positions[]` of `GET /technician/robots/{id}/paper-positions`).
class PaperPosition {
  final int id;
  /// A4, A5 or A6: every paper of this size uses the position.
  final String paperSize;
  /// The paper picked when it was measured, if any (0036 rows).
  final int? paperTypeId;
  final String paperName;
  final List<Mm3> points;
  final Map<String, dynamic>? frameTransform;
  final bool hasMotion;
  final String? note;
  final bool isActive;
  final String? measuredByName;
  final DateTime? createdAt;

  const PaperPosition({
    required this.id,
    required this.paperSize,
    required this.points,
    required this.hasMotion,
    required this.isActive,
    this.paperTypeId,
    this.paperName = '',
    this.frameTransform,
    this.note,
    this.measuredByName,
    this.createdAt,
  });

  factory PaperPosition.fromJson(Map<String, dynamic> j) => PaperPosition(
        id: j['id'] as int,
        paperSize: j['paper_size'] as String? ?? '',
        paperTypeId: j['paper_type_id'] as int?,
        paperName: j['paper_name'] as String? ?? '',
        points: [for (final p in (j['probe_points'] as List<dynamic>? ?? const [])) _point(p)],
        frameTransform: j['frame_transform'] as Map<String, dynamic>?,
        hasMotion: j['has_motion'] as bool? ?? false,
        note: j['note'] as String?,
        isActive: j['is_active'] as bool? ?? false,
        measuredByName: j['measured_by_name'] as String?,
        createdAt: _time(j['created_at']),
      );
}

/// A sheet the robot can measure (`sizes[]`, 0037): A4, A5 or A6, with the papers on sale of that size. 0040: also the
/// sheet of every paper entered in the catalogue that is not a whole standard size, named `WxH` in mm (e.g. `112x165`).
class PaperKind {
  final String size;
  final double? widthMm;
  final double? heightMm;
  final List<String> papers;
  /// 0040: a sheet that is not a whole A4 / A5 / A6.
  final bool custom;
  /// 0040: the standard size that holds the sheet (A4 / A5 / A6).
  final String? standardSize;
  /// 0040: every paper entered with this sheet (on sale or not).
  final List<int> paperIds;
  const PaperKind(
      {required this.size, this.widthMm, this.heightMm, this.papers = const [], this.custom = false, this.standardSize,
      this.paperIds = const []});

  factory PaperKind.fromJson(Map<String, dynamic> j) => PaperKind(
        size: j['size'] as String? ?? '',
        widthMm: (j['width_mm'] as num?)?.toDouble(),
        heightMm: (j['height_mm'] as num?)?.toDouble(),
        papers: [for (final n in (j['papers'] as List<dynamic>? ?? const [])) n as String],
        custom: j['custom'] as bool? ?? false,
        standardSize: j['standard_size'] as String?,
        paperIds: [for (final n in (j['paper_ids'] as List<dynamic>? ?? const [])) n as int],
      );
}

/// 0040: what a paper asks of the pen, entered by the technician on the sheet itself (`writing_area` of `papers[]`,
/// `PUT /technician/papers/{id}/writing-area`). The real sheet ([sheetWidthMm] x [sheetHeightMm], null = its whole standard
/// size), the margins that keep the pen off the printed decoration, and the printed ruling as even lines: the first one
/// [firstLineMm] from the top edge, then one every [linePitchMm]. Null = not given.
class WritingArea {
  final double? sheetWidthMm;
  final double? sheetHeightMm;
  final double? marginTopMm;
  final double? marginBottomMm;
  final double? marginLeftMm;
  final double? marginRightMm;
  final double? linePitchMm;
  final double? firstLineMm;
  /// SUPPLIER / MEASURED / ASSUMED per spec given (ASSUMED = read from a photo, not measured yet).
  final Map<String, String> sources;
  const WritingArea(
      {this.sheetWidthMm,
      this.sheetHeightMm,
      this.marginTopMm,
      this.marginBottomMm,
      this.marginLeftMm,
      this.marginRightMm,
      this.linePitchMm,
      this.firstLineMm,
      this.sources = const {}});

  static double? _n(Object? v) => (v as num?)?.toDouble();

  factory WritingArea.fromJson(Map<String, dynamic> j) => WritingArea(
        sheetWidthMm: _n(j['sheet_width_mm']),
        sheetHeightMm: _n(j['sheet_height_mm']),
        marginTopMm: _n(j['margin_top_mm']),
        marginBottomMm: _n(j['margin_bottom_mm']),
        marginLeftMm: _n(j['margin_left_mm']),
        marginRightMm: _n(j['margin_right_mm']),
        linePitchMm: _n(j['line_pitch_mm']),
        firstLineMm: _n(j['first_line_mm']),
        sources: {
          if (j['sources'] case final Map<dynamic, dynamic> m)
            for (final e in m.entries)
              if (e.value != null) '${e.key}': '${e.value}',
        },
      );

  /// The whole form, as the backend takes it (a null field is removed there).
  Map<String, dynamic> toJson() => {
        'sheet_width_mm': sheetWidthMm,
        'sheet_height_mm': sheetHeightMm,
        'margin_top_mm': marginTopMm,
        'margin_bottom_mm': marginBottomMm,
        'margin_left_mm': marginLeftMm,
        'margin_right_mm': marginRightMm,
        'line_pitch_mm': linePitchMm,
        'first_line_mm': firstLineMm,
      };

  bool get hasMargins => [marginTopMm, marginBottomMm, marginLeftMm, marginRightMm].any((v) => v != null);
  bool get ruled => linePitchMm != null && firstLineMm != null;
  bool get isEmpty => !hasMargins && !ruled && sheetWidthMm == null;
  bool get anyAssumed => sources.values.contains('ASSUMED');

  /// How many printed lines fit between the first line and the bottom margin of a sheet [heightMm] high (0 when not ruled).
  int lineCount(double heightMm) {
    if (!ruled || linePitchMm! <= 0) return 0;
    final last = heightMm - (marginBottomMm ?? 0);
    if (firstLineMm! > last) return 0;
    return ((last - firstLineMm!) / linePitchMm! + 1e-6).floor() + 1;
  }

  /// What the form refuses before sending (the backend checks the same and more): a [WritingAreaProblem] or null.
  ///
  /// With the Manager's [orientation] (0041) the standard size is the class lying that way and the measured sheet follows
  /// the backend's rule (`class_mismatch`): a portrait sheet is not wider than high, a landscape one not higher than wide,
  /// and each side is at most [classToleranceMm] over the class. Without it (an older server) the sheet fits inside the size.
  WritingAreaProblem? problem({required double standardWidthMm, required double standardHeightMm, String? orientation}) {
    if ((sheetWidthMm == null) != (sheetHeightMm == null)) return WritingAreaProblem.sheetIncomplete;
    final w = sheetWidthMm ?? standardWidthMm, h = sheetHeightMm ?? standardHeightMm;
    if (sheetWidthMm != null && orientation != null) {
      if (orientation == 'LANDSCAPE' ? w < h : w > h) return WritingAreaProblem.orientation;
      if (w < 30 || h < 30 || w > standardWidthMm + classToleranceMm || h > standardHeightMm + classToleranceMm) {
        return WritingAreaProblem.overClass;
      }
    } else if (sheetWidthMm != null) {
      final dims = [w, h]..sort(), std = [standardWidthMm, standardHeightMm]..sort();
      if (dims[0] < 30 || dims[0] > std[0] + 1e-6 || dims[1] > std[1] + 1e-6) return WritingAreaProblem.sheetTooLarge;
    }
    if ((linePitchMm == null) != (firstLineMm == null)) return WritingAreaProblem.rulingIncomplete;
    final top = marginTopMm ?? 0, bottom = marginBottomMm ?? 0, left = marginLeftMm ?? 0, right = marginRightMm ?? 0;
    if (w - left - right < 10 || h - top - bottom < 10) return WritingAreaProblem.areaTooSmall;
    if (firstLineMm != null && !(firstLineMm! > top && firstLineMm! <= h - bottom)) return WritingAreaProblem.rulingOutside;
    return null;
  }
}

enum WritingAreaProblem { sheetIncomplete, sheetTooLarge, orientation, overClass, rulingIncomplete, areaTooSmall, rulingOutside }

/// 0041: the size classes a Manager files a paper under, nominal and upright (backend `trajectory.CLASS_MM`).
const paperClassMm = {
  'A4': (210.0, 297.0), 'A5': (148.0, 210.0), 'A6': (105.0, 148.0), 'A7': (74.0, 105.0), 'A8': (52.0, 74.0),
  'B5': (176.0, 250.0), 'B6': (125.0, 176.0), 'DL': (99.0, 210.0), 'SQ150': (150.0, 150.0),
};

/// How far a measured sheet may go beyond its class on a side (backend `CLASS_TOLERANCE_MM`).
const classToleranceMm = 10.0;

/// The class's nominal (width, height) as the sheet lies: LANDSCAPE puts the long side across (backend `nominal_mm`).
(double, double) nominalMm(String size, String orientation) {
  final (a, b) = paperClassMm[size] ?? paperClassMm['A4']!;
  final lo = a < b ? a : b, hi = a < b ? b : a;
  return orientation == 'LANDSCAPE' ? (hi, lo) : (lo, hi);
}

/// One paper entered in the catalogue (`papers[]` of the positions list), with its sheet and writing area (0040).
class PaperOnRobot {
  final int id;
  final String name;
  /// The sheet: A4 / A5 / A6 or `WxH`.
  final String size;
  final String standardSize;
  /// 0041: PORTRAIT or LANDSCAPE as the Manager entered it; null from an older server.
  final String? orientation;
  final bool isActive;
  final WritingArea area;
  const PaperOnRobot(
      {required this.id, required this.name, required this.size, required this.standardSize, this.orientation,
      this.isActive = true, this.area = const WritingArea()});

  factory PaperOnRobot.fromJson(Map<String, dynamic> j) => PaperOnRobot(
        id: j['id'] as int,
        name: j['name'] as String? ?? '',
        size: j['size'] as String? ?? '',
        standardSize: j['standard_size'] as String? ?? j['size'] as String? ?? '',
        orientation: switch (j['orientation']) { 'PORTRAIT' => 'PORTRAIT', 'LANDSCAPE' => 'LANDSCAPE', _ => null },
        isActive: j['is_active'] as bool? ?? true,
        area: j['writing_area'] is Map<String, dynamic>
            ? WritingArea.fromJson(j['writing_area'] as Map<String, dynamic>)
            : const WritingArea(),
      );
}

/// The sheet sizes the system writes on (BR-07, `PAPER_MM` of the backend), largest first.
const paperSizesMm = {'A4': (210.0, 297.0), 'A5': (148.0, 210.0), 'A6': (105.0, 148.0)};

/// A backend from before 0037 sends no `sizes[]`: A4, A5, A6 with the names of its `papers[]` of each size.
List<PaperKind> _sizesFromPapers(List<dynamic> papers) => [
      for (final e in paperSizesMm.entries)
        PaperKind(size: e.key, widthMm: e.value.$1, heightMm: e.value.$2, papers: [
          for (final p in papers.cast<Map<String, dynamic>>())
            if (p['size'] == e.key) p['name'] as String? ?? '',
        ]),
    ];

/// `GET /technician/robots/{id}/paper-positions`.
class RobotPapers {
  final int robotId;
  final String robotCode;
  /// A4, A5, A6 (largest first, as the backend sends them).
  final List<PaperKind> sizes;
  final List<PaperPosition> positions;
  final double toleranceMm;
  /// 0040: every paper entered, with its sheet and writing area (older servers: without them).
  final List<PaperOnRobot> papers;
  const RobotPapers(
      {required this.robotId, required this.robotCode, required this.sizes, required this.positions, this.toleranceMm = 10,
      this.papers = const []});

  /// The papers whose sheet is [size].
  List<PaperOnRobot> papersOf(String size) => [for (final p in papers) if (p.size == size) p];

  factory RobotPapers.fromJson(Map<String, dynamic> j) => RobotPapers(
        robotId: j['robot_id'] as int,
        robotCode: j['robot_code'] as String? ?? '',
        sizes: j['sizes'] is List<dynamic>
            ? [for (final p in j['sizes'] as List<dynamic>) PaperKind.fromJson(p as Map<String, dynamic>)]
            : _sizesFromPapers(j['papers'] as List<dynamic>? ?? const []),
        positions: [
          for (final p in (j['positions'] as List<dynamic>? ?? const [])) PaperPosition.fromJson(p as Map<String, dynamic>),
        ],
        toleranceMm: (j['size_tolerance_mm'] as num?)?.toDouble() ?? 10,
        papers: [
          for (final p in (j['papers'] as List<dynamic>? ?? const []))
            if (p is Map<String, dynamic> && p['id'] is int) PaperOnRobot.fromJson(p),
        ],
      );

  /// The position in use for [size], or null when that size was never measured (or was taken out of use).
  PaperPosition? activeFor(String size) {
    for (final p in positions) {
      if (p.paperSize == size && p.isActive) return p;
    }
    return null;
  }

  /// A motion block already saved on this robot, to reuse when the workstation has no `calibration.json`.
  Map<String, dynamic>? get anyMotion {
    for (final p in positions) {
      if (p.isActive && p.hasMotion && p.frameTransform != null) return p.frameTransform;
    }
    return null;
  }
}

/// `saved_position` of `GET /technician/jobs/{id}`: the position in use for this job's robot and paper size, or null.
class SavedPosition {
  final int id;
  final String? paperSize;
  final int probes;
  final bool hasMotion;
  final DateTime? measuredAt;
  final String? measuredByName;
  final String? note;
  const SavedPosition(
      {required this.id, required this.probes, required this.hasMotion, this.paperSize, this.measuredAt, this.measuredByName, this.note});

  factory SavedPosition.fromJson(Map<String, dynamic> j) => SavedPosition(
        id: j['id'] as int,
        paperSize: j['paper_size'] as String?,
        probes: j['probes'] as int? ?? 0,
        hasMotion: j['has_motion'] as bool? ?? false,
        measuredAt: _time(j['measured_at']),
        measuredByName: j['measured_by_name'] as String?,
        note: j['note'] as String?,
      );
}

/// The corners in the order the backend reads them: P0 top-left, P1 top-right, P2 bottom-left, P3 bottom-right.
const paperCorners = ['tl', 'tr', 'bl', 'br'];

double _dist(Mm3 a, Mm3 b) => math.sqrt(math.pow(a.x - b.x, 2) + math.pow(a.y - b.y, 2) + math.pow(a.z - b.z, 2));

/// P0-P1 and P0-P2 against the sheet's width and height (the backend's `SHEET_SIZE_MISMATCH` check, same tolerance).
({double across, double down, bool fits})? sheetSpan(List<Mm3?> points, PaperKind paper, double toleranceMm) {
  final p0 = points.isNotEmpty ? points[0] : null, p1 = points.length > 1 ? points[1] : null, p2 = points.length > 2 ? points[2] : null;
  if (p0 == null || p1 == null || p2 == null) return null;
  final across = _dist(p0, p1), down = _dist(p0, p2);
  final w = paper.widthMm, h = paper.heightMm;
  final fits = w == null || h == null || ((across - w).abs() <= toleranceMm && (down - h).abs() <= toleranceMm);
  return (across: across, down: down, fits: fits);
}

/// The `frame_transform` block of the workstation's `calibration.json` (schema `vhrs-motion/1`), with the notes for people
/// (keys starting with `_`) dropped. Null when the file has no such block or a value in it is not measured yet.
Map<String, dynamic>? readMotionBlock(String text) {
  Object? raw;
  try {
    raw = jsonDecode(text.startsWith('﻿') ? text.substring(1) : text);
  } on FormatException {
    return null;
  }
  if (raw is! Map<String, dynamic>) return null;
  Object? strip(Object? x) => switch (x) {
        Map<String, dynamic>() => {for (final e in x.entries) if (!e.key.startsWith('_')) e.key: strip(e.value)},
        List<dynamic>() => [for (final v in x) strip(v)],
        _ => x,
      };
  final block = strip(raw['frame_transform']);
  if (block is! Map<String, dynamic> || block['schema'] != 'vhrs-motion/1') return null;
  bool unmeasured(Object? x) => switch (x) {
        null => true,
        String() => x.startsWith('<'),
        Map<String, dynamic>() => x.values.any(unmeasured),
        List<dynamic>() => x.any(unmeasured),
        _ => false,
      };
  return unmeasured(block) ? null : block;
}

/// The band kept around the sheet's corners by [motionForSheet] (chosen with the owner 2026-12-10, not measured).
const sheetBoxMarginMm = 10.0;

/// Owner 2026-12-10: the safe box follows the sheet. A copy of the [motion] block whose `workspace` box spans, in x and y,
/// the four [corners] of the sheet (the fitted ones when the server gave them) plus [marginMm], widened just enough to hold
/// the fixed start point of the workstation ([startPoint], `start_point_mm` of agent.json) so the pen can still go back
/// there. The box's z range stays as the file gives it, and so do the station's own limits (`station_limits`), which are
/// not part of this block. Returned unchanged when the block has no complete box (no z range to keep) or fewer than four
/// corners are given.
Map<String, dynamic>? motionForSheet(Map<String, dynamic>? motion, List<Mm3> corners,
    {List<double>? startPoint, double marginMm = sheetBoxMarginMm}) {
  final ws = motion?['workspace'];
  if (motion == null || ws is! Map<String, dynamic> || corners.length < 4) return motion;
  List<double>? box(Object? v) =>
      v is List && v.length == 3 && v.every((e) => e is num) ? [for (final e in v) (e as num).toDouble()] : null;
  final lo = box(ws['box_min_mm']), hi = box(ws['box_max_mm']);
  if (lo == null || hi == null) return motion;
  final xs = [for (final c in corners) c.x], ys = [for (final c in corners) c.y];
  if (![...xs, ...ys].every((v) => v.isFinite)) return motion;
  var x0 = xs.reduce(math.min) - marginMm, x1 = xs.reduce(math.max) + marginMm;
  var y0 = ys.reduce(math.min) - marginMm, y1 = ys.reduce(math.max) + marginMm;
  if (startPoint != null && startPoint.length == 3 && startPoint.every((v) => v.isFinite)) {
    x0 = math.min(x0, startPoint[0]);
    x1 = math.max(x1, startPoint[0]);
    y0 = math.min(y0, startPoint[1]);
    y1 = math.max(y1, startPoint[1]);
  }
  // To 0.01 mm, always outwards: rounding to the nearest cut the start point out of its own box (2026-12-21, start y 379.863
  // against a box ending at 379.86: "Về điểm chờ" refused with START_OUTSIDE_WORKSPACE).
  double down(double v) => (v * 100).floorToDouble() / 100;
  double up(double v) => (v * 100).ceilToDouble() / 100;
  return {
    ...motion,
    'workspace': {
      ...ws,
      'box_min_mm': [down(x0), down(y0), lo[2]],
      'box_max_mm': [up(x1), up(y1), hi[2]],
    },
  };
}

/// One corner of a [SheetCheck]: how far the measured corner is from the fitted sheet.
typedef CornerDeviation = ({String corner, double deviationMm, bool ok});

/// `POST /technician/robots/{id}/paper-positions/check` (migration 0038): the sheet-sized rectangle that fits the measured
/// corners best (what saving stores) and how far each measured corner is from it. The fit shares one misplaced corner's error
/// out over all four, so [suspect] names the corner to measure again when [ok] is false.
class SheetCheck {
  final List<Mm3> fitted;
  final List<CornerDeviation> corners;
  final double maxDeviationMm;
  final double limitMm;
  final bool ok;
  final String? suspect;
  const SheetCheck(
      {required this.fitted, required this.corners, required this.maxDeviationMm, required this.limitMm, required this.ok, this.suspect});

  factory SheetCheck.fromJson(Map<String, dynamic> j) => SheetCheck(
        fitted: [for (final p in (j['probe_points'] as List<dynamic>? ?? const [])) _point(p)],
        corners: [
          for (final c in (j['corners'] as List<dynamic>? ?? const []).cast<Map<String, dynamic>>())
            (corner: c['corner'] as String, deviationMm: (c['deviation_mm'] as num).toDouble(), ok: c['ok'] as bool? ?? false),
        ],
        maxDeviationMm: (j['max_deviation_mm'] as num?)?.toDouble() ?? 0,
        limitMm: (j['limit_mm'] as num?)?.toDouble() ?? 3,
        ok: j['ok'] as bool? ?? false,
        suspect: j['suspect'] as String?,
      );
}
