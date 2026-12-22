import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

/// The pen TCP of THIS workstation as the agent uses it (`fairino` of `agent.json`; owner 2026-12-07: the TCP is still taught
/// on the FAIRINO controller, everything after that is done in the desktop app).
///
/// * `tool_id`: the controller slot holding the pen TCP; the agent refuses another slot (`TOOL_MISMATCH`).
/// * `tcp_offset_mm`: the pen length measured with a ruler; the agent refuses a controller TCP more than 1 mm away from it
///   (`TCP_OFFSET_MISMATCH`). It is the operator's own measurement, never copied from the controller, so the check stays a check.
/// * `orientation_deg`: rx, ry, rz of the pen held perpendicular to the paper, the fixed writing direction.
/// Like the station limits, these never leave this computer.
class ToolSetup {
  final int? toolId;
  final double? tcpOffsetMm;
  final List<double>? orientationDeg;

  /// The controller's tool offset (x, y, z mm, rx, ry, rz deg) when the app last saved: the agent refuses a different one
  /// (`TCP_CHANGED_ON_CONTROLLER`, owner 2026-12-08), so a TCP taught again on the controller has to be saved here too.
  final List<double>? toolOffset;

  /// When the desktop app last wrote them (null: typed by hand in agent.json, or never).
  final DateTime? setAt;
  const ToolSetup({this.toolId, this.tcpOffsetMm, this.orientationDeg, this.toolOffset, this.setAt});
}

/// What the agent read from the controller (`POST /api/robot/tool-setup`, read only, the arm does not move).
class ToolReading {
  final int activeToolId;
  final double flangeToTcpMm;

  /// rx, ry, rz of the TCP pose now.
  final List<double> orientationDeg;
  final double toleranceMm;

  /// The TCP in the flange frame (x, y, z mm, rx, ry, rz deg), worked out by the agent from the TCP and flange poses.
  final List<double>? toolOffset;

  /// The flange pose now (x, y, z mm, rx, ry, rz deg in the base frame): one point of the "measure the TCP" dialog.
  final List<double>? flangePose;
  const ToolReading(
      {required this.activeToolId,
      required this.flangeToTcpMm,
      required this.orientationDeg,
      this.toleranceMm = 1.0,
      this.toolOffset,
      this.flangePose});

  factory ToolReading.fromJson(Map<String, dynamic> j) {
    final r = j['robot'] as Map<String, dynamic>;
    final pose = [for (final v in r['tcp_pose'] as List<dynamic>) (v as num).toDouble()];
    return ToolReading(
      activeToolId: (r['active_tool_id'] as num).toInt(),
      flangeToTcpMm: (r['flange_to_tcp_mm'] as num).toDouble(),
      orientationDeg: pose.length >= 6 ? pose.sublist(3, 6) : const [],
      toleranceMm: (j['tolerance_mm'] as num?)?.toDouble() ?? 1.0,
      toolOffset: _six(r['tool_offset_mm_deg']),
      flangePose: _six(r['flange_pose']),
    );
  }
}

/// One check of the TCP solve (`POST /api/robot/tcp-solve`).
class TcpCheck {
  final String name;
  final bool ok;
  final Object? value;
  final String limit;
  const TcpCheck(this.name, this.ok, this.value, this.limit);
}

/// The pen tip worked out from flange poses held on one fixed point (agent `tcp-solve`, pure computation, owner 2026-12-08).
class TcpSolve {
  final List<double> tcpMm;
  final double lengthMm;
  final double rmsMm;
  final double maxMm;
  final List<double> residualsMm;
  final double tiltSpreadDeg;
  final double maxTiltDeg;
  final List<TcpCheck> checks;
  final bool ok;
  final Map<String, dynamic> raw;
  const TcpSolve(
      {required this.tcpMm,
      required this.lengthMm,
      required this.rmsMm,
      required this.maxMm,
      required this.residualsMm,
      required this.tiltSpreadDeg,
      required this.maxTiltDeg,
      required this.checks,
      required this.ok,
      required this.raw});

  factory TcpSolve.fromJson(Map<String, dynamic> j) {
    List<double> l(Object? o) => [for (final v in (o as List<dynamic>? ?? const [])) (v as num).toDouble()];
    return TcpSolve(
      tcpMm: l(j['tcp_mm']),
      lengthMm: (j['tcp_length_mm'] as num).toDouble(),
      rmsMm: (j['rms_mm'] as num).toDouble(),
      maxMm: (j['max_mm'] as num).toDouble(),
      residualsMm: l(j['residuals_mm']),
      tiltSpreadDeg: (j['tilt_spread_deg'] as num).toDouble(),
      maxTiltDeg: (j['max_tilt_deg'] as num).toDouble(),
      checks: [
        for (final c in (j['checks'] as List<dynamic>? ?? const []))
          TcpCheck((c as Map)['name'] as String, c['ok'] == true, c['value'], '${c['limit']}')
      ],
      ok: j['ok'] == true,
      raw: j,
    );
  }
}

/// One backup the agent kept before writing a tool slot (`GET /api/robot/tcp-history`).
class TcpHistoryEntry {
  final String entry;
  final String? at;
  final String? kind;
  final int? slot;
  final int? loadNum;
  final List<double>? before;
  final List<double>? written;
  const TcpHistoryEntry({required this.entry, this.at, this.kind, this.slot, this.loadNum, this.before, this.written});

  factory TcpHistoryEntry.fromJson(Map<String, dynamic> j) => TcpHistoryEntry(
        entry: j['entry'] as String,
        at: j['at'] as String?,
        kind: j['kind'] as String?,
        slot: (j['slot'] as num?)?.toInt(),
        loadNum: (j['load_num'] as num?)?.toInt(),
        before: _six(j['before']),
        written: _six(j['written']),
      );
}

File _file(String dir) => File('$dir${Platform.pathSeparator}agent.json');

Map<String, dynamic> _decode(String text) =>
    jsonDecode(text.startsWith('﻿') ? text.substring(1) : text) as Map<String, dynamic>;

double? _num(Object? v) => v is num && v.isFinite ? v.toDouble() : null;

List<double>? _six(Object? o) =>
    o is List && o.length == 6 && o.every((v) => _num(v) != null) ? [for (final v in o) _num(v)!] : null;

/// What `agent.json` in [dir] holds now (an empty value when the file has none or cannot be read).
ToolSetup readToolSetup(String dir) {
  try {
    final j = _decode(_file(dir).readAsStringSync());
    final f = j['fairino'];
    final meta = j['_tool_setup'];
    final at = meta is Map && meta['set_at'] is String ? DateTime.tryParse(meta['set_at'] as String) : null;
    if (f is! Map) return ToolSetup(setAt: at);
    final o = f['orientation_deg'];
    final ori = o is List && o.length == 3 && o.every((v) => _num(v) != null) ? [for (final v in o) _num(v)!] : null;
    return ToolSetup(
        toolId: (f['tool_id'] as num?)?.toInt(),
        tcpOffsetMm: _num(f['tcp_offset_mm']),
        orientationDeg: ori,
        toolOffset: _six(f['tool_offset_mm_deg']),
        setAt: at);
  } catch (_) {
    return const ToolSetup();
  }
}

/// Why [rulerMm] cannot be saved against what the controller reports, or null when it can: the agent's own rule
/// (`TCP_OFFSET_MISMATCH`, flange-TCP distance within [toleranceMm] of the measured pen length).
String? toolLengthProblem(double? rulerMm, ToolReading reading) {
  if (rulerMm == null || !rulerMm.isFinite || rulerMm <= 0) return 'not_number';
  if (rulerMm < 50 || rulerMm > 400) return 'out_of_range';
  if ((rulerMm - reading.flangeToTcpMm).abs() > reading.toleranceMm) return 'disagrees';
  return null;
}

/// Angle (degrees) between two rx, ry, rz directions, each R = Rz @ Ry @ Rx (the convention confirmed on the FR3, datum.py).
double orientationDiffDeg(List<double> a, List<double> b) {
  List<List<double>> m(List<double> e) {
    double r(double d) => d * math.pi / 180;
    final (cx, sx) = (math.cos(r(e[0])), math.sin(r(e[0])));
    final (cy, sy) = (math.cos(r(e[1])), math.sin(r(e[1])));
    final (cz, sz) = (math.cos(r(e[2])), math.sin(r(e[2])));
    return [
      [cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
      [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
      [-sy, cy * sx, cy * cx],
    ];
  }

  final ma = m(a), mb = m(b);
  var trace = 0.0;                                            // trace(Ma^T Mb)
  for (var i = 0; i < 3; i++) {
    for (var k = 0; k < 3; k++) {
      trace += ma[k][i] * mb[k][i];
    }
  }
  final c = ((trace - 1) / 2).clamp(-1.0, 1.0);
  return math.acos(c) * 180 / math.pi;
}

/// Whether saving [reading] with [rulerMm] and [orientationDeg] changes where the pen tip is for the agent (owner 2026-12-08, A):
/// another slot, another length, another writing direction, or another tool offset on the controller (or none saved yet). The
/// saved paper positions are then taken out of use, because they were touched with the old TCP.
bool toolSetupChanges(ToolSetup before, ToolReading reading, double rulerMm, List<double>? orientationDeg) {
  if (before.toolId != reading.activeToolId) return true;
  if (before.tcpOffsetMm == null || (before.tcpOffsetMm! - rulerMm).abs() > 0.005) return true;
  if (orientationDeg != null && (before.orientationDeg == null || orientationDiffDeg(before.orientationDeg!, orientationDeg) > 0.01)) {
    return true;
  }
  final a = before.toolOffset, b = reading.toolOffset;
  if (b == null) return false;                               // an agent too old to report it: the slot and length decide
  if (a == null) return true;
  final d = math.sqrt([for (var i = 0; i < 3; i++) (a[i] - b[i]) * (a[i] - b[i])].reduce((x, y) => x + y));
  return d > 0.5 || orientationDiffDeg(a.sublist(3), b.sublist(3)) > 0.5;
}

/// Writes the slot the controller uses, the ruler length and (when [orientationDeg] is given) the pen direction into the
/// `fairino` block of `agent.json` in [dir], keeping every other setting as it is. The previous file is kept as
/// `agent.json.bak`; the new one is written beside it first and then moved over. The running agent uses the new values only
/// after a restart.
void writeToolSetup(String dir,
    {required int toolId, required double tcpOffsetMm, required ToolReading reading, List<double>? orientationDeg, DateTime? now}) {
  if (toolLengthProblem(tcpOffsetMm, reading) != null) {
    throw ArgumentError('tcp_offset_mm $tcpOffsetMm does not match the controller (${reading.flangeToTcpMm} mm)');
  }
  if (toolId < 0 || (orientationDeg != null && (orientationDeg.length != 3 || orientationDeg.any((v) => !v.isFinite)))) {
    throw ArgumentError('tool_id must be >= 0 and orientation_deg three numbers');
  }
  final f = _file(dir);
  final text = f.readAsStringSync();
  final j = _decode(text);
  final fairino = j['fairino'];
  if (fairino is! Map) throw StateError('agent.json has no "fairino" block: this computer is not set up for the real robot');
  fairino['tool_id'] = toolId;
  fairino['tcp_offset_mm'] = tcpOffsetMm;
  if (orientationDeg != null) fairino['orientation_deg'] = orientationDeg;
  if (reading.toolOffset != null) fairino['tool_offset_mm_deg'] = reading.toolOffset;
  final at = (now ?? DateTime.now()).toUtc().toIso8601String();
  j['_tool_setup'] = {
    'set_at': at,
    'tool_id': toolId,
    'ruler_mm': tcpOffsetMm,
    'controller_flange_to_tcp_mm': reading.flangeToTcpMm,
    'controller_tool_offset_mm_deg': reading.toolOffset,
    'orientation_from_robot': orientationDeg != null,
    'note': 'Entered in the desktop app after the TCP was taught on the controller; previous file in agent.json.bak. '
        'Paper positions measured before $at must be measured again.',
  };
  File('${f.path}.bak').writeAsStringSync(text);
  final tmp = File('${f.path}.tmp')..writeAsStringSync('${const JsonEncoder.withIndent('  ').convert(j)}\n');
  tmp.renameSync(f.path);
}

/// `start_point_mm` of `agent.json` in [dir]: the fixed point the pen waits at ("Về điểm chờ"), or null when it has none.
List<double>? readStartPoint(String dir) {
  try {
    final v = _decode(_file(dir).readAsStringSync())['start_point_mm'];
    return v is List && v.length == 3 && v.every((e) => _num(e) != null) ? [for (final e in v) _num(e)!] : null;
  } on Object {
    return null;
  }
}

/// Owner 2026-12-21 (robot table moved): writes the pen tip read from the robot as `start_point_mm` of `agent.json` in
/// [dir], keeping every other setting; the previous file stays as `agent.json.bak`. The running agent reads it again at
/// every move (no restart). Paper positions saved before keep a safe box built around the old point: measure them again.
void writeStartPoint(String dir, List<double> xyzMm, {DateTime? now}) {
  if (xyzMm.length != 3 || xyzMm.any((v) => !v.isFinite)) throw ArgumentError('start_point_mm must be three numbers');
  final f = _file(dir);
  final text = f.readAsStringSync();
  final j = _decode(text);
  final old = j['start_point_mm'];
  j['start_point_mm'] = [for (final v in xyzMm) (v * 1000).roundToDouble() / 1000];
  j['_start_point_setup'] = {
    'set_at': (now ?? DateTime.now()).toUtc().toIso8601String(),
    'previous': old,
    'note': 'Read from the robot in the desktop app (pen tip, robot base frame); previous file in agent.json.bak.',
  };
  File('${f.path}.bak').writeAsStringSync(text);
  final tmp = File('${f.path}.tmp')..writeAsStringSync('${const JsonEncoder.withIndent('  ').convert(j)}\n');
  tmp.renameSync(f.path);
}
