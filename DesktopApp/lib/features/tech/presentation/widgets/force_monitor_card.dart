import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/agent_process.dart';
import '../../i18n/tech_strings.dart';
import 'tech_ui.dart';

/// One sample from the agent: [t_unix, seq, signal, force_n | null, flags].
class ForcePoint {
  final double t;
  final int seq;
  final double? signal;
  final double? forceN;
  const ForcePoint(this.t, this.seq, this.signal, this.forceN);

  static ForcePoint fromRow(List<dynamic> r) => ForcePoint(
    (r[0] as num).toDouble(),
    (r[1] as num).toInt(),
    (r[2] as num?)?.toDouble(),
    (r[3] as num?)?.toDouble(),
  );
}

/// What `/api/gripper` says, for display. A force that is not known stays null: it is never shown as 0.
class GripperView {
  final bool configured;
  final String state;
  final bool simulated;
  final String? deviceId, firmware, calibration, calibrationVersion, error;

  /// The copy sent to the backend for the Manager (display only): CONNECTED, DOWN, IDLE, or null when switched off.
  final String? relay;
  final double? ageS, signal, forceN;
  final ({double min, double target, double max, double hard})? limits;
  final int dropped, reconnects;
  final List<ForcePoint> series;
  const GripperView({
    required this.configured,
    required this.state,
    this.simulated = false,
    this.deviceId,
    this.firmware,
    this.calibration,
    this.calibrationVersion,
    this.error,
    this.relay,
    this.ageS,
    this.signal,
    this.forceN,
    this.limits,
    this.dropped = 0,
    this.reconnects = 0,
    this.series = const [],
  });

  bool get calibrated => calibration == 'VALID';

  static GripperView fromJson(Map<String, dynamic> j) {
    final lim = j['limits'] as Map<String, dynamic>?;
    final stats = (j['stats'] as Map<String, dynamic>?) ?? const {};
    double n(Object? v) => (v as num).toDouble();
    return GripperView(
      configured: j['configured'] == true,
      state: '${j['state'] ?? 'UNKNOWN'}',
      simulated: j['simulated'] == true,
      deviceId: j['device_id'] as String?,
      firmware: j['firmware'] as String?,
      calibration: j['calibration'] as String?,
      calibrationVersion: j['calibration_version'] as String?,
      error: (j['error'] ?? j['profile_error']) as String?,
      relay: (j['relay'] as Map<String, dynamic>?)?['state'] as String?,
      ageS: (j['age_s'] as num?)?.toDouble(),
      signal: (j['signal'] as num?)?.toDouble(),
      forceN: (j['force_n'] as num?)?.toDouble(),
      limits: lim == null
          ? null
          : (min: n(lim['f_min_n']), target: n(lim['f_target_n']), max: n(lim['f_max_n']), hard: n(lim['f_hard_n'])),
      dropped: (stats['dropped'] as num?)?.toInt() ?? 0,
      reconnects: (stats['reconnects'] as num?)?.toInt() ?? 0,
      series: [for (final r in (j['series'] as List<dynamic>? ?? const [])) ForcePoint.fromRow(r as List<dynamic>)],
    );
  }
}

/// Green only for a state that was measured and is fine; red for "stop / cannot trust the sensor"; amber for the rest.
Color forceStateColor(String state) => switch (state) {
  'NORMAL' || 'READY' => AppColors.success,
  'NO_CONTACT' || 'THRESHOLD_WATCH' => AppColors.info,   // THRESHOLD_WATCH: two signal levels are watched, no force is measured
  'LOW_FORCE' || 'HIGH_FORCE' || 'CALIBRATION_REQUIRED' || 'CONNECTING' || 'UNKNOWN' => AppColors.warning,
  'NO_SENSOR' => AppColors.textSecondary,
  _ => AppColors.error,
};

/// Merges a poll's new samples into the 30 s kept for the chart. A device restart (the sequence starts again) clears it.
List<ForcePoint> mergeSeries(List<ForcePoint> old, List<ForcePoint> fresh, {double keepSeconds = 30}) {
  if (fresh.isEmpty) return old;
  final restarted = old.isNotEmpty && fresh.first.seq < old.last.seq - 1000;
  final all = restarted ? [...fresh] : [...old.where((p) => p.seq < fresh.first.seq), ...fresh];
  final from = all.last.t - keepSeconds;
  return [for (final p in all) if (p.t >= from) p];
}

/// The gripper's force sensor on the workstation wired to the robot: device, calibration, the force (or the raw signal when it
/// is not calibrated), and the last 30 seconds as a chart. Reads the local agent only; nothing here commands the robot.
class ForceMonitorCard extends ConsumerStatefulWidget {
  const ForceMonitorCard({super.key});

  @override
  ConsumerState<ForceMonitorCard> createState() => _ForceMonitorCardState();
}

class _ForceMonitorCardState extends ConsumerState<ForceMonitorCard> {
  Timer? _timer;
  GripperView? _view;
  List<ForcePoint> _series = const [];
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _timer = Timer.periodic(const Duration(milliseconds: 300), (_) => _poll());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _poll() async {
    final api = ref.read(agentLocalApiProvider);
    if (api == null || _busy) return;
    _busy = true;
    try {
      final v = GripperView.fromJson(await api.gripper(afterSeq: _series.isEmpty ? null : _series.last.seq));
      if (!mounted) return;
      setState(() {
        _view = v;
        _series = v.configured ? mergeSeries(_series, v.series) : const [];
        _error = null;
      });
    } on AgentApiError catch (e) {
      if (mounted) setState(() => _error = '${e.code}: ${e.message}');
    } finally {
      _busy = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final api = ref.watch(agentLocalApiProvider);
    final v = _view;
    Widget body;
    if (api == null) {
      body = Text(t('dk.force.agentOff'), style: const TextStyle(color: AppColors.textSecondary));
    } else if (v == null) {
      body = Text(_error ?? '…', style: const TextStyle(color: AppColors.textSecondary));
    } else if (!v.configured) {
      body = Text(t('dk.force.none'), style: const TextStyle(color: AppColors.textSecondary, height: 1.4));
    } else {
      body = _live(t, v, api);
    }
    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text(t('dk.force.title'), style: Theme.of(context).textTheme.headlineSmall)),
              if (v != null && v.simulated) ...[TagText(t('dk.force.simTag')), const SizedBox(width: 8)],
              if (v != null) StatusPill(t('dk.force.st.${v.state}'), forceStateColor(v.state)),
            ],
          ),
          const SizedBox(height: 16),
          body,
        ],
      ),
    );
  }

  Widget _live(T t, GripperView v, AgentLocalApi api) {
    final known = v.calibrated && v.forceN != null;
    final lim = v.limits;
    final peaks = [for (final p in _series) if (p.forceN != null) p.forceN!];
    String n2(double x) => x.toStringAsFixed(2);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 32,
          runSpacing: 16,
          children: [
            _fact(t(known ? 'dk.force.now' : 'dk.force.signal'),
                known ? '${n2(v.forceN!)} N' : (v.signal == null ? t('dk.force.unknown') : v.signal!.toStringAsFixed(4)), big: true),
            if (v.calibrated) _fact(t('dk.force.peak'), peaks.isEmpty ? t('dk.force.unknown') : '${n2(peaks.reduce((a, b) => a > b ? a : b))} N'),
            if (lim != null) _fact(t('dk.force.target'), '${n2(lim.target)} N'),
            if (lim != null) _fact(t('dk.force.band'), '${n2(lim.min)} – ${n2(lim.max)} N'),
            if (lim != null) _fact(t('dk.force.hard'), '${n2(lim.hard)} N'),
            _fact(t('dk.force.device'), v.deviceId ?? t('dk.force.unknown')),
            _fact(t('dk.force.firmware'), v.firmware ?? t('dk.force.unknown')),
            _fact(t('dk.force.calibration'), v.calibrationVersion ?? t('dk.force.st.${v.calibration ?? 'UNKNOWN'}')),
            _fact(t('dk.force.updated'),
                v.ageS == null ? t('dk.force.noSample') : t('dk.force.ageMs', {'ms': (v.ageS! * 1000).round()})),
          ],
        ),
        if (!v.calibrated) ...[
          const SizedBox(height: 12),
          Text(t('dk.force.notNewton'), style: const TextStyle(fontSize: 13, color: AppColors.warning)),
        ],
        if (v.error != null) ...[
          const SizedBox(height: 8),
          Text(v.error!, style: const TextStyle(fontSize: 13, color: AppColors.error)),
        ],
        const SizedBox(height: 16),
        Label(t(v.calibrated ? 'dk.force.chartForce' : 'dk.force.chartSignal')),
        const SizedBox(height: 8),
        SizedBox(
          height: 180,
          width: double.infinity,
          child: CustomPaint(painter: ForceChartPainter(_series, useForce: v.calibrated, limits: lim)),
        ),
        const SizedBox(height: 8),
        Row(
          children: [
            Expanded(
              child: Text(
                  t('dk.force.lost', {'n': v.dropped, 'r': v.reconnects}) +
                      (v.relay == null ? '' : ' · ${t('dk.force.relay.${v.relay}')}'),
                  style: const TextStyle(fontSize: 12, color: AppColors.textTertiary)),
            ),
            if (!v.simulated)
              TechButton(t('dk.force.cal.open'), small: true, style: CustomButtonStyle.outline,
                  onPressed: () => showDialog<void>(context: context, builder: (_) => ForceCalibrationDialog(api: api))),
          ],
        ),
      ],
    );
  }

  Widget _fact(String label, String value, {bool big = false}) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [Label(label), const SizedBox(height: 4), MonoText(value, size: big ? 24 : 14)],
  );
}

/// The line breaks wherever samples are missing (a sequence jump or more than 150 ms between two points) and wherever the
/// force is not known: a gap is drawn as a gap, never bridged as if the sensor had been working.
class ForceChartPainter extends CustomPainter {
  final List<ForcePoint> points;
  final bool useForce;
  final ({double min, double target, double max, double hard})? limits;
  ForceChartPainter(this.points, {required this.useForce, this.limits});

  static const gapSeconds = 0.15;

  /// The runs of consecutive points that may be joined by a line.
  static List<List<ForcePoint>> segments(List<ForcePoint> pts, {required bool useForce}) {
    final out = <List<ForcePoint>>[];
    var cur = <ForcePoint>[];
    ForcePoint? prev;
    for (final p in pts) {
      final v = useForce ? p.forceN : p.signal;
      final broken = prev != null && (p.t - prev.t > gapSeconds || p.seq < prev.seq);
      if (v == null || broken) {
        if (cur.isNotEmpty) out.add(cur);
        cur = <ForcePoint>[];
      }
      if (v != null) cur.add(p);
      prev = p;
    }
    if (cur.isNotEmpty) out.add(cur);
    return out;
  }

  @override
  void paint(Canvas canvas, Size size) {
    final frame = Paint()
      ..color = AppColors.border
      ..style = PaintingStyle.stroke;
    canvas.drawRRect(RRect.fromRectAndRadius(Offset.zero & size, const Radius.circular(8)), frame);
    final segs = segments(points, useForce: useForce);
    if (segs.isEmpty) return;
    double val(ForcePoint p) => useForce ? p.forceN! : p.signal!;
    final all = [for (final s in segs) ...s];
    var lo = all.map(val).reduce((a, b) => a < b ? a : b);
    var hi = all.map(val).reduce((a, b) => a > b ? a : b);
    final lim = useForce ? limits : null;
    if (useForce) lo = 0;
    if (lim != null) hi = hi > lim.hard ? hi : lim.hard;
    if (hi - lo < 1e-6) hi = lo + (useForce ? 1.0 : 0.01);
    final pad = (hi - lo) * 0.08;
    lo -= useForce ? 0 : pad;
    hi += pad;
    final t1 = points.last.t, t0 = t1 - 30;
    double x(double t) => ((t - t0) / (t1 - t0)).clamp(0.0, 1.0) * size.width;
    double y(double v) => size.height - (v - lo) / (hi - lo) * size.height;

    if (lim != null) {
      final band = Paint()..color = AppColors.success.withValues(alpha: 0.08);
      canvas.drawRect(Rect.fromLTRB(0, y(lim.max), size.width, y(lim.min)), band);
      void line(double v, Color c) => canvas.drawLine(Offset(0, y(v)), Offset(size.width, y(v)), Paint()
        ..color = c
        ..strokeWidth = 1);
      line(lim.target, AppColors.success.withValues(alpha: 0.6));
      line(lim.hard, AppColors.alarm);
    }
    final pen = Paint()
      ..color = AppColors.textPrimary
      ..strokeWidth = 1.5
      ..style = PaintingStyle.stroke;
    for (final s in segs) {
      if (s.length == 1) {
        canvas.drawCircle(Offset(x(s.first.t), y(val(s.first))), 1.5, pen);
        continue;
      }
      final path = Path()..moveTo(x(s.first.t), y(val(s.first)));
      for (final p in s.skip(1)) {
        path.lineTo(x(p.t), y(val(p)));
      }
      canvas.drawPath(path, pen);
    }
  }

  @override
  bool shouldRepaint(ForceChartPainter old) => old.points != points || old.useForce != useForce || old.limits != limits;
}

/// Hall -> newtons against a reference force the technician reads off a scale or a force gauge. The agent decides whether the
/// measurements are good enough; pressing Save with too little or with a check point that is off saves nothing.
class ForceCalibrationDialog extends ConsumerStatefulWidget {
  final AgentLocalApi api;
  const ForceCalibrationDialog({super.key, required this.api});

  @override
  ConsumerState<ForceCalibrationDialog> createState() => _ForceCalibrationDialogState();
}

class _ForceCalibrationDialogState extends ConsumerState<ForceCalibrationDialog> {
  final _force = TextEditingController();
  final _reference = TextEditingController();
  Map<String, dynamic>? _session;
  Map<String, dynamic>? _rest;
  String? _error;
  String? _notice;
  bool _busy = false;
  bool _saved = false;

  @override
  void initState() {
    super.initState();
    _run(() async => _session = await widget.api.gripperCalStart());
  }

  @override
  void dispose() {
    if (!_saved) widget.api.gripperCalCancel().catchError((_) {});
    _force.dispose();
    _reference.dispose();
    super.dispose();
  }

  Future<void> _run(Future<void> Function() fn) async {
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      await fn();
    } on AgentApiError catch (e) {
      _error = e.message;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  double? get _typed {
    final v = double.tryParse(_force.text.trim().replaceAll(',', '.'));
    return v != null && v > 0 && v <= 20 ? v : null;
  }

  Future<void> _level(T t, String direction, {bool check = false}) => _run(() async {
    final r = await widget.api.gripperCalLevel(_typed!, direction: direction, check: check);
    _session = r['session'] as Map<String, dynamic>?;
    if (r['steady'] == false) _notice = t('dk.force.cal.unsteady');
  });

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final levels = (_session?['levels'] as List<dynamic>? ?? const []).cast<Map<String, dynamic>>();
    final ready = _session != null && !_busy;
    return AlertDialog(
      title: Text(t('dk.force.cal.title')),
      content: SizedBox(
        width: 560,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(t('dk.force.cal.intro'), style: const TextStyle(color: AppColors.textSecondary, height: 1.4)),
              const SizedBox(height: 16),
              Label(t('dk.force.cal.rest')),
              const SizedBox(height: 8),
              TechButton(t('dk.force.cal.rest').split(':').last.trim(), small: true, style: CustomButtonStyle.outline,
                  onPressed: !ready ? null : () => _run(() async {
                    final r = await widget.api.gripperCalRest();
                    _rest = r;
                    _session = r['session'] as Map<String, dynamic>?;
                  })),
              if (_rest != null) ...[
                const SizedBox(height: 6),
                Text(t('dk.force.cal.restDone', {
                  's': (_rest!['signal'] as num).toStringAsFixed(4),
                  'n': (_rest!['noise'] as num).toStringAsFixed(4),
                }), style: const TextStyle(fontSize: 13)),
              ],
              const SizedBox(height: 16),
              Label(t('dk.force.cal.level')),
              const SizedBox(height: 8),
              TextField(
                controller: _force,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(labelText: t('dk.force.cal.forceN'), helperText: t('dk.force.cal.grams')),
                onChanged: (_) => setState(() {}),
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  TechButton(t('dk.force.cal.load'), small: true,
                      onPressed: ready && _rest != null && _typed != null ? () => _level(t, 'load') : null),
                  TechButton(t('dk.force.cal.unload'), small: true, style: CustomButtonStyle.outline,
                      onPressed: ready && _rest != null && _typed != null ? () => _level(t, 'unload') : null),
                  TechButton(t('dk.force.cal.check'), small: true, style: CustomButtonStyle.outline,
                      onPressed: ready && _rest != null && _typed != null ? () => _level(t, 'load', check: true) : null),
                ],
              ),
              const SizedBox(height: 8),
              Text(t('dk.force.cal.need'), style: const TextStyle(fontSize: 12, color: AppColors.textTertiary)),
              for (final lv in levels)
                Row(
                  children: [
                    Expanded(
                      child: MonoText(t('dk.force.cal.row', {
                        'f': (lv['force_n'] as num).toStringAsFixed(2),
                        'd': lv['check'] == true ? t('dk.force.cal.rowCheck') : '${lv['direction']}',
                        's': (lv['signal'] as num).toStringAsFixed(4),
                      }), size: 13, weight: FontWeight.w500),
                    ),
                    IconButton(
                      icon: const Icon(Icons.close, size: 16),
                      onPressed: !ready ? null : () => _run(() async =>
                          _session = await widget.api.gripperCalRemove((lv['index'] as num).toInt())),
                    ),
                  ],
                ),
              const SizedBox(height: 16),
              TextField(controller: _reference, decoration: InputDecoration(labelText: t('dk.force.cal.reference')),
                  onChanged: (_) => setState(() {})),
              if (_notice != null) ...[
                const SizedBox(height: 12),
                Text(_notice!, style: const TextStyle(fontSize: 13, color: AppColors.warning)),
              ],
              if (_error != null) ...[
                const SizedBox(height: 12),
                Text(_error!, style: const TextStyle(fontSize: 13, color: AppColors.error)),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TechButton(t('dk.force.cal.cancel'), small: true, style: CustomButtonStyle.outline, onPressed: () => Navigator.of(context).pop()),
        TechButton(t('dk.force.cal.save'), small: true,
            onPressed: !ready || _saved || _reference.text.trim().length < 3 ? null : () => _run(() async {
              final r = await widget.api.gripperCalSave(_reference.text.trim());
              final q = r['quality'] as Map<String, dynamic>;
              String n(Object? mn) => ((mn as num) / 1000).toStringAsFixed(3);
              _saved = true;
              _notice = t('dk.force.cal.saved', {
                'e': n(q['max_error_mn']),
                'r': n(q['repeatability_mn']),
                'm': n((q['valid_force_mn'] as List<dynamic>).last),
              });
            })),
      ],
    );
  }
}
