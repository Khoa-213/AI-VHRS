import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/agent_process.dart';
import '../../data/providers.dart';
import '../../data/tool_setup.dart';
import '../../domain/paper_position.dart';
import '../../i18n/tech_strings.dart';
import 'job_flow.dart';
import 'tcp_measure_dialog.dart';
import 'tech_ui.dart';

/// The pen TCP and pen direction of this workstation (owner 2026-12-07): the TCP is taught on the FAIRINO controller as
/// before; here the agent reads it (read only), the operator types the pen length measured with a ruler, and the app writes
/// `tool_id`, `tcp_offset_mm` and, if asked, `orientation_deg` into `agent.json`. It then lists the paper positions measured
/// with the old TCP. Shown on the Robot page for the robot of THIS computer only.
class ToolSetupCard extends ConsumerStatefulWidget {
  /// The `robot_agent` folder holding `agent.json`.
  final String dir;
  final int robotId;

  /// Told after agent.json was written, so the Robot page can update its step status.
  final VoidCallback? onSaved;
  const ToolSetupCard({super.key, required this.dir, required this.robotId, this.onSaved});

  @override
  ConsumerState<ToolSetupCard> createState() => _ToolSetupCardState();
}

class _ToolSetupCardState extends ConsumerState<ToolSetupCard> {
  late ToolSetup _now = readToolSetup(widget.dir);
  final _ruler = TextEditingController();
  ToolReading? _read;
  bool _useOrientation = false;
  bool _reading = false;
  bool _saving = false;
  String? _error;
  String? _notice;

  static double? _parse(String s) {
    final v = double.tryParse(s.trim().replaceAll(',', '.'));
    return v != null && v.isFinite ? v : null;
  }

  @override
  void dispose() {
    _ruler.dispose();
    super.dispose();
  }

  Future<void> _readRobot(AgentLocalApi api) async {
    setState(() {
      _reading = true;
      _error = null;
      _notice = null;
    });
    try {
      final r = await api.toolSetup();                        // read only: the arm does not move
      if (!mounted) return;
      final ori = _now.orientationDeg;
      setState(() {
        _read = r;
        // offer the robot's direction when it differs from the saved one by more than half a degree
        _useOrientation = ori == null || orientationDiffDeg(ori, r.orientationDeg) > 0.5;
      });
    } on AgentApiError catch (e) {
      if (mounted) setState(() => _error = '${e.code}: ${e.message}');
    } finally {
      if (mounted) setState(() => _reading = false);
    }
  }

  /// Owner 2026-12-08 (A): positions touched with the old TCP put the new pen tip somewhere else, so they are taken out of use
  /// (each job then measures its sheet again). Returns the sizes that could not be retired.
  Future<List<String>> _retire(List<PaperPosition> rows) async {
    final t = ref.read(tProvider);
    final api = ref.read(techApiProvider);
    final at = DateFormat('dd/MM/yyyy HH:mm').format(DateTime.now());
    final failed = <String>[];
    for (final p in rows) {
      try {
        await api.retirePaperPosition(p.id, t('dk.tcp.retireReason', {'at': at}));
      } catch (_) {
        failed.add(p.paperSize);
      }
    }
    ref.invalidate(paperPositionsProvider(widget.robotId));
    return failed;
  }

  Future<void> _retireStale(List<PaperPosition> stale) async {
    final t = ref.read(tProvider);
    final sizes = stale.map((p) => p.paperSize).toSet().join(', ');
    if (!await confirmAction(context, t, t('dk.tcp.retireAsk', {'sizes': sizes}))) return;
    if (!mounted) return;
    setState(() {
      _saving = true;
      _error = null;
      _notice = null;
    });
    final failed = await _retire(stale);
    if (!mounted) return;
    setState(() {
      _saving = false;
      if (failed.isEmpty) {
        _notice = t('dk.tcp.retired', {'sizes': sizes});
      } else {
        _error = t('dk.tcp.retireFailed', {'sizes': failed.toSet().join(', ')});
      }
    });
  }

  Future<void> _save(ToolReading r, double ruler, List<PaperPosition> active) async {
    final t = ref.read(tProvider);
    final ori = _useOrientation ? r.orientationDeg : null;
    final changes = toolSetupChanges(_now, r, ruler, ori);
    final retire = changes ? active : const <PaperPosition>[];
    final sizes = retire.map((p) => p.paperSize).toSet().join(', ');
    final ask = t('dk.tcp.ask', {'tool': r.activeToolId, 'len': ruler.toStringAsFixed(2)}) +
        (ori == null ? '' : ' ${t('dk.tcp.askOri', {'ori': _deg(ori)})}') +
        (retire.isEmpty ? '' : ' ${t('dk.tcp.askRetire', {'sizes': sizes})}');
    if (!await confirmAction(context, t, ask)) return;
    if (!mounted) return;
    setState(() {
      _saving = true;
      _error = null;
      _notice = null;
    });
    try {
      writeToolSetup(widget.dir, toolId: r.activeToolId, tcpOffsetMm: ruler, reading: r, orientationDeg: ori);
      setState(() => _now = readToolSetup(widget.dir));
      widget.onSaved?.call();
      // after agent.json: the new TCP is what counts; a position the backend did not take out stays listed below (measured
      // before the TCP was saved), with a button to try again, and the agent refuses a job calibrated before it either way
      final failed = retire.isEmpty ? const <String>[] : await _retire(retire);
      if (!mounted) return;
      setState(() {
        _notice = [
          t('dk.tcp.saved'),
          if (retire.isNotEmpty && failed.isEmpty) t('dk.tcp.retired', {'sizes': sizes}),
          t('dk.tcp.restart'),
        ].join(' ');
        if (failed.isNotEmpty) _error = t('dk.tcp.retireFailed', {'sizes': failed.toSet().join(', ')});
      });
    } catch (e) {
      setState(() => _error = t('dk.sl.writeFailed', {'error': '$e'}));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  /// Owner 2026-12-08: measure the TCP here instead of the controller's four-point page. After a write the robot is read
  /// again; agent.json still changes only through Save below (ruler check, Q4).
  Future<void> _measure(AgentLocalApi api) async {
    final wrote = await showDialog<bool>(
        context: context, barrierDismissible: false, builder: (_) => TcpMeasureDialog(slot: _now.toolId ?? _read?.activeToolId ?? 2));
    if (wrote == true && mounted) await _readRobot(api);
  }

  /// Puts back the tool slot values the agent saved before its last write from this app.
  Future<void> _restore(AgentLocalApi api) async {
    final t = ref.read(tProvider);
    setState(() {
      _reading = true;
      _error = null;
      _notice = null;
    });
    TcpHistoryEntry? last;
    try {
      last = (await api.tcpHistory()).where((e) => e.kind == 'write' && e.before != null).firstOrNull;
    } on AgentApiError catch (e) {
      if (mounted) setState(() => _error = '${e.code}: ${e.message}');
    } finally {
      if (mounted) setState(() => _reading = false);
    }
    if (!mounted || _error != null) return;
    if (last == null) {
      setState(() => _notice = t('dk.tcpm.noHistory'));
      return;
    }
    final b = last.before!;
    if (!await confirmAction(context, t, t('dk.tcpm.restoreAsk', {'slot': last.slot ?? '—', 'at': last.at ?? '—', 'vals': b.map((v) => v.toStringAsFixed(3)).join(', ')}))) {
      return;
    }
    if (!mounted) return;
    setState(() => _reading = true);
    try {
      await api.tcpRestore(last.entry);
      if (!mounted) return;
      setState(() => _reading = false);
      await _readRobot(api);
      if (mounted) setState(() => _notice = t('dk.tcpm.restored', {'slot': last!.slot ?? '—'}));
    } on AgentApiError catch (e) {
      if (mounted) setState(() => _error = '${e.code}: ${e.message}');
    } finally {
      if (mounted) setState(() => _reading = false);
    }
  }

  static String _deg(List<double> v) => v.map((x) => x.toStringAsFixed(2)).join(', ');

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final api = ref.watch(agentLocalApiProvider);
    final info = ref.watch(agentControllerProvider.select((a) => a.info));
    final papers = ref.watch(paperPositionsProvider(widget.robotId)).valueOrNull;
    final canRead = api != null && info != null && info.robotId == widget.robotId;
    final r = _read;
    final ruler = _parse(_ruler.text);
    final problem = r == null || _ruler.text.trim().isEmpty ? null : toolLengthProblem(ruler, r);
    final canSave = r != null && ruler != null && problem == null && !_saving && !_reading;

    // Paper positions in use on this robot measured before the TCP was last set here: they were touched with the old TCP.
    final active = [for (final p in papers?.positions ?? const <PaperPosition>[]) if (p.isActive) p];
    final stale = <PaperPosition>[
      if (_now.setAt != null)
        for (final p in active)
          if (p.createdAt != null && p.createdAt!.isBefore(_now.setAt!)) p,
    ];

    final toolOk = r != null && _now.toolId == r.activeToolId;
    final lenDiff = r == null || _now.tcpOffsetMm == null ? null : (r.flangeToTcpMm - _now.tcpOffsetMm!).abs();
    final lenOk = lenDiff != null && lenDiff <= r!.toleranceMm;
    final oriDiff = r == null || _now.orientationDeg == null ? null : orientationDiffDeg(_now.orientationDeg!, r.orientationDeg);
    final (pill, colour) = r == null
        ? (t('dk.tcp.notRead'), AppColors.textSecondary)
        : toolOk && lenOk
            ? (t('dk.tcp.matches'), AppColors.success)
            : (t('dk.tcp.differs'), AppColors.warning);

    const hint = TextStyle(fontSize: 13, height: 1.45, color: AppColors.textSecondary);
    const warn = TextStyle(fontSize: 13, height: 1.45, color: AppColors.warning);
    const good = TextStyle(fontSize: 13, height: 1.45, color: AppColors.success);
    String mm(double? v) => v == null ? '—' : v.toStringAsFixed(2);
    Widget row(String label, String robot, String here, {bool? ok}) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 4),
          child: Wrap(spacing: 12, runSpacing: 2, children: [
            SizedBox(width: 200, child: Text(label, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500))),
            Text('${t('dk.tcp.robot')}: $robot', style: hint),
            Text('${t('dk.tcp.here')}: $here', style: ok == null ? hint : (ok ? good : warn)),
          ]),
        );

    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(child: Text(t('dk.tcp.title'), style: Theme.of(context).textTheme.headlineSmall)),
              StatusPill(pill, colour),
            ],
          ),
          const SizedBox(height: 12),
          HelpToggle(t('dk.tcp.help'), style: hint),
          const SizedBox(height: 12),
          Text(
            t('dk.tcp.current', {'tool': _now.toolId ?? '—', 'len': mm(_now.tcpOffsetMm), 'ori': _now.orientationDeg == null ? '—' : _deg(_now.orientationDeg!)}),
            style: hint,
          ),
          if (_now.setAt != null)
            Text(t('dk.tcp.setAt', {'at': DateFormat('dd/MM/yyyy HH:mm').format(_now.setAt!.toLocal())}), style: hint),
          const SizedBox(height: 12),
          Wrap(
            spacing: 12,
            runSpacing: 8,
            children: [
              TechButton(
                _reading ? t('td.flow.working') : t('dk.tcp.read'),
                small: true,
                style: CustomButtonStyle.outline,
                onPressed: canRead && !_reading && !_saving ? () => _readRobot(api) : null,
              ),
              TechButton(
                t('dk.tcpm.open'),
                small: true,
                style: CustomButtonStyle.outline,
                onPressed: canRead && !_reading && !_saving ? () => _measure(api) : null,
              ),
              TechButton(
                t('dk.tcpm.restore'),
                small: true,
                style: CustomButtonStyle.text,
                onPressed: canRead && !_reading && !_saving ? () => _restore(api) : null,
              ),
            ],
          ),
          if (!canRead) ...[const SizedBox(height: 4), Text(t('dk.tcp.noAgent'), style: hint)],

          if (r != null) ...[
            const SizedBox(height: 12),
            row(t('dk.tcp.slot'), '${r.activeToolId}', '${_now.toolId ?? '—'}', ok: toolOk),
            row(t('dk.tcp.length'), '${mm(r.flangeToTcpMm)} mm', '${mm(_now.tcpOffsetMm)} mm', ok: lenOk),
            row(t('dk.tcp.direction'), _deg(r.orientationDeg), _now.orientationDeg == null ? '—' : _deg(_now.orientationDeg!),
                ok: oriDiff == null ? null : oriDiff <= 0.5),
            if (oriDiff != null) Text(t('dk.tcp.oriDiff', {'deg': oriDiff.toStringAsFixed(2)}), style: hint),
            const SizedBox(height: 16),
            Label(t('dk.tcp.ruler')),
            const SizedBox(height: 4),
            Text(t('dk.tcp.rulerHelp', {'tol': r.toleranceMm}), style: hint),
            const SizedBox(height: 8),
            SizedBox(
              width: 200,
              child: CustomTextField(
                hint: 'mm',
                controller: _ruler,
                enabled: !_saving,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
                errorText: problem == 'not_number' || problem == 'out_of_range' ? t('dk.tcp.rulerBad') : null,
                onChanged: (_) => setState(() {}),
              ),
            ),
            if (problem == 'disagrees') ...[
              const SizedBox(height: 4),
              Text(t('dk.tcp.disagrees', {'robot': mm(r.flangeToTcpMm), 'tol': r.toleranceMm}), style: warn),
            ],
            const SizedBox(height: 8),
            Semantics(
              checked: _useOrientation,
              label: t('dk.tcp.useOri', {'ori': _deg(r.orientationDeg)}),
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: _saving ? null : () => setState(() => _useOrientation = !_useOrientation),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      width: 40,
                      height: 40,
                      child: Checkbox(
                        value: _useOrientation,
                        activeColor: AppColors.ink,
                        onChanged: _saving ? null : (v) => setState(() => _useOrientation = v ?? false),
                      ),
                    ),
                    const SizedBox(width: 4),
                    Expanded(
                      child: Padding(
                        padding: const EdgeInsets.only(top: 10),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(t('dk.tcp.useOri', {'ori': _deg(r.orientationDeg)}), style: const TextStyle(fontSize: 13, height: 1.4)),
                            Text(t('dk.tcp.useOriHelp'), style: hint),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],

          if (stale.isNotEmpty) ...[
            const SizedBox(height: 12),
            Text(t('dk.tcp.stale', {'sizes': stale.map((p) => p.paperSize).toSet().join(', ')}), style: warn),
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerLeft,
              child: TechButton(
                t('dk.tcp.retireStale'),
                small: true,
                style: CustomButtonStyle.outline,
                onPressed: _saving || _reading ? null : () => _retireStale(stale),
              ),
            ),
          ],
          if (_error != null) ...[
            const SizedBox(height: 12),
            Semantics(liveRegion: true, child: Text(_error!, style: const TextStyle(fontSize: 13, height: 1.45, color: AppColors.error))),
          ],
          if (_notice != null) ...[
            const SizedBox(height: 12),
            Semantics(liveRegion: true, child: Text(_notice!, style: good)),
          ],
          const SizedBox(height: 16),
          Align(
            alignment: Alignment.centerLeft,
            child: TechButton(
              _saving ? t('td.flow.working') : t('dk.tcp.save'),
              // the positions must be known before a save that may take them out of use
              onPressed: canSave && papers != null ? () => _save(r, ruler, active) : null,
            ),
          ),
          const SizedBox(height: 6),
          Text(t('dk.tcp.afterSave'), style: hint),
        ],
      ),
    );
  }
}
