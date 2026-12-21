import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/agent_process.dart';
import '../../data/providers.dart';
import '../../domain/calibration.dart';
import '../../domain/job.dart';
import '../../domain/paper_position.dart';
import '../../domain/robot.dart';
import '../../i18n/tech_strings.dart';
import '../screens/robot_screen.dart';
import 'job_flow.dart';
import 'job_widgets.dart';
import 'my_robots.dart';
import 'tech_ui.dart';

// ─── Steps ───────────────────────────────────────────────────────────

/// One step of a job's workflow (`BE/docs/FE_TECH_WORKSPACE_HANDOFF.md` 2.4). [why] is the translation key of what holds it.
class JobStep {
  final String key;
  final bool done;
  final String? why;

  /// No API on purpose (allowing the real arm): never ticked, shown with the workstation command.
  final bool manual;
  const JobStep(this.key, {this.done = false, this.why, this.manual = false});
}

const _afterPrepare = [JobStatus.preparing, JobStatus.writing, JobStatus.paused, JobStatus.written, JobStatus.photoUploaded, JobStatus.done];
const _afterStart = [JobStatus.writing, JobStatus.paused, JobStatus.written, JobStatus.photoUploaded, JobStatus.done];
const _afterFinish = [JobStatus.written, JobStatus.photoUploaded, JobStatus.done];

/// The steps of a job, in order, with what is done and why the next ones wait. A LOAD, PREFLIGHT or DRY_RUN counts only
/// when it finished after the current calibration, since a new calibration asks for them again.
/// Owner 2026-12-21, fewer steps for the technician: no Prepare (materials are managed by people; the job moves to
/// PREPARING by itself, [prepareJob]); the package is downloaded and verified by itself when the job opens; LOAD, the
/// check (PREFLIGHT) and the simulation result are one step (one button, the result recorded by itself).
/// [soleRobot]: the technician's one robot in service when the job has none yet (owner 2026-11-30): it is attached when the
/// job is prepared, so the robot step needs no click of its own. With two or more robots the technician still picks.
List<JobStep> jobSteps(TechJobDetail d, {required bool verified, List<RobotCommand> commands = const [], RobotStatus? soleRobot}) {
  final j = d.job;
  final s = j.status;
  final cal = d.calibration;
  final calibrated = cal?.isValid ?? false;
  bool ran(CommandKind k) => commands.any((c) =>
      c.jobId == j.id && c.kind == k && c.status == CommandStatus.done && (cal == null || !c.createdAt.isBefore(cal.createdAt)));
  final prepared = _afterPrepare.contains(s);
  final started = _afterStart.contains(s);
  final finished = _afterFinish.contains(s);
  final loaded = started || ran(CommandKind.load);
  final checked = started || (loaded && ran(CommandKind.preflight) && j.simulationPassed == true);
  return [
    JobStep('robot', done: j.robotId != null || soleRobot != null),
    JobStep('calibrate',
        done: started || calibrated,
        why: prepared
            ? null
            : j.downloadedAt == null || !verified
                ? 'tw.why.download'
                : j.robotId == null && soleRobot == null
                    ? 'tw.why.robot'
                    : null),
    JobStep('load', done: checked, why: calibrated ? null : 'tw.why.calibrate'),
    JobStep('real', manual: true, why: loaded ? null : 'tw.why.load'),
    JobStep('dryRun', done: started || ran(CommandKind.dryRun), why: checked ? null : 'tw.why.load'),
    JobStep('write', done: started, why: checked ? null : 'tw.why.load'),
    JobStep('finish', done: finished, why: s == JobStatus.writing || finished ? null : 'tw.why.finish'),
    JobStep('photos', done: s == JobStatus.photoUploaded || s == JobStatus.done, why: finished ? null : 'tw.why.photos'),
  ];
}

/// Steps done on the robot control page: robot control opens when one of them is the job's current step.
const robotSteps = {'load', 'real', 'dryRun', 'write'};

/// The workstation command that allows the real arm for this job: shown where the app does not run that robot's agent.
/// On the workstation itself the REAL step is a button on the robot control page, after LOAD (`RealSwitch`, the agent's
/// local API; still no backend API).
String realEnableCommand(int jobId) => 'real-enable --config agent.json --job $jobId --minutes $realMinutes';

/// Vertical list of the job's steps: ✓ for done, the current step in ink, a lock and the reason for one that waits.
class JobStepList extends ConsumerWidget {
  final TechJobDetail detail;
  final bool verified;
  const JobStepList({super.key, required this.detail, required this.verified});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final commands = ref.watch(jobCommandsProvider(detail.job.id)).valueOrNull ?? const <RobotCommand>[];
    final steps = jobSteps(detail, verified: verified, commands: commands);
    final current = steps.indexWhere((s) => !s.done && !s.manual && s.why == null);
    final live = !const [JobStatus.cancelled, JobStatus.failed, JobStatus.rewriteRequired].contains(detail.job.status);

    Widget rows(int from, int to) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (var i = from; i < to; i++)
              _StepRow(n: i + 1, step: steps[i], current: live && i == current, last: i == to - 1, jobId: detail.job.id,
                  robotId: detail.job.robotId),
          ],
        );
    final half = (steps.length / 2).ceil();

    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('tw.steps')),
          // Two columns where the window is wide, so all the steps stay in view above the forms.
          LayoutBuilder(builder: (context, c) {
            if (c.maxWidth < 860) return rows(0, steps.length);
            return Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [Expanded(child: rows(0, half)), const SizedBox(width: 32), Expanded(child: rows(half, steps.length))],
            );
          }),
        ],
      ),
    );
  }
}

class _StepRow extends ConsumerWidget {
  final int n;
  final JobStep step;
  final bool current;
  final bool last;
  final int jobId;
  final int? robotId;
  const _StepRow({required this.n, required this.step, required this.current, required this.last, required this.jobId, this.robotId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final s = step;
    final locked = !s.done && s.why != null;
    final Widget mark = s.done
        ? Container(
            width: 26,
            height: 26,
            decoration: const BoxDecoration(color: AppColors.success, shape: BoxShape.circle),
            child: const Icon(Icons.check_rounded, size: 16, color: AppColors.onInk),
          )
        : Container(
            width: 26,
            height: 26,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: current ? AppColors.ink : AppColors.surfaceVariant,
              shape: BoxShape.circle,
            ),
            child: locked
                ? const Icon(Icons.lock_outline_rounded, size: 13, color: AppColors.textSecondary)
                : MonoText('$n', size: 12, color: current ? AppColors.onInk : AppColors.textSecondary),
          );
    final state = s.done ? t('td.api.passed') : (locked ? t(s.why!) : null);

    return Semantics(
      label: [t('tw.step.${s.key}'), if (state != null) state].join(', '),
      excludeSemantics: !s.manual,
      child: IntrinsicHeight(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Column(
              children: [
                mark,
                if (!last) Expanded(child: Container(width: 1.5, color: s.done ? AppColors.success : AppColors.border)),
              ],
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Padding(
                padding: EdgeInsets.only(top: 3, bottom: last ? 0 : 16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      t('tw.step.${s.key}'),
                      style: TextStyle(
                        fontSize: 14,
                        height: 1.35,
                        fontWeight: current ? FontWeight.w700 : FontWeight.w500,
                        color: s.done || current ? AppColors.textPrimary : AppColors.secondaryLight,
                      ),
                    ),
                    if (locked)
                      Padding(
                        padding: const EdgeInsets.only(top: 2),
                        child: Text(t(s.why!), style: const TextStyle(fontSize: 12, color: AppColors.textSecondary, height: 1.4)),
                      ),
                    if (s.manual && !locked) ...[
                      const SizedBox(height: 4),
                      Text(t('dk.ctl.here'), style: const TextStyle(fontSize: 12, color: AppColors.textSecondary, height: 1.4)),
                    ],
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class CopyCommand extends ConsumerStatefulWidget {
  final String command;
  const CopyCommand({super.key, required this.command});

  @override
  ConsumerState<CopyCommand> createState() => _CopyCommandState();
}

class _CopyCommandState extends ConsumerState<CopyCommand> {
  bool _copied = false;

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    return Container(
      padding: const EdgeInsets.fromLTRB(12, 6, 6, 6),
      decoration: BoxDecoration(color: AppColors.inkSoft, borderRadius: BorderRadius.circular(TechRadius.inner)),
      child: Row(
        children: [
          Expanded(
            child: SelectableText(
              widget.command,
              style: const TextStyle(fontSize: 12, color: AppColors.onInk, height: 1.4, fontFeatures: [FontFeature.tabularFigures()]),
            ),
          ),
          const SizedBox(width: 8),
          TechButton(
            t(_copied ? 'tw.copied' : 'tw.copy'),
            small: true,
            style: CustomButtonStyle.inverted,
            icon: _copied ? Icons.check_rounded : Icons.copy_rounded,
            onPressed: () async {
              await Clipboard.setData(ClipboardData(text: widget.command));
              if (mounted) setState(() => _copied = true);
            },
          ),
        ],
      ),
    );
  }
}

// ─── Choose the robot ────────────────────────────────────────────────

/// Step 2 on a SCHEDULED job: one of the robots the Manager gave me (`PUT /technician/jobs/{id}/robot`). A robot in maintenance
/// or broken cannot be chosen; an offline one can, with a warning. The pen fit is the backend's (`ROBOT_NOT_SUITABLE`).
class ChooseRobotCard extends ConsumerStatefulWidget {
  final TechJob job;
  final bool disabled;
  final TechRun run;
  const ChooseRobotCard({super.key, required this.job, required this.disabled, required this.run});

  @override
  ConsumerState<ChooseRobotCard> createState() => _ChooseRobotCardState();
}

class _ChooseRobotCardState extends ConsumerState<ChooseRobotCard> {
  int? _pick;

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final q = ref.watch(myRobotsProvider);
    final robots = q.valueOrNull?.robots ?? const <RobotStatus>[];
    final current = widget.job.robotId;
    final pick = _pick ?? current;
    final picked = robots.where((r) => r.robotId == pick).firstOrNull;
    final changed = pick != null && pick != current;

    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('tw.step.robot'), tag: current == null ? t('tw.noRobot') : widget.job.robotCode),
          Text(t('tw.pickRobotHelp'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
          const SizedBox(height: 12),
          if (q.hasError && !q.hasValue) Text(t('tw.robots.none'), style: const TextStyle(fontSize: 13, color: AppColors.error)),
          if (q.hasValue && robots.isEmpty) Text(t('tw.robots.none'), style: const TextStyle(fontSize: 14, height: 1.5)),
          for (final r in robots)
            _RobotOption(
              robot: r,
              selected: r.robotId == pick,
              onTap: widget.disabled || r.outOfService ? null : () => setState(() => _pick = r.robotId),
            ),
          if (picked != null && !picked.online) ...[
            const SizedBox(height: 8),
            Semantics(
              liveRegion: true,
              child: Text(t('tw.pickOffline', {'code': picked.robotCode}), style: const TextStyle(fontSize: 13, color: AppColors.warning, height: 1.4)),
            ),
          ],
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.centerLeft,
            child: TechButton(
              t(current == null ? 'tw.chooseRobot' : 'tw.changeRobot'),
              small: true,
              onPressed: widget.disabled || !changed
                  ? null
                  : () async {
                      final ok = await widget.run(() async {
                        final api = ref.read(techApiProvider);
                        await api.chooseRobot(widget.job.id, pick);
                        // No Prepare step (owner 2026-12-21): with the package already verified the job moves on at once.
                        final v = ref.read(verifiedPackageProvider(widget.job.id));
                        if (v != null && v.hash == widget.job.packageHash) await api.prepare(widget.job.id);
                      });
                      if (ok && mounted) setState(() => _pick = null);
                    },
            ),
          ),
        ],
      ),
    );
  }
}

class _RobotOption extends ConsumerWidget {
  final RobotStatus robot;
  final bool selected;
  final VoidCallback? onTap;
  const _RobotOption({required this.robot, required this.selected, required this.onTap});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final r = robot;
    final row = Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: selected ? AppColors.surfaceVariant : AppColors.surface,
        borderRadius: BorderRadius.circular(TechRadius.inner),
        border: Border.all(color: selected ? AppColors.ink : AppColors.border, width: selected ? 1.5 : 1),
      ),
      child: Opacity(
        opacity: r.outOfService ? 0.5 : 1,
        child: Row(
          children: [
            Icon(selected ? Icons.radio_button_checked_rounded : Icons.radio_button_unchecked_rounded, size: 20,
                color: selected ? AppColors.ink : AppColors.textTertiary),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  MonoText(r.robotCode, size: 14),
                  if (r.penCategories.isNotEmpty)
                    Text(t('tw.pens', {'list': r.penCategories.map(t.tn).join(', ')}),
                        style: const TextStyle(fontSize: 12, color: AppColors.textSecondary, height: 1.4)),
                ],
              ),
            ),
            const SizedBox(width: 8),
            Flexible(
              child: Align(
                alignment: Alignment.centerRight,
                child: Wrap(
                  alignment: WrapAlignment.end,
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    if (r.outOfService) StatusPill(t('tw.out.${r.robotStatus}'), r.robotStatus == 'BROKEN' ? AppColors.error : AppColors.warning),
                    StatusPill(robotLinkLabel(t, r.connection), robotLinkColor(r.connection)),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
    return Semantics(
      inMutuallyExclusiveGroup: true,
      checked: selected,
      enabled: onTap != null,
      child: MouseRegion(
        cursor: onTap == null ? SystemMouseCursors.forbidden : SystemMouseCursors.click,
        child: GestureDetector(behavior: HitTestBehavior.opaque, onTap: onTap, child: row),
      ),
    );
  }
}

// ─── Calibration ─────────────────────────────────────────────────────

/// Step 4 on a PREPARING or PAUSED job: the position saved for this robot and paper (`POST .../calibration/saved`, migration
/// 0036, the default when there is one), the workstation's `calibration.json` read like `robot_console.py calibrate`
/// (`POST .../calibration`), or the checklist, force zero and P0 to P2 by hand. A new calibration clears the earlier
/// simulation result (stale on a PAUSED job), so it asks first when there is one.
class CalibrationCard extends ConsumerStatefulWidget {
  final TechJobDetail detail;
  final bool disabled;
  final TechRun run;
  const CalibrationCard({super.key, required this.detail, required this.disabled, required this.run});

  @override
  ConsumerState<CalibrationCard> createState() => _CalibrationCardState();
}

class _CalibrationCardState extends ConsumerState<CalibrationCard> {
  /// 'saved', 'corners', 'file' or 'manual'. Without a saved position for the sheet, measuring its 4 corners with the robot
  /// comes first (0041).
  late String _mode = widget.detail.savedPosition != null ? 'saved' : (widget.detail.job.robotId != null ? 'corners' : 'file');
  String? _cornersError;
  bool get _manual => _mode == 'manual';
  String? _fileName;
  Map<String, dynamic>? _fileBody;
  String? _fileError;
  /// backend 0041: the file's first four points are the sheet's corners; save them as the robot's position for this sheet
  bool _savePosition = false;

  final Map<String, bool> _checks = {for (final k in calibrationChecklist) k: false};
  final _offset = TextEditingController();
  final _points = [for (var i = 0; i < 9; i++) TextEditingController()];

  @override
  void dispose() {
    _offset.dispose();
    for (final c in _points) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _pickFile() async {
    final t = ref.read(tProvider);
    final file = await openFile(acceptedTypeGroups: const [XTypeGroup(label: 'JSON', extensions: ['json'])]);
    if (file == null || !mounted) return;
    final text = await file.readAsString();
    if (!mounted) return;
    setState(() {
      _fileName = file.name;
      try {
        _fileBody = readCalibrationFile(text);
        _fileError = null;
      } on CalibrationFileError catch (e) {
        _fileBody = null;
        _fileError = e.key == 'td.cal.todo' ? t(e.key, {'list': e.paths.join(', ')}) : t(e.key);
      }
    });
  }

  double? _num(TextEditingController c) => double.tryParse(c.text.trim().replaceAll(',', '.'));

  /// The hand-typed body, or the translation key of what is wrong with it.
  (Map<String, dynamic>?, String?) _manualBody() {
    final offset = _num(_offset);
    final values = [for (final c in _points) _num(c)];
    if (offset == null || values.any((v) => v == null)) return (null, 'td.cal.number');
    final points = [for (var i = 0; i < 3; i++) (x: values[i * 3]!, y: values[i * 3 + 1]!, z: values[i * 3 + 2]!)];
    if (!probePlaneValid(points)) return (null, 'td.cal.line');
    return (manualCalibration(checklist: _checks, forceZeroOffset: offset, points: points), null);
  }

  /// The force zero typed for a saved position: null when left empty (the backend keeps its default), NaN when not a number.
  double? get _savedOffset => _offset.text.trim().isEmpty ? null : (_num(_offset) ?? double.nan);

  Future<void> _sendSaved() async {
    final t = ref.read(tProvider);
    final d = widget.detail;
    final clears = d.job.simulationPassed != null || d.calibration != null;
    await widget.run(
      () => ref.read(techApiProvider).calibrateSaved(d.job.id, checklist: Map.of(_checks), forceZeroOffset: _savedOffset),
      confirm: clears ? t('td.cal.confirmRedo') : null,
    );
  }

  /// 0041: reads the four corners of the order's sheet in a dialog; on Save the job is calibrated on them
  /// (`save_position: true`) and they become the robot's position for that sheet.
  Future<void> _measureCorners() async {
    final t = ref.read(tProvider);
    final d = widget.detail;
    final robot = d.job.robotId;
    final offset = _savedOffset ?? 0.0;
    if (robot == null || offset.isNaN) return;
    final clears = d.job.simulationPassed != null || d.calibration != null;
    if (clears && !await confirmAction(context, t, t('td.cal.confirmRedo'))) return;
    if (!mounted) return;
    setState(() => _cornersError = null);
    final RobotPapers data;
    try {
      data = await ref.read(techApiProvider).paperPositions(robot);
    } catch (e) {
      if (mounted) setState(() => _cornersError = techErrorText(t, e));
      return;
    }
    if (!mounted) return;
    final s = d.sheet;
    final key = s?.sheet ?? d.paperSize;
    PaperKind? kind;
    for (final k in data.sizes) {
      if (k.size == key) kind = k;
    }
    if (kind == null && s != null && s.widthMm > 0 && s.heightMm > 0) {
      kind = PaperKind(size: s.sheet, widthMm: s.widthMm, heightMm: s.heightMm);
    }
    if (kind == null) {
      setState(() => _cornersError = t('dk.cal.c.noSheet'));
      return;
    }
    final paper = kind;
    final checks = Map.of(_checks);
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => MeasurePaperDialog(
        data: data,
        paper: paper,
        saveForJob: (corners, motion) => ref.read(techApiProvider).calibrateCorners(d.job.id,
            checklist: checks, forceZeroOffset: offset, corners: corners, frameTransform: motion),
      ),
    );
    if (saved == true && mounted) {
      ref.invalidate(paperPositionsProvider(robot));
      await widget.run(() async {});                       // loads the job again
    }
  }

  /// The corners mode: why the corners are measured, the checklist, the force zero and the button to the dialog.
  List<Widget> _cornersPart(T t, bool off, List<Widget> checklist, Widget offsetField) {
    const small = TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4);
    final d = widget.detail;
    if (d.job.robotId == null) {
      return [Text(t('dk.cal.noRobot'), style: const TextStyle(fontSize: 13, color: AppColors.warning, height: 1.4))];
    }
    final offset = _savedOffset;
    final badOffset = offset != null && offset.isNaN;
    return [
      Text(t('dk.cal.c.help'), style: small),
      if (d.savedPosition != null) ...[
        const SizedBox(height: 4),
        Text(t('dk.cal.c.replaces'), style: const TextStyle(fontSize: 13, color: AppColors.warning, height: 1.4)),
      ],
      const SizedBox(height: 12),
      ...checklist,
      const SizedBox(height: 8),
      offsetField,
      if (badOffset) ...[
        const SizedBox(height: 8),
        Text(t('td.cal.number'), style: const TextStyle(fontSize: 13, color: AppColors.error, height: 1.4)),
      ],
      if (_cornersError != null) ...[
        const SizedBox(height: 8),
        Semantics(
          liveRegion: true,
          child: Text(_cornersError!, style: const TextStyle(fontSize: 13, color: AppColors.error, height: 1.4)),
        ),
      ],
      const SizedBox(height: 12),
      Align(
        alignment: Alignment.centerLeft,
        child: TechButton(
          t('dk.cal.c.open'),
          key: const ValueKey('cal-corners-open'),
          small: true,
          onPressed: off || badOffset || _checks.values.any((v) => !v) ? null : _measureCorners,
        ),
      ),
    ];
  }

  Future<void> _send(Map<String, dynamic> body) async {
    final t = ref.read(tProvider);
    final d = widget.detail;
    final clears = d.job.simulationPassed != null || d.calibration != null;
    final ok = await widget.run(
      () => ref.read(techApiProvider).calibrate(d.job.id, body),
      confirm: clears ? t('td.cal.confirmRedo') : null,
    );
    if (ok && mounted) {
      setState(() {
        _fileBody = null;
        _fileName = null;
      });
    }
  }

  /// The saved-position mode: what was measured, the checklist and an optional force zero, or the way to the Robot page.
  List<Widget> _savedPart(T t, bool off, List<Widget> checklist, Widget offsetField) {
    const small = TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4);
    final d = widget.detail;
    final saved = d.savedPosition;
    final paper = d.paperSize ?? (d.paper == null ? '' : t.tn(d.paper!));      // 0037: positions belong to a size
    if (saved == null) {
      final robot = d.job.robotId;
      return [
        Text(robot == null ? t('dk.cal.noRobot') : t('dk.cal.savedNone', {'paper': paper}),
            style: const TextStyle(fontSize: 13, color: AppColors.warning, height: 1.4)),
        if (robot != null) ...[
          const SizedBox(height: 6),
          Text(t('dk.cal.savedNoneHint'), style: small),
          const SizedBox(height: 12),
          Wrap(spacing: 8, runSpacing: 8, children: [
            TechButton(t('dk.cal.c.mode'), small: true, onPressed: off ? null : () => setState(() => _mode = 'corners')),
            TechButton(
              t('dk.cal.savedGo'),
              small: true,
              style: CustomButtonStyle.outline,
              onPressed: () => context.go('/tech/robot?robot=$robot${d.paperSize == null ? '' : '&size=${d.paperSize}'}'),
            ),
          ]),
        ],
      ];
    }
    final offset = _savedOffset;
    final badOffset = offset != null && offset.isNaN;
    return [
      Text(
        t('dk.cal.savedInfo', {
          'paper': paper,
          'when': saved.measuredAt == null ? '' : jobStamp(t, saved.measuredAt!),
          'by': saved.measuredByName == null ? '' : t('dk.cal.savedBy', {'who': saved.measuredByName}),
          'n': saved.probes,
        }),
        style: const TextStyle(fontSize: 14, height: 1.4),
      ),
      if (saved.note case final String note when note.isNotEmpty) ...[
        const SizedBox(height: 4),
        Text(t('dk.cal.savedNote', {'note': note}), style: small),
      ],
      if (!saved.hasMotion) ...[
        const SizedBox(height: 4),
        Text(t('dk.pp.noMotion'), style: const TextStyle(fontSize: 13, color: AppColors.warning, height: 1.4)),
      ],
      const SizedBox(height: 8),
      Text(t('dk.cal.savedHint'), style: small),
      const SizedBox(height: 12),
      ...checklist,
      const SizedBox(height: 8),
      offsetField,
      if (badOffset) ...[
        const SizedBox(height: 8),
        Text(t('td.cal.number'), style: const TextStyle(fontSize: 13, color: AppColors.error, height: 1.4)),
      ],
      const SizedBox(height: 12),
      Align(
        alignment: Alignment.centerLeft,
        child: TechButton(
          t('dk.cal.savedUse'),
          small: true,
          onPressed: off || badOffset || _checks.values.any((v) => !v) ? null : _sendSaved,
        ),
      ),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final cal = widget.detail.calibration;
    final off = widget.disabled;
    final (manualBody, manualError) = _manualBody();
    final anyTyped = _offset.text.isNotEmpty || _points.any((c) => c.text.isNotEmpty);

    final checklist = <Widget>[
      Label(t('td.cal.checklist')),
      // The card paints its own white; ticks and ripples need a Material of their own on top of it.
      Material(
        type: MaterialType.transparency,
        child: Column(
          children: [
            // owner 2026-11-30: one tick for the three checks (the backend still records each of them)
            CheckboxListTile(
              value: _checks.values.every((v) => v),
              dense: true,
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              title: Text(t('dk.cal.allChecks'), style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
              subtitle: Text([for (final k in calibrationChecklist) t('td.cal.chk.$k')].join(' · '),
                  style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
              onChanged: off ? null : (v) => setState(() => _checks.updateAll((_, _) => v ?? false)),
            ),
          ],
        ),
      ),
    ];
    // owner 2026-11-30: a station without a force sensor (agent.json `unsensed_gripper`) has no force zero to type
    final unsensed = ref.watch(agentControllerProvider.select((s) => s.info?.unsensedGripper ?? false));
    final Widget offsetField = unsensed && (_mode == 'saved' || _mode == 'corners')
        ? Text(t('dk.cal.noSensor'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4))
        : ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 260),
      child: CustomTextField(
        label: t('td.cal.offset'),
        controller: _offset,
        enabled: !off,
        keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
        onChanged: (_) => setState(() {}),
      ),
    );

    Widget modeButton(String label, bool on, VoidCallback tap) => TechButton(
          label,
          small: true,
          style: on ? CustomButtonStyle.primary : CustomButtonStyle.outline,
          onPressed: off ? null : tap,
        );

    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(
            t('tw.step.calibrate'),
            tag: cal == null ? null : t(cal.isValid ? 'td.api.passed' : 'td.api.notPassed'),
          ),
          if (widget.detail.sheet != null) ...[
            Text(
              t(widget.detail.sheet!.measured ? 'dk.cal.sheetMeasured' : 'dk.cal.sheetStandard', {
                'w': widget.detail.sheet!.widthMm.toStringAsFixed(1),
                'h': widget.detail.sheet!.heightMm.toStringAsFixed(1),
              }),
              style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4),
            ),
            const SizedBox(height: 8),
          ],
          // Backend 2026-12-06: the trajectory was laid out for another sheet than the paper has now; calibration is refused
          // (PAPER_SIZE_MISMATCH) until the Staff makes the sketch again.
          if (widget.detail.sheetMismatch != null) ...[
            Text(
              t('dk.cal.sheetMismatch', {
                'sketch': ((widget.detail.sheetMismatch!['sketch'] as List<dynamic>?) ?? const []).join(', '),
                'paper': '${widget.detail.sheetMismatch!['paper'] ?? ''}',
              }),
              style: const TextStyle(fontSize: 13, color: AppColors.error, height: 1.4),
            ),
            const SizedBox(height: 8),
          ],
          if (widget.detail.ruledLines.isNotEmpty) ...[
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: Text(t('dk.cal.lines', {'n': widget.detail.ruledLines.length}), style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
              subtitle: Text(t('dk.cal.linesHint'), style: const TextStyle(fontSize: 12, color: AppColors.textSecondary)),
              children: [
                for (final l in widget.detail.ruledLines)
                  Align(
                    alignment: Alignment.centerLeft,
                    child: MonoText(
                      '${l.no.toString().padLeft(2)}  y ${l.yMm.toStringAsFixed(1)} mm   '
                      '(${l.start.x.toStringAsFixed(2)}, ${l.start.y.toStringAsFixed(2)}, ${l.start.z.toStringAsFixed(2)}) → '
                      '(${l.end.x.toStringAsFixed(2)}, ${l.end.y.toStringAsFixed(2)}, ${l.end.z.toStringAsFixed(2)})',
                      size: 12,
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 8),
          ],
          Text(t('td.cal.clears'), style: const TextStyle(fontSize: 13, color: AppColors.warning, height: 1.4)),
          const SizedBox(height: 12),
          Wrap(spacing: 8, runSpacing: 8, children: [
            modeButton(t('dk.cal.saved'), _mode == 'saved', () => setState(() => _mode = 'saved')),
            modeButton(t('dk.cal.c.mode'), _mode == 'corners', () => setState(() => _mode = 'corners')),
            modeButton(t('td.cal.file'), _mode == 'file', () => setState(() => _mode = 'file')),
            modeButton(t('td.cal.manual'), _manual, () => setState(() => _mode = 'manual')),
          ]),
          const SizedBox(height: 16),
          if (_mode == 'saved')
            ..._savedPart(t, off, checklist, offsetField)
          else if (_mode == 'corners')
            ..._cornersPart(t, off, checklist, offsetField)
          else if (_mode == 'file') ...[
            Text(t('td.cal.help'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
            const SizedBox(height: 12),
            Wrap(spacing: 8, runSpacing: 8, children: [
              TechButton(t('td.cal.pickFile'), small: true, style: CustomButtonStyle.outline, icon: Icons.upload_file_rounded, onPressed: off ? null : _pickFile),
              TechButton(
                t('td.cal.send'),
                small: true,
                onPressed: off || _fileBody == null ? null : () => _send({..._fileBody!, if (_savePosition) 'save_position': true}),
              ),
            ]),
            if (_fileError != null || _fileBody != null) ...[
              const SizedBox(height: 10),
              Semantics(
                liveRegion: true,
                child: Text(
                  _fileError ?? t('td.cal.ready', {'name': _fileName ?? '', 'n': (_fileBody!['probe_points'] as List).length}),
                  style: TextStyle(fontSize: 13, height: 1.4, color: _fileError != null ? AppColors.error : AppColors.success),
                ),
              ),
            ],
            if (_fileBody != null && (_fileBody!['probe_points'] as List).length >= 4)
              Material(
                type: MaterialType.transparency,
                child: CheckboxListTile(
                  value: _savePosition,
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  controlAffinity: ListTileControlAffinity.leading,
                  title: Text(t('dk.cal.savePosition', {'sheet': widget.detail.paperSize ?? ''}), style: const TextStyle(fontSize: 14)),
                  subtitle: Text(t('dk.cal.savePositionHint'), style: const TextStyle(fontSize: 12, color: AppColors.textSecondary)),
                  onChanged: off ? null : (v) => setState(() => _savePosition = v ?? false),
                ),
              ),
          ] else ...[
            ...checklist,
            const SizedBox(height: 8),
            offsetField,
            for (var p = 0; p < 3; p++) ...[
              const SizedBox(height: 12),
              Label(t('td.cal.point', {'n': p})),
              const SizedBox(height: 6),
              Row(
                children: [
                  for (var a = 0; a < 3; a++) ...[
                    if (a > 0) const SizedBox(width: 8),
                    Expanded(
                      child: CustomTextField(
                        label: const ['x', 'y', 'z'][a],
                        controller: _points[p * 3 + a],
                        enabled: !off,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
                        onChanged: (_) => setState(() {}),
                      ),
                    ),
                  ],
                ],
              ),
            ],
            if (anyTyped && manualError != null) ...[
              const SizedBox(height: 8),
              Text(t(manualError), style: const TextStyle(fontSize: 13, color: AppColors.error, height: 1.4)),
            ],
            const SizedBox(height: 12),
            Align(
              alignment: Alignment.centerLeft,
              child: TechButton(
                t('td.cal.send'),
                small: true,
                onPressed: off || manualBody == null || _checks.values.any((v) => !v) ? null : () => _send(manualBody),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
