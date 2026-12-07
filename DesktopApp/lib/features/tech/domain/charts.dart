/// The robot log as numbers for charts (`GET /technician/robot-charts`, BE `ChartsOut`, FE_API_GUIDE 7f.1).
/// Technician scope is MINE: runs and commands I made, strokes of my jobs, alerts of my robots. Days and the
/// ten-minute slots of today are in workshop time (Asia/Ho_Chi_Minh).
library;

int _i(Object? v) => (v as num?)?.toInt() ?? 0;

Map<String, int> _counts(Object? v) => {for (final e in ((v as Map?) ?? const {}).entries) '${e.key}': _i(e.value)};

List<int> _ints(Object? v) => [for (final x in (v as List?) ?? const []) _i(x)];

List<Map<String, dynamic>> _list(Object? v) => [for (final x in (v as List?) ?? const []) x as Map<String, dynamic>];

class ChartCommandKind {
  final String kind;
  final int done;
  final int failed;
  final int total;
  const ChartCommandKind({required this.kind, required this.done, required this.failed, required this.total});

  factory ChartCommandKind.fromJson(Map<String, dynamic> j) =>
      ChartCommandKind(kind: j['kind'] as String? ?? '', done: _i(j['done']), failed: _i(j['failed']), total: _i(j['total']));
}

class ChartAlertCode {
  final String code;
  final String titleVi;
  final int level;
  final int count;
  const ChartAlertCode({required this.code, required this.titleVi, required this.level, required this.count});

  factory ChartAlertCode.fromJson(Map<String, dynamic> j) => ChartAlertCode(
      code: j['code'] as String? ?? '', titleVi: j['title_vi'] as String? ?? '', level: _i(j['level']), count: _i(j['count']));
}

class ChartAlertItem {
  final int id;
  final int robotId;
  final String robotCode;
  final String code;
  final int level;
  final String titleVi;
  final int occurrences;
  final DateTime raisedAt;
  final bool acknowledged;
  final bool resolved;
  const ChartAlertItem({
    required this.id,
    required this.robotId,
    required this.robotCode,
    required this.code,
    required this.level,
    required this.titleVi,
    required this.occurrences,
    required this.raisedAt,
    required this.acknowledged,
    required this.resolved,
  });

  factory ChartAlertItem.fromJson(Map<String, dynamic> j) => ChartAlertItem(
        id: _i(j['id']),
        robotId: _i(j['robot_id']),
        robotCode: j['robot_code'] as String? ?? '',
        code: j['code'] as String? ?? '',
        level: _i(j['level']),
        titleVi: j['title_vi'] as String? ?? '',
        occurrences: _i(j['occurrences']),
        raisedAt: DateTime.parse(j['raised_at'] as String),
        acknowledged: j['acknowledged'] == true,
        resolved: j['resolved'] == true,
      );
}

class ChartDay {
  /// `YYYY-MM-DD`, workshop day.
  final String date;
  final Map<String, int> runs;
  final int strokes;

  /// Alerts raised that day by level ("2", "3", "4").
  final Map<String, int> alerts;
  const ChartDay({required this.date, required this.runs, required this.strokes, required this.alerts});

  factory ChartDay.fromJson(Map<String, dynamic> j) =>
      ChartDay(date: j['date'] as String? ?? '', runs: _counts(j['runs']), strokes: _i(j['strokes']), alerts: _counts(j['alerts']));

  int get runCount => runs.values.fold(0, (a, b) => a + b);
  int get alertCount => alerts.values.fold(0, (a, b) => a + b);
}

class RobotCharts {
  final int days;
  final String today;
  final int slotMinutes;
  final int nowSlot;

  final int runsTotal;
  final int runsDone;
  final Map<String, int> runsByResult;

  final int strokesWritten;
  final int strokesCompleted;
  final int strokesPlanned;

  final int commandsTotal;
  final int commandsDone;
  final int commandsFailed;

  /// Most failures first (sorted by the backend).
  final List<ChartCommandKind> commandsByKind;

  final int alertsTotal;
  final int alertsOpen;
  final int alertsResolved;
  final Map<String, int> alertsByLevel;

  /// Most frequent first; same count, higher level first (sorted by the backend).
  final List<ChartAlertCode> topAlerts;

  /// Newest first, at most 200.
  final List<ChartAlertItem> alerts;

  /// One per day, oldest first.
  final List<ChartDay> daily;

  /// 144 ten-minute slots of today: index i starts at 00:00 + 10·i minutes.
  final List<int> slotStrokes;
  final List<int> slotCommandsDone;
  final List<int> slotCommandsFailed;

  const RobotCharts({
    required this.days,
    required this.today,
    required this.slotMinutes,
    required this.nowSlot,
    required this.runsTotal,
    required this.runsDone,
    required this.runsByResult,
    required this.strokesWritten,
    required this.strokesCompleted,
    required this.strokesPlanned,
    required this.commandsTotal,
    required this.commandsDone,
    required this.commandsFailed,
    required this.commandsByKind,
    required this.alertsTotal,
    required this.alertsOpen,
    required this.alertsResolved,
    required this.alertsByLevel,
    required this.topAlerts,
    required this.alerts,
    required this.daily,
    required this.slotStrokes,
    required this.slotCommandsDone,
    required this.slotCommandsFailed,
  });

  factory RobotCharts.fromJson(Map<String, dynamic> j) {
    final runs = (j['runs'] as Map<String, dynamic>?) ?? const {};
    final strokes = (j['strokes'] as Map<String, dynamic>?) ?? const {};
    final commands = (j['commands'] as Map<String, dynamic>?) ?? const {};
    final alerts = (j['alerts'] as Map<String, dynamic>?) ?? const {};
    final slots = (j['today_slots'] as Map<String, dynamic>?) ?? const {};
    return RobotCharts(
      days: _i(j['days']),
      today: j['today'] as String? ?? '',
      slotMinutes: j['slot_minutes'] == null ? 10 : _i(j['slot_minutes']),
      nowSlot: _i(j['now_slot']),
      runsTotal: _i(runs['total']),
      runsDone: _i(runs['done']),
      runsByResult: _counts(runs['by_result']),
      strokesWritten: _i(strokes['written']),
      strokesCompleted: _i(strokes['completed']),
      strokesPlanned: _i(strokes['planned']),
      commandsTotal: _i(commands['total']),
      commandsDone: _i(commands['done']),
      commandsFailed: _i(commands['failed']),
      commandsByKind: [for (final k in _list(commands['by_kind'])) ChartCommandKind.fromJson(k)],
      alertsTotal: _i(alerts['total']),
      alertsOpen: _i(alerts['open']),
      alertsResolved: _i(alerts['resolved']),
      alertsByLevel: _counts(alerts['by_level']),
      topAlerts: [for (final a in _list(alerts['top_codes'])) ChartAlertCode.fromJson(a)],
      alerts: [for (final a in _list(alerts['items'])) ChartAlertItem.fromJson(a)],
      daily: [for (final d in _list(j['daily'])) ChartDay.fromJson(d)],
      slotStrokes: _ints(slots['strokes']),
      slotCommandsDone: _ints(slots['commands_done']),
      slotCommandsFailed: _ints(slots['commands_failed']),
    );
  }
}
