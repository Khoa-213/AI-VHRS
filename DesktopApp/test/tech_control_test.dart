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
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/job_workspace.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/ready_board.dart';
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

class _Info implements JobPackage {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Api implements TechApi {
  final started = <int>[];

  @override
  Future<TechJob> start(int id) async {
    started.add(id);
    return _detail(JobStatus.writing).job;
  }

  final finished = <int>[];

  @override
  Future<TechJob> finish(int id) async {
    finished.add(id);
    return _detail(JobStatus.written).job;
  }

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

/// Opens a tile of the readiness board.
Future<void> _tile(WidgetTester tester, String id) async {
  final f = find.byKey(ValueKey('ready-$id'));
  await tester.ensureVisible(f);
  await tester.pumpAndSettle();
  await tester.tap(f);
  await tester.pumpAndSettle();
}

Future<_Robot> _pumpControl(
  WidgetTester tester, {
  JobStatus status = JobStatus.preparing,
  LiveView? live,
  List<RobotCommand> commands = const [],
  Size size = const Size(1440, 1400),
  TechApi? api,
  bool verified = false,
  List<Map<String, dynamic>> runs = const [],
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
      if (verified)
        verifiedPackageProvider.overrideWith((ref, id) => VerifiedPackage(info: _Info(), bytes: Uint8List(0), pages: const [], hash: 'abc')),
      techJobProvider.overrideWith((ref, id) => Stream.value(_detail(status))),
      techJobsProvider.overrideWith((ref) => Stream.value(const [])),
      robotStatusProvider.overrideWith((ref) => Stream.value(const [])),
      robotLiveProvider.overrideWith((ref, id) => Stream.value(live ?? _live())),
      jobCommandsProvider.overrideWith((ref, id) async => commands),
      jobEventsProvider.overrideWith((ref, id) async => const []),
      jobWritingTimeProvider.overrideWith((ref, id) => Stream.value(WritingTime.fromJson({'runs': runs, 'total': const <String, dynamic>{}}))),
      jobPhotosProvider.overrideWith((ref, id) => Stream.value(const [])),
      robotWebViewProvider.overrideWithValue((url) => Text('3D $url')),
      // The sketch beside the console: an older server without /reference, no call to the real backend.
      jobReferenceProvider.overrideWith((ref, id) => Stream<JobReference>.error(StateError('no /reference'))),
    ],
    child: MaterialApp.router(routerConfig: router),
  ));
  await tester.pumpAndSettle();
  return robot;
}

/// The robot at rest, with what its last run answered.
LiveView _after(Map<String, dynamic> last) => LiveView(
      Live(robotId: 46, robotCode: 'FR3-01', online: true, status: AgentStatus(busy: false, enabledModes: const ['REAL'], last: last), lastSeq: 1, frames: const []),
      null,
    );

Future<void> _openAdvanced(WidgetTester tester) async {
  final f = find.text(const T(Lang.en)('td.flow.advanced'));
  await tester.ensureVisible(f);
  await tester.pumpAndSettle();
  await tester.tap(f);
  await tester.pumpAndSettle();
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
      await tester.tap(find.text(const T(Lang.en)('dk.ctl.loadCheck')), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(robot.sent, isEmpty);
    });

    testWidgets('one button loads the job and then runs the check before writing (owner 2026-11-30)', (tester) async {
      final robot = await _pumpControl(tester);
      await tester.ensureVisible(find.text(const T(Lang.en)('dk.ctl.loadCheck')));
      await tester.pumpAndSettle();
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
      await tester.ensureVisible(find.text(t('dk.ctl.redoStroke', {'n': 4})));
      await tester.pumpAndSettle();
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
      await tester.ensureVisible(find.text(t('dk.ctl.skip', {'n': 5})));
      await tester.pumpAndSettle();
      await tester.tap(find.text(t('dk.ctl.skip', {'n': 5})));
      await tester.pumpAndSettle();
      expect(find.text(t('dk.ctl.skipAsk')), findsOneWidget);
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(again.sent.single.$2['resume_from'], 4);
    });

    testWidgets('Tools always lists the ways to go on, dimmed while they cannot be used (owner 2026-12-22)', (tester) async {
      const t = T(Lang.en);
      bool on(String label) => tester.widget<TechButton>(find.widgetWithText(TechButton, label)).onPressed != null;
      final load = _command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'});
      final refused = _command(CommandKind.run, CommandStatus.failed, result: {'details': {'allowed': [3, 4], 'completed': 3}},
          errorCode: 'PARTIAL_JOB_EXISTS');
      await _pumpControl(tester, status: JobStatus.writing, commands: [load]);
      expect([on(t('rb.do.RESUME')), on(t('dk.ctl.redoAny')), on(t('dk.ctl.skipAny')), on(t('dk.ctl.home'))], [false, false, false, true]);
      // the choice is known but the job is not loaded: shown with its numbers, dimmed
      await _pumpControl(tester, status: JobStatus.writing, commands: [refused]);
      expect([on(t('dk.ctl.redoStroke', {'n': 4})), on(t('dk.ctl.skip', {'n': 5})), on(t('dk.ctl.restart'))], [false, false, false]);
      // paused: Resume is the only one that works, and Pause does not
      final robot = await _pumpControl(tester, status: JobStatus.paused, commands: [load],
          live: LiveView(_live(busy: true).live, const LiveFrame(seq: 1, state: 'PAUSED', mode: 'REAL', moveKind: '', stroke: 3,
              totalStrokes: 9, progressPct: 30, touching: false, message: '', level: 1, alerts: [])));
      expect([on(t('rb.do.RESUME')), on(t('dk.ctl.redoAny')), on(t('dk.ctl.skipAny'))], [true, false, false]);
      await tester.tap(find.text(t('rb.do.PAUSE')), warnIfMissed: false);
      await tester.ensureVisible(find.text(t('rb.do.RESUME')));
      await tester.pumpAndSettle();
      await tester.tap(find.text(t('rb.do.RESUME')));
      await tester.pumpAndSettle();
      expect(robot.sent.map((s) => s.$1), [CommandKind.resume]);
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
      await tester.ensureVisible(find.text(t('dk.ctl.sawPaper')));
      await tester.pumpAndSettle();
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
      await _tile(tester, 'pen');
      expect(corner('TL'), findsNothing);
      expect(find.text(t('dk.ready.goMissing')), findsOneWidget, reason: 'says what it waits for');
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, t('dk.ctl.home'))).onPressed, isNull);

      final robot = await _pumpControl(
        tester,
        status: JobStatus.writing,
        commands: [_command(CommandKind.load, CommandStatus.done, result: {'authorization_token': 'AUTHORIZE-276-X'})],
      );
      expect(find.text(t('dk.ctl.needLoad')), findsNothing);
      await _tile(tester, 'pen');
      final tl = corner('TL');
      await tester.ensureVisible(tl);
      await tester.pumpAndSettle();
      await tester.tap(tl);
      await tester.pumpAndSettle();
      expect(robot.sent, isEmpty, reason: 'asks first');
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(robot.sent.single.$1, CommandKind.alignStart);
      expect(robot.sent.single.$2, {'mode': 'REAL', 'authorization': 'AUTHORIZE-276-X', 'corner': 'TL'});
      expect(find.text(t('dk.ctl.penDone', {'corner': t('dk.ctl.corner.TL')})), findsOneWidget);
    });

    RobotCommand cmd(CommandKind kind, int minute, {Map<String, dynamic> params = const {}, Map<String, dynamic>? result}) => RobotCommand(
        id: '$kind$minute', robotId: 46, jobId: 276, kind: kind, params: params, status: CommandStatus.done, result: result,
        createdAt: DateTime.utc(2026, 12, 22, 9, minute), expiresAt: DateTime.utc(2026, 12, 22, 10));
    final loaded = cmd(CommandKind.load, 1, result: {'authorization_token': 'AUTHORIZE-276-X', 'plan_digest': 'a'});
    final checked = cmd(CommandKind.preflight, 2, result: {'ok': true, 'moves': 12});
    final rehearsed = cmd(CommandKind.dryRun, 3);

    testWidgets('mounting the pen is optional: writing can start without the arm ever going to a corner (owner 2026-12-22)', (tester) async {
      const t = T(Lang.en);
      final api = _Api();
      final robot = await _pumpControl(tester, commands: [rehearsed, checked, loaded], api: api, verified: true);
      expect(find.text(t('dk.ready.yes')), findsOneWidget);
      expect(find.text(t('dk.ready.optional')), findsNWidgets(2)); // the pen and the robot position
      final start = find.text(t('td.flow.start'));
      await tester.ensureVisible(start);
      await tester.pumpAndSettle();
      await tester.tap(start);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(api.started, [276]);
      expect(robot.sent, isEmpty, reason: 'the arm was never asked to move');
    });

    testWidgets('start writing stays off and the board names what is missing', (tester) async {
      const t = T(Lang.en);
      await _pumpControl(tester, commands: [checked, loaded]);
      expect(find.text(t('dk.ready.missing', {'list': t('rb.kind.DRY_RUN')})), findsOneWidget);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, t('td.flow.start'))).onPressed, isNull);
    });

    testWidgets('writing already, but the load is gone: one tile says so and the others keep their state', (tester) async {
      const t = T(Lang.en);
      await _pumpControl(tester, status: JobStatus.writing, commands: [rehearsed, checked]);
      expect(find.text(t('dk.ready.noRun')), findsOneWidget);
      expect(find.text(t('dk.ready.notLoaded')), findsOneWidget);
      expect(find.text(t('dk.ready.passed')), findsOneWidget);
      expect(find.text(t('dk.ready.ran')), findsOneWidget);
      expect(find.text(t('td.flow.start')), findsNothing);
    });

    testWidgets('a job loaded again with another plan needs a new dry run', (tester) async {
      const t = T(Lang.en);
      final other = cmd(CommandKind.load, 5, result: {'authorization_token': 'AUTHORIZE-276-Y', 'plan_digest': 'b'});
      await _pumpControl(tester, commands: [other, rehearsed, checked, loaded]);
      expect(find.text(t('dk.ready.again')), findsOneWidget);
      final same = cmd(CommandKind.load, 5, result: {'authorization_token': 'AUTHORIZE-276-X', 'plan_digest': 'a'});
      await _pumpControl(tester, commands: [same, rehearsed, checked, loaded]);
      expect(find.text(t('dk.ready.ran')), findsOneWidget);
    });

    testWidgets('after the clamp went down at a corner the board says where the arm is, without blocking', (tester) async {
      const t = T(Lang.en);
      await _pumpControl(tester, commands: [cmd(CommandKind.alignStart, 4, params: const {'corner': 'TL'}), rehearsed, checked, loaded]);
      expect(find.text(t('dk.ready.atCorner')), findsOneWidget);
      expect(find.text(t('dk.ready.yes')), findsOneWidget);
    });

    testWidgets('the board fits a phone', (tester) async {
      await _pumpControl(tester, size: const Size(360, 780), commands: [checked, loaded]);
      for (final id in const ['plan', 'real', 'check', 'dry', 'pen', 'pose']) {
        await _tile(tester, id);
        expect(tester.takeException(), isNull, reason: id);
      }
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
      await tester.pumpAndSettle();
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
      await _tile(tester, 'pen');
      expect(find.text(t('dk.ctl.penBusy')), findsOneWidget);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Top-left corner (P0)')).onPressed, isNull);
      final home = find.widgetWithText(TechButton, t('dk.ctl.home'));
      await tester.ensureVisible(home);
      await tester.pumpAndSettle();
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

    testWidgets('no telemetry boxes; what writing needs is a board of conditions, the next one open', (tester) async {
      const t = T(Lang.en);
      await _pumpControl(tester, commands: [_command(CommandKind.load, CommandStatus.done, result: {'pages': 1, 'strokes': 34})]);
      expect(find.text(t('rb.agentState')), findsNothing);
      expect(find.text(t('rb.tcp')), findsNothing);
      expect(find.text(t('dk.ready.loaded')), findsOneWidget);
      expect(find.text(t('dk.ready.notChecked')), findsOneWidget);
      // The check is the next thing to do, so it is the open tile.
      expect(find.text(t('rb.do.PREFLIGHT', {'mode': 'REAL'})), findsOneWidget);
      expect(find.text(t('rb.do.record')), findsNothing);
      expect(find.text(t('dk.ref.sketch')), findsOneWidget);
      // No console card: the operator code is at the top of the page, above the 3D view.
      expect(find.text(t('rb.title')), findsNothing);
      final codeTop = tester.getTopLeft(find.byType(TextFormField).first).dy;
      expect(codeTop, lessThan(tester.getTopLeft(find.text('3D https://x/viewer')).dy));
      // the board stands beside the 3D view; the sketch is a button above that opens it (owner 2026-12-22)
      expect(tester.getTopLeft(find.byType(ReadyBoard)).dy, tester.getTopLeft(find.byType(RobotView3D)).dy);
      expect(find.byType(JobSketchCard), findsNothing);
      await tester.tap(find.widgetWithText(TechButton, t('dk.ref.sketch')));
      await tester.pumpAndSettle();
      expect(find.byType(JobSketchCard), findsOneWidget);
      await tester.tap(find.byTooltip(t('dk.ref.close')));
      await tester.pumpAndSettle();
      expect(find.byType(JobSketchCard), findsNothing);
      // REAL never waits for the check. No agent for this robot here, so it shows the workstation command.
      await _tile(tester, 'real');
      expect(find.text(realEnableCommand(276)), findsOneWidget);
      // The loaded job can be loaded again.
      await _tile(tester, 'plan');
      expect(find.text(t('dk.ctl.redo')), findsOneWidget);
      expect(tester.takeException(), isNull);
      // A check refused for the arm's pose leaves REAL reachable, and before the job is loaded REAL has nothing to switch.
      await _pumpControl(tester, commands: [
        _command(CommandKind.load, CommandStatus.done, result: {'pages': 1, 'strokes': 34}),
        _command(CommandKind.preflight, CommandStatus.done, result: {'ok': false, 'code': 'START_ORIENTATION_MISMATCH', 'message': 'x'}),
      ]);
      // ... and offers the way out: back to the ready pose (also in Tools)
      expect(find.widgetWithText(TechButton, t('dk.ctl.home')), findsNWidgets(2));
      await _tile(tester, 'real');
      expect(find.text(realEnableCommand(276)), findsOneWidget);
      await _pumpControl(tester);
      await _tile(tester, 'real');
      expect(find.text(realEnableCommand(276)), findsNothing);
    });

    testWidgets('when the robot has written the job, Writing done is recorded beside the clock', (tester) async {
      const t = T(Lang.en);
      await _pumpControl(tester, status: JobStatus.writing);
      expect(find.text(t('td.flow.finish')), findsNothing);
      await _pumpControl(
        tester,
        status: JobStatus.writing,
        commands: [_command(CommandKind.run, CommandStatus.done, result: {'state': 'DONE', 'completed_strokes': 34, 'total_strokes': 34})],
      );
      expect(find.text(t('dk.ctl.doneTitle')), findsOneWidget);
      // one copy of the order's is not on record yet: the button says what it waits for
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, t('td.flow.finish'))).onPressed, isNull);
      expect(find.byTooltip(t('dk.ws.why.finish')), findsOneWidget);
      final api = _Api();
      await _pumpControl(tester, status: JobStatus.writing, api: api, runs: [
        for (var i = 0; i < _detail(JobStatus.writing).quantity; i++)
          {'run_id': 'r$i', 'mode': 'REAL', 'counts': true, 'result': 'DONE', 'started_at': '2026-12-22T07:0$i:00Z'},
      ]);
      await tester.tap(find.widgetWithText(TechButton, t('td.flow.finish')));
      await tester.pumpAndSettle();
      expect(api.finished, isEmpty, reason: 'asks first');
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(api.finished, [276]);
      expect(find.textContaining('job 276'), findsOneWidget);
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
      await tester.pumpAndSettle();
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
      await tester.pumpAndSettle();
      await tester.tap(find.text(t('dk.ctl.rewrite')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(again.sent.single.$2['restart'], isTrue);
      // A run that was stopped is not "written".
      await _pumpControl(tester, status: JobStatus.writing, commands: [_command(CommandKind.run, CommandStatus.done, result: {'state': 'STOPPED'})]);
      expect(find.text(t('td.flow.finish')), findsNothing);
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
      await tester.pumpAndSettle();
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
      await tester.pumpAndSettle();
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
          ],
          child: const MaterialApp(home: Scaffold(body: JobPhotosScreen(jobId: 276))),
        ));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull, reason: '$size');
        expect(find.byType(TechCard), findsWidgets);
      }
    });
  });

  group('last run (owner 2026-12-24: a few lines, not the raw answer)', () {
    testWidgets('a finished run: strokes, time and clock, no JSON', (tester) async {
      await _pumpControl(tester, live: _after({
        'dry_run': false,
        'result': {
          'state': 'DONE', 'reason': '', 'completed_strokes': 72, 'total_strokes': 72, 'interrupted_stroke': null, 'fault': null,
          'force_summary': null, 'duration_s': 137.12, 'writing_s': 62.17, 'pen_up_s': 74.17, 'wait_s': 0.78,
          'first_write_at': 1798107467.2533152, 'last_write_at': 1798107600.1857264,
        },
      }));
      await _openAdvanced(tester);
      expect(find.text('Writing run · Done · 72/72 strokes · 2 min 17 s'), findsOneWidget);
      expect(find.text('pen on paper 1 min 2 s · lifting and moving the pen 1 min 14 s'), findsOneWidget);
      expect(find.text('First stroke 17:17 24/12, last stroke done 17:20 24/12'), findsOneWidget);
      expect(find.textContaining('completed_strokes'), findsNothing);
      expect(find.textContaining('Stopped at'), findsNothing);
      expect(find.textContaining('Pen force'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('a fault says where and why, and fits a phone', (tester) async {
      await _pumpControl(tester, size: const Size(360, 900), live: _after({
        'dry_run': false,
        'result': {
          'state': 'FAULT', 'reason': 'Pen force too high', 'completed_strokes': 12, 'total_strokes': 72, 'interrupted_stroke': 12,
          'fault': 'OVER_FORCE', 'force_summary': {'f_mean': 0.812, 'f_max': 2.4}, 'duration_s': 30.0, 'writing_s': 10.0,
          'pen_up_s': 12.0, 'wait_s': 8.0, 'first_write_at': null, 'last_write_at': null,
        },
      }));
      await _openAdvanced(tester);
      expect(find.text('Writing run · Fault · 12/72 strokes · 30 s'), findsOneWidget);
      expect(find.text('Pen force too high (OVER_FORCE)'), findsOneWidget);
      expect(find.text('Stopped at stroke 12'), findsOneWidget);
      expect(find.text('Pen force: average 0.81 N, highest 2.40 N'), findsOneWidget);
      expect(find.textContaining('First stroke'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('a rehearsal is named as one, without writing times', (tester) async {
      await _pumpControl(tester, live: _after({
        'dry_run': true,
        'result': {'state': 'DRY_RUN_DONE', 'reason': '', 'completed_strokes': 72, 'total_strokes': 72, 'duration_s': 90.0, 'writing_s': 40.0, 'pen_up_s': 50.0},
      }));
      await _openAdvanced(tester);
      expect(find.text('Pen-up rehearsal · Done · 72/72 strokes · 1 min 30 s'), findsOneWidget);
      expect(find.textContaining('pen on paper'), findsNothing);
    });
  });
}
