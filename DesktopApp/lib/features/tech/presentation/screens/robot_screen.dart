import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/agent_process.dart';
import '../../data/providers.dart';
import '../../data/station_limits.dart';
import '../../data/tool_setup.dart';
import '../../domain/paper_position.dart';
import '../../domain/robot.dart';
import '../../i18n/tech_strings.dart';
import '../widgets/force_monitor_card.dart';
import '../widgets/block_paper_dialog.dart';
import '../widgets/job_widgets.dart';
import '../widgets/start_point_card.dart';
import '../widgets/station_limits_card.dart';
import '../widgets/tech_shell.dart';
import '../widgets/tech_ui.dart';
import '../widgets/tool_setup_card.dart';
import '../widgets/writing_area_dialog.dart';

/// The technician's robots and the paper positions saved on them (migration 0036, owner request 2026-11-29: a menu of its
/// own; 0037: by paper size). [robotId] / [paperSize] come from the job's Calibrate step: that robot is shown and the measure
/// dialog opens for that size.
///
/// Owner 2026-12-08: the page is three steps in working order (pen TCP, hard limits, paper positions), shown one at a time
/// under a strip that says where each one stands. The first two live in agent.json, so they are steps only for the robot of
/// THIS computer.
class RobotScreen extends ConsumerStatefulWidget {
  final int? robotId;
  final String? paperSize;
  const RobotScreen({super.key, this.robotId, this.paperSize});

  @override
  ConsumerState<RobotScreen> createState() => _RobotScreenState();
}

enum RobotStep { tcp, limits, papers }

class _RobotScreenState extends ConsumerState<RobotScreen> {
  int? _picked;
  RobotStep _step = RobotStep.papers;

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final mine = ref.watch(myRobotsProvider);
    final robots = mine.valueOrNull?.robots ?? const <RobotStatus>[];
    final here = ref.watch(agentControllerProvider.select((a) => a.info?.robotId));
    final agentDir = ref.watch(agentControllerProvider.select((a) => a.info?.dir));
    final ids = robots.map((r) => r.robotId).toList();
    int? pick(int? id) => id != null && ids.contains(id) ? id : null;
    final selected = pick(_picked) ?? pick(widget.robotId) ?? pick(here) ?? (ids.isEmpty ? null : ids.first);

    final Widget body;
    if (robots.isEmpty) {
      body = mine.isLoading || mine.hasError
          ? JobFeedback(loading: mine.isLoading, error: mine.error, retry: () => ref.invalidate(myRobotsProvider))
          : EmptyCard(title: t('dk.robot.none'), body: t('dk.robot.noneBody'));
    } else {
      // The hard limits and the TCP live in agent.json of the computer wired to the robot: steps for that robot only.
      final wired = agentDir != null && selected == here;
      final step = wired ? _step : RobotStep.papers;
      final tool = wired ? readToolSetup(agentDir) : null;
      final limits = wired ? readStationLimits(agentDir) : null;
      final papers = ref.watch(paperPositionsProvider(selected!)).valueOrNull;
      void saved() => setState(() {});                       // agent.json changed: read the step status again
      Widget pane(RobotStep s, Widget child) => Visibility(visible: step == s, maintainState: true, child: child);

      body = Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (robots.length > 1) ...[
            Wrap(spacing: 8, runSpacing: 8, children: [
              for (final r in robots)
                TechButton(
                  r.robotId == here ? '${r.robotCode} · ${t('dk.robot.thisMachine')}' : r.robotCode,
                  small: true,
                  style: r.robotId == selected ? CustomButtonStyle.primary : CustomButtonStyle.outline,
                  onPressed: () => setState(() => _picked = r.robotId),
                ),
            ]),
            const SizedBox(height: 16),
          ],
          RobotSteps(
            step: step,
            onPick: (s) => setState(() => _step = s),
            tcp: tool == null ? null : _tcpStatus(t, tool),
            limits: limits == null ? null : _limitsStatus(t, limits),
            papers: _papersStatus(t, papers, tool?.setAt),
          ),
          const SizedBox(height: 16),
          if (wired) ...[
            pane(RobotStep.tcp,
                ToolSetupCard(key: ValueKey('tcp$selected'), dir: agentDir, robotId: selected, onSaved: saved)),
            pane(RobotStep.limits,
                StationLimitsCard(key: ValueKey('sl$selected'), dir: agentDir, robotId: selected, onSaved: saved)),
          ],
          if (wired) ...[
            // the gripper's force sensor of THIS workstation: always in view, whatever setup step is open
            const ForceMonitorCard(),
            const SizedBox(height: 16),
          ],
          // owner 2026-12-21: the waiting point is set before the sheet is measured, so the sheet's safe box holds it
          if (wired) pane(RobotStep.papers, StartPointCard(key: ValueKey('sp$selected'), dir: agentDir, robotId: selected)),
          if (wired) const SizedBox(height: 16),
          pane(
            RobotStep.papers,
            PaperPositionsCard(
              key: ValueKey(selected),
              robotId: selected,
              openSize: selected == widget.robotId || widget.robotId == null ? widget.paperSize : null,
              tcpSetAt: tool?.setAt,
            ),
          ),
        ],
      );
    }
    return TechPage(
      title: t('dk.robot.title'),
      subtitle: t('dk.robot.subtitle'),
      actions: [
        TechButton(t('td.api.reload'), small: true, style: CustomButtonStyle.outline, onPressed: () {
          ref.invalidate(myRobotsProvider);
          if (selected != null) ref.invalidate(paperPositionsProvider(selected));
          setState(() {});
        }),
      ],
      body: Align(
        alignment: Alignment.topLeft,
        child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 880), child: body),
      ),
    );
  }

  static StepStatus _tcpStatus(T t, ToolSetup s) => s.toolId == null || s.tcpOffsetMm == null
      ? StepStatus(t('dk.robot.tcpUnset'), AppColors.warning)
      : StepStatus(t('dk.robot.tcpSet'), AppColors.success,
          hint: t('dk.robot.tcpHint', {'tool': s.toolId, 'len': s.tcpOffsetMm!.toStringAsFixed(2)}));

  static StepStatus _limitsStatus(T t, StationLimits s) => s.configured
      ? StepStatus(t('dk.sl.set'), AppColors.success,
          hint: t('dk.robot.limitsHint', {'floor': _short(s.zFloorMm!), 'press': _short(s.maxPressMm!)}))
      : StepStatus(t('dk.sl.unset'), AppColors.warning);

  /// Up to two decimals without trailing zeros: -0.85, 1.5, 2.
  static String _short(double v) => v.toStringAsFixed(2).replaceFirst(RegExp(r'\.?0+$'), '');

  static StepStatus? _papersStatus(T t, RobotPapers? data, DateTime? tcpSetAt) {
    if (data == null) return null;
    final measured = data.sizes.where((p) => data.activeFor(p.size) != null).length;
    final stale = data.sizes.where((p) => measuredWithOldTcp(data.activeFor(p.size), tcpSetAt)).length;
    final missing = data.sizes.length - measured;
    final hint = t('dk.robot.papersHint', {'n': measured, 'm': data.sizes.length});
    if (stale > 0) return StepStatus(t('dk.robot.papersStale', {'n': stale}), AppColors.warning, hint: hint);
    if (missing > 0) return StepStatus(t('dk.robot.papersMissing', {'n': missing}), AppColors.warning, hint: hint);
    return StepStatus(t('dk.robot.papersAll'), AppColors.success, hint: hint);
  }
}

/// A position in use that was touched before the pen TCP was last saved on this workstation (owner 2026-12-08 (A)).
bool measuredWithOldTcp(PaperPosition? p, DateTime? tcpSetAt) =>
    p != null && tcpSetAt != null && p.createdAt != null && p.createdAt!.isBefore(tcpSetAt);

/// Where one setup step stands: a coloured pill and a short line of numbers.
class StepStatus {
  final String label;
  final Color color;
  final String? hint;
  const StepStatus(this.label, this.color, {this.hint});
}

/// The three steps as one segmented strip, in the style of the job list filter: the chosen one is a white tile on the grey
/// track. [tcp] / [limits] null: this computer is not wired to the robot, so those steps are shown but cannot be opened.
class RobotSteps extends ConsumerWidget {
  final RobotStep step;
  final ValueChanged<RobotStep> onPick;
  final StepStatus? tcp;
  final StepStatus? limits;
  final StepStatus? papers;
  const RobotSteps({super.key, required this.step, required this.onPick, this.tcp, this.limits, this.papers});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    Widget tile(RobotStep s, String title, StepStatus? status, {required bool open}) {
      final on = s == step;
      final content = Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(title,
              style: TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w600,
                  color: open ? AppColors.textPrimary : AppColors.textSecondary)),
          const SizedBox(height: 4),
          Text(
            open ? (status?.hint ?? ' ') : t('dk.robot.otherMachine'),
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(fontSize: 12, height: 1.35, color: AppColors.textSecondary),
          ),
          if (open && status != null) ...[const SizedBox(height: 8), StatusPill(status.label, status.color)],
        ],
      );
      return Semantics(
        button: open,
        selected: on,
        enabled: open,
        child: MouseRegion(
          cursor: open ? SystemMouseCursors.click : SystemMouseCursors.basic,
          child: GestureDetector(
            key: ValueKey('step-${s.name}'),
            behavior: HitTestBehavior.opaque,
            onTap: open ? () => onPick(s) : null,
            child: AnimatedContainer(
              duration: AppTheme.motionFast,
              padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
              decoration: BoxDecoration(
                color: on ? AppColors.surface : Colors.transparent,
                borderRadius: BorderRadius.circular(6),
                border: on ? Border.all(color: AppColors.border) : null,
              ),
              child: content,
            ),
          ),
        ),
      );
    }

    final tiles = [
      tile(RobotStep.tcp, t('dk.robot.step.tcp'), tcp, open: tcp != null),
      tile(RobotStep.limits, t('dk.robot.step.limits'), limits, open: limits != null),
      tile(RobotStep.papers, t('dk.robot.step.papers'), papers, open: true),
    ];
    return Semantics(
      container: true,
      label: t('dk.robot.steps'),
      child: Container(
        padding: const EdgeInsets.all(4),
        decoration: BoxDecoration(color: AppColors.surfaceVariant, borderRadius: BorderRadius.circular(TechRadius.control)),
        child: LayoutBuilder(
          builder: (context, c) => c.maxWidth < 560
              ? Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: tiles)
              : IntrinsicHeight(
                  child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [for (final w in tiles) Expanded(child: w)]),
                ),
        ),
      ),
    );
  }
}

/// Every paper size (A4, A5, A6), measured on [robotId] or not, with Measure / Measure again / Stop using.
class PaperPositionsCard extends ConsumerStatefulWidget {
  final int robotId;
  final String? openSize;

  /// When the pen TCP was last saved on this workstation: positions touched before it are flagged (null: not this robot's
  /// computer, or never saved here).
  final DateTime? tcpSetAt;
  const PaperPositionsCard({super.key, required this.robotId, this.openSize, this.tcpSetAt});

  @override
  ConsumerState<PaperPositionsCard> createState() => _PaperPositionsCardState();
}

class _PaperPositionsCardState extends ConsumerState<PaperPositionsCard> {
  bool _opened = false;
  String? _notice;

  Future<void> _measure(RobotPapers data, PaperKind paper) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => MeasurePaperDialog(data: data, paper: paper),
    );
    if (saved == true && mounted) {
      ref.invalidate(paperPositionsProvider(widget.robotId));
      setState(() => _notice = ref.read(tProvider)('dk.pp.saved'));
    }
  }

  /// 2026-12-08: every size at once from the 3-socket CNC block.
  Future<void> _fromBlock(RobotPapers data) async {
    final n = await showDialog<int>(context: context, barrierDismissible: false, builder: (_) => BlockPaperDialog(data: data));
    if ((n ?? 0) > 0 && mounted) {
      ref.invalidate(paperPositionsProvider(widget.robotId));
      setState(() => _notice = ref.read(tProvider)('dk.blk.saved', {'n': n}));
    }
  }

  Future<void> _area(PaperKind sheet, PaperOnRobot paper) async {
    final saved = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (_) => WritingAreaDialog(paper: paper),
    );
    if (saved != null && mounted) {
      ref.invalidate(paperPositionsProvider(widget.robotId));
      final t = ref.read(tProvider);
      setState(() => _notice = saved == sheet.size ? t('dk.pp.a.saved') : t('dk.pp.a.savedNewSheet', {'size': sheetName(t, saved)}));
    }
  }

  Future<void> _retire(PaperKind paper, PaperPosition pos) async {
    final done = await showDialog<bool>(context: context, builder: (_) => RetirePositionDialog(paper: paper, position: pos));
    if (done == true && mounted) {
      ref.invalidate(paperPositionsProvider(widget.robotId));
      setState(() => _notice = ref.read(tProvider)('dk.pp.retired'));
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final q = ref.watch(paperPositionsProvider(widget.robotId));
    final data = q.valueOrNull;

    // Arrived from a job's Calibrate step: open the measure dialog for that size once.
    if (!_opened && data != null && widget.openSize != null) {
      _opened = true;
      final paper = data.sizes.where((p) => p.size == widget.openSize).firstOrNull;
      if (paper != null) WidgetsBinding.instance.addPostFrameCallback((_) => mounted ? _measure(data, paper) : null);
    }

    final head = Text(data == null ? t('dk.pp.title') : '${t('dk.pp.title')} · ${data.robotCode}',
        style: Theme.of(context).textTheme.headlineSmall);
    // 2026-12-08: the CNC block is optional, a quicker way to measure every size at once, so it is a secondary button
    final block = data == null
        ? null
        : Tooltip(
            message: t('dk.blk.optional'),
            child: TechButton(t('dk.blk.button'),
                small: true, icon: Icons.view_in_ar_outlined, style: CustomButtonStyle.outline, onPressed: () => _fromBlock(data)),
          );

    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          LayoutBuilder(
            builder: (context, c) => c.maxWidth < 520 || block == null
                ? Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    head,
                    if (block != null) ...[const SizedBox(height: 12), block],
                  ])
                : Row(children: [Expanded(child: head), const SizedBox(width: 16), block]),
          ),
          const SizedBox(height: 4),
          HelpToggle(t('dk.pp.help')),
          const SizedBox(height: 8),
          if (_notice != null)
            Semantics(
              liveRegion: true,
              child: Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Text(_notice!, style: const TextStyle(fontSize: 13, color: AppColors.success)),
              ),
            ),
          if (data == null)
            JobFeedback(loading: q.isLoading, error: q.error, retry: () => ref.invalidate(paperPositionsProvider(widget.robotId)))
          else
            for (final p in data.sizes)
              _PaperRow(
                paper: p,
                position: data.activeFor(p.size),
                oldTcp: measuredWithOldTcp(data.activeFor(p.size), widget.tcpSetAt),
                entered: data.papersOf(p.size),
                onMeasure: () => _measure(data, p),
                onRetire: (pos) => _retire(p, pos),
                onArea: (paper) => _area(p, paper),
              ),
        ],
      ),
    );
  }
}

/// A number of millimetres as the page shows it: `12`, `12.5`, `?` when unknown.
String mmText(double? v) => v == null ? '?' : (v == v.roundToDouble() ? v.toInt().toString() : v.toStringAsFixed(1));

/// "Size A5", or for a sheet of any size (0040, `112x165`) "Sheet 112 × 165 mm".
String sheetName(T t, String size) {
  final m = RegExp(r'^(\d+(?:\.5)?)x(\d+(?:\.5)?)$').firstMatch(size);
  return m == null ? t('dk.pp.sizeName', {'size': size}) : t('dk.pp.customName', {'w': m.group(1), 'h': m.group(2)});
}

/// The lines under a paper that say what its writing area is (0040).
List<String> writingAreaLines(T t, WritingArea a, double? sheetHeightMm) => [
      if (a.isEmpty) t('dk.pp.a.none'),
      if (a.hasMargins)
        t('dk.pp.a.margins', {
          'top': mmText(a.marginTopMm ?? 0),
          'bottom': mmText(a.marginBottomMm ?? 0),
          'left': mmText(a.marginLeftMm ?? 0),
          'right': mmText(a.marginRightMm ?? 0),
        }),
      if (a.ruled)
        t('dk.pp.a.lines', {
          'n': sheetHeightMm == null ? '?' : a.lineCount(sheetHeightMm),
          'p': mmText(a.linePitchMm),
          'f': mmText(a.firstLineMm),
        })
      else if (!a.isEmpty)
        t('dk.pp.a.plain'),
      if (a.anyAssumed) t('dk.pp.a.assumed'),
    ];

/// One sheet as a row: name and size on the left, where its position stands and its papers' writing areas in the middle, the
/// actions on the right. The button that needs doing (not measured, or measured with the old TCP) is the dark one.
class _PaperRow extends ConsumerWidget {
  final PaperKind paper;
  final PaperPosition? position;
  final bool oldTcp;
  final List<PaperOnRobot> entered;
  final VoidCallback onMeasure;
  final void Function(PaperPosition) onRetire;
  final void Function(PaperOnRobot) onArea;
  const _PaperRow(
      {required this.paper,
      required this.position,
      required this.onMeasure,
      required this.onRetire,
      required this.onArea,
      this.oldTcp = false,
      this.entered = const []});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final pos = position;
    const num = mmText;
    const small = TextStyle(fontSize: 13, height: 1.4, color: AppColors.textSecondary);
    final when = pos?.createdAt == null ? '' : jobStamp(t, pos!.createdAt!);
    final info = pos == null
        ? null
        : pos.measuredByName == null
            ? t('dk.pp.whenNoBy', {'when': when, 'n': pos.points.length})
            : t('dk.pp.when', {'when': when, 'who': pos.measuredByName, 'n': pos.points.length});
    final (pill, colour) = pos == null
        ? (t('dk.pp.notMeasured'), AppColors.textSecondary)
        : oldTcp
            ? (t('dk.pp.oldTcp'), AppColors.warning)
            : (t('dk.pp.measured'), AppColors.success);
    final todo = pos == null || oldTcp;

    final buttons = Row(mainAxisSize: MainAxisSize.min, children: [
      TechButton(pos == null ? t('dk.pp.add') : t('dk.pp.again'),
          small: true, style: todo ? CustomButtonStyle.primary : CustomButtonStyle.outline, onPressed: onMeasure),
      if (pos != null)
        PopupMenuButton<String>(
          tooltip: t('dk.pp.more'),
          icon: const Icon(Icons.more_horiz_rounded, color: AppColors.textSecondary),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(TechRadius.control)),
          color: AppColors.surface,
          onSelected: (_) => onRetire(pos),
          itemBuilder: (_) => [PopupMenuItem(value: 'retire', child: Text(t('dk.pp.retire')))],
        ),
    ]);

    final name = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(sheetName(t, paper.size), style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
        const SizedBox(height: 2),
        Text(
            paper.custom && paper.standardSize != null
                ? '${t('dk.pp.size', {'w': num(paper.widthMm), 'h': num(paper.heightMm)})} · ${t('dk.pp.inSize', {'size': paper.standardSize})}'
                : t('dk.pp.size', {'w': num(paper.widthMm), 'h': num(paper.heightMm)}),
            style: small),
      ],
    );

    final details = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(spacing: 10, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
          StatusPill(pill, colour),
          if (info != null) Text(info, style: small),
        ]),
        const SizedBox(height: 4),
        Text(paper.papers.isEmpty ? t('dk.pp.noPaperOfSize') : t('dk.pp.usedBy', {'list': paper.papers.map(t.tn).join(', ')}),
            style: small),
        if (pos != null && !pos.hasMotion)
          Text(t('dk.pp.noMotion'), style: const TextStyle(fontSize: 13, height: 1.4, color: AppColors.warning)),
        if (pos?.note case final String note when note.isNotEmpty) Text(t('dk.cal.savedNote', {'note': note}), style: small),
        // 0040: what each paper of this sheet asks of the pen, with the link to enter it
        for (final p in entered)
          Padding(
            key: ValueKey('area-${p.id}'),
            padding: const EdgeInsets.only(top: 6),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(t.tn(p.name), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, height: 1.4)),
                  for (final line in writingAreaLines(t, p.area, paper.heightMm))
                    Text(line,
                        style: TextStyle(
                            fontSize: 12.5,
                            height: 1.4,
                            color: line == t('dk.pp.a.assumed') ? AppColors.warning : AppColors.textSecondary)),
                ]),
              ),
              const SizedBox(width: 8),
              TechButton(t('dk.pp.a.button'), small: true, style: CustomButtonStyle.text, onPressed: () => onArea(p)),
            ]),
          ),
      ],
    );

    return Container(
      padding: const EdgeInsets.symmetric(vertical: 14),
      decoration: const BoxDecoration(border: Border(top: BorderSide(color: AppColors.divider))),
      child: LayoutBuilder(
        builder: (context, c) => c.maxWidth < 560
            ? Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                name,
                const SizedBox(height: 8),
                details,
                const SizedBox(height: 10),
                buttons,
              ])
            : Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                SizedBox(width: 130, child: name),
                const SizedBox(width: 16),
                Expanded(child: details),
                const SizedBox(width: 16),
                buttons,
              ]),
      ),
    );
  }
}

/// The agent mode the pen tip is read in: REAL when this workstation allows it, otherwise what it has.
String readMode(AgentInfo info) => info.modes.contains('real') ? 'real' : (info.modes.isNotEmpty ? info.modes.first : 'sim');

/// The motion block of this workstation's `calibration.json`, or null when it has none (or it is not filled in).
Map<String, dynamic>? workstationMotion(AgentInfo? info) {
  if (info == null) return null;
  final f = File('${info.dir}${Platform.pathSeparator}calibration.json');
  try {
    return f.existsSync() ? readMotionBlock(f.readAsStringSync()) : null;
  } on FileSystemException {
    return null;
  }
}

/// `start_point_mm` of this workstation's `agent.json` (the fixed point the pen waits at), or null when it has none.
List<double>? workstationStartPoint(AgentInfo? info) {
  if (info == null) return null;
  try {
    final f = File('${info.dir}${Platform.pathSeparator}agent.json');
    if (!f.existsSync()) return null;
    final text = f.readAsStringSync();
    final j = jsonDecode(text.startsWith('﻿') ? text.substring(1) : text);
    final v = j is Map<String, dynamic> ? j['start_point_mm'] : null;
    return v is List && v.length == 3 && v.every((e) => e is num) ? [for (final e in v) (e as num).toDouble()] : null;
  } on Object {
    return null;
  }
}

/// Reads the four corners P0 to P3 from the robot through the agent on this computer (read only, the arm does not move),
/// checks them against the sheet size and saves them with the workstation's motion settings.
///
/// 0041: opened from a job's calibration step with [saveForJob], the corners are sent with the job's calibration instead
/// (`save_position: true`): the job is calibrated on the fitted sheet and the corners become the robot's position for it.
class MeasurePaperDialog extends ConsumerStatefulWidget {
  final RobotPapers data;
  final PaperKind paper;
  final Future<void> Function(List<Mm3> corners, Map<String, dynamic>? motion)? saveForJob;
  const MeasurePaperDialog({super.key, required this.data, required this.paper, this.saveForJob});

  @override
  ConsumerState<MeasurePaperDialog> createState() => MeasurePaperDialogState();
}

class MeasurePaperDialogState extends ConsumerState<MeasurePaperDialog> {
  final List<Mm3?> _points = [null, null, null, null];
  // 2026-12-08: how far the pen was turned from the writing direction at each read (null = the robot did not say)
  final List<double?> _off = [null, null, null, null];
  double _offLimit = 3;
  final _note = TextEditingController();
  int? _reading;
  bool _saving = false;
  String? _error;
  // 0038: the fitted sheet for the four corners read (null while checking, before all four, or on an older server)
  SheetCheck? _check;
  bool _checking = false;
  bool _checkUnavailable = false;
  int _checkRun = 0;
  late final Map<String, dynamic>? _fileMotion = workstationMotion(ref.read(agentControllerProvider).info);

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _read(int i, AgentLocalApi api, String mode) async {
    setState(() {
      _reading = i;
      _error = null;
      _check = null;
      _checkRun++;                                         // an answer for the old corners no longer counts
    });
    try {
      final r = await api.penReading(mode);
      if (mounted) {
        setState(() {
          _points[i] = r.tip;
          _off[i] = r.offDeg;
          _offLimit = r.limitDeg ?? _offLimit;
        });
      }
    } on AgentApiError catch (e) {
      if (mounted) setState(() => _error = '${e.code}: ${e.message}');
    } finally {
      if (mounted) setState(() => _reading = null);
    }
    if (mounted && _points.every((p) => p != null)) await _runCheck();
  }

  /// Fits the sheet to the four corners on the server and shows how far each one is off (nothing is saved).
  Future<void> _runCheck() async {
    final run = ++_checkRun;
    final t = ref.read(tProvider);
    setState(() => _checking = true);
    try {
      final c = await ref.read(techApiProvider).checkPaperPosition(widget.data.robotId,
          paperSize: widget.paper.size, points: [for (final p in _points) p!]);
      if (!mounted || run != _checkRun) return;
      setState(() {
        _check = c;
        _checkUnavailable = c == null;
      });
    } catch (e) {
      if (mounted && run == _checkRun) setState(() => _error = techErrorText(t, e));
    } finally {
      if (mounted && run == _checkRun) setState(() => _checking = false);
    }
  }

  Future<void> _save(Map<String, dynamic>? fileMotion) async {
    final t = ref.read(tProvider);
    setState(() {
      _saving = true;
      _error = null;
    });
    // owner 2026-12-10: the safe box (x, y) follows the fitted sheet instead of the fixed box of calibration.json
    final fitted = _check?.fitted;
    final motion = motionForSheet(fileMotion, fitted != null && fitted.length >= 4 ? fitted : [for (final p in _points) p!],
        startPoint: workstationStartPoint(ref.read(agentControllerProvider).info));
    try {
      if (widget.saveForJob case final forJob?) {
        await forJob([for (final p in _points) p!], motion);
        if (mounted) Navigator.of(context).pop(true);
        return;
      }
      await ref.read(techApiProvider).savePaperPosition(
            widget.data.robotId,
            paperSize: widget.paper.size,
            points: [for (final p in _points) p!],
            frameTransform: motion,
            note: _note.text.trim().isEmpty ? null : _note.text.trim(),
          );
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = techErrorText(t, e);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final agent = ref.watch(agentControllerProvider);
    final api = ref.watch(agentLocalApiProvider);
    final info = agent.info;
    final canRead = api != null && info != null && info.robotId == widget.data.robotId;
    final mode = info == null ? 'sim' : readMode(info);
    final motion = _fileMotion ?? widget.data.anyMotion;
    final span = sheetSpan(_points, widget.paper, widget.data.toleranceMm);
    final replaces = widget.data.activeFor(widget.paper.size) != null;
    final forJob = widget.saveForJob != null;
    final fitOk = _check?.ok ?? _checkUnavailable;              // an older server: saved as measured, as before 0038
    final ready = _points.every((p) => p != null) && !_saving && _reading == null && !_checking && fitOk;
    String mm(double v) => v.toStringAsFixed(1);
    const small = TextStyle(fontSize: 13, height: 1.45, color: AppColors.textSecondary);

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
              Text(t('dk.pp.m.title', {'paper': widget.paper.size}), style: Theme.of(context).textTheme.headlineMedium),
              const SizedBox(height: 8),
              Text(t(forJob ? 'dk.cal.c.body' : 'dk.pp.m.body'), style: small),
              const SizedBox(height: 8),
              if (canRead)
                Text(t('dk.pp.m.mode', {'mode': mode.toUpperCase()}), style: small)
              else
                Text(t('dk.pp.m.noAgent'), style: const TextStyle(fontSize: 13, height: 1.45, color: AppColors.warning)),
              const SizedBox(height: 12),
              for (var i = 0; i < 4; i++)
                Container(
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  decoration: const BoxDecoration(border: Border(top: BorderSide(color: AppColors.divider))),
                  child: Row(
                    children: [
                      SizedBox(width: 36, child: MonoText('P$i', size: 15)),
                      // Corner and value stacked: on a phone the row has no room for both beside the button.
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(t('dk.pp.m.corner.${paperCorners[i]}'), style: const TextStyle(fontSize: 14, height: 1.4)),
                            if (_points[i] == null)
                              Text(t('dk.pp.m.empty'), style: small)
                            else
                              MonoText('${mm(_points[i]!.x)}, ${mm(_points[i]!.y)}, ${mm(_points[i]!.z)}', size: 13),
                            if (_points[i] != null && _off[i] != null && _off[i]! > _offLimit)
                              Text(
                                t('dk.pp.m.tilt', {'d': _off[i]!.toStringAsFixed(1), 'limit': _offLimit.toStringAsFixed(0)}),
                                style: const TextStyle(fontSize: 13, height: 1.4, color: AppColors.warning),
                              ),
                            if (_check != null && i < _check!.corners.length)
                              Text(
                                _check!.suspect == 'P$i'
                                    ? t('dk.pp.m.devSuspect', {'d': _check!.corners[i].deviationMm.toStringAsFixed(1)})
                                    : t('dk.pp.m.dev', {'d': _check!.corners[i].deviationMm.toStringAsFixed(1)}),
                                style: TextStyle(
                                  fontSize: 13,
                                  height: 1.4,
                                  color: _check!.suspect == 'P$i'
                                      ? AppColors.error
                                      : (_check!.corners[i].ok ? AppColors.success : AppColors.warning),
                                ),
                              ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 8),
                      TechButton(
                        _reading == i ? t('td.flow.working') : (_points[i] == null ? t('dk.pp.m.read', {'n': i}) : t('dk.pp.m.readAgain')),
                        small: true,
                        style: _points[i] == null || _check?.suspect == 'P$i' ? CustomButtonStyle.primary : CustomButtonStyle.outline,
                        onPressed: !canRead || _reading != null || _saving ? null : () => _read(i, api, mode),
                      ),
                    ],
                  ),
                ),
              if (span != null) ...[
                const SizedBox(height: 6),
                Text(
                  '${t('dk.pp.m.span', {
                        'across': mm(span.across),
                        'w': widget.paper.widthMm ?? '?',
                        'down': mm(span.down),
                        'h': widget.paper.heightMm ?? '?',
                      })}\n${span.fits ? t('dk.pp.m.fits') : t('dk.pp.m.noFit', {'tol': widget.data.toleranceMm.toStringAsFixed(0)})}',
                  style: TextStyle(fontSize: 13, height: 1.45, color: span.fits ? AppColors.success : AppColors.error),
                ),
              ],
              if (_off.any((d) => d != null && d > _offLimit)) ...[
                const SizedBox(height: 6),
                Semantics(
                  liveRegion: true,
                  child: Text(t('dk.pp.m.tiltHelp'), style: const TextStyle(fontSize: 13, height: 1.45, color: AppColors.warning)),
                ),
              ],
              if (_checking) ...[const SizedBox(height: 6), Text(t('dk.pp.m.checking'), style: small)],
              if (_check != null) ...[
                const SizedBox(height: 6),
                Semantics(
                  liveRegion: true,
                  child: Text(
                    _check!.ok
                        ? t('dk.pp.m.fitOk', {
                            'max': _check!.maxDeviationMm.toStringAsFixed(1),
                            'limit': _check!.limitMm.toStringAsFixed(0),
                          })
                        : t('dk.pp.m.fitOff', {'limit': _check!.limitMm.toStringAsFixed(0), 'corner': _check!.suspect ?? '?'}),
                    style: TextStyle(fontSize: 13, height: 1.45, color: _check!.ok ? AppColors.success : AppColors.error),
                  ),
                ),
              ],
              if (_checkUnavailable) ...[const SizedBox(height: 6), Text(t('dk.pp.m.fitOld'), style: small)],
              const SizedBox(height: 12),
              Text(
                _fileMotion != null ? t('dk.pp.m.motionFile') : (motion != null ? t('dk.pp.m.motionSaved') : t('dk.pp.m.motionNone')),
                style: TextStyle(fontSize: 13, height: 1.45, color: motion != null ? AppColors.textSecondary : AppColors.warning),
              ),
              const SizedBox(height: 12),
              if (!forJob)
                CustomTextField(label: t('dk.pp.m.note'), hint: t('dk.pp.m.noteHint'), controller: _note, maxLength: 500, enabled: !_saving),
              if (replaces) ...[
                const SizedBox(height: 4),
                Text(t('dk.pp.m.replace'), style: const TextStyle(fontSize: 13, height: 1.45, color: AppColors.warning)),
              ],
              if (_error != null) ...[
                const SizedBox(height: 8),
                Semantics(liveRegion: true, child: Text(_error!, style: const TextStyle(fontSize: 13, height: 1.45, color: AppColors.error))),
              ],
              const SizedBox(height: 20),
              Wrap(
                spacing: 12,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  TechButton(_saving ? t('td.flow.working') : t(forJob ? 'dk.cal.c.save' : 'dk.pp.m.save'), onPressed: ready ? () => _save(motion) : null),
                  TechButton(t('dk.confirm.cancel'),
                      style: CustomButtonStyle.text, small: true, onPressed: _saving ? null : () => Navigator.of(context).pop(false)),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Takes a saved position out of use, with the reason the backend asks for (at least 5 characters).
class RetirePositionDialog extends ConsumerStatefulWidget {
  final PaperKind paper;
  final PaperPosition position;
  const RetirePositionDialog({super.key, required this.paper, required this.position});

  @override
  ConsumerState<RetirePositionDialog> createState() => _RetirePositionDialogState();
}

class _RetirePositionDialogState extends ConsumerState<RetirePositionDialog> {
  final _reason = TextEditingController();
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final t = ref.read(tProvider);
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await ref.read(techApiProvider).retirePaperPosition(widget.position.id, _reason.text);
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = techErrorText(t, e);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final ok = _reason.text.trim().length >= 5 && !_saving;
    return Dialog(
      insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
      backgroundColor: AppColors.surface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(TechRadius.card)),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 460),
        child: Padding(
          padding: const EdgeInsets.all(28),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(t('dk.pp.r.title'), style: Theme.of(context).textTheme.headlineMedium),
              const SizedBox(height: 8),
              Text(t('dk.pp.r.body', {'paper': widget.paper.size}),
                  style: const TextStyle(fontSize: 14, height: 1.5, color: AppColors.textSecondary)),
              const SizedBox(height: 16),
              CustomTextField(
                label: t('dk.pp.r.reason'),
                controller: _reason,
                autofocus: true,
                enabled: !_saving,
                maxLength: 500,
                onChanged: (_) => setState(() {}),
              ),
              if (_error != null) ...[
                const SizedBox(height: 8),
                Text(_error!, style: const TextStyle(fontSize: 13, color: AppColors.error)),
              ],
              const SizedBox(height: 20),
              Row(children: [
                TechButton(t('dk.pp.retire'), onPressed: ok ? _send : null),
                const SizedBox(width: 12),
                TechButton(t('dk.confirm.cancel'),
                    style: CustomButtonStyle.text, small: true, onPressed: _saving ? null : () => Navigator.of(context).pop(false)),
              ]),
            ],
          ),
        ),
      ),
    );
  }
}
