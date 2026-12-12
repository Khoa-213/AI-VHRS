import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/agent_process.dart';
import '../../data/providers.dart';
import '../../domain/block_datum.dart';
import '../../domain/paper_position.dart';
import '../../i18n/tech_strings.dart';
import '../screens/robot_screen.dart';
import 'job_widgets.dart';
import 'tech_ui.dart';

/// Paper positions of every sheet size from the 3-socket CNC block (owner request 2026-12-08), instead of four pen touches
/// per size: the pen (Tool 2) is set into the sockets S0, S1, S2, then touched once on the sheet's reference corner. Every
/// reading is read only (the arm does not move). Each chosen size is checked on the server and saved like a measured one.
class BlockPaperDialog extends ConsumerStatefulWidget {
  final RobotPapers data;
  const BlockPaperDialog({super.key, required this.data});

  @override
  ConsumerState<BlockPaperDialog> createState() => _BlockPaperDialogState();
}

class _BlockPaperDialogState extends ConsumerState<BlockPaperDialog> {
  final List<Mm3?> _sockets = [null, null, null];
  Mm3? _touch;
  // How far the pen was turned from the writing direction at each read (S0, S1, S2, P0; null = the robot did not say). A pen
  // turned between reads shifts each one differently when the tool point is not exactly the pen tip (seen 2026-12-08: socket
  // distances 2-4 mm long), so a turned read blocks saving.
  final List<double?> _off = [null, null, null, null];
  double _offLimit = 3;
  int? _reading;                 // 0..2 sockets, 3 the paper touch
  bool _saving = false;
  String? _error;
  final List<String> _done = [];
  late final AgentInfo? _info = ref.read(agentControllerProvider).info;
  late final ({Map<String, double> caliper, PaperStop stop}) _file = readBlockFile(_readFile());
  late final _cal = {for (final k in ['S0-S1', 'S0-S2', 'S1-S2']) k: TextEditingController(text: _file.caliper[k]!.toString())};
  late final Set<String> _picked = {for (final p in _sizes) p.size};
  late final Map<String, dynamic>? _fileMotion = workstationMotion(_info);

  List<PaperKind> get _sizes => [for (final p in widget.data.sizes) if (p.widthMm != null && p.heightMm != null) p];

  String? _readFile() {
    final info = _info;
    if (info == null) return null;
    try {
      final f = File('${info.dir}${Platform.pathSeparator}block_datum.json');
      return f.existsSync() ? f.readAsStringSync() : null;
    } on FileSystemException {
      return null;
    }
  }

  @override
  void dispose() {
    for (final c in _cal.values) {
      c.dispose();
    }
    super.dispose();
  }

  List<double>? get _caliper {
    final v = [for (final c in _cal.values) double.tryParse(c.text.trim().replaceAll(',', '.'))];
    return v.every((d) => d != null && d > 0) ? [for (final d in v) d!] : null;
  }

  ({BlockFrame? frame, String? error}) get _fit {
    final c = _caliper;
    if (c == null || _sockets.any((s) => s == null)) return (frame: null, error: null);
    try {
      return (frame: BlockFrame.fit([for (final s in _sockets) s!], c[0], c[1], c[2]), error: null);
    } on BlockError catch (e) {
      return (frame: null, error: e.code);
    }
  }

  Future<void> _read(int i, AgentLocalApi api, String mode) async {
    setState(() {
      _reading = i;
      _error = null;
      _done.clear();
    });
    try {
      final r = await api.penReading(mode);
      if (mounted) {
        setState(() {
          i < 3 ? _sockets[i] = r.tip : _touch = r.tip;
          _off[i] = r.offDeg;
          _offLimit = r.limitDeg ?? _offLimit;
        });
      }
    } on AgentApiError catch (e) {
      if (mounted) setState(() => _error = '${e.code}: ${e.message}');
    } finally {
      if (mounted) setState(() => _reading = null);
    }
  }

  Future<void> _save(BlockFrame f, double paperZ, Map<String, dynamic>? motion) async {
    final t = ref.read(tProvider);
    final api = ref.read(techApiProvider);
    final stop = _file.stop;
    setState(() {
      _saving = true;
      _error = null;
      _done.clear();
    });
    final note = t('dk.blk.note', {'max': f.maxErrorMm.toStringAsFixed(2)});
    try {
      for (final p in _sizes.where((p) => _picked.contains(p.size))) {
        final corners = sheetCorners(f, stop, p.widthMm!, p.heightMm!, paperZ);
        final check = await api.checkPaperPosition(widget.data.robotId, paperSize: p.size, points: corners);
        if (check != null && !check.ok) {
          throw t('dk.blk.fitOff', {'size': sheetName(t, p.size), 'max': check.maxDeviationMm.toStringAsFixed(1)});
        }
        // owner 2026-12-10: each sheet gets a safe box (x, y) around its own fitted corners
        final fitted = check?.fitted;
        final sheetMotion = motionForSheet(motion, fitted != null && fitted.length >= 4 ? fitted : corners,
            startPoint: workstationStartPoint(_info));
        await api.savePaperPosition(widget.data.robotId, paperSize: p.size, points: corners, frameTransform: sheetMotion, note: note);
        if (mounted) setState(() => _done.add(p.size));
      }
      _writeFile(f, paperZ, stop);
      if (mounted) Navigator.of(context).pop(_done.length);
    } catch (e) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = e is String ? e : techErrorText(t, e);
        });
      }
    }
  }

  /// Keeps the block reading beside the agent (caliper values come back next time; the file is a record, not a gate).
  void _writeFile(BlockFrame f, double paperZ, PaperStop stop) {
    final info = _info;
    if (info == null) return;
    try {
      File('${info.dir}${Platform.pathSeparator}block_datum.json').writeAsStringSync(const JsonEncoder.withIndent('  ').convert({
        'saved_at': DateTime.now().toIso8601String(),
        'robot_id': widget.data.robotId,
        'block': f.toJson(),
        'paper_stop': stop.toJson(),
        'paper_z_block_mm': paperZ,
        'touch_base_mm': [_touch!.x, _touch!.y, _touch!.z],
        'sizes': _done,
      }));
    } on FileSystemException {
      // the positions are saved on the server; the local record is only a convenience
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final api = ref.watch(agentLocalApiProvider);
    final info = ref.watch(agentControllerProvider).info;
    final canRead = api != null && info != null && info.robotId == widget.data.robotId;
    final mode = info == null ? 'sim' : readMode(info);
    final motion = _fileMotion ?? widget.data.anyMotion;
    final fit = _fit;
    final f = fit.frame;
    final touch = f != null && _touch != null ? cornerTouch(f, _file.stop, _touch!) : null;
    final touchOk = touch != null && touch.offMm <= blockTouchLimitMm;
    bool turned(int i) => _off[i] != null && _off[i]! > _offLimit;
    final socketsTurned = [for (var i = 0; i < 3; i++) if (_sockets[i] != null && turned(i)) blockSockets[i]];
    final anyTurned = socketsTurned.isNotEmpty || (_touch != null && turned(3));
    final ready = f != null && f.ok && touchOk && !anyTurned && _picked.isNotEmpty && !_saving && _reading == null;
    String mm(double v) => v.toStringAsFixed(1);
    const small = TextStyle(fontSize: 13, height: 1.45, color: AppColors.textSecondary);
    TextStyle tone(bool ok) => TextStyle(fontSize: 13, height: 1.45, color: ok ? AppColors.success : AppColors.error);

    Widget readRow(int i, String label, String help, Mm3? p) => Container(
          padding: const EdgeInsets.symmetric(vertical: 10),
          decoration: const BoxDecoration(border: Border(top: BorderSide(color: AppColors.divider))),
          child: Row(
            children: [
              SizedBox(width: 36, child: MonoText(label, size: 15)),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(help, style: const TextStyle(fontSize: 14, height: 1.4)),
                    if (p == null) Text(t('dk.pp.m.empty'), style: small) else MonoText('${mm(p.x)}, ${mm(p.y)}, ${mm(p.z)}', size: 13),
                    if (p != null && _off[i] != null)
                      Text(
                        turned(i)
                            ? t('dk.pp.m.tilt', {'d': _off[i]!.toStringAsFixed(1), 'limit': _offLimit.toStringAsFixed(0)})
                            : t('dk.blk.tiltOk', {'d': _off[i]!.toStringAsFixed(1)}),
                        style: TextStyle(fontSize: 13, height: 1.4, color: turned(i) ? AppColors.error : AppColors.textSecondary),
                      ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              TechButton(
                _reading == i ? t('td.flow.working') : (p == null ? t('dk.blk.read') : t('dk.pp.m.readAgain')),
                small: true,
                style: p == null ? CustomButtonStyle.primary : CustomButtonStyle.outline,
                onPressed: !canRead || _reading != null || _saving || (i == 3 && f == null) ? null : () => _read(i, api, mode),
              ),
            ],
          ),
        );

    return Dialog(
      insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
      backgroundColor: AppColors.surface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(TechRadius.card)),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 620),
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(28),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(t('dk.blk.title'), style: Theme.of(context).textTheme.headlineMedium),
              const SizedBox(height: 8),
              Text(t('dk.blk.body'), style: small),
              const SizedBox(height: 8),
              if (canRead)
                Text(t('dk.pp.m.mode', {'mode': mode.toUpperCase()}), style: small)
              else
                Text(t('dk.pp.m.noAgent'), style: const TextStyle(fontSize: 13, height: 1.45, color: AppColors.warning)),
              const SizedBox(height: 16),
              Text(t('dk.blk.caliper'), style: const TextStyle(fontSize: 14, height: 1.4)),
              const SizedBox(height: 8),
              Wrap(
                spacing: 12,
                runSpacing: 8,
                children: [
                  for (final e in _cal.entries)
                    SizedBox(
                      width: 170,
                      child: CustomTextField(label: e.key, controller: e.value, enabled: !_saving, onChanged: (_) => setState(() {})),
                    ),
                ],
              ),
              if (_caliper == null) Text(t('dk.blk.caliperBad'), style: tone(false)),
              const SizedBox(height: 12),
              for (var i = 0; i < 3; i++) readRow(i, blockSockets[i], t('dk.blk.socket.$i'), _sockets[i]),
              if (fit.error != null) Text(t('dk.blk.err.${fit.error}'), style: tone(false)),
              if (socketsTurned.isNotEmpty)
                Semantics(
                  liveRegion: true,
                  child: Text(t('dk.blk.tiltBlock', {'which': socketsTurned.join(', '), 'limit': _offLimit.toStringAsFixed(0)}), style: tone(false)),
                ),
              if (f != null) ...[
                const SizedBox(height: 6),
                Semantics(
                  liveRegion: true,
                  child: Text(
                    [
                      t('dk.blk.dist', {
                        for (final e in f.errorMm.entries) e.key: '${f.measuredMm[e.key]!.toStringAsFixed(2)} (${e.value >= 0 ? '+' : ''}${e.value.toStringAsFixed(2)})',
                      }),
                      if (f.normalZ < blockMinNormalZ)
                        t('dk.blk.upside')
                      else if (f.maxErrorMm > blockDistLimitMm)
                        t('dk.blk.distOff', {'limit': blockDistLimitMm.toStringAsFixed(1)})
                      else
                        t('dk.blk.distOk', {'limit': blockDistLimitMm.toStringAsFixed(1)}),
                    ].join('\n'),
                    style: tone(f.ok),
                  ),
                ),
              ],
              const SizedBox(height: 12),
              readRow(3, 'P0', t('dk.blk.touch'), _touch),
              if (_touch != null && turned(3))
                Text(t('dk.blk.tiltBlock', {'which': 'P0', 'limit': _offLimit.toStringAsFixed(0)}), style: tone(false)),
              if (touch != null)
                Semantics(
                  liveRegion: true,
                  child: Text(
                    touchOk
                        ? t('dk.blk.touchOk', {'off': mm(touch.offMm), 'z': mm(touch.z)})
                        : t('dk.blk.touchOff', {'off': mm(touch.offMm), 'limit': mm(blockTouchLimitMm)}),
                    style: tone(touchOk),
                  ),
                ),
              const SizedBox(height: 12),
              Text(t('dk.blk.sizes'), style: const TextStyle(fontSize: 14, height: 1.4)),
              for (final p in _sizes)
                Row(
                  children: [
                    Checkbox(
                      value: _picked.contains(p.size),
                      onChanged: _saving ? null : (v) => setState(() => v == true ? _picked.add(p.size) : _picked.remove(p.size)),
                    ),
                    Expanded(
                      child: Text(
                        '${sheetName(t, p.size)} · ${mmText(p.widthMm)} × ${mmText(p.heightMm)} mm'
                        '${widget.data.activeFor(p.size) != null ? ' · ${t('dk.blk.replaces')}' : ''}${_done.contains(p.size) ? ' ✓' : ''}',
                        style: const TextStyle(fontSize: 13, height: 1.4),
                      ),
                    ),
                  ],
                ),
              const SizedBox(height: 12),
              Text(
                _fileMotion != null ? t('dk.pp.m.motionFile') : (motion != null ? t('dk.pp.m.motionSaved') : t('dk.pp.m.motionNone')),
                style: TextStyle(fontSize: 13, height: 1.45, color: motion != null ? AppColors.textSecondary : AppColors.warning),
              ),
              if (_error != null) ...[
                const SizedBox(height: 8),
                Semantics(liveRegion: true, child: Text(_error!, style: tone(false))),
              ],
              const SizedBox(height: 20),
              Wrap(
                spacing: 12,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  TechButton(_saving ? t('td.flow.working') : t('dk.blk.save', {'n': _picked.length}),
                      onPressed: ready ? () => _save(f, touch.z, motion) : null),
                  TechButton(t('dk.confirm.cancel'),
                      style: CustomButtonStyle.text, small: true, onPressed: _saving ? null : () => Navigator.of(context).pop(_done.length)),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
