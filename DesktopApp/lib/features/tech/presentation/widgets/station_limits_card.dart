import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/agent_process.dart';
import '../../data/providers.dart';
import '../../data/station_limits.dart';
import '../../domain/paper_position.dart';
import '../../i18n/tech_strings.dart';
import '../screens/robot_screen.dart' show readMode, workstationMotion;
import 'job_flow.dart';
import 'tech_ui.dart';

/// How the floor sits against the lowest point a plan can reach (lowest paper corner minus the press).
enum FloorFit { ok, tight, high }

/// Display only, never stored or sent to the agent (2026-12-07): below this gap between the floor and "lowest corner - press", a
/// sheet whose corners are measured again a few tenths lower is refused (BELOW_Z_FLOOR), so the card says the floor is tight.
const floorTightGapMm = 0.5;

/// The lowest point a plan can reach: a plan goes down to the paper MINUS the spring press (up to max_press_mm).
double lowestPlanZ(double lowestCornerZ, double? maxPressMm) =>
    lowestCornerZ - (maxPressMm != null && maxPressMm > 0 ? maxPressMm : 0);

FloorFit floorFit(double floor, double lowestPlan) {
  if (floor > lowestPlan) return FloorFit.high;
  return lowestPlan - floor < floorTightGapMm ? FloorFit.tight : FloorFit.ok;
}

/// `station_limits` of this workstation's `agent.json` (owner 2026-11-29): the two hard limits the agent needs before any REAL
/// move down to the paper. Shown on the Robot page for the robot of THIS computer only; the numbers never leave it.
class StationLimitsCard extends ConsumerStatefulWidget {
  /// The `robot_agent` folder holding `agent.json`.
  final String dir;
  final int robotId;

  /// Told after agent.json was written, so the Robot page can update its step status.
  final VoidCallback? onSaved;
  const StationLimitsCard({super.key, required this.dir, required this.robotId, this.onSaved});

  @override
  ConsumerState<StationLimitsCard> createState() => _StationLimitsCardState();
}

class _StationLimitsCardState extends ConsumerState<StationLimitsCard> {
  late StationLimits _now = readStationLimits(widget.dir);
  late final _floor = TextEditingController(text: _text(_now.zFloorMm));
  late final _press = TextEditingController(text: _text(_now.maxPressMm));
  bool _reading = false;
  bool _saving = false;
  String? _error;
  String? _notice;

  static String _text(double? v) => v == null ? '' : v.toString();

  /// "6,08" or "6.08"; null when not a number.
  static double? _parse(String s) {
    final v = double.tryParse(s.trim().replaceAll(',', '.'));
    return v != null && v.isFinite ? v : null;
  }

  @override
  void dispose() {
    _floor.dispose();
    _press.dispose();
    super.dispose();
  }

  Future<void> _readTip(AgentLocalApi api, String mode) async {
    setState(() {
      _reading = true;
      _error = null;
    });
    try {
      final p = await api.penTip(mode);                      // read only: the arm does not move
      if (mounted) setState(() => _floor.text = p.z.toStringAsFixed(2));
    } on AgentApiError catch (e) {
      if (mounted) setState(() => _error = '${e.code}: ${e.message}');
    } finally {
      if (mounted) setState(() => _reading = false);
    }
  }

  Future<void> _save(double floor, double press) async {
    final t = ref.read(tProvider);
    if (!await confirmAction(context, t, t('dk.sl.ask', {'floor': floor, 'press': press}))) return;
    if (!mounted) return;
    setState(() {
      _saving = true;
      _error = null;
      _notice = null;
    });
    try {
      writeStationLimits(widget.dir, zFloorMm: floor, maxPressMm: press);
      final running = ref.read(agentControllerProvider).phase == AgentPhase.running;
      setState(() {
        _now = readStationLimits(widget.dir);
        _notice = running ? '${t('dk.sl.saved')} ${t('dk.sl.restart')}' : t('dk.sl.saved');
      });
      widget.onSaved?.call();
    } catch (e) {
      setState(() => _error = t('dk.sl.writeFailed', {'error': '$e'}));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final api = ref.watch(agentLocalApiProvider);
    final info = ref.watch(agentControllerProvider.select((a) => a.info));
    final papers = ref.watch(paperPositionsProvider(widget.robotId)).valueOrNull;
    final motion = workstationMotion(info)?['motion'];
    final travel = motion is Map ? (motion['max_spring_travel_mm'] as num?)?.toDouble() : null;

    // The lowest paper corner measured on this robot: the floor must sit under it minus the press (BELOW_Z_FLOOR otherwise).
    ({double z, String size})? lowest;
    for (final s in papers?.sizes ?? const <PaperKind>[]) {
      final pos = papers!.activeFor(s.size);
      for (final p in pos?.points ?? const <Mm3>[]) {
        if (lowest == null || p.z < lowest.z) lowest = (z: p.z, size: s.size);
      }
    }

    final floor = _parse(_floor.text), press = _parse(_press.text);
    final floorBad = _floor.text.trim().isNotEmpty && floor == null;
    final pressBad = _press.text.trim().isNotEmpty && (press == null || press <= 0);
    final lowestPlan = lowest == null ? null : lowestPlanZ(lowest.z, press);
    final fit = floor == null || lowestPlan == null ? null : floorFit(floor, lowestPlan);
    final floorHigh = fit == FloorFit.high, floorTight = fit == FloorFit.tight;
    final pressHigh = press != null && travel != null && press >= travel;
    final changed = floor != _now.zFloorMm || press != _now.maxPressMm;
    final canSave = floor != null && press != null && press > 0 && changed && !_saving && !_reading;
    final canRead = api != null && info != null && info.robotId == widget.robotId;

    const hint = TextStyle(fontSize: 13, height: 1.45, color: AppColors.textSecondary);
    const warn = TextStyle(fontSize: 13, height: 1.45, color: AppColors.warning);
    final numbers = [FilteringTextInputFormatter.allow(RegExp(r'[-0-9.,]'))];
    String mm(double v) => v.toStringAsFixed(2);

    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(child: Text(t('dk.sl.title'), style: Theme.of(context).textTheme.headlineSmall)),
              StatusPill(t(_now.configured ? 'dk.sl.set' : 'dk.sl.unset'), _now.configured ? AppColors.success : AppColors.warning),
            ],
          ),
          const SizedBox(height: 12),
          HelpToggle(t('dk.sl.help'), style: hint),
          if (!_now.configured) ...[const SizedBox(height: 6), Text(t('dk.sl.blocked'), style: warn)],
          const SizedBox(height: 16),

          // z_floor_mm
          Label(t('dk.sl.floor')),
          const SizedBox(height: 4),
          Text(t('dk.sl.floorHelp'), style: hint),
          if (lowest != null) ...[
            const SizedBox(height: 4),
            Text(t('dk.sl.lowestPaper', {'z': mm(lowest.z), 'size': lowest.size}), style: hint),
            if (lowestPlan != null && lowestPlan != lowest.z)
              Text(t('dk.sl.lowestPlan', {'z': mm(lowestPlan), 'press': mm(lowest.z - lowestPlan)}), style: hint),
          ],
          const SizedBox(height: 8),
          Wrap(
            spacing: 12,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              SizedBox(
                width: 200,
                child: CustomTextField(
                  hint: 'mm',
                  controller: _floor,
                  enabled: !_saving,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
                  inputFormatters: numbers,
                  errorText: floorBad ? t('dk.sl.notNumber') : null,
                  onChanged: (_) => setState(() {}),
                ),
              ),
              TechButton(
                _reading ? t('td.flow.working') : t('dk.sl.readTip'),
                small: true,
                style: CustomButtonStyle.outline,
                onPressed: canRead && !_reading && !_saving ? () => _readTip(api, readMode(info)) : null,
              ),
            ],
          ),
          if (!canRead) ...[const SizedBox(height: 4), Text(t('dk.sl.noAgent'), style: hint)],
          if (floorHigh) ...[
            const SizedBox(height: 4),
            Text(t('dk.sl.floorHigh', {'z': mm(lowestPlan!), 'size': lowest!.size}), style: warn),
          ],
          if (floorTight) ...[
            const SizedBox(height: 4),
            Text(t('dk.sl.floorTight', {'gap': mm(lowestPlan! - floor!), 'z': mm(lowestPlan)}), style: warn),
          ],
          const SizedBox(height: 16),

          // max_press_mm
          Label(t('dk.sl.press')),
          const SizedBox(height: 4),
          Text(t('dk.sl.pressHelp'), style: hint),
          if (travel != null) ...[const SizedBox(height: 4), Text(t('dk.sl.travel', {'travel': travel}), style: hint)],
          const SizedBox(height: 8),
          SizedBox(
            width: 200,
            child: CustomTextField(
              hint: 'mm',
              controller: _press,
              enabled: !_saving,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              inputFormatters: numbers,
              errorText: pressBad ? t('dk.sl.notPositive') : null,
              onChanged: (_) => setState(() {}),
            ),
          ),
          if (pressHigh) ...[const SizedBox(height: 4), Text(t('dk.sl.pressHigh', {'travel': travel}), style: warn)],

          if (_error != null) ...[
            const SizedBox(height: 12),
            Semantics(liveRegion: true, child: Text(_error!, style: const TextStyle(fontSize: 13, height: 1.45, color: AppColors.error))),
          ],
          if (_notice != null) ...[
            const SizedBox(height: 12),
            Semantics(liveRegion: true, child: Text(_notice!, style: const TextStyle(fontSize: 13, height: 1.45, color: AppColors.success))),
          ],
          const SizedBox(height: 16),
          Align(
            alignment: Alignment.centerLeft,
            child: TechButton(
              _saving ? t('td.flow.working') : t('dk.sl.save'),
              onPressed: canSave ? () => _save(floor, press) : null,
            ),
          ),
          const SizedBox(height: 6),
          Text(t('dk.sl.afterSave'), style: hint),
        ],
      ),
    );
  }
}
