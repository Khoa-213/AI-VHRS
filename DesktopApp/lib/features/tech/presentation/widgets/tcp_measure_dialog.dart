import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/agent_process.dart';
import '../../data/providers.dart';
import '../../data/tool_setup.dart';
import '../../i18n/tech_strings.dart';
import 'job_flow.dart';
import 'tech_ui.dart';

/// Measure the pen TCP in the app instead of the controller's four-point page (owner approved 2026-12-08, Q1–Q4).
///
/// The operator jogs the arm on the teach pendant so the pen tip rests in one fixed point (a dimple, the block's socket),
/// at a different tilt each time, and presses "Record point": the agent reads the flange pose (read only, the arm does not
/// move here). With at least 4 points the agent works out the tip in the flange frame; when every check passes, the app may
/// write x, y, z into the controller's tool slot (its rx, ry, rz are kept), with a backup the card can restore. Pops `true`
/// after a write, so the card reads the robot again and the ruler check (Q4) still decides what goes into agent.json.
class TcpMeasureDialog extends ConsumerStatefulWidget {
  final int slot;
  const TcpMeasureDialog({super.key, required this.slot});

  @override
  ConsumerState<TcpMeasureDialog> createState() => _TcpMeasureDialogState();
}

/// The owner's numbers (Q3): at least 4 points, 6–8 recommended.
const tcpMinPoints = 4;
const tcpGoodPoints = 6;

class _TcpMeasureDialogState extends ConsumerState<TcpMeasureDialog> {
  final List<List<double>> _points = [];
  late final _slot = TextEditingController(text: '${widget.slot}');
  final _load = TextEditingController(text: '2');
  TcpSolve? _solve;
  int? _activeTool;
  bool _busy = false;
  bool _written = false;
  String? _error;
  String? _notice;

  @override
  void dispose() {
    _slot.dispose();
    _load.dispose();
    super.dispose();
  }

  int? get _slotNo {
    final v = int.tryParse(_slot.text.trim());
    return v != null && v >= 1 && v <= 14 ? v : null;
  }

  int? get _loadNo {
    final v = int.tryParse(_load.text.trim());
    return v != null && v >= 0 && v <= 19 ? v : null;
  }

  Future<void> _run(Future<void> Function() body) async {
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      await body();
    } on AgentApiError catch (e) {
      if (mounted) setState(() => _error = '${e.code}: ${e.message}');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _record(AgentLocalApi api) => _run(() async {
        final r = await api.toolSetup(); // read only: the arm does not move
        final f = r.flangePose;
        if (!mounted) return;
        if (f == null) {
          setState(() => _error = ref.read(tProvider)('dk.tcpm.noFlange'));
          return;
        }
        setState(() {
          _points.add(f);
          _activeTool = r.activeToolId;
          _solve = null;
        });
      });

  Future<void> _compute(AgentLocalApi api) => _run(() async {
        final s = await api.tcpSolve(_points);
        if (mounted) setState(() => _solve = s);
      });

  Future<void> _write(AgentLocalApi api, TcpSolve s, int slot, int load) async {
    final t = ref.read(tProvider);
    final xyz = s.tcpMm.map((v) => v.toStringAsFixed(3)).join(', ');
    if (!await confirmAction(context, t, t('dk.tcpm.writeAsk', {'slot': slot, 'xyz': xyz, 'len': s.lengthMm.toStringAsFixed(2), 'load': load}))) {
      return;
    }
    await _run(() async {
      await api.tcpWrite(slot, s.tcpMm, loadNum: load, solve: s.raw);
      if (mounted) {
        setState(() {
          _written = true;
          _notice = t('dk.tcpm.written', {'slot': slot});
        });
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final api = ref.watch(agentLocalApiProvider);
    final s = _solve;
    final slot = _slotNo;
    final load = _loadNo;
    const small = TextStyle(fontSize: 13, height: 1.45, color: AppColors.textSecondary);
    TextStyle tone(bool ok) => TextStyle(fontSize: 13, height: 1.45, color: ok ? AppColors.success : AppColors.warning);
    String n3(double v) => v.toStringAsFixed(3);
    String n2(double v) => v.toStringAsFixed(2);

    final failed = [for (final c in s?.checks ?? const <TcpCheck>[]) if (!c.ok) c];
    final wrongTool = _activeTool != null && slot != null && _activeTool != slot;
    final canWrite = api != null && s != null && s.ok && slot != null && load != null && !_busy && !_written;

    return Dialog(
      insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
      backgroundColor: AppColors.surface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(TechRadius.card)),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 640),
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(28),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(t('dk.tcpm.title'), style: Theme.of(context).textTheme.headlineMedium),
              const SizedBox(height: 8),
              Text(t('dk.tcpm.body', {'min': tcpMinPoints, 'good': tcpGoodPoints}), style: small),
              if (api == null) ...[
                const SizedBox(height: 8),
                Text(t('dk.tcp.noAgent'), style: tone(false)),
              ],
              const SizedBox(height: 16),

              // ---- points
              Row(
                children: [
                  Expanded(
                    child: Text(t('dk.tcpm.points', {'n': _points.length, 'good': tcpGoodPoints}),
                        style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w500)),
                  ),
                  TechButton(
                    _busy ? t('td.flow.working') : t('dk.tcpm.record'),
                    small: true,
                    onPressed: api == null || _busy || _written ? null : () => _record(api),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              if (_points.isEmpty) Text(t('dk.tcpm.noPoints'), style: small),
              for (var i = 0; i < _points.length; i++)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 2),
                  child: Row(
                    children: [
                      SizedBox(width: 28, child: Text('${i + 1}', style: small)),
                      Expanded(
                        child: Text(
                          'x ${n2(_points[i][0])}  y ${n2(_points[i][1])}  z ${n2(_points[i][2])}  ·  '
                          'rx ${n2(_points[i][3])}  ry ${n2(_points[i][4])}  rz ${n2(_points[i][5])}',
                          style: const TextStyle(fontSize: 13, height: 1.4, fontFeatures: [FontFeature.tabularFigures()]),
                        ),
                      ),
                      if (s != null && i < s.residualsMm.length)
                        Padding(
                          padding: const EdgeInsets.only(right: 8),
                          child: Text('${n3(s.residualsMm[i])} mm', style: tone(s.residualsMm[i] <= 0.3)),
                        ),
                      IconButton(
                        tooltip: t('dk.tcpm.remove'),
                        icon: const Icon(Icons.close, size: 18),
                        onPressed: _busy || _written ? null : () => setState(() {
                          _points.removeAt(i);
                          _solve = null;
                        }),
                      ),
                    ],
                  ),
                ),
              if (wrongTool) Text(t('dk.tcpm.wrongTool', {'active': _activeTool, 'slot': slot}), style: tone(false)),
              const SizedBox(height: 12),
              Align(
                alignment: Alignment.centerLeft,
                child: TechButton(
                  t('dk.tcpm.compute'),
                  small: true,
                  style: CustomButtonStyle.outline,
                  onPressed: api == null || _busy || _written || _points.length < 3 ? null : () => _compute(api),
                ),
              ),

              // ---- result
              if (s != null) ...[
                const SizedBox(height: 12),
                Semantics(
                  liveRegion: true,
                  child: Text(
                    t('dk.tcpm.result', {
                      'x': n3(s.tcpMm[0]),
                      'y': n3(s.tcpMm[1]),
                      'z': n3(s.tcpMm[2]),
                      'len': n2(s.lengthMm),
                      'rms': n3(s.rmsMm),
                      'max': n3(s.maxMm),
                      'spread': s.tiltSpreadDeg.toStringAsFixed(1),
                      'tilt': s.maxTiltDeg.toStringAsFixed(1),
                    }),
                    style: const TextStyle(fontSize: 13, height: 1.5),
                  ),
                ),
                const SizedBox(height: 4),
                if (failed.isEmpty)
                  Text(t('dk.tcpm.ok'), style: tone(true))
                else
                  for (final c in failed) Text(t('dk.tcpm.check.${c.name}', {'v': '${c.value}', 'limit': c.limit}), style: tone(false)),
              ],

              // ---- write
              const SizedBox(height: 16),
              Wrap(
                spacing: 12,
                runSpacing: 8,
                children: [
                  SizedBox(
                    width: 150,
                    child: CustomTextField(
                      label: t('dk.tcpm.slot'),
                      controller: _slot,
                      enabled: !_busy && !_written,
                      inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                      errorText: slot == null ? t('dk.tcpm.slotBad') : null,
                      onChanged: (_) => setState(() {}),
                    ),
                  ),
                  SizedBox(
                    width: 150,
                    child: CustomTextField(
                      label: t('dk.tcpm.load'),
                      controller: _load,
                      enabled: !_busy && !_written,
                      inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                      errorText: load == null ? t('dk.tcpm.loadBad') : null,
                      onChanged: (_) => setState(() {}),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Text(t('dk.tcpm.writeHelp'), style: small),
              if (_error != null) ...[
                const SizedBox(height: 8),
                Semantics(liveRegion: true, child: Text(_error!, style: const TextStyle(fontSize: 13, height: 1.45, color: AppColors.error))),
              ],
              if (_notice != null) ...[
                const SizedBox(height: 8),
                Semantics(liveRegion: true, child: Text(_notice!, style: tone(true))),
              ],
              const SizedBox(height: 20),
              Wrap(
                spacing: 12,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  TechButton(
                    _busy ? t('td.flow.working') : t('dk.tcpm.write', {'slot': slot ?? '—'}),
                    onPressed: canWrite ? () => _write(api, s, slot, load) : null,
                  ),
                  TechButton(_written ? t('dk.tcpm.done') : t('dk.confirm.cancel'),
                      style: _written ? CustomButtonStyle.primary : CustomButtonStyle.text,
                      small: true,
                      onPressed: _busy ? null : () => Navigator.of(context).pop(_written)),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
