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
import '../widgets/last_run_summary.dart';
import '../widgets/ready_board.dart';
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
/// Agent on the workstation pulls and runs them on the real arm. What writing needs (LOAD, REAL on, PREFLIGHT, DRY_RUN pen up)
/// is a board of conditions, not a sequence; mounting the pen is optional. Then start writing, RUN, PAUSE, RESUME, STOP. A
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
  /// job's robot: its tile then shows the workstation command and does not hold up the start of writing.
  bool? _realOn;
  /// REAL is on for this job with the pen-up dry run waived: that condition counts as met.
  bool _dryWaived = false;

  /// The tile the technician opened; null follows the next one to do.
  String? _picked;

  /// Keeps the one REAL switch alive (it tells whether REAL is on) while its tile is closed.
  final _realKey = GlobalKey();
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
          _picked = null;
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
  Future<void> _penMount(String corner) async {
    final t = ref.read(tProvider);
    final name = t('dk.ctl.corner.$corner');
    final done = await _exec(CommandKind.alignStart,
        params: _modeParams({'corner': corner}), confirm: t('dk.ctl.penAsk', {'corner': name}), doneText: t('dk.ctl.penDone', {'corner': name}));
    // the clamp is on the paper now: the next thing is the way back up
    if (mounted && done?.status == CommandStatus.done) setState(() => _picked = 'pose');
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

    final viewer = RobotView3D(robotId: robotId, robotCode: j.robotCode, height: compact ? 220 : 420);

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
        onPressed: !goEnabled ? null : () => _exec(CommandKind.run, params: _modeParams({'restart': true}), confirm: t('dk.ctl.restartAsk')));
    final rewriteButton = TechButton(t('dk.ctl.rewrite'), small: true, style: CustomButtonStyle.outline,
        onPressed: rewriteEnabled
            ? () => _exec(CommandKind.run, params: _modeParams({'restart': true}), confirm: t('dk.ctl.rewriteAsk'))
            : null);
    // owner 2026-12-22: every way to go on stays in Tools beside "Back to the ready pose", dimmed while it cannot be used.
    final canResume = paused && stopEnabled && !simStale;
    final offerRewrite = alreadyWritten && !robotDone;
    final resumeHelp = robotDone
        ? null
        : partial != null
            ? 'dk.ctl.resumeHelp'
            : unknownOutcome
                ? 'dk.ctl.unknownHelp'
                : planChanged
                    ? 'dk.ctl.planChangedHelp'
                    : alreadyWritten
                        ? 'dk.ctl.rewriteHelp'
                        : null;
    final resumeButtons = [
      TechButton(t('rb.do.RESUME'), small: true, style: CustomButtonStyle.outline,
          onPressed: canResume ? () => _control(CommandKind.resume) : null),
      TechButton(
          partial == null ? t('dk.ctl.redoAny') : t('dk.ctl.redoStroke', {'n': (partial[0] as num).toInt() + 1}),
          small: true, style: CustomButtonStyle.outline,
          onPressed: goEnabled && partial != null ? () => goFrom((partial[0] as num).toInt()) : null),
      TechButton(
          partial == null ? t('dk.ctl.skipAny') : t('dk.ctl.skip', {'n': (partial[1] as num).toInt() + 1}),
          small: true, style: CustomButtonStyle.outline,
          onPressed: goEnabled && partial != null ? () => goFrom((partial[1] as num).toInt(), ask: t('dk.ctl.skipAsk')) : null),
      if (unknownOutcome)
        TechButton(t('dk.ctl.sawPaper'), small: true, style: CustomButtonStyle.outline,
            onPressed: goEnabled ? () => goFrom(null, confirmUnknown: true, ask: t('dk.ctl.sawPaperAsk')) : null),
      if (!robotDone && (partial != null || unknownOutcome || planChanged)) restartButton,
      if (offerRewrite) rewriteButton,
    ];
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
          // Resume is in Tools; on a phone it also takes this place, in reach while the page scrolls.
          child: paused && compact
              ? _BigButton(
                  label: t('rb.do.RESUME'),
                  icon: Icons.play_arrow_outlined,
                  bg: AppColors.surface,
                  fg: AppColors.textPrimary,
                  border: AppColors.border,
                  onTap: canResume ? () => _control(CommandKind.resume) : null,
                )
              : _BigButton(
                  label: t('rb.do.PAUSE'),
                  icon: Icons.pause_rounded,
                  bg: AppColors.surface,
                  fg: AppColors.textPrimary,
                  border: AppColors.border,
                  onTap: stopEnabled && !paused ? () => _control(CommandKind.pause) : null,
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
            // Its own Material: the card's colour would hide the ink of a tap.
            Material(
              type: MaterialType.transparency,
              child: CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                controlAffinity: ListTileControlAffinity.leading,
                value: _confirmUnknown,
                onChanged: (v) => setState(() => _confirmUnknown = v ?? false),
                title: Text(t('rb.confirmUnknown'), style: const TextStyle(fontSize: 13)),
              ),
            ),
            if (last != null && !busy) ...[
              const SizedBox(height: 8),
              Text(t('rb.lastRun'), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
              if (last['refused'] case final Map<String, dynamic> r) errorText('${r['code']}: ${r['message']}'),
              if (last['error'] case final String e) errorText(e),
              const SizedBox(height: 4),
              LastRunSummary(last: last),
            ],
          ],
        ],
      ),
    );

    // Tools (owner request 2026-11-29): back to the ready pose and the pen change at a sheet corner, as on the workstation page.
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
          TechButton(
            t('dk.ctl.home'),
            expand: true,
            icon: Icons.vertical_align_top_rounded,
            onPressed: homeEnabled ? () => _home(robotId, busy: busy) : null,
          ),
          const SizedBox(height: 12),
          if (resumeHelp != null) ...[Text(t(resumeHelp), style: warn), const SizedBox(height: 8)],
          Wrap(spacing: 8, runSpacing: 8, children: resumeButtons),
        ],
      ),
    );
    // Mount the pen: the clamp comes down at a sheet corner, the pen is fitted there, then Back to the ready pose. Never
    // required (owner 2026-12-22): the paper was measured already, so start writing does not wait for this move.
    final penAction = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (busy && loaded != null) ...[Text(t('dk.ctl.penBusy'), style: warn), const SizedBox(height: 6)],
        Wrap(spacing: 8, runSpacing: 8, children: [
          for (final c in const ['TL', 'TR', 'BL', 'BR'])
            TechButton(
              _capital(t('dk.ctl.corner.$c')),
              small: true,
              style: CustomButtonStyle.outline,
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
    // What writing needs, as conditions that depend on each other (owner 2026-12-22): each tile says how it stands now.
    ReadyState stateOf({required bool ok, bool bad = false, bool wait = false, CommandKind? kind}) =>
        kind != null && _pending?.kind == kind
            ? ReadyState.busy
            : ok
                ? ReadyState.ok
                : bad
                    ? ReadyState.bad
                    : wait
                        ? ReadyState.wait
                        : ReadyState.todo;
    const gap = SizedBox(height: 10);
    // REAL is off for sure (null: this computer cannot tell, the agent then answers for itself)
    final realOff = _realOn == false;
    final notLoaded = [if (loaded == null) 'plan'];
    final needsReal = [...notLoaded, if (realOff) 'real'];
    String waitWord(List<String> missing) => t(missing.first == 'plan' ? 'dk.ready.waitJob' : 'dk.ready.waitReal');

    final checkOk = pre?['ok'] == true && simRecorded && !simStale;
    final checkBad = (pre != null && pre['ok'] != true) || failed(preflight) || simStale || j.simulationPassed == false;
    final toRecord = pre?['ok'] == true && (!simRecorded || simStale);
    // A dry run counts for the plan it ran: a job loaded again with another plan needs a new one (the agent compares the
    // same digest and would refuse the run).
    final dryLoad = dryRun == null
        ? null
        : commands
            .where((c) =>
                c.jobId == j.id && c.kind == CommandKind.load && c.status == CommandStatus.done && !c.createdAt.isAfter(dryRun.createdAt))
            .firstOrNull;
    final digest = loadResult['plan_digest'], dryDigest = dryLoad?.result?['plan_digest'];
    final dryStale = digest != null && dryDigest != null && digest != dryDigest;
    final dryRan = dryRun?.status == CommandStatus.done && !dryStale;
    final homeButton = TechButton(
      t('dk.ctl.home'),
      small: true,
      icon: Icons.vertical_align_top_rounded,
      style: CustomButtonStyle.outline,
      onPressed: homeEnabled ? () => _home(robotId, busy: busy) : null,
    );
    final poseCode = '${pre?['code'] ?? preflight?.errorCode}';
    final poseWrong = checkBad && _poseCodes.contains(poseCode);
    // Where the last finished move of this job left the arm.
    final lastMove = commands
        .where((c) =>
            c.jobId == j.id &&
            c.status == CommandStatus.done &&
            const [CommandKind.alignStart, CommandKind.dryRun, CommandKind.run].contains(c.kind))
        .firstOrNull;
    final atCorner = lastMove?.kind == CommandKind.alignStart && lastMove?.params['corner'] != null;
    final atHome = lastMove?.kind == CommandKind.alignStart && !atCorner;

    final planState = stateOf(ok: loaded != null && validationErrors == null, bad: failed(load) || validationErrors != null, wait: !canLoad, kind: CommandKind.load);
    final checkState = stateOf(ok: checkOk, bad: checkBad, wait: loaded == null, kind: CommandKind.preflight);
    final dryState = stateOf(ok: dryRan || _dryWaived, bad: failed(dryRun), wait: needsReal.isNotEmpty, kind: CommandKind.dryRun);
    final realState = _realOn == null && loaded != null
        ? ReadyState.idle
        : stateOf(ok: _realOn == true, wait: loaded == null);
    final realSwitch = RealSwitch(
      key: _realKey,
      jobId: j.id,
      robotId: robotId,
      fallback: CopyCommand(command: realEnableCommand(j.id)),
      onChanged: (on) => setState(() {
        _realOn = on;
        if (on == true) _picked = null;
      }),
      onWaived: (w) => setState(() => _dryWaived = w),
      suggestWaive: d.positionProven,
    );
    final showSwitch = loaded != null || _realOn == true;

    final items = <ReadyItem>[
      ReadyItem(
        id: 'plan',
        name: t('dk.ready.plan'),
        state: planState,
        word: t(switch (planState) {
          ReadyState.ok => 'dk.ready.loaded',
          ReadyState.bad => 'dk.ready.failed',
          ReadyState.wait => 'dk.ready.needCal',
          ReadyState.busy => 'dk.ready.running',
          _ => 'dk.ready.notLoaded',
        }),
        help: t(canLoad ? 'rb.help.LOAD' : 'rb.help.loadBlocked'),
        body: [
          if (loaded != null) resultText(loadSummary),
          for (final line in validationErrors ?? const <String>[]) resultText(line, bad: true),
          if (loaded == null && failed(load)) resultText(commandError(load!, t), bad: true),
          gap,
          // owner 2026-11-30: one button loads the job and runs the check before writing (it needs no REAL switch)
          TechButton(
            t(loaded != null ? 'dk.ctl.redo' : 'dk.ctl.loadCheck'),
            small: true,
            style: loaded != null ? CustomButtonStyle.outline : CustomButtonStyle.primary,
            onPressed: loadEnabled
                ? () async {
                    final c = await _exec(CommandKind.load);
                    if (c?.status != CommandStatus.done || !mounted) return;
                    final p = await _exec(CommandKind.preflight, params: {'mode': _mode});
                    await checkThenRecord(c, p);
                  }
                : null,
          ),
        ],
      ),
      ReadyItem(
        id: 'real',
        name: 'REAL',
        state: realState,
        word: t(switch (realState) {
          ReadyState.ok => 'dk.ready.on',
          ReadyState.idle => 'dk.ready.atStation',
          ReadyState.wait => 'dk.ready.waitJob',
          _ => 'dk.ready.off',
        }),
        help: t('dk.ws.desc.real'),
        missing: _realOn == true ? const [] : notLoaded,
        body: [if (showSwitch) ...[gap, realSwitch]],
      ),
      ReadyItem(
        id: 'check',
        name: t('rb.kind.PREFLIGHT'),
        state: checkState,
        word: t(switch (checkState) {
          ReadyState.ok => 'dk.ready.passed',
          ReadyState.bad => simStale ? 'dk.ready.again' : 'dk.ready.failed',
          ReadyState.wait => 'dk.ready.waitJob',
          ReadyState.busy => 'dk.ready.running',
          _ => 'dk.ready.notChecked',
        }),
        help: t('dk.ctl.checkHelp'),
        missing: checkOk ? const [] : notLoaded,
        body: [
          ?_withRecalibrate(
            pre != null
                ? (pre['ok'] == true
                    ? (simStale
                        ? resultText(t('rb.simStale'), bad: true)
                        : (pre['moves'] == null ? null : resultText(t('rb.preflightOk', {'n': pre['moves'], 'mode': _mode}))))
                    : resultText('${pre['code']}: ${pre['message']}', bad: true))
                : (failed(preflight) ? resultText(commandError(preflight!, t), bad: true) : null),
            recalibrate,
          ),
          if (loaded != null) ...[
            gap,
            Wrap(spacing: 8, runSpacing: 8, children: [
              // A check that passed but whose result did not reach the server (a network error) is recorded again from here.
              TechButton(
                toRecord ? t('rb.do.record') : t(checkOk ? 'dk.ctl.redo' : 'rb.do.PREFLIGHT', {'mode': _mode}),
                small: true,
                style: checkOk ? CustomButtonStyle.outline : CustomButtonStyle.primary,
                onPressed: toRecord
                    ? (recordEnabled ? recordSimulation : null)
                    : preflightEnabled
                        ? () async => checkThenRecord(loaded, await _exec(CommandKind.preflight, params: {'mode': _mode}))
                        : null,
              ),
              // refused for where the arm stands: the way out is one button away
              if (poseWrong) homeButton,
            ]),
          ],
        ],
      ),
      ReadyItem(
        id: 'dry',
        name: t('rb.kind.DRY_RUN'),
        state: dryState,
        word: dryState == ReadyState.wait
            ? waitWord(needsReal)
            : t(switch (dryState) {
                ReadyState.ok => dryRan ? 'dk.ready.ran' : 'dk.ready.skipped',
                ReadyState.bad => 'dk.ready.failed',
                ReadyState.busy => 'dk.ready.running',
                _ => dryStale ? 'dk.ready.again' : 'dk.ready.notRun',
              }),
        help: t('rb.help.DRY_RUN'),
        missing: dryState == ReadyState.ok ? const [] : needsReal,
        body: [
          if (failed(dryRun)) resultText(commandError(dryRun!, t), bad: true) else if (_dryWaived && !dryRan) resultText(t('dk.real.waived')),
          if (needsReal.isEmpty) ...[
            gap,
            TechButton(
              t(dryRan ? 'dk.ctl.redo' : 'rb.do.DRY_RUN', {'mode': _mode}),
              small: true,
              style: dryState == ReadyState.ok ? CustomButtonStyle.outline : CustomButtonStyle.primary,
              onPressed: dryEnabled ? () => _exec(CommandKind.dryRun, params: _modeParams(), confirm: t('rb.confirmReal')) : null,
            ),
          ],
        ],
      ),
      ReadyItem(
        id: 'pen',
        name: t('dk.ctl.penStep'),
        optional: true,
        state: needsReal.isNotEmpty ? ReadyState.wait : ReadyState.idle,
        word: needsReal.isNotEmpty ? waitWord(needsReal) : t('dk.ready.optional'),
        missing: needsReal,
        body: [if (needsReal.isEmpty) penAction],
      ),
      ReadyItem(
        id: 'pose',
        name: t('dk.ready.pose'),
        optional: true,
        state: needsReal.isNotEmpty ? ReadyState.wait : (atCorner ? ReadyState.todo : (atHome ? ReadyState.ok : ReadyState.idle)),
        word: needsReal.isNotEmpty
            ? waitWord(needsReal)
            : t(atCorner ? 'dk.ready.atCorner' : (atHome ? 'dk.ready.atHome' : 'dk.ready.optional')),
        missing: needsReal,
        body: [if (needsReal.isEmpty) homeButton],
      ),
    ];
    // Once writing has started the agent checks the plan again by itself at RUN: only a check that failed still counts here.
    final blocking = [
      for (final i in items)
        if (!i.optional && !i.ok && i.state != ReadyState.idle && !(writing && i.id == 'check' && i.state != ReadyState.bad)) i,
    ];
    final ready = blocking.isEmpty && _loadable.contains(j.status);
    final next = blocking.where((i) => i.state != ReadyState.wait).firstOrNull ?? blocking.firstOrNull;
    final picked = _picked ?? (busy || robotDone ? null : (next?.id ?? (atCorner ? 'pose' : null)));
    // Written: the card above already says so and what to do next.
    final (String head, String? sub) = busy
            ? (t('dk.ready.busy'), null)
            : robotDone || !_loadable.contains(j.status)
                ? (t('rb.prepare'), null)
                : ready
                    ? (t('dk.ready.yes'), t(writing ? 'dk.ready.pressRun' : 'dk.ready.pressStart'))
                    : (t(writing ? 'dk.ready.noRun' : 'dk.ready.no'), t('dk.ready.missing', {'list': blocking.map((i) => i.name).join(', ')}));
    final prepareCard = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        ReadyBoard(
          headline: head,
          subline: sub,
          ready: ready && !busy && !robotDone,
          items: items,
          selected: picked,
          onSelect: (id) => setState(() => _picked = id),
          optionalLabel: t('dk.ready.whenNeeded'),
          missingLabel: t('dk.ready.goMissing'),
          footer: [
            if (j.status == JobStatus.preparing) ...[
              if (!verified) ...[
                TechButton(
                  t('dk.control.preparing'),
                  small: true,
                  style: CustomButtonStyle.outline,
                  onPressed: disabled ? null : () => run(() => downloadPackage(ref, j.id)),
                ),
                const SizedBox(height: 8),
              ] else if (ready && !d.canStart) ...[
                Text(t('dk.ready.cannotStart'), style: warn),
                const SizedBox(height: 8),
              ],
              TechButton(
                t('td.flow.start'),
                expand: true,
                onPressed: ready && startEnabled
                    ? () => run(() => ref.read(techApiProvider).start(j.id), confirm: t('td.flow.confirmStart'))
                    : null,
              ),
            ],
          ],
        ),
        // the closed REAL tile: its switch stays mounted, so the board knows when REAL goes on, off or expires
        if (!(picked == 'real' && showSwitch)) Offstage(child: realSwitch),
      ],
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
                  rewriteButton,
                ]),
                const SizedBox(height: 6),
                Text(t('dk.ctl.rewriteHelp'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
              ],
            ),
          );
    // Written: recorded right here, beside the clock (owner 2026-12-22). The backend wants every copy written first.
    final written = ref.watch(jobWritingTimeProvider(j.id)).valueOrNull?.wrote(d.quantity) ?? false;
    final finishButton = j.status != JobStatus.writing || busy || !(robotDone || written)
        ? null
        : Tooltip(
            message: written ? '' : t('dk.ws.why.finish'),
            child: TechButton(
              t('td.flow.finish'),
              icon: Icons.check_rounded,
              onPressed: disabled || !written
                  ? null
                  : () async {
                      final ok = await run(() => ref.read(techApiProvider).finish(j.id), confirm: t('td.flow.confirmFinish'));
                      if (ok && context.mounted) context.go(jobPath(j.id)); // opens on QC, the next step
                    },
            ),
          );

    final page = TechPage(
      title: '$code · ${t('td.api.jobId', {'id': j.id})}',
      subtitle: [j.robotCode, d.paper, d.pen, d.ink].whereType<String>().where((s) => s.isNotEmpty).map(t.tn).join(' · '),
      actions: [
        JobSketchButton(jobId: j.id, verifiedPages: verified ? verifiedPack.pages : null),
        TechButton(t('td.api.back'), small: true, style: CustomButtonStyle.outline, icon: Icons.arrow_back_rounded, onPressed: () => context.go(jobPath(j.id))),
        TechButton(t('td.api.reload'), small: true, style: CustomButtonStyle.outline, onPressed: () => reloadTechData(ref)),
      ],
      body: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          feedback,
          FlowMessages(busy: flowBusy, error: flowError),
          // The operator code, at the top of the page: filled in by the LOAD, needed by Dry run and Run.
          Align(
            alignment: Alignment.centerLeft,
            child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 560), child: authField),
          ),
          const SizedBox(height: 16),
          // how far the run is and how long it has taken, live
          WritingTimeCard(jobId: j.id, live: robotLiveProvider(robotId), commands: commands, action: finishButton),
          LayoutBuilder(builder: (context, c) {
            // Left: what the arm does (3D view, Run / Pause / Stop and the link status under it, history, advanced).
            // Right: what writing needs.
            if (c.maxWidth < 980) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (doneCard != null) ...[doneCard, const SizedBox(height: 16)],
                  viewer,
                  if (!compact) ...[const SizedBox(height: 12), runRow],
                  const SizedBox(height: 12),
                  statusBar,
                  const SizedBox(height: 16),
                  toolsCard,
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
                      runRow,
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
                  child: prepareCard,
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
          child: runRow,
        ),
      ],
    );
  }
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

/// The agent's refusal of a job calibrated before the TCP was last saved on this workstation.
const tcpStaleCode = 'CALIBRATION_BEFORE_TCP_CHANGE';

/// The check refused for where the arm stands now: Back to the ready pose solves it.
const _poseCodes = {'START_ORIENTATION_MISMATCH', 'START_POSE_UNSAFE', 'START_OUTSIDE_WORKSPACE', 'INVALID_START_POSE'};

/// [result] with the recalibrate button under it, when there is one.
Widget? _withRecalibrate(Widget? result, Widget? button) => button == null
    ? result
    : Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [?result, const SizedBox(height: 8), button],
      );

String _capital(String s) => s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);
