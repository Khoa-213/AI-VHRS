import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/providers.dart';
import '../../data/tech_api.dart';
import '../../domain/job.dart';
import '../../domain/robot.dart';
import '../../i18n/tech_strings.dart';
import '../widgets/job_flow.dart';
import '../widgets/job_setup.dart';
import '../widgets/job_workspace.dart';
import '../widgets/job_widgets.dart';
import '../widgets/real_switch.dart';
import '../widgets/robot_view_3d.dart';
import '../widgets/tech_shell.dart';
import '../widgets/tech_ui.dart';
import '../widgets/writing_time_card.dart';

/// The workshop runs the real arm only; MOCK and SIM stay on the workstation for testing.
const _mode = 'REAL';
const _loadable = [JobStatus.preparing, JobStatus.writing, JobStatus.paused];
final _authCode = RegExp(r'^AUTHORIZE-\S+$');

/// The agent's answer to a command, in words: a translated code when known, else its own message.
/// What the load check refused, for the technician: one line per distinct code (the agent reports one error per move, so
/// a sheet in the wrong place gives the same code hundreds of times) saying what is wrong and what to do, with the code
/// and the count kept for whoever supports the workstation.
List<String> validationErrorLines(List<dynamic> errors, T t) {
  final counts = <String, int>{};
  for (final e in errors) {
    final code = '${(e as Map)['code'] ?? '?'}';
    counts[code] = (counts[code] ?? 0) + 1;
  }
  return [
    for (final e in counts.entries)
      t('dk.val.line', {
        'text': t('dk.val.${e.key}') == 'dk.val.${e.key}' ? t('dk.val.other') : t('dk.val.${e.key}'),
        'code': e.key,
        'n': e.value,
      }),
  ];
}

String commandError(RobotCommand c, T t) {
  if (c.status == CommandStatus.expired) return t('rb.err.expired');
  if (c.status == CommandStatus.cancelled) return t('rb.err.cancelled');
  final key = 'rb.agentErr.${c.errorCode}';
  final known = c.errorCode == null ? key : t(key);
  if (known == key) return c.errorMessage ?? c.errorCode ?? t('rb.err.failed');
  // The robot is not ready: the agent says which (E-Stop, controller error, no answer) and what to do, e.g. switch the
  // control box off and on for a "slave status" error. Its words (Vietnamese) follow the translated headline.
  const robotState = {'ROBOT_NOT_READY', 'ROBOT_UNREACHABLE'};
  final msg = c.errorMessage;
  if (robotState.contains(c.errorCode) && msg != null && msg.isNotEmpty && msg != known) return '$known\n$msg';
  return known;
}

/// Robot control through the backend (FE `RobotConsole.tsx`): the app sends commands, the Robot
/// Agent on the workstation pulls and runs them on the real arm. Order of a job: LOAD, PREFLIGHT, turn REAL on,
/// record the simulation, mount the pen, DRY_RUN (pen up), start writing, RUN, then PAUSE, RESUME, STOP. A
/// software Stop never replaces the physical E-Stop.
class RobotControlScreen extends ConsumerStatefulWidget {
  final int jobId;
  const RobotControlScreen({super.key, required this.jobId});

  @override
  ConsumerState<RobotControlScreen> createState() => _RobotControlScreenState();
}

class _RobotControlScreenState extends ConsumerState<RobotControlScreen> with JobRunner {
  @override
  int get runnerJobId => widget.jobId;

  final _auth = TextEditingController();
  final _resumeFrom = TextEditingController();
  bool _confirmUnknown = false;
  bool _advanced = false;
  bool _showHistory = false;
  RobotCommand? _pending;

  /// The LOAD whose operator code was put in the field (filled once per load, the operator can still change it).
  String? _filledFor;
  bool _controlBusy = false;

  /// REAL is on for this job on this workstation's agent (told by [RealSwitch]); null where this computer does not run the
  /// job's robot: the step then shows the workstation command and does not hold up the steps after it.
  bool? _realOn;
  /// REAL is on for this job with the pen-up dry run waived: that step is skipped, "record start" comes next.
  bool _dryWaived = false;
  /// Control commands sent and not answered yet. STOP may go out while another one waits (audit FU-13): halting the arm never
  /// waits for the answer to an earlier PAUSE.
  int _controlsPending = 0;
  String? _error;
  String? _notice;

  @override
  void dispose() {
    _auth.dispose();
    _resumeFrom.dispose();
    super.dispose();
  }

  /// A command that takes time (load, check, run). One at a time, followed until the agent answers. [doneText] replaces the
  /// generic "done" line.
  /// The command as it ended (null: not sent, or no answer).
  Future<RobotCommand?> _exec(CommandKind kind, {Map<String, dynamic> params = const {}, String? confirm, String? doneText}) async {
    if (_pending != null) return null;
    final t = ref.read(tProvider);
    if (confirm != null && !await confirmAction(context, t, confirm)) return null;
    if (!mounted) return null;
    RobotCommand? out;
    setState(() {
      _error = null;
      _notice = null;
    });
    final api = ref.read(robotApiProvider);
    try {
      final cmd = await api.sendCommand(kind, jobId: widget.jobId, params: params);
      if (!mounted) return null;
      setState(() => _pending = cmd);
      final done = await api.waitCommand(
        cmd,
        onUpdate: (c) {
          if (mounted) setState(() => _pending = c);
        },
        cancelled: () => !mounted,
      );
      out = done;
      if (!mounted) return out;
      setState(() {
        if (done.status == CommandStatus.done) {
          _notice = doneText ?? t('rb.done', {'kind': t('rb.kind.${kind.code}')});
        } else {
          _error = commandError(done, t);
        }
      });
    } catch (e) {
      if (mounted) setState(() => _error = techErrorText(t, e));
    }
    if (!mounted) return out;
    setState(() => _pending = null);
    await refreshJob(ref, widget.jobId);
    return out;
  }

  /// PAUSE, RESUME, STOP, PAPER_CHANGED: never wait behind a running command.
  Future<void> _control(CommandKind kind, {String? confirm}) async {
    if (_controlBusy && kind != CommandKind.stop) return;
    final t = ref.read(tProvider);
    if (confirm != null && !await confirmAction(context, t, confirm)) return;
    if (!mounted) return;
    _controlsPending++;
    setState(() {
      _controlBusy = true;
      _error = null;
    });
    final api = ref.read(robotApiProvider);
    try {
      final cmd = await api.sendCommand(kind, jobId: widget.jobId);
      final done = await api.waitCommand(cmd, cancelled: () => !mounted);
      if (mounted && done.status != CommandStatus.done) setState(() => _error = commandError(done, t));
    } catch (e) {
      if (mounted) setState(() => _error = techErrorText(t, e));
    }
    if (!mounted) return;
    _controlsPending--;
    if (_controlsPending <= 0) {
      _controlsPending = 0;
      setState(() => _controlBusy = false);
    }
    await refreshJob(ref, widget.jobId);
  }

  /// "Back to the ready pose" (as the workstation page's "Về điểm chờ"): the agent does not move while a run holds it, so a run
  /// is stopped first and the pose is asked for once the agent is free.
  Future<void> _home(int robotId, {required bool busy}) async {
    final t = ref.read(tProvider);
    if (!await confirmAction(context, t, t(busy ? 'dk.ctl.homeStopAsk' : 'dk.ctl.homeAsk'))) return;
    if (!mounted) return;
    if (busy) {
      await _control(CommandKind.stop);
      if (!mounted || _error != null) return;
      var free = false;
      for (var i = 0; i < 60 && mounted; i++) {
        // The live view polls by itself; the run has ended once it reads not busy.
        if (ref.read(robotLiveProvider(robotId)).valueOrNull?.live.status.busy == false) {
          free = true;
          break;
        }
        await Future<void>.delayed(const Duration(seconds: 1));
      }
      if (!mounted) return;
      if (!free) {
        setState(() => _error = t('dk.ctl.homeStillBusy'));
        return;
      }
    }
    await _exec(CommandKind.alignStart, params: _modeParams(), doneText: t('dk.ctl.homeDone'));
  }

  /// "Change the pen": down onto the paper at a sheet corner (ALIGN_START with `corner`, the agent's pen-mount move).
  Future<void> _penMount(String corner) {
    final t = ref.read(tProvider);
    final name = t('dk.ctl.corner.$corner');
    return _exec(CommandKind.alignStart,
        params: _modeParams({'corner': corner}), confirm: t('dk.ctl.penAsk', {'corner': name}), doneText: t('dk.ctl.penDone', {'corner': name}));
  }

  Map<String, dynamic> _modeParams([Map<String, dynamic> extra = const {}]) => {'mode': _mode, 'authorization': _auth.text.trim(), ...extra};

  /// Backend and agent codes we have words for; anything new is shown as it came.
  String _label(T t, String key, String raw) {
    final s = t(key);
    return s == key ? raw : s;
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final q = ref.watch(techJobProvider(widget.jobId));
    final d = q.valueOrNull;
    final feedback = JobFeedback(loading: !q.hasValue && q.isLoading, error: q.hasError ? q.error : null, retry: () => reloadTechData(ref));
    if (d == null) {
      return TechPage(title: t('rb.title'), body: feedback);
    }
    final j = d.job;
    final robotId = j.robotId;
    if (robotId == null) {
      // A SCHEDULED job without a robot yet (migration 0032): it is picked on the job page first.
      return TechPage(
        title: t('rb.title'),
        actions: [
          TechButton(t('td.api.back'), small: true, style: CustomButtonStyle.outline, icon: Icons.arrow_back_rounded, onPressed: () => context.go(jobPath(j.id))),
        ],
        body: EmptyCard(title: t('tw.noRobot'), body: t('tw.why.robot')),
      );
    }
    final disabled = flowBusy || q.hasError || q.isLoading;
    final liveQ = ref.watch(robotLiveProvider(robotId));
    final view = liveQ.valueOrNull;
    final live = view?.live;
    final frame = view?.frame;
    final status = ref.watch(robotStatusProvider).valueOrNull;
    final row = status?.where((r) => r.robotId == robotId).firstOrNull;
    final commands = ref.watch(jobCommandsProvider(j.id)).valueOrNull ?? const <RobotCommand>[];
    final verifiedPack = ref.watch(verifiedPackageProvider(j.id));
    final verified = verifiedPack != null && verifiedPack.hash == j.packageHash;

    // The workstation lists the modes it allows; without REAL nothing can run from here.
    final enabled = live?.status.enabledModes ?? const <String>[];
    final realEnabled = enabled.isEmpty || enabled.map((m) => m.toUpperCase()).contains(_mode);
    final online = live?.online ?? false;
    final busy = live?.status.busy ?? false;
    final agentState = frame?.state ?? live?.status.state ?? '';
    RobotCommand? latest(CommandKind k) => commands.where((c) => c.kind == k && c.jobId == j.id).firstOrNull;
    final load = latest(CommandKind.load);
    final loaded = load?.status == CommandStatus.done ? load : null;
    final preflight = latest(CommandKind.preflight);
    final loadResult = loaded?.result ?? const <String, dynamic>{};
    final validation = loadResult['validation'] as Map<String, dynamic>?;
    final pre = preflight?.status == CommandStatus.done ? preflight?.result : null;
    // The agent hands out the operator code with the LOAD: it goes straight into the field (owner, 2026-11-27).
    // RUN and DRY RUN still ask for a confirmation before the arm moves.
    final token = loadResult['authorization_token'] as String?;
    if (loaded != null && token != null && _filledFor != loaded.id) {
      _filledFor = loaded.id;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) setState(() => _auth.text = token);
      });
    }
    final authValid = _authCode.hasMatch(_auth.text.trim());
    final locked = disabled || _pending != null || !online || !realEnabled;
    final canLoad = _loadable.contains(j.status) && (d.calibration?.isValid ?? false);
    final simRecorded = j.simulationPassed == true;
    // A PAUSED job calibrated again needs a new simulation before RUN / RESUME (the backend answers SIMULATION_STALE).
    final simStale = j.status == JobStatus.paused && simulationStale(ref.watch(jobEventsProvider(j.id)).valueOrNull ?? const []);
    final writing = j.status == JobStatus.writing || j.status == JobStatus.paused;
    final paused = agentState == 'PAUSED';
    final pct = (frame?.progressPct ?? j.progress ?? 0).clamp(0, 100).round();
    final compact = isCompact(context);
    final code = j.orderCode.isEmpty ? '${j.orderId}' : j.orderCode;

    // The simulation result is recorded by itself right after a check (owner 2026-12-21: no step or click of its own). [ld]
    // and [pf] are the LOAD and PREFLIGHT just finished, whose results this build may not show yet. The server still
    // rebuilds the plan and may turn a claimed pass into a fail.
    Future<void> recordSimulation([RobotCommand? ld, RobotCommand? pf]) => run(() async {
          final l = ld ?? loaded;
          final p = pf ?? preflight;
          final res = p?.status == CommandStatus.done ? p?.result : null;
          if (res == null || p == null || l == null) return;
          final lr = l.result ?? const <String, dynamic>{};
          final val = lr['validation'] as Map<String, dynamic>?;
          final errors = <String>[
            for (final e in (val?['errors'] as List<dynamic>? ?? const [])) '${(e as Map)['code']}: ${e['message']}',
            if (res['ok'] != true) '${res['code'] ?? 'PREFLIGHT_REFUSED'}: ${res['message'] ?? ''}',
          ].map((s) => s.length > 500 ? s.substring(0, 500) : s).take(100).toList();
          final passed = res['ok'] == true && val?['passed'] != false && errors.isEmpty;
          final warnings = val?['warnings'] as List<dynamic>?;
          final saved = await ref.read(techApiProvider).simulate(
            j.id,
            passed: passed,
            errors: errors,
            report: {
              'source': 'robot_agent',
              'mode': (res['mode'] as String?)?.toUpperCase() ?? p.params['mode'],
              'load_command_id': l.id,
              'preflight_command_id': p.id,
              'plan_digest': lr['plan_digest'],
              'moves': res['moves'],
              'checks': val?['checks'],
              'warnings': warnings?.length ?? 0,
              'calibration_id': d.calibration?.id,
              'auto': true,
            },
          );
          if (passed && saved.simulationPassed == false) throw const TechFlowError('td.flow.simServerRejected');
        });

    /// A check just finished: record it as the simulation when the job can take one (PREPARING, or PAUSED after a recalibration).
    Future<void> checkThenRecord(RobotCommand? ld, RobotCommand? pf) async {
      if (pf?.status != CommandStatus.done || !mounted) return;
      final s = ref.read(techJobProvider(widget.jobId)).valueOrNull?.job.status ?? j.status;
      if (s == JobStatus.preparing || s == JobStatus.paused) await recordSimulation(ld, pf);
    }

    final strip = Padding(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
      child: Row(
        children: [
          MonoText('$pct%', color: AppColors.onInk),
          const SizedBox(width: 16),
          Expanded(child: _Bar(pct / 100, label: t('rb.progress'))),
          const SizedBox(width: 16),
          MonoText('${t('rb.stroke')} ${frame == null ? '–' : '${frame.stroke} / ${frame.totalStrokes}'}', size: 13, color: AppColors.onInkMuted),
        ],
      ),
    );
    final viewer = RobotView3D(robotId: robotId, robotCode: j.robotCode, height: compact ? 220 : 420, footer: ColoredBox(color: AppColors.inkSoft, child: strip));

    // RUN answered DONE for this job while it is still WRITING: the technician confirms Writing done on the job page.
    final runCmd = latest(CommandKind.run);
    final robotDone =
        j.status == JobStatus.writing && !busy && runCmd?.status == CommandStatus.done && (runCmd?.result?['state'] ?? 'DONE') == 'DONE';
    final stopEnabled = online && !_controlBusy && busy;
    // Written already: Run stays off, so the whole job is not written a second time by mistake.
    final goEnabled = !locked && !busy && loaded != null && writing && authValid && !simStale && !robotDone;
    // owner 2026-12-08: a job written to the last stroke can be written again from stroke 1 on a NEW sheet (a bad copy, or the
    // next copy of the order), only through the restart button and its confirm; Run itself stays off
    final rewriteEnabled = !locked && !busy && loaded != null && writing && authValid && !simStale;
    // owner 2026-11-30: after a stop in the middle the agent accepts only two places to go on from; two buttons say them
    // instead of a number to type (the field stays under Advanced)
    final runRefused = runCmd?.status == CommandStatus.failed ? runCmd : null;
    final allowed = (runRefused?.result?['details'] as Map?)?['allowed'];
    final partial = runRefused?.errorCode == 'PARTIAL_JOB_EXISTS' && allowed is List && allowed.length == 2 ? allowed : null;
    final unknownOutcome = runRefused?.errorCode == 'OUTCOME_UNKNOWN';
    final alreadyWritten = runRefused?.errorCode == 'JOB_ALREADY_WRITTEN';
    final planChanged = runRefused?.errorCode == 'PLAN_CHANGED';
    void goFrom(int? from, {bool confirmUnknown = false, String? ask}) => _exec(
          CommandKind.run,
          params: _modeParams({
            if (from != null) 'resume_from': from,
            if (confirmUnknown || _confirmUnknown || (runRefused?.params['confirm_unknown'] == true)) 'confirm_unknown': true,
          }),
          confirm: ask ?? t('rb.confirmReal'),
        );
    // owner 2026-12-03: write the whole job again from stroke 1 on a NEW sheet; the agent takes it only as `restart`
    final restartButton = TechButton(t('dk.ctl.restart'), small: true, style: CustomButtonStyle.outline,
        onPressed: () => _exec(CommandKind.run, params: _modeParams({'restart': true}), confirm: t('dk.ctl.restartAsk')));
    final rewriteButton = TechButton(t('dk.ctl.rewrite'), small: true, style: CustomButtonStyle.outline,
        onPressed: rewriteEnabled
            ? () => _exec(CommandKind.run, params: _modeParams({'restart': true}), confirm: t('dk.ctl.rewriteAsk'))
            : null);
    final Widget? resumeChoice = alreadyWritten && !robotDone && rewriteEnabled
        ? rewriteButton
        : !goEnabled
        ? null
        : partial != null
            ? Wrap(spacing: 8, runSpacing: 8, children: [
                TechButton(t('dk.ctl.redoStroke', {'n': (partial[0] as num).toInt() + 1}), small: true,
                    onPressed: () => goFrom((partial[0] as num).toInt())),
                TechButton(t('dk.ctl.skip', {'n': (partial[1] as num).toInt() + 1}), small: true, style: CustomButtonStyle.outline,
                    onPressed: () => goFrom((partial[1] as num).toInt(), ask: t('dk.ctl.skipAsk'))),
                restartButton,
              ])
            : unknownOutcome
                ? Wrap(spacing: 8, runSpacing: 8, children: [
                    TechButton(t('dk.ctl.sawPaper'), small: true,
                        onPressed: () => goFrom(null, confirmUnknown: true, ask: t('dk.ctl.sawPaperAsk'))),
                    restartButton,
                  ])
                : planChanged
                    ? restartButton
                    : null;
    final runRow = Row(
      children: [
        Expanded(
          child: _BigButton(
            label: t('rb.kind.RUN'),
            icon: Icons.play_arrow_rounded,
            bg: AppColors.ink,
            fg: AppColors.onInk,
            onTap: !goEnabled
                ? null
                : () {
                    final from = int.tryParse(_resumeFrom.text.trim());
                    _exec(
                      CommandKind.run,
                      params: _modeParams({
                        if (from != null) 'resume_from': from,
                        if (_confirmUnknown) 'confirm_unknown': true,
                      }),
                      confirm: t('rb.confirmReal'),
                    );
                  },
          ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: paused
              ? _BigButton(
                  label: t('rb.do.RESUME'),
                  icon: Icons.play_arrow_outlined,
                  bg: AppColors.surface,
                  fg: AppColors.textPrimary,
                  border: AppColors.border,
                  onTap: stopEnabled && !simStale ? () => _control(CommandKind.resume) : null,
                )
              : _BigButton(
                  label: t('rb.do.PAUSE'),
                  icon: Icons.pause_rounded,
                  bg: AppColors.surface,
                  fg: AppColors.textPrimary,
                  border: AppColors.border,
                  onTap: stopEnabled ? () => _control(CommandKind.pause) : null,
                ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: _BigButton(
            label: t('rb.do.STOP'),
            icon: Icons.stop_rounded,
            bg: AppColors.alarm,
            fg: Colors.white,
            // FU-13: STOP stays available while another control command waits for its answer
            onTap: online && busy ? () => _control(CommandKind.stop, confirm: t('rb.confirmStop')) : null,
          ),
        ),
      ],
    );
    final runButtons = resumeChoice == null
        ? runRow
        : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            runRow,
            const SizedBox(height: 8),
            Text(
                t(alreadyWritten && !robotDone
                    ? 'dk.ctl.rewriteHelp'
                    : partial != null
                        ? 'dk.ctl.resumeHelp'
                        : planChanged
                            ? 'dk.ctl.planChangedHelp'
                            : 'dk.ctl.unknownHelp'),
                style: const TextStyle(fontSize: 13, color: AppColors.warning, height: 1.4)),
            const SizedBox(height: 6),
            resumeChoice,
          ]);

    final badges = Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        StatusPill(t(online ? 'rb.online' : 'rb.offline'), online ? AppColors.success : AppColors.error),
        StatusPill(_label(t, 'rb.mode.$_mode', _mode), AppColors.ink),
        if (row != null && row.state != RobotHealth.unknown) StatusPill(t('rb.state.${row.state.code}'), robotHealthColor(row.state)),
        if (busy) StatusPill(t('rb.busy'), AppColors.warning),
      ],
    );

    Widget errorText(String s) => Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Semantics(liveRegion: true, child: Text(s, style: const TextStyle(fontSize: 13, color: AppColors.error, height: 1.4))),
        );

    final last = live?.status.last;
    final authField = TextFormField(
      controller: _auth,
      autocorrect: false,
      enableSuggestions: false,
      onChanged: (_) => setState(() {}),
      decoration: InputDecoration(
        labelText: t('rb.authLabel'),
        hintText: t('rb.authPlaceholder'),
        helperText: token != null && _auth.text.trim() == token ? t('dk.ctl.authFilled') : null,
        helperMaxLines: 2,
      ),
    );
    // No console card (owner, 2026-11-27): the operator code sits at the top of the page, the link status and messages under
    // Run / Pause / Stop, the rest in the collapsed "advanced" card.
    final statusBar = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        badges,
        if (live != null && !realEnabled) errorText(t('rb.realDisabled')),
        if (liveQ.hasError && live == null) errorText(techErrorText(t, liveQ.error)),
        if (_error != null) errorText(_error!),
        if (_pending != null || _notice != null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Semantics(
              liveRegion: true,
              child: Text(
                _pending != null
                    ? t('rb.waiting', {'kind': t('rb.kind.${_pending!.kind.code}'), 'status': t('rb.cmd.${_pending!.status.code}')})
                    : _notice!,
                style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4),
              ),
            ),
          ),
        if (agentState == 'AWAITING_PAPER') ...[
          const SizedBox(height: 8),
          TechButton(t('rb.do.PAPER_CHANGED'), expand: true, onPressed: online && !_controlBusy ? () => _control(CommandKind.paperChanged) : null),
        ],
      ],
    );
    final advancedCard = TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: () => setState(() => _advanced = !_advanced),
              icon: Icon(_advanced ? Icons.expand_less_rounded : Icons.expand_more_rounded, size: 18),
              label: Text(t('td.flow.advanced')),
            ),
          ),
          if (_advanced) ...[
            const SizedBox(height: 8),
            if (frame?.jointsDeg != null) ...[
              Text(
                [for (final (i, v) in frame!.jointsDeg!.indexed) 'J${i + 1} ${v.toStringAsFixed(1)}°'].join('  '),
                style: const TextStyle(fontSize: 11, color: AppColors.textSecondary, fontFeatures: [FontFeature.tabularFigures()]),
              ),
              const SizedBox(height: 12),
            ],
            CustomTextField(label: t('rb.resumeFrom'), controller: _resumeFrom, keyboardType: TextInputType.number),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              value: _confirmUnknown,
              onChanged: (v) => setState(() => _confirmUnknown = v ?? false),
              title: Text(t('rb.confirmUnknown'), style: const TextStyle(fontSize: 13)),
            ),
            if (last != null && !busy) ...[
              const SizedBox(height: 8),
              Text(t('rb.lastRun'), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
              if (last['refused'] case final Map<String, dynamic> r) errorText('${r['code']}: ${r['message']}'),
              if (last['error'] case final String e) errorText(e),
              if (last['result'] != null)
                SelectableText(
                  const JsonEncoder.withIndent('  ').convert(last['result']),
                  style: const TextStyle(fontSize: 11, color: AppColors.textSecondary),
                ),
            ],
          ],
        ],
      ),
    );

    // Tools (owner request 2026-11-29): back to the ready pose and the pen change at a sheet corner, as on the workstation page.
    const hint = TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4);
    const warn = TextStyle(fontSize: 13, color: AppColors.warning, height: 1.4);
    final toolsReady = !locked && loaded != null && authValid;
    final homeEnabled = toolsReady && !_controlBusy;
    final penEnabled = toolsReady && !busy;
    final toolsCard = TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('dk.ctl.tools')),
          if (loaded == null) ...[Text(t('dk.ctl.needLoad'), style: warn), const SizedBox(height: 8)],
          Text(t('dk.ctl.homeHelp'), style: hint),
          const SizedBox(height: 8),
          Align(
            alignment: Alignment.centerLeft,
            child: TechButton(
              t('dk.ctl.home'),
              small: true,
              icon: Icons.vertical_align_top_rounded,
              onPressed: homeEnabled ? () => _home(robotId, busy: busy) : null,
            ),
          ),
        ],
      ),
    );
    // Mount the pen (owner 2026-11-30): a step of its own after the simulation is recorded, before the dry run. The clamp
    // comes down at a sheet corner; the pen is fitted there, then Back to the ready pose (Tools). It stays usable afterwards
    // to change the pen.
    final penMounted = commands.any((c) =>
        c.jobId == j.id && c.kind == CommandKind.alignStart && c.status == CommandStatus.done && c.params['corner'] != null);
    final penAction = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (busy && loaded != null) ...[Text(t('dk.ctl.penBusy'), style: warn), const SizedBox(height: 6)],
        Wrap(spacing: 8, runSpacing: 8, children: [
          for (final c in const ['TL', 'TR', 'BL', 'BR'])
            TechButton(
              _capital(t('dk.ctl.corner.$c')),
              small: true,
              style: c == 'TL' ? CustomButtonStyle.primary : CustomButtonStyle.outline,
              onPressed: penEnabled ? () => _penMount(c) : null,
            ),
        ]),
      ],
    );

    Widget resultText(String s, {bool bad = false}) => Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Text(s, style: TextStyle(fontSize: 13, height: 1.4, color: bad ? AppColors.error : AppColors.textSecondary)),
        );

    final estimated = (loadResult['estimated_seconds'] as num?)?.round();
    final loadSummary = [
      t('rb.loadSummary', {'pages': loadResult['pages'] ?? '–', 'strokes': loadResult['strokes'] ?? '–'}),
      if (estimated != null) t('rb.seconds', {'n': estimated}),
    ].join(' · ');
    final validationErrors = validation?['passed'] == false
        ? validationErrorLines(validation?['errors'] as List<dynamic>? ?? const [], t)
        : null;

    bool failed(RobotCommand? c) => c != null && const [CommandStatus.failed, CommandStatus.expired, CommandStatus.cancelled].contains(c.status);
    final dryRun = latest(CommandKind.dryRun);
    final loadEnabled = !(locked || busy || !canLoad);
    final preflightEnabled = !(locked || busy || loaded == null);
    final recordEnabled =
        !(disabled || _pending != null || !(j.status == JobStatus.preparing || j.status == JobStatus.paused) || pre == null || loaded == null);
    // WRITING too (backend 2026-11-27): "start" may be recorded before the REAL rehearsal the agent requires
    final dryEnabled = !(locked ||
        busy ||
        loaded == null ||
        !(j.status == JobStatus.preparing || j.status == JobStatus.paused || j.status == JobStatus.writing) ||
        !authValid);
    final startEnabled = !(disabled || _pending != null || j.status != JobStatus.preparing || !verified || !d.canStart);
    // The job was calibrated before the TCP was last saved here (agent CALIBRATION_BEFORE_TCP_CHANGE, owner 2026-12-08): the
    // calibration card opens only on a PREPARING or PAUSED job, so one button pauses a WRITING job and opens that step.
    final tcpStale = (pre != null && pre['code'] == tcpStaleCode) ||
        (failed(preflight) && preflight!.errorCode == tcpStaleCode) ||
        runRefused?.errorCode == tcpStaleCode;
    final recalibrate = !tcpStale || busy || !const [JobStatus.preparing, JobStatus.paused, JobStatus.writing].contains(j.status)
        ? null
        : TechButton(
            t('dk.ctl.recalibrate'),
            small: true,
            icon: Icons.tune_rounded,
            onPressed: disabled || _pending != null
                ? null
                : () async {
                    if (j.status == JobStatus.writing) {
                      final ok = await run(
                        () => ref.read(techApiProvider).postEvent(j.id, ClientEvent.pause,
                            payload: {'source': 'desktop_manual', 'reason': tcpStaleCode}),
                        confirm: t('dk.ctl.recalibrateConfirm'),
                      );
                      if (!ok) return;
                    }
                    if (context.mounted) context.go('${jobPath(j.id)}?step=calibrate');
                  },
          );
    final prep = <_Prep>[
      _Prep(
        title: t('rb.kind.LOAD'),
        help: t(canLoad ? 'rb.help.LOAD' : 'rb.help.loadBlocked'),
        done: loaded != null,
        failed: loaded == null && failed(load),
        result: loaded != null
            ? Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [resultText(loadSummary), for (final line in validationErrors ?? const <String>[]) resultText(line, bad: true)],
              )
            : (failed(load) ? resultText(commandError(load!, t), bad: true) : null),
        // owner 2026-11-30: one button loads the job and runs the check before writing (it needs no REAL switch)
        label: t('dk.ctl.loadCheck'),
        onRun: loadEnabled
            ? () async {
                final c = await _exec(CommandKind.load);
                if (c?.status != CommandStatus.done || !mounted) return;
                final p = await _exec(CommandKind.preflight, params: {'mode': _mode});
                await checkThenRecord(c, p);
              }
            : null,
      ),
      _Prep(
        title: t('rb.kind.PREFLIGHT'),
        help: t('dk.ctl.checkHelp'),
        // The check counts once its simulation result is recorded too (owner 2026-12-21: recorded by itself, no step of its own)
        done: pre?['ok'] == true && simRecorded && !simStale,
        failed: (pre != null && pre['ok'] != true) || failed(preflight) || simStale || j.simulationPassed == false,
        result: _withRecalibrate(
          pre != null
              ? (pre['ok'] == true
                  ? (simStale
                      ? resultText(t('rb.simStale'), bad: true)
                      : resultText(t('rb.preflightOk', {'n': pre['moves'] ?? 0, 'mode': _mode})))
                  : resultText('${pre['code']}: ${pre['message']}', bad: true))
              : (failed(preflight) ? resultText(commandError(preflight!, t), bad: true) : null),
          recalibrate,
        ),
        // A check that passed but whose result did not reach the server (a network error) is recorded again from here.
        label: pre?['ok'] == true && (!simRecorded || simStale) ? t('rb.do.record') : t('rb.do.PREFLIGHT', {'mode': _mode}),
        onRun: pre?['ok'] == true && (!simRecorded || simStale)
            ? (recordEnabled ? recordSimulation : null)
            : preflightEnabled
                ? () async => checkThenRecord(loaded, await _exec(CommandKind.preflight, params: {'mode': _mode}))
                : null,
      ),
      // Turn REAL on is listed after the check (owner 2026-12-08), but its switch works as soon as the job is loaded: "Về điểm
      // chờ" needs REAL, and the REAL check fails until the arm stands at the ready pose.
      _Prep(
        title: t('tw.step.real'),
        help: t('dk.ws.desc.real'),
        done: _realOn == true,
        skip: _realOn == null,
        label: t('dk.real.on'),
        action: loaded == null
            ? null
            : RealSwitch(
                jobId: j.id,
                robotId: robotId,
                fallback: CopyCommand(command: realEnableCommand(j.id)),
                onChanged: (on) => setState(() => _realOn = on),
                onWaived: (w) => setState(() => _dryWaived = w),
                suggestWaive: d.positionProven,
              ),
      ),
      _Prep(
        title: t('dk.ctl.penStep'),
        help: t('dk.ctl.penHelp'),
        done: penMounted,
        label: t('dk.ctl.penStep'),
        action: penAction,
      ),
      _Prep(
        title: t('rb.kind.DRY_RUN'),
        help: t('rb.help.DRY_RUN'),
        done: dryRun?.status == CommandStatus.done,
        // the REAL switch was turned on with "skip the dry run": the step stays optional, Record start comes next
        skip: _dryWaived && dryRun?.status != CommandStatus.done,
        failed: failed(dryRun),
        result: failed(dryRun)
            ? resultText(commandError(dryRun!, t), bad: true)
            : (_dryWaived && dryRun?.status != CommandStatus.done ? resultText(t('dk.real.waived')) : null),
        label: t('rb.do.DRY_RUN', {'mode': _mode}),
        onRun: dryEnabled ? () => _exec(CommandKind.dryRun, params: _modeParams(), confirm: t('rb.confirmReal')) : null,
      ),
      _Prep(
        title: t('td.flow.start'),
        done: writing,
        result: Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Wrap(
            spacing: 6,
            runSpacing: 4,
            children: [
              for (final (key, ok) in [
                ('td.flow.verified', verified),
                ('td.api.calibration', d.calibration?.isValid ?? false),
                ('td.api.simulation', simRecorded),
              ])
                StatusPill(t(key), ok ? AppColors.success : AppColors.textSecondary),
            ],
          ),
        ),
        label: t('td.flow.start'),
        onRun: startEnabled ? () => run(() => ref.read(techApiProvider).start(j.id), confirm: t('td.flow.confirmStart')) : null,
        extra: verified
            ? null
            : TechButton(
                t('dk.control.preparing'),
                small: true,
                style: CustomButtonStyle.outline,
                onPressed: disabled ? null : () => run(() => downloadPackage(ref, j.id)),
              ),
      ),
    ];
    // The step to do now: the first one not done. A step done further down (a simulation recorded earlier) keeps its tick.
    // Once writing has started there is no step left to do here; the ones not done can still be run again.
    final active = writing ? -1 : prep.indexWhere((p) => !p.done && !p.skip);
    final prepareCard = TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('rb.prepare'), tag: t('dk.ctl.stepsDone', {'n': prep.where((p) => p.done).length, 'total': prep.length})),
          for (final (i, p) in prep.indexed)
            _PrepRow(
              n: i + 1,
              step: p,
              state: i == active ? _PrepState.active : (active < 0 || i < active || p.done ? _PrepState.past : _PrepState.later),
              last: i == prep.length - 1,
              redo: t(p.failed ? 'dk.ctl.retry' : 'dk.ctl.redo'),
            ),
        ],
      ),
    );

    final historyCard = TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: () => setState(() => _showHistory = !_showHistory),
              icon: Icon(_showHistory ? Icons.expand_less_rounded : Icons.expand_more_rounded, size: 18),
              label: Text(t('rb.history', {'n': commands.length})),
            ),
          ),
          if (_showHistory)
            for (final c in commands)
              Container(
                padding: const EdgeInsets.symmetric(vertical: 10),
                decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: AppColors.divider))),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(child: Text('${jobStamp(t, c.createdAt)} · ${_label(t, 'rb.kind.${c.kind.code}', c.kind.code)}', style: const TextStyle(fontSize: 14))),
                        Flexible(
                          child: Align(
                            alignment: Alignment.centerRight,
                            child: StatusPill(
                              _label(t, 'rb.cmd.${c.status.code}', c.status.code),
                              c.status == CommandStatus.done
                                  ? AppColors.success
                                  : (c.status == CommandStatus.failed || c.status == CommandStatus.expired ? AppColors.error : AppColors.textSecondary),
                            ),
                          ),
                        ),
                      ],
                    ),
                    if (c.status != CommandStatus.done && (c.errorCode != null || c.errorMessage != null))
                      resultText(commandError(c, t)),
                  ],
                ),
              ),
        ],
      ),
    );

    final doneCard = !robotDone
        ? null
        : TechCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(
                  children: [
                    const Icon(Icons.check_circle_rounded, size: 22, color: AppColors.success),
                    const SizedBox(width: 10),
                    Expanded(child: Text(t('dk.ctl.doneTitle'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600))),
                  ],
                ),
                const SizedBox(height: 6),
                Text(t('dk.ctl.doneBody'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
                const SizedBox(height: 12),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  TechButton(t('dk.ctl.backToFinish'), icon: Icons.arrow_back_rounded, onPressed: () => context.go(jobPath(j.id))),
                  rewriteButton,
                ]),
                const SizedBox(height: 6),
                Text(t('dk.ctl.rewriteHelp'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
              ],
            ),
          );
    final sketchCard = JobSketchCard(jobId: j.id, verifiedPages: verified ? verifiedPack.pages : null);

    final page = TechPage(
      title: '$code · ${t('td.api.jobId', {'id': j.id})}',
      subtitle: [j.robotCode, d.paper, d.pen, d.ink].whereType<String>().where((s) => s.isNotEmpty).map(t.tn).join(' · '),
      actions: [
        TechButton(t('td.api.back'), small: true, style: CustomButtonStyle.outline, icon: Icons.arrow_back_rounded, onPressed: () => context.go(jobPath(j.id))),
        TechButton(t('td.api.reload'), small: true, style: CustomButtonStyle.outline, onPressed: () => reloadTechData(ref)),
      ],
      body: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          feedback,
          FlowMessages(busy: flowBusy, error: flowError, notice: flowNotice),
          // The operator code, at the top of the page: filled in by the LOAD, needed by Dry run and Run.
          Align(
            alignment: Alignment.centerLeft,
            child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 560), child: authField),
          ),
          const SizedBox(height: 16),
          // how long the robot has written this job so far (writing runs only), refreshed while it writes
          WritingTimeCard(jobId: j.id),
          LayoutBuilder(builder: (context, c) {
            // Left: what the arm does (3D view, Run / Pause / Stop and the link status under it, history, advanced).
            // Right: the sketch being written, then the steps before writing.
            if (c.maxWidth < 980) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (doneCard != null) ...[doneCard, const SizedBox(height: 16)],
                  viewer,
                  if (!compact) ...[const SizedBox(height: 12), runButtons],
                  const SizedBox(height: 12),
                  statusBar,
                  const SizedBox(height: 16),
                  toolsCard,
                  const SizedBox(height: 16),
                  sketchCard,
                  const SizedBox(height: 16),
                  prepareCard,
                  const SizedBox(height: 16),
                  historyCard,
                  const SizedBox(height: 16),
                  advancedCard,
                ],
              );
            }
            return Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      viewer,
                      const SizedBox(height: 12),
                      runButtons,
                      const SizedBox(height: 12),
                      statusBar,
                      if (doneCard != null) ...[const SizedBox(height: 16), doneCard],
                      const SizedBox(height: 16),
                      toolsCard,
                      const SizedBox(height: 16),
                      historyCard,
                      const SizedBox(height: 16),
                      advancedCard,
                    ],
                  ),
                ),
                const SizedBox(width: 16),
                SizedBox(
                  width: 400,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [sketchCard, const SizedBox(height: 16), prepareCard],
                  ),
                ),
              ],
            );
          }),
        ],
      ),
    );
    if (!compact) return page;
    // On a phone the Run, Pause and Stop buttons stay in reach while the page scrolls.
    return Column(
      children: [
        Expanded(child: page),
        Container(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
          decoration: const BoxDecoration(
            color: AppColors.background,
            border: Border(top: BorderSide(color: AppColors.divider)),
          ),
          child: runButtons,
        ),
      ],
    );
  }
}

class _Bar extends StatelessWidget {
  final double value;
  final String label;
  const _Bar(this.value, {required this.label});

  @override
  Widget build(BuildContext context) => Semantics(
        label: label,
        value: '${(value * 100).round()}%',
        child: ClipRRect(
          borderRadius: BorderRadius.circular(6),
          child: SizedBox(
            height: 6,
            child: Stack(
              children: [
                Container(color: AppColors.primaryLight),
                FractionallySizedBox(widthFactor: value.clamp(0.0, 1.0), child: Container(color: const Color(0xFF6FBF8B))),
              ],
            ),
          ),
        ),
      );
}

class _BigButton extends StatelessWidget {
  final String label;
  final IconData icon;
  final Color bg;
  final Color fg;
  final Color? border;
  final VoidCallback? onTap;
  const _BigButton({required this.label, required this.icon, required this.bg, required this.fg, this.border, this.onTap});

  @override
  Widget build(BuildContext context) => MouseRegion(
        cursor: onTap == null ? SystemMouseCursors.forbidden : SystemMouseCursors.click,
        child: Pressable(
          onTap: onTap,
          semanticLabel: label,
          child: Container(
            constraints: const BoxConstraints(minHeight: 64),
            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 8),
            decoration: BoxDecoration(
              color: bg,
              borderRadius: BorderRadius.circular(TechRadius.control),
              border: border == null ? null : Border.all(color: border!, width: 1.2),
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(icon, size: 20, color: fg),
                const SizedBox(height: 4),
                Text(label, textAlign: TextAlign.center, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: fg)),
              ],
            ),
          ),
        ),
      );
}

enum _PrepState { past, active, later }

/// One step before writing: what it is, whether it is done, its result line and its action.
/// The agent's refusal of a job calibrated before the TCP was last saved on this workstation.
const tcpStaleCode = 'CALIBRATION_BEFORE_TCP_CHANGE';

/// [result] with the recalibrate button under it, when there is one.
Widget? _withRecalibrate(Widget? result, Widget? button) => button == null
    ? result
    : Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [?result, const SizedBox(height: 8), button],
      );

class _Prep {
  final String title;
  final String? help;
  final bool done, failed;
  final Widget? result;
  final String label;
  final VoidCallback? onRun;
  final Widget? extra;

  /// A step whose own widget is its action (the REAL switch): shown in place of the button, also once the step is done.
  final Widget? action;

  /// Not done but not the step to do now either (REAL where this computer cannot switch it).
  final bool skip;
  const _Prep({
    required this.title,
    this.help,
    required this.done,
    this.failed = false,
    this.result,
    required this.label,
    this.onRun,
    this.extra,
    this.action,
    this.skip = false,
  });
}

/// A step of the Prepare card as a vertical stepper: a marker with a line down to the next step, then the title and result.
/// Only the active step carries a full button; a step behind can be run again with a small one; steps ahead wait greyed.
class _PrepRow extends StatelessWidget {
  final int n;
  final _Prep step;
  final _PrepState state;
  final bool last;
  final String redo;
  const _PrepRow({required this.n, required this.step, required this.state, required this.last, required this.redo});

  @override
  Widget build(BuildContext context) {
    final active = state == _PrepState.active;
    // A step with its own widget (the REAL switch) never waits greyed: moving the arm to the ready pose needs REAL on, and
    // the check before writing refuses until the arm is there (START_ORIENTATION_MISMATCH), so REAL must be reachable first.
    final later = state == _PrepState.later && step.action == null;
    final Color ring = step.done ? AppColors.ink : (step.failed ? AppColors.error : (active ? AppColors.ink : AppColors.border));
    final marker = Container(
      width: 28,
      height: 28,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: step.done ? AppColors.ink : AppColors.surface,
        shape: BoxShape.circle,
        border: Border.all(color: ring, width: active ? 2 : 1.4),
      ),
      child: step.done
          ? const Icon(Icons.check_rounded, size: 16, color: AppColors.onInk)
          : step.failed
              ? const Icon(Icons.priority_high_rounded, size: 15, color: AppColors.error)
              : Text('$n', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: later ? AppColors.textTertiary : AppColors.textPrimary)),
    );
    final title = Text(
      step.title,
      style: TextStyle(
        fontSize: 14,
        height: 1.3,
        fontWeight: active ? FontWeight.w700 : FontWeight.w600,
        color: later ? AppColors.textTertiary : AppColors.textPrimary,
      ),
    );
    final again = state == _PrepState.past && step.onRun != null
        ? TextButton(
            onPressed: step.onRun,
            style: TextButton.styleFrom(
              minimumSize: const Size(0, 32),
              padding: const EdgeInsets.symmetric(horizontal: 10),
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              visualDensity: VisualDensity.compact,
            ),
            child: Text(redo, style: const TextStyle(fontSize: 13)),
          )
        : null;
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            width: 28,
            child: Column(
              children: [
                marker,
                if (!last)
                  Expanded(
                    child: Center(
                      child: Container(
                        width: 1.4,
                        margin: const EdgeInsets.symmetric(vertical: 4),
                        color: step.done ? AppColors.ink : AppColors.border,
                      ),
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Padding(
              padding: EdgeInsets.only(top: again == null ? 4 : 0, bottom: last ? 0 : 18),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(children: [Expanded(child: title), ?again]),
                  if (!later) ?step.result,
                  if (step.action != null && !later) ...[
                    if (active && step.help != null) ...[
                      const SizedBox(height: 4),
                      Text(step.help!, style: const TextStyle(fontSize: 12, height: 1.4, color: AppColors.textSecondary)),
                    ],
                    const SizedBox(height: 8),
                    step.action!,
                  ] else if (active) ...[
                    if (step.help != null) ...[
                      const SizedBox(height: 4),
                      Text(step.help!, style: const TextStyle(fontSize: 12, height: 1.4, color: AppColors.textSecondary)),
                    ],
                    const SizedBox(height: 10),
                    Wrap(spacing: 8, runSpacing: 8, children: [?step.extra, TechButton(step.label, small: true, onPressed: step.onRun)]),
                  ],
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

String _capital(String s) => s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);
