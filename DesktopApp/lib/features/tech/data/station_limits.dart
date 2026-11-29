import 'dart:convert';
import 'dart:io';

/// The hard limits of THIS workstation (`station_limits` in the agent's `agent.json`, RB-02 of the 2026-11 audit).
///
/// The agent refuses every REAL move down to the paper without them (`STATION_LIMITS_UNCONFIGURED`). They live on the
/// workstation only: never sent to the backend, never taken from a job package or the calibration file, so a mistyped probe
/// height cannot move them. The app only helps the person at the workstation type what they measured (owner 2026-11-29).
class StationLimits {
  /// Lowest height (mm, robot base frame) the pen tip may ever be sent to: just under the paper surface, above the table.
  final double? zFloorMm;

  /// The largest spring compression a plan may ask for (mm), smaller than the gripper's travel.
  final double? maxPressMm;
  const StationLimits({this.zFloorMm, this.maxPressMm});

  /// Same rule as the agent's `StationLimits.configured()`.
  bool get configured => zFloorMm != null && maxPressMm != null && maxPressMm! > 0;
}

File _file(String dir) => File('$dir${Platform.pathSeparator}agent.json');

Map<String, dynamic> _decode(String text) =>
    jsonDecode(text.startsWith('﻿') ? text.substring(1) : text) as Map<String, dynamic>;

double? _num(Object? v) => v is num && v.isFinite ? v.toDouble() : null;

/// What `agent.json` in [dir] holds now (an empty value when the file has none or cannot be read).
StationLimits readStationLimits(String dir) {
  try {
    final s = _decode(_file(dir).readAsStringSync())['station_limits'];
    if (s is! Map) return const StationLimits();
    return StationLimits(zFloorMm: _num(s['z_floor_mm']), maxPressMm: _num(s['max_press_mm']));
  } catch (_) {
    return const StationLimits();
  }
}

/// Writes the two numbers into `agent.json` in [dir], keeping every other setting as it is. The previous file is kept as
/// `agent.json.bak`; the new one is written beside it first and then moved over, so a failure never leaves half a file.
/// The running agent reads the file when it starts: it uses the new numbers only after a restart.
void writeStationLimits(String dir, {required double zFloorMm, required double maxPressMm, DateTime? now}) {
  if (!zFloorMm.isFinite || !maxPressMm.isFinite || maxPressMm <= 0) {
    throw ArgumentError('z_floor_mm must be a number and max_press_mm a positive number');
  }
  final f = _file(dir);
  final text = f.readAsStringSync();
  final j = _decode(text);
  j['station_limits'] = {'z_floor_mm': zFloorMm, 'max_press_mm': maxPressMm};
  j['_station_limits_set'] =
      'Entered in the desktop app ${(now ?? DateTime.now()).toIso8601String()} from the operator\'s measurement; previous file in agent.json.bak.';
  File('${f.path}.bak').writeAsStringSync(text);
  final tmp = File('${f.path}.tmp')..writeAsStringSync('${const JsonEncoder.withIndent('  ').convert(j)}\n');
  tmp.renameSync(f.path);
}
