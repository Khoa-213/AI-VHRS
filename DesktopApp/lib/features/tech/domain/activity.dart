/// What the robots really did (`GET /technician/robot-activity`, BE `services/robot_activity.py`, owner 2026-11-30).
library;

import 'robot.dart';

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

  /// Writing runs: time with the pen on the paper (null: not measured).
  final double? writingS;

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
    this.writingS,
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
        writingS: _num(j['writing_s']),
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

/// One writing run of a job (`GET /technician/jobs/{id}/writing-time`).
class WritingRun {
  final String runId;
  final String mode;

  /// Moved a real arm: part of the totals.
  final bool counts;
  final String result;
  final DateTime startedAt;
  final DateTime? endedAt;
  final int completedStrokes;
  final int totalStrokes;
  final double? durationS;

  /// Pen on the paper; null when the agent did not measure it yet (`measured` false).
  final double? writingS;
  final double? penUpS;
  final double? waitS;
  final bool measured;
  final bool backfilled;
  final String? reason;

  const WritingRun({
    required this.runId,
    required this.mode,
    required this.counts,
    required this.result,
    required this.startedAt,
    this.endedAt,
    required this.completedStrokes,
    required this.totalStrokes,
    this.durationS,
    this.writingS,
    this.penUpS,
    this.waitS,
    required this.measured,
    this.backfilled = false,
    this.reason,
  });

  factory WritingRun.fromJson(Map<String, dynamic> j) => WritingRun(
        runId: j['run_id'] as String,
        mode: (j['mode'] as String?) ?? '',
        counts: (j['counts'] as bool?) ?? false,
        result: (j['result'] as String?) ?? '',
        startedAt: DateTime.parse(j['started_at'] as String),
        endedAt: j['ended_at'] == null ? null : DateTime.parse(j['ended_at'] as String),
        completedStrokes: _int(j['completed_strokes']) ?? 0,
        totalStrokes: _int(j['total_strokes']) ?? 0,
        durationS: _num(j['duration_s']),
        writingS: _num(j['writing_s']),
        penUpS: _num(j['pen_up_s']),
        waitS: _num(j['wait_s']),
        measured: (j['measured'] as bool?) ?? false,
        backfilled: (j['backfilled'] as bool?) ?? false,
        reason: j['reason'] as String?,
      );
}

/// How long writing the whole loaded job should take, known from its LOAD on, so it does not move while the robot writes (owner
/// 2026-12-22); null when no LOAD of a plan with [strokes] strokes says it. The plan's own `estimated_seconds` leaves out what the
/// arm needs to speed up, slow down and settle. The two numbers fit the six jobs written in one go by then (6733 to 6741, 88 to
/// 542 strokes) within 5 %: fit them again when the writing speed changes.
double? expectedSeconds(List<RobotCommand> commands, {int? strokes}) {
  for (final c in commands) {
    if (c.kind != CommandKind.load || c.status != CommandStatus.done) continue;
    final planned = _num(c.result?['estimated_seconds']), n = _int(c.result?['strokes']);
    if (planned == null || n == null || n == 0 || (strokes != null && n != strokes)) continue;
    return 2.08 * planned + 0.55 * n;
  }
  return null;
}

/// How long the robot wrote one job: only its writing runs, never the time since the job started.
class WritingTime {
  final List<WritingRun> runs;
  final int countedRuns;
  final int measuredRuns;
  final int strokesWritten;
  final double durationS;
  final double writingS;
  final double penUpS;
  final double waitS;
  final double? strokesPerMin;
  final DateTime? firstWriteAt;
  final DateTime? lastWriteAt;

  const WritingTime({
    required this.runs,
    required this.countedRuns,
    required this.measuredRuns,
    required this.strokesWritten,
    required this.durationS,
    required this.writingS,
    required this.penUpS,
    required this.waitS,
    this.strokesPerMin,
    this.firstWriteAt,
    this.lastWriteAt,
  });

  /// The run writing now. The backend knows its strokes and times only once it is closed: until then they are 0 there, and
  /// the real ones are in the agent's live frames.
  WritingRun? get openRun => runs.where((r) => r.counts && r.result == 'OPEN').lastOrNull;

  /// The robot has written [copies] copies and no run is open: what the backend asks before it takes "Writing done"
  /// (`written_runs`: one finished run per copy, a run sent later from the workstation's log is no evidence).
  bool wrote(int copies) =>
      runs.every((r) => r.result != 'OPEN') && runs.where((r) => r.counts && r.result == 'DONE' && !r.backfilled).length >= copies;

  /// The stroke [run] began at (0 for the first), or null when nothing here says it. A run goes on from where another stopped
  /// (`resume_from`) or starts again on a new sheet (`restart`); the backend keeps only the last stroke of each run.
  int? startStroke(WritingRun run, List<RobotCommand> commands) {
    final before = runs.where((r) => r.counts && r.runId != run.runId && r.startedAt.isBefore(run.startedAt)).lastOrNull;
    // the first run, or the next copy after a finished one
    if (before == null || before.completedStrokes == 0 || before.result == 'DONE') return 0;
    if (run.result != 'OPEN' && run.completedStrokes < before.completedStrokes) return 0; // written again from the start
    final sent = commands
        .where((c) =>
            c.kind == CommandKind.run &&
            c.createdAt.isBefore(run.startedAt.add(const Duration(seconds: 30))) &&
            c.createdAt.isAfter(run.startedAt.subtract(const Duration(minutes: 2))))
        .firstOrNull; // newest first
    if (sent == null) return null;
    if (sent.params['restart'] == true) return 0;
    if (sent.params['resume_from'] case final num from) return from.toInt();
    return sent.params['confirm_unknown'] == true ? before.completedStrokes : null;
  }

  factory WritingTime.fromJson(Map<String, dynamic> j) {
    final t = (j['total'] as Map<String, dynamic>?) ?? const {};
    DateTime? at(Object? v) => v == null ? null : DateTime.tryParse(v as String);
    return WritingTime(
      runs: [for (final r in (j['runs'] as List? ?? const [])) WritingRun.fromJson(r as Map<String, dynamic>)],
      countedRuns: _int(t['runs']) ?? 0,
      measuredRuns: _int(t['measured_runs']) ?? 0,
      strokesWritten: _int(t['strokes_written']) ?? 0,
      durationS: _num(t['duration_s']) ?? 0,
      writingS: _num(t['writing_s']) ?? 0,
      penUpS: _num(t['pen_up_s']) ?? 0,
      waitS: _num(t['wait_s']) ?? 0,
      strokesPerMin: _num(t['strokes_per_min']),
      firstWriteAt: at(j['first_write_at']),
      lastWriteAt: at(j['last_write_at']),
    );
  }
}
