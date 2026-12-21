import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/activity.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/notification.dart';
import 'package:ai_vhrs_mobile/features/tech/data/robot_api.dart';
import 'package:ai_vhrs_mobile/features/tech/data/tech_api.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/job.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/robot.dart';
import 'package:ai_vhrs_mobile/features/tech/i18n/tech_strings.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/job_photos_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/robot_control_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/job_setup.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/robot_view_3d.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_ui.dart';

TechJobDetail _detail(JobStatus status, {bool sim = true}) => TechJobDetail(
      job: TechJob(
        id: 276,
        orderId: 9,
        orderCode: 'VHRS-SEED02',
        robotId: 46,
        robotCode: 'FR3-01',
        technicianId: 4,
        technicianName: 'Tech',
        status: status,
        isRewrite: false,
        slotStart: DateTime.utc(2026, 10, 23),
        slotEnd: DateTime.utc(2026, 10, 23, 1),
        durationMin: 25,
        downloadedAt: DateTime.utc(2026, 10, 23),
        simulationPassed: sim ? true : null,
        packageHash: 'abc',
      ),
      orderType: 'OT3_TEMPLATE',
      quantity: 1,
      canStart: true,
      incidents: const [],
      calibration: Calibration(id: 1, isValid: true, createdAt: DateTime.utc(2026)),
    );

RobotCommand _command(CommandKind kind, CommandStatus status, {Map<String, dynamic>? result, String? errorCode}) => RobotCommand(
      id: 'c-${kind.code}',
      robotId: 46,
      jobId: 276,
      kind: kind,
      params: const {},
      status: status,
      result: result,
      errorCode: errorCode,
      createdAt: DateTime.utc(2026, 10, 23),
      expiresAt: DateTime.utc(2026, 10, 23, 1),
    );

class _Robot implements RobotApi {
  final sent = <(CommandKind, Map<String, dynamic>)>[];

  @override
  Future<RobotCommand> sendCommand(CommandKind kind, {int? jobId, int? robotId, Map<String, dynamic> params = const {}}) async {
    sent.add((kind, params));
    return _command(kind, CommandStatus.done);
  }

  @override
  Future<RobotCommand> waitCommand(RobotCommand cmd, {void Function(RobotCommand)? onUpdate, bool Function()? cancelled, Duration every = Duration.zero}) async => cmd;

  @override
  Future<ViewTicket> viewTicket(int robotId) async => const ViewTicket(url: 'https://x/viewer', expiresIn: 3600);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Api implements TechApi {
  final events = <(int, ClientEvent, Map<String, dynamic>?)>[];

  @override
  Future<JobEvent> postEvent(int id, ClientEvent event,
      {double? progressPct, int? strokeIndex, Map<String, num>? forceSummary, Map<String, dynamic>? payload}) async {
    events.add((id, event, payload));
    throw StateError('no event in this test');
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

LiveView _live({bool online = true, bool busy = false, List<String> modes = const ['REAL']}) => LiveView(
      Live(robotId: 46, robotCode: 'FR3-01', online: online, status: AgentStatus(busy: busy, enabledModes: modes), lastSeq: 1, frames: const []),
      null,
    );

Future<_Robot> _pumpControl(
  WidgetTester tester, {
  JobStatus status = JobStatus.preparing,
  LiveView? live,
  List<RobotCommand> commands = const [],
  Size size = const Size(1440, 1400),
  TechApi? api,
}) async {
  // A fresh ProviderScope each call: overrides of a scope already mounted are not replaced.
  await tester.pumpWidget(const SizedBox());
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  FlutterSecureStorage.setMockInitialValues({});
  SharedPreferences.setMockInitialValues({'aivhrs-lang': 'en'});
  final prefs = await SharedPreferences.getInstance();
  final robot = _Robot();
  final router = GoRouter(routes: [
    GoRoute(path: '/', builder: (_, _) => const Scaffold(body: RobotControlScreen(jobId: 276))),
    GoRoute(path: '/tech/jobs/:id', builder: (_, s) => Text('job ${s.pathParameters['id']} step ${s.uri.queryParameters['step']}')),
  ]);
  addTearDown(router.dispose);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      // The header's notification bell: no call to the real backend from a test.
      notificationsProvider.overrideWith((ref) => Stream.value(const NotificationPage(items: [], unreadCount: 0))),
      robotApiProvider.overrideWithValue(robot),
      if (api != null) techApiProvider.overrideWithValue(api),
      techJobProvider.overrideWith((ref, id) => Stream.value(_detail(status))),
      techJobsProvider.overrideWith((ref) => Stream.value(const [])),
      robotStatusProvider.overrideWith((ref) => Stream.value(const [])),
      robotLiveProvider.overrideWith((ref, id) => Stream.value(live ?? _live())),
      jobCommandsProvider.overrideWith((ref, id) async => commands),
      jobEventsProvider.overrideWith((ref, id) async => const []),
      jobWritingTimeProvider.overrideWith((ref, id) => Stream.value(WritingTime.fromJson(const {'runs': [], 'total': {}}))),
      jobPhotosProvider.overrideWith((ref, id) => Stream.value(const [])),
      jobQualityProvider.overrideWith((ref, id) async => const []),
      // The AI check of photos is off here: no call to the real backend.
      aiCheckStatusProvider.overrideWith((ref) async => const AiCheckStatus()),
      robotWebViewProvider.overrideWithValue((url) => Text('3D $url')),
      // The sketch beside the console: an older server without /reference, no call to the real backend.
      jobReferenceProvider.overrideWith((ref, id) => Stream<JobReference>.error(StateError('no /reference'))),
    ],
    child: MaterialApp.router(routerConfig: router),
  ));
  await tester.pumpAndSettle();
  return robot;
}

void main() {
  setUpAll(() async {
    for (final l in Lang.values) {
      await initializeDateFormatting(l.locale);
    }
  });

  group('robot control', () {
    testWidgets('shows the 3D page from the backend, on desktop and phone', (tester) async {
      await _pumpControl(tester);
      expect(find.text('3D https://x/viewer'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await _pumpControl(tester, size: const Size(390, 844));
      expect(find.text('3D https://x/viewer'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('an offline agent locks every command', (tester) async {
      final robot = await _pumpControl(tester, live: _live(online: false));
      await tester.tap(find.text('Load job'), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(robot.sent, isEmpty);
    });

    testWidgets('one button loads the job and then runs the check before writing (owner 2026-11-30)', (tester) async {
      final robot = await _pumpControl(tester);
      await tester.tap(find.text(const T(Lang.en)('dk.ctl.loadCheck')));
      await tester.pumpAndSettle();
      expect(robot.sent.first.$1, CommandKind.load);
      expect(robot.sent.map((s) => s.$1), [CommandKind.load, CommandKind.preflight]);
    });

    testWidgets('Run needs a loaded job and the operator code; the code comes in with the LOAD, Run still asks', (tester) async {
      const t = T(Lang.en);
      // No LOAD yet: Run stays locked and the field is empty.
      final idle = await _pumpControl(tester, status: JobStatus.writing);
      await tester.tap(find.text(t('rb.kind.RUN')), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(idle.sent, isEmpty);
      expect(tester.widget<TextFormField>(find.byType(TextFormField).first).controller!.text, '');

      final robot = await _pumpControl(
        tester,
        status: JobStatus.writing,
        commands: [_command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'})],
      );
      // Filled in from the LOAD (owner, 2026-11-27), with a line saying where it came from.
      expect(tester.widget<TextFormField>(find.byType(TextFormField).first).controller!.text, 'AUTHORIZE-276-X');
      expect(find.text(t('dk.ctl.authFilled')), findsOneWidget);
      await tester.tap(find.text(t('rb.kind.RUN')));
      await tester.pumpAndSettle();
      // Asks first: nothing moves until the operator confirms.
      expect(robot.sent, isEmpty);
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(robot.sent.single.$1, CommandKind.run);
      expect(robot.sent.single.$2, {'mode': 'REAL', 'authorization': 'AUTHORIZE-276-X'});
    });

    testWidgets('after a stop in the middle: two buttons say where to go on from, no number to type (owner 2026-11-30)', (tester) async {
      const t = T(Lang.en);
      final robot = await _pumpControl(
        tester,
        status: JobStatus.writing,
        commands: [
          _command(CommandKind.run, CommandStatus.failed, result: {'details': {'allowed': [3, 4], 'completed': 3}},
              errorCode: 'PARTIAL_JOB_EXISTS'),
          _command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'}),
        ],
      );
      expect(find.text(t('dk.ctl.resumeHelp')), findsOneWidget);
      await tester.tap(find.text(t('dk.ctl.redoStroke', {'n': 4})));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(robot.sent.single.$1, CommandKind.run);
      expect(robot.sent.single.$2['resume_from'], 3);                    // the half-written stroke is written again

      final again = await _pumpControl(
        tester,
        status: JobStatus.writing,
        commands: [
          _command(CommandKind.run, CommandStatus.failed, result: {'details': {'allowed': [3, 4], 'completed': 3}},
              errorCode: 'PARTIAL_JOB_EXISTS'),
          _command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'}),
        ],
      );
      await tester.tap(find.text(t('dk.ctl.skip', {'n': 5})));
      await tester.pumpAndSettle();
      expect(find.text(t('dk.ctl.skipAsk')), findsOneWidget);
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(again.sent.single.$2['resume_from'], 4);
    });

    testWidgets('a run that ended without a result: one button after looking at the paper', (tester) async {
      const t = T(Lang.en);
      final robot = await _pumpControl(
        tester,
        status: JobStatus.writing,
        commands: [
          _command(CommandKind.run, CommandStatus.failed, result: {'details': {'completed': 3}}, errorCode: 'OUTCOME_UNKNOWN'),
          _command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'}),
        ],
      );
      await tester.tap(find.text(t('dk.ctl.sawPaper')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(robot.sent.single.$2['confirm_unknown'], isTrue);
    });

    testWidgets('pen change: locked before LOAD, then a corner lowers the clamp onto the paper after a confirm', (tester) async {
      const t = T(Lang.en);
      Finder corner(String c) => find.widgetWithText(TechButton, 'T${t('dk.ctl.corner.$c').substring(1)}');
      await _pumpControl(tester, status: JobStatus.writing);
      expect(find.text(t('dk.ctl.needLoad')), findsOneWidget);
      for (final c in const ['TL', 'TR', 'BL', 'BR']) {
        final f = find.widgetWithText(TechButton, t('dk.ctl.corner.$c').replaceFirstMapped(RegExp('^.'), (m) => m[0]!.toUpperCase()));
        expect(tester.widget<TechButton>(f).onPressed, isNull, reason: c);
      }
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, t('dk.ctl.home'))).onPressed, isNull);

      final robot = await _pumpControl(
        tester,
        status: JobStatus.writing,
        commands: [_command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'})],
      );
      expect(find.text(t('dk.ctl.needLoad')), findsNothing);
      final tl = corner('TL');
      await tester.ensureVisible(tl);
      await tester.tap(tl);
      await tester.pumpAndSettle();
      expect(robot.sent, isEmpty, reason: 'asks first');
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(robot.sent.single.$1, CommandKind.alignStart);
      expect(robot.sent.single.$2, {'mode': 'REAL', 'authorization': 'AUTHORIZE-276-X', 'corner': 'TL'});
      expect(find.text(t('dk.ctl.penDone', {'corner': t('dk.ctl.corner.TL')})), findsOneWidget);
    });

    testWidgets('Mount the pen is a step after the check, ticked once the clamp went down at a corner', (tester) async {
      const t = T(Lang.en);
      final load = _command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'});
      await _pumpControl(tester, commands: [load]);
      final titles = [t('rb.kind.PREFLIGHT'), t('dk.ctl.penStep'), t('rb.kind.DRY_RUN')].map((s) => tester.getTopLeft(find.text(s)).dy).toList();
      expect(titles[0], lessThan(titles[1]));
      expect(titles[1], lessThan(titles[2]));
      // owner 2026-12-21: no "record the simulation" row of its own, it is recorded by itself after the check
      expect(find.text(t('rb.recordSim')), findsNothing);
      expect(find.text(t('dk.ctl.stepsDone', {'n': 1, 'total': 6})), findsOneWidget);
      final mounted = RobotCommand(id: 'pen', robotId: 46, jobId: 276, kind: CommandKind.alignStart, params: const {'corner': 'TL'},
          status: CommandStatus.done, createdAt: DateTime.utc(2026, 11, 30), expiresAt: DateTime.utc(2026, 11, 30));
      await _pumpControl(tester, commands: [mounted, load]);
      expect(find.text(t('dk.ctl.stepsDone', {'n': 2, 'total': 6})), findsOneWidget);
    });

    testWidgets('Back to the ready pose: the start pose without a corner, after a confirm', (tester) async {
      const t = T(Lang.en);
      final robot = await _pumpControl(
        tester,
        status: JobStatus.writing,
        commands: [_command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'})],
      );
      final home = find.widgetWithText(TechButton, t('dk.ctl.home'));
      await tester.ensureVisible(home);
      await tester.tap(home);
      await tester.pumpAndSettle();
      expect(find.text(t('dk.ctl.homeAsk')), findsOneWidget);
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(robot.sent.single.$1, CommandKind.alignStart);
      expect(robot.sent.single.$2, {'mode': 'REAL', 'authorization': 'AUTHORIZE-276-X'});
      expect(find.text(t('dk.ctl.homeDone')), findsOneWidget);
    });

    testWidgets('while the robot runs: no pen change, and the ready pose stops the run first', (tester) async {
      const t = T(Lang.en);
      final robot = await _pumpControl(
        tester,
        status: JobStatus.writing,
        live: _live(busy: true),
        commands: [_command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'})],
      );
      expect(find.text(t('dk.ctl.penBusy')), findsOneWidget);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Top-left corner (P0)')).onPressed, isNull);
      final home = find.widgetWithText(TechButton, t('dk.ctl.home'));
      await tester.ensureVisible(home);
      await tester.tap(home);
      await tester.pumpAndSettle();
      expect(find.text(t('dk.ctl.homeStopAsk')), findsOneWidget);
      await tester.tap(find.text('Confirm'));
      // The fake live view stays busy: after STOP the screen waits, then says the robot has not stopped, and moves nothing.
      for (var i = 0; i < 62; i++) {
        await tester.pump(const Duration(seconds: 1));
      }
      await tester.pumpAndSettle();
      expect(robot.sent.map((s) => s.$1), [CommandKind.stop]);
      expect(find.text(t('dk.ctl.homeStillBusy')), findsOneWidget);
    });

    testWidgets('Stop works while the robot runs, and asks first', (tester) async {
      const t = T(Lang.en);
      final robot = await _pumpControl(tester, status: JobStatus.writing, live: _live(busy: true));
      await tester.tap(find.text(t('rb.do.STOP')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(robot.sent.single.$1, CommandKind.stop);
    });

    testWidgets('no telemetry boxes; the steps before writing read as a stepper with one action at a time', (tester) async {
      const t = T(Lang.en);
      await _pumpControl(tester, commands: [_command(CommandKind.load, CommandStatus.done, result: {'pages': 1, 'strokes': 34})]);
      expect(find.text(t('rb.agentState')), findsNothing);
      expect(find.text(t('rb.tcp')), findsNothing);
      expect(find.text(t('dk.ctl.stepsDone', {'n': 1, 'total': 6})), findsOneWidget); // LOAD; the check waits
      // Turn REAL on sits after PREFLIGHT (owner 2026-12-08) but does not wait for it: going to the ready pose needs REAL,
      // and the REAL check refuses until the arm is there. No agent for this robot here, so it shows the workstation command.
      expect(find.text(t('tw.step.real')), findsOneWidget);
      expect(find.text(realEnableCommand(276)), findsOneWidget);
      expect(
        tester.getTopLeft(find.text(t('rb.kind.PREFLIGHT'))).dy,
        lessThan(tester.getTopLeft(find.text(t('tw.step.real'))).dy),
      );
      // LOAD is done: it can be run again with a small button; PREFLIGHT is the step to do now; the ones after wait.
      expect(find.text(t('dk.ctl.redo')), findsOneWidget);
      expect(find.text(t('rb.do.PREFLIGHT', {'mode': 'REAL'})), findsOneWidget);
      expect(find.text(t('rb.do.record')), findsNothing);
      expect(find.text(t('dk.ref.sketch')), findsOneWidget);
      // No console card: the operator code is at the top of the page, above the 3D view; the sketch heads the right column.
      expect(find.text(t('rb.title')), findsNothing);
      final codeTop = tester.getTopLeft(find.byType(TextFormField).first).dy;
      expect(codeTop, lessThan(tester.getTopLeft(find.text('3D https://x/viewer')).dy));
      expect(tester.getTopLeft(find.text(t('dk.ref.sketch'))).dy, lessThan(tester.getTopLeft(find.text(t('rb.prepare'))).dy));
      expect(tester.takeException(), isNull);
      // A check refused for the arm's pose leaves REAL reachable, and before the job is loaded REAL has nothing to switch.
      await _pumpControl(tester, commands: [
        _command(CommandKind.load, CommandStatus.done, result: {'pages': 1, 'strokes': 34}),
        _command(CommandKind.preflight, CommandStatus.done, result: {'ok': false, 'code': 'START_ORIENTATION_MISMATCH', 'message': 'x'}),
      ]);
      expect(find.text(realEnableCommand(276)), findsOneWidget);
      await _pumpControl(tester);
      expect(find.text(realEnableCommand(276)), findsNothing);
    });

    testWidgets('when the robot has written the job, a button leads back to the job to confirm Writing done', (tester) async {
      const t = T(Lang.en);
      await _pumpControl(tester, status: JobStatus.writing);
      expect(find.text(t('dk.ctl.backToFinish')), findsNothing);
      await _pumpControl(
        tester,
        status: JobStatus.writing,
        commands: [_command(CommandKind.run, CommandStatus.done, result: {'state': 'DONE', 'completed_strokes': 34, 'total_strokes': 34})],
      );
      expect(find.text(t('dk.ctl.doneTitle')), findsOneWidget);
      expect(find.text(t('dk.ctl.backToFinish')), findsOneWidget);
      // Run is off once written, even with a loaded job and its code.
      final robot = await _pumpControl(tester, status: JobStatus.writing, commands: [
        _command(CommandKind.run, CommandStatus.done, result: {'state': 'DONE'}),
        _command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'}),
      ]);
      await tester.tap(find.text(t('rb.kind.RUN')), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(robot.sent, isEmpty);
      // owner 2026-12-08: written again from stroke 1 only through its own button, on a new sheet, after a confirm
      await tester.ensureVisible(find.text(t('dk.ctl.rewrite')));
      await tester.tap(find.text(t('dk.ctl.rewrite')));
      await tester.pumpAndSettle();
      expect(find.text(t('dk.ctl.rewriteAsk')), findsOneWidget);
      expect(robot.sent, isEmpty, reason: 'nothing before the confirm');
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect((robot.sent.single.$1, robot.sent.single.$2['restart']), (CommandKind.run, true));
      expect(robot.sent.single.$2.containsKey('resume_from'), isFalse);
      // the app was opened again: the agent's refusal offers the same button
      final again = await _pumpControl(tester, status: JobStatus.writing, commands: [
        _command(CommandKind.run, CommandStatus.failed, result: {'details': {'completed': 34}}, errorCode: 'JOB_ALREADY_WRITTEN'),
        _command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'}),
      ]);
      expect(find.text(t('dk.ctl.rewriteHelp')), findsOneWidget);
      await tester.ensureVisible(find.text(t('dk.ctl.rewrite')));
      await tester.tap(find.text(t('dk.ctl.rewrite')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(again.sent.single.$2['restart'], isTrue);
      // A run that was stopped is not "written".
      await _pumpControl(tester, status: JobStatus.writing, commands: [_command(CommandKind.run, CommandStatus.done, result: {'state': 'STOPPED'})]);
      expect(find.text(t('dk.ctl.backToFinish')), findsNothing);
    });

    testWidgets('a job calibrated before the TCP change: one button pauses it and opens its calibration step', (tester) async {
      const t = T(Lang.en);
      final stale = _command(CommandKind.preflight, CommandStatus.failed, errorCode: 'CALIBRATION_BEFORE_TCP_CHANGE');
      final loaded = _command(CommandKind.load, CommandStatus.done, result: {'pages': 1, 'strokes': 20});
      // another refusal: no button
      await _pumpControl(tester, status: JobStatus.writing, commands: [
        loaded,
        _command(CommandKind.preflight, CommandStatus.done, result: {'ok': false, 'code': 'START_ORIENTATION_MISMATCH', 'message': 'x'}),
      ]);
      expect(find.text(t('dk.ctl.recalibrate')), findsNothing);
      // WRITING: paused first, after a confirm, then the job page on its calibration step
      final api = _Api();
      await _pumpControl(tester, status: JobStatus.writing, commands: [loaded, stale], api: api);
      await tester.ensureVisible(find.text(t('dk.ctl.recalibrate')));
      await tester.tap(find.text(t('dk.ctl.recalibrate')));
      await tester.pumpAndSettle();
      expect(find.text(t('dk.ctl.recalibrateConfirm')), findsOneWidget);
      expect(api.events, isEmpty, reason: 'nothing before the confirm');
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(api.events.single.$2, ClientEvent.pause);
      // the pause was refused (the fake throws): the page stays
      expect(find.text('job 276 step calibrate'), findsNothing);
      // PAUSED already (or the preflight answered with the code): straight to the step, no event
      final paused = _Api();
      await _pumpControl(tester, status: JobStatus.paused, api: paused, commands: [
        loaded,
        _command(CommandKind.preflight, CommandStatus.done, result: {'ok': false, 'code': 'CALIBRATION_BEFORE_TCP_CHANGE', 'message': 'x'}),
      ]);
      await tester.ensureVisible(find.text(t('dk.ctl.recalibrate')));
      await tester.tap(find.text(t('dk.ctl.recalibrate')));
      await tester.pumpAndSettle();
      expect(paused.events, isEmpty);
      expect(find.text('job 276 step calibrate'), findsOneWidget);
    });

    test('load check errors read in words, one line per code', () {
      const t = T(Lang.vi);
      final lines = validationErrorLines([
        for (var i = 0; i < 172; i++) {'code': 'OUTSIDE_WORKSPACE', 'message': 'x', 'page': 0, 'stroke': i},
        {'code': 'SOMETHING_NEW', 'message': 'x'},
      ], t);
      expect(lines, hasLength(2));
      expect(lines[0], t('dk.val.line', {'text': t('dk.val.OUTSIDE_WORKSPACE'), 'code': 'OUTSIDE_WORKSPACE', 'n': 172}));
      expect(lines[0], contains('Hiệu chuẩn'));
      expect(lines[1], t('dk.val.line', {'text': t('dk.val.other'), 'code': 'SOMETHING_NEW', 'n': 1}));
    });

    test('a command error reads in words', () {
      const t = T(Lang.en);
      expect(commandError(_command(CommandKind.load, CommandStatus.expired), t), t('rb.err.expired'));
      expect(commandError(_command(CommandKind.load, CommandStatus.failed), t), t('rb.err.failed'));
    });
  });

  group('photos', () {
    Future<Uint8List> png(int w, int h) async {
      final recorder = ui.PictureRecorder();
      Canvas(recorder).drawRect(Rect.fromLTWH(0, 0, w.toDouble(), h.toDouble()), Paint());
      final image = await recorder.endRecording().toImage(w, h);
      final data = await image.toByteData(format: ui.ImageByteFormat.png);
      return data!.buffer.asUint8List();
    }

    testWidgets('a photo must be a real JPG or PNG with a long side of 1280 px', (tester) async {
      await tester.runAsync(() async {
        await expectLater(validateProductPhoto(Uint8List.fromList([1, 2, 3, 4, 5])), throwsA(isA<TechFlowError>().having((e) => e.key, 'key', 'td.flow.invalidPhoto')));
        await expectLater(validateProductPhoto(await png(640, 480)), throwsA(isA<TechFlowError>().having((e) => e.key, 'key', 'td.flow.photoTooSmall')));
        expect(await validateProductPhoto(await png(1280, 10)), 'image/png');
      });
    });

    testWidgets('the page lays out on desktop and phone for a written job', (tester) async {
      for (final size in const [Size(1440, 1000), Size(390, 844)]) {
        tester.view.physicalSize = size;
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.reset);
        SharedPreferences.setMockInitialValues({'aivhrs-lang': 'vi'});
        final prefs = await SharedPreferences.getInstance();
        await tester.pumpWidget(ProviderScope(
          key: ValueKey(size),
          overrides: [
            prefsProvider.overrideWithValue(prefs),
            // The header's notification bell: no call to the real backend from a test.
            notificationsProvider.overrideWith((ref) => Stream.value(const NotificationPage(items: [], unreadCount: 0))),
            techJobProvider.overrideWith((ref, id) => Stream.value(_detail(JobStatus.written))),
            robotStatusProvider.overrideWith((ref) => Stream.value(const [])),
            jobPhotosProvider.overrideWith((ref, id) => Stream.value([
                  ProductPhoto(id: 1, kind: PhotoKind.overall, qcResult: QcResult.pass, urlExpiresIn: 0, createdAt: DateTime.utc(2026)),
                ])),
            jobQualityProvider.overrideWith((ref, id) async => const []),
      // The AI check of photos is off here: no call to the real backend.
      aiCheckStatusProvider.overrideWith((ref) async => const AiCheckStatus()),
          ],
          child: const MaterialApp(home: Scaffold(body: JobPhotosScreen(jobId: 276))),
        ));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull, reason: '$size');
        expect(find.byType(TechCard), findsWidgets);
      }
    });
  });
}
