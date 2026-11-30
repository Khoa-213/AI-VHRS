/// What the robots really did (`GET /technician/robot-activity`, BE `services/robot_activity.py`, owner 2026-11-30).
library;

enum ActivityKind {
  write('WRITE'),
  dryRun('DRY_RUN'),
  refused('REFUSED'),
  penToStart('PEN_TO_START'),
  penToCorner('PEN_TO_CORNER'),
  commandRefused('COMMAND_REFUSED'),
  unknown('UNKNOWN');

  final String code;
  const ActivityKind(this.code);

  static ActivityKind parse(String? code) => values.firstWhere((k) => k.code == code, orElse: () => unknown);
}

int? _int(Object? v) => (v as num?)?.toInt();
double? _num(Object? v) => (v as num?)?.toDouble();

class ActivityItem {
  final String key;
  final ActivityKind kind;
  final DateTime at;
  final DateTime? endedAt;
  final double? durationS;
  final int robotId;
  final String robotCode;
  final int? jobId;
  final String? orderCode;

  /// REAL / SIM / MOCK: only REAL moved the arm.
  final String? mode;
  final String result;
  final int? completedStrokes;
  final int? totalStrokes;
  final String? reason;
  final String? by;
  final String? corner;
  final double? distanceMm;

  /// Sent later from the workstation's own log (history only).
  final bool backfilled;
  final String? kindDetail;

  const ActivityItem({
    required this.key,
    required this.kind,
    required this.at,
    this.endedAt,
    this.durationS,
    required this.robotId,
    required this.robotCode,
    this.jobId,
    this.orderCode,
    this.mode,
    required this.result,
    this.completedStrokes,
    this.totalStrokes,
    this.reason,
    this.by,
    this.corner,
    this.distanceMm,
    this.backfilled = false,
    this.kindDetail,
  });

  bool get real => mode == 'REAL';

  factory ActivityItem.fromJson(Map<String, dynamic> j) => ActivityItem(
        key: j['key'] as String,
        kind: ActivityKind.parse(j['kind'] as String?),
        at: DateTime.parse(j['at'] as String),
        endedAt: j['ended_at'] == null ? null : DateTime.parse(j['ended_at'] as String),
        durationS: _num(j['duration_s']),
        robotId: _int(j['robot_id']) ?? 0,
        robotCode: (j['robot_code'] as String?) ?? '',
        jobId: _int(j['job_id']),
        orderCode: j['order_code'] as String?,
        mode: j['mode'] as String?,
        result: (j['result'] as String?) ?? '',
        completedStrokes: _int(j['completed_strokes']),
        totalStrokes: _int(j['total_strokes']),
        reason: j['reason'] as String?,
        by: j['by'] as String?,
        corner: j['corner'] as String?,
        distanceMm: _num(j['distance_mm']),
        backfilled: (j['backfilled'] as bool?) ?? false,
        kindDetail: j['kind_detail'] as String?,
      );
}

/// REAL motion only, for one workshop day or the whole window.
class ActivityTotals {
  final String? date;
  final int writeRuns;
  final int strokesWritten;
  final double writeSeconds;
  final int dryRuns;
  final int penMoves;
  final int refused;
  final int faults;

  const ActivityTotals({
    this.date,
    this.writeRuns = 0,
    this.strokesWritten = 0,
    this.writeSeconds = 0,
    this.dryRuns = 0,
    this.penMoves = 0,
    this.refused = 0,
    this.faults = 0,
  });

  factory ActivityTotals.fromJson(Map<String, dynamic> j) => ActivityTotals(
        date: j['date'] as String?,
        writeRuns: _int(j['write_runs']) ?? 0,
        strokesWritten: _int(j['strokes_written']) ?? 0,
        writeSeconds: _num(j['write_seconds']) ?? 0,
        dryRuns: _int(j['dry_runs']) ?? 0,
        penMoves: _int(j['pen_moves']) ?? 0,
        refused: _int(j['refused']) ?? 0,
        faults: _int(j['faults']) ?? 0,
      );
}

class ActivityPage {
  final DateTime since;
  final DateTime until;
  final ActivityTotals real;
  final List<ActivityTotals> byDay;
  final List<ActivityItem> items;
  final int total;
  final int page;
  final int pageSize;

  const ActivityPage({
    required this.since,
    required this.until,
    required this.real,
    required this.byDay,
    required this.items,
    required this.total,
    required this.page,
    required this.pageSize,
  });

  factory ActivityPage.fromJson(Map<String, dynamic> j) {
    final summary = (j['summary'] as Map<String, dynamic>?) ?? const {};
    return ActivityPage(
      since: DateTime.parse(j['since'] as String),
      until: DateTime.parse(j['until'] as String),
      real: ActivityTotals.fromJson((summary['real'] as Map<String, dynamic>?) ?? const {}),
      byDay: [for (final d in (summary['by_day'] as List? ?? const [])) ActivityTotals.fromJson(d as Map<String, dynamic>)],
      items: [for (final it in (j['items'] as List? ?? const [])) ActivityItem.fromJson(it as Map<String, dynamic>)],
      total: _int(j['total']) ?? 0,
      page: _int(j['page']) ?? 1,
      pageSize: _int(j['page_size']) ?? 50,
    );
  }
}
