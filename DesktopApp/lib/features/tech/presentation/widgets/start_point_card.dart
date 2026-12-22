import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/agent_process.dart';
import '../../data/tool_setup.dart';
import '../../i18n/tech_strings.dart';
import '../screens/robot_screen.dart';
import 'job_flow.dart';
import 'tech_ui.dart';

/// The fixed point the pen waits at on THIS workstation (`start_point_mm` of `agent.json`; "Về điểm chờ" goes there).
/// Owner 2026-12-21: after the robot table moved it was left on the old side. The operator jogs the pen above the new
/// sheet at the controller, the agent reads where its tip is (read only, the arm does not move) and the app writes it.
class StartPointCard extends ConsumerStatefulWidget {
  /// The `robot_agent` folder holding `agent.json`.
  final String dir;
  final int robotId;
  const StartPointCard({super.key, required this.dir, required this.robotId});

  @override
  ConsumerState<StartPointCard> createState() => _StartPointCardState();
}

class _StartPointCardState extends ConsumerState<StartPointCard> {
  late List<double>? _now = readStartPoint(widget.dir);
  List<double>? _read;
  bool _busy = false;
  String? _error;
  String? _notice;

  static String _xyz(List<double> v) => v.map((x) => x.toStringAsFixed(2)).join(', ');

  Future<void> _readRobot(AgentLocalApi api, String mode) async {
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      final r = await api.penReading(mode);
      if (mounted) setState(() => _read = [r.tip.x, r.tip.y, r.tip.z]);
    } on AgentApiError catch (e) {
      if (mounted) setState(() => _error = '${e.code}: ${e.message}');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save() async {
    final t = ref.read(tProvider);
    final p = _read;
    if (p == null) return;
    if (!await confirmAction(context, t, t('dk.sp.ask', {'xyz': _xyz(p)}))) return;
    if (!mounted) return;
    try {
      writeStartPoint(widget.dir, p);
      setState(() {
        _now = readStartPoint(widget.dir);
        _read = null;
        _notice = t('dk.sp.saved');
      });
    } catch (e) {
      setState(() => _error = t('dk.sl.writeFailed', {'error': '$e'}));
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final api = ref.watch(agentLocalApiProvider);
    final info = ref.watch(agentControllerProvider.select((a) => a.info));
    final canRead = api != null && info != null && info.robotId == widget.robotId;
    final now = _now;
    final read = _read;
    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('dk.sp.title'), tag: now == null ? t('dk.sp.none') : _xyz(now)),
          Text(t('dk.sp.help'), style: const TextStyle(fontSize: 13, height: 1.4, color: AppColors.textSecondary)),
          if (read != null) ...[
            const SizedBox(height: 10),
            Text(t('dk.sp.read', {'xyz': _xyz(read)}), style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
          ],
          if (_error != null) ...[
            const SizedBox(height: 8),
            Text(_error!, style: const TextStyle(fontSize: 13, color: AppColors.error, height: 1.4)),
          ],
          if (_notice != null) ...[
            const SizedBox(height: 8),
            Text(_notice!, style: const TextStyle(fontSize: 13, color: AppColors.success, height: 1.4)),
          ],
          const SizedBox(height: 12),
          Wrap(spacing: 8, runSpacing: 8, children: [
            TechButton(
              t('dk.sp.readBtn'),
              small: true,
              style: CustomButtonStyle.outline,
              onPressed: !canRead || _busy ? null : () => _readRobot(api, readMode(info)),
            ),
            TechButton(t('dk.sp.saveBtn'), small: true, onPressed: read == null || _busy ? null : _save),
          ]),
        ],
      ),
    );
  }
}
