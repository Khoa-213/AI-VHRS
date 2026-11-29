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

/// A sheet size the robot can measure (`sizes[]`, 0037): A4, A5 or A6, with the papers on sale of that size.
class PaperKind {
  final String size;
  final double? widthMm;
  final double? heightMm;
  final List<String> papers;
  const PaperKind({required this.size, this.widthMm, this.heightMm, this.papers = const []});

  factory PaperKind.fromJson(Map<String, dynamic> j) => PaperKind(
        size: j['size'] as String? ?? '',
        widthMm: (j['width_mm'] as num?)?.toDouble(),
        heightMm: (j['height_mm'] as num?)?.toDouble(),
        papers: [for (final n in (j['papers'] as List<dynamic>? ?? const [])) n as String],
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
  const RobotPapers({required this.robotId, required this.robotCode, required this.sizes, required this.positions, this.toleranceMm = 10});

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
