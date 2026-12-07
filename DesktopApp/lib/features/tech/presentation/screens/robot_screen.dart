import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/agent_process.dart';
import '../../data/providers.dart';
import '../../domain/paper_position.dart';
import '../../domain/robot.dart';
import '../../i18n/tech_strings.dart';
import '../widgets/job_widgets.dart';
import '../widgets/station_limits_card.dart';
import '../widgets/tech_shell.dart';
import '../widgets/tech_ui.dart';
import '../widgets/tool_setup_card.dart';
import '../widgets/writing_area_dialog.dart';

/// The technician's robots and the paper positions saved on them (migration 0036, owner request 2026-11-29: a menu of its
/// own; 0037: by paper size). [robotId] / [paperSize] come from the job's Calibrate step: that robot is shown and the measure
/// dialog opens for that size.
class RobotScreen extends ConsumerStatefulWidget {
  final int? robotId;
  final String? paperSize;
  const RobotScreen({super.key, this.robotId, this.paperSize});

  @override
  ConsumerState<RobotScreen> createState() => _RobotScreenState();
}

class _RobotScreenState extends ConsumerState<RobotScreen> {
  int? _picked;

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
          PaperPositionsCard(
            key: ValueKey(selected),
            robotId: selected!,
            openSize: selected == widget.robotId || widget.robotId == null ? widget.paperSize : null,
          ),
          // The hard limits live in agent.json of the computer wired to the robot: shown for that robot only.
          if (agentDir != null && selected == here) ...[
            const SizedBox(height: 16),
            ToolSetupCard(key: ValueKey('tcp$selected'), dir: agentDir, robotId: selected),
            const SizedBox(height: 16),
            StationLimitsCard(key: ValueKey('sl$selected'), dir: agentDir, robotId: selected),
          ],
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
        }),
      ],
      body: Align(
        alignment: Alignment.topLeft,
        child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 880), child: body),
      ),
    );
  }
}

/// Every paper size (A4, A5, A6), measured on [robotId] or not, with Measure / Measure again / Stop using.
class PaperPositionsCard extends ConsumerStatefulWidget {
  final int robotId;
  final String? openSize;
  const PaperPositionsCard({super.key, required this.robotId, this.openSize});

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

    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(
            data == null ? t('dk.pp.title') : '${t('dk.pp.title')} · ${data.robotCode}',
            tag: data == null ? null : '${data.sizes.where((p) => data.activeFor(p.size) != null).length}/${data.sizes.length}',
          ),
          Text(t('dk.pp.help'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.45)),
          const SizedBox(height: 12),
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

class _PaperRow extends ConsumerWidget {
  final PaperKind paper;
  final PaperPosition? position;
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
      this.entered = const []});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final pos = position;
    const num = mmText;
    final when = pos?.createdAt == null ? '' : jobStamp(t, pos!.createdAt!);
    final info = pos == null
        ? null
        : pos.measuredByName == null
            ? t('dk.pp.whenNoBy', {'when': when, 'n': pos.points.length})
            : t('dk.pp.when', {'when': when, 'who': pos.measuredByName, 'n': pos.points.length});

    final buttons = Wrap(spacing: 8, runSpacing: 8, children: [
      TechButton(pos == null ? t('dk.pp.add') : t('dk.pp.again'),
          small: true, style: pos == null ? CustomButtonStyle.primary : CustomButtonStyle.outline, onPressed: onMeasure),
      if (pos != null) TechButton(t('dk.pp.retire'), small: true, style: CustomButtonStyle.text, onPressed: () => onRetire(pos)),
    ]);

    final text = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 10,
          runSpacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(sheetName(t, paper.size), style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
            StatusPill(pos == null ? t('dk.pp.notMeasured') : t('dk.pp.measured'),
                pos == null ? AppColors.textSecondary : AppColors.success),
          ],
        ),
        const SizedBox(height: 4),
        Text(
            paper.custom && paper.standardSize != null
                ? '${t('dk.pp.size', {'w': num(paper.widthMm), 'h': num(paper.heightMm)})} · ${t('dk.pp.inSize', {'size': paper.standardSize})}'
                : t('dk.pp.size', {'w': num(paper.widthMm), 'h': num(paper.heightMm)}),
            style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
        const SizedBox(height: 2),
        Text(
          paper.papers.isEmpty ? t('dk.pp.noPaperOfSize') : t('dk.pp.usedBy', {'list': paper.papers.map(t.tn).join(', ')}),
          style: const TextStyle(fontSize: 13, color: AppColors.textSecondary),
        ),
        if (info != null) ...[
          const SizedBox(height: 2),
          Text(info, style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
        ],
        if (pos != null && !pos.hasMotion) ...[
          const SizedBox(height: 2),
          Text(t('dk.pp.noMotion'), style: const TextStyle(fontSize: 13, color: AppColors.warning)),
        ],
        if (pos?.note case final String note when note.isNotEmpty) ...[
          const SizedBox(height: 2),
          Text(t('dk.cal.savedNote', {'note': note}), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
        ],
        // 0040: what each paper of this sheet asks of the pen, and where to enter it
        for (final p in entered)
          Container(
            key: ValueKey('area-${p.id}'),
            margin: const EdgeInsets.only(top: 10),
            padding: const EdgeInsets.fromLTRB(12, 10, 8, 10),
            decoration: BoxDecoration(
              color: AppColors.surfaceVariant,
              borderRadius: BorderRadius.circular(TechRadius.control),
            ),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(t.tn(p.name), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                  for (final line in writingAreaLines(t, p.area, paper.heightMm))
                    Padding(
                      padding: const EdgeInsets.only(top: 2),
                      child: Text(line,
                          style: TextStyle(
                              fontSize: 12.5,
                              height: 1.4,
                              color: line == t('dk.pp.a.assumed') ? AppColors.warning : AppColors.textSecondary)),
                    ),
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
        builder: (context, c) => c.maxWidth < 520
            ? Column(crossAxisAlignment: CrossAxisAlignment.start, children: [text, const SizedBox(height: 10), buttons])
            : Row(crossAxisAlignment: CrossAxisAlignment.start, children: [Expanded(child: text), const SizedBox(width: 16), buttons]),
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
      final p = await api.penTip(mode);
      if (mounted) setState(() => _points[i] = p);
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

  Future<void> _save(Map<String, dynamic>? motion) async {
    final t = ref.read(tProvider);
    setState(() {
      _saving = true;
      _error = null;
    });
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
