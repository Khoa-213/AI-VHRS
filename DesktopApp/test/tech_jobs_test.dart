import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/core/constants/app_colors.dart';
import 'package:ai_vhrs_mobile/core/network/network_exceptions.dart';
import 'package:ai_vhrs_mobile/core/theme/app_theme.dart';
import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/activity.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/notification.dart';
import 'package:ai_vhrs_mobile/features/tech/data/tech_api.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/calibration.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/job.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/paper_position.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/robot.dart';
import 'package:ai_vhrs_mobile/features/tech/i18n/tech_strings.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/job_detail_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/jobs_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/tech_dashboard_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/job_setup.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/job_workspace.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/job_widgets.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/my_robots.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_shell.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_ui.dart';

/// A 1x1 transparent PNG: what the customer's pictures are in these tests.
final _pixel = Uint8List.fromList(const [
  0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52, 0x00, 0x00, 0x00, 0x01,
  0x00, 0x00, 0x00, 0x01, 0x08, 0x06, 0x00, 0x00, 0x00, 0x1F, 0x15, 0xC4, 0x89, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x44, 0x41,
  0x54, 0x78, 0x9C, 0x63, 0x00, 0x01, 0x00, 0x00, 0x05, 0x00, 0x01, 0x0D, 0x0A, 0x2D, 0xB4, 0x00, 0x00, 0x00, 0x00, 0x49,
  0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
]);

TechJob _job(int id, JobStatus status, {int minutes = 25, bool rewrite = false, int? robot = 46, String slot = 'OPEN', DateTime? start}) => TechJob(
      id: id,
      orderId: id + 1000,
      orderCode: 'VHRS-$id',
      robotId: robot,
      robotCode: robot == null ? '' : 'FR3-01',
      technicianId: 4,
      technicianName: 'Technical Staff',
      status: status,
      isRewrite: rewrite,
      slotStart: start ?? DateTime.utc(2026, 10, 23, 7, 50),
      slotEnd: DateTime.utc(2026, 10, 23, 8, 15),
      durationMin: minutes,
      slotState: slot,
    );

final _jobs = [
  _job(276, JobStatus.preparing),
  _job(275, JobStatus.scheduled, minutes: 30),
  _job(277, JobStatus.scheduled, minutes: 40, rewrite: true),
  _job(280, JobStatus.written),
  _job(279, JobStatus.done),
  _job(281, JobStatus.failed),
  _job(282, JobStatus.scheduled, robot: null),
];

TechJobDetail _detail(int id, {Calibration? calibration, SavedPosition? saved, JobStatus? status}) => TechJobDetail(
      calibration: calibration,
      paperTypeId: 3,
      paperSize: 'A5',
      savedPosition: saved,
      job: status == null ? _jobs.firstWhere((j) => j.id == id) : _job(id, status),
      orderType: 'OT3_TEMPLATE',
      quantity: 2,
      canStart: false,
      incidents: const [],
      paper: 'A5',
      pen: 'Ballpoint',
      ink: 'Black',
    );

/// A SCHEDULED job whose package was downloaded, with the hash 'abc'.
TechJobDetail _ready(int id, {int? robot}) => TechJobDetail(
      job: TechJob(
        id: id,
        orderId: id + 1000,
        orderCode: 'VHRS-$id',
        robotId: robot,
        robotCode: robot == null ? '' : 'FR3-01',
        technicianId: 4,
        technicianName: 'Technical Staff',
        status: JobStatus.scheduled,
        isRewrite: false,
        slotStart: DateTime.utc(2026, 10, 23, 7, 50),
        slotEnd: DateTime.utc(2026, 10, 23, 8, 15),
        durationMin: 25,
        packageHash: 'abc',
        downloadedAt: DateTime.utc(2026, 10, 23, 7),
      ),
      orderType: 'OT3_TEMPLATE',
      quantity: 1,
      canStart: false,
      incidents: const [],
      paper: 'A5',
      pen: 'Ballpoint',
      ink: 'Black',
    );

const _danger = RobotStatus(
  robotId: 46,
  robotCode: 'FR3-01',
  state: RobotHealth.danger,
  headline: 'Máy trạm mất kết nối',
  level: 4,
  connection: 'OFFLINE',
  alerts: [],
);

const _writer = RobotStatus(
  robotId: 47,
  robotCode: 'FR3-02',
  state: RobotHealth.writing,
  headline: 'Đang viết',
  level: 1,
  connection: 'ONLINE',
  alerts: [],
  active: true,
  enabledModes: ['SIM', 'REAL'],
);

const _broken = RobotStatus(
  robotId: 48,
  robotCode: 'FR3-03',
  state: RobotHealth.offline,
  headline: '',
  level: 1,
  connection: 'UNKNOWN',
  alerts: [],
  robotStatus: 'MAINTENANCE',
);

/// The job calls the pages make; the rest are not used here.
class _Api implements TechApi {
  final chosen = <(int, int)>[];
  final calibrations = <Map<String, dynamic>>[];
  final prepared = <int>[];
  final downloaded = <int>[];

  /// The hash of the package a download gives; null: the download fails.
  String? packageHash;

  @override
  Future<VerifiedPackage> downloadPackage(int id) async {
    downloaded.add(id);
    final hash = packageHash;
    if (hash == null) throw const NotFoundException('x', 'NOT_FOUND');
    return VerifiedPackage(
      info: JobPackage(
        jobId: id,
        orderCode: 'VHRS-$id',
        packageHash: hash,
        trajectoryUrl: '',
        trajectoryFormat: 'json',
        trajectoryUrlExpiresIn: 60,
        pages: 1,
      ),
      bytes: Uint8List(0),
      pages: const [TrajectoryPage(widthMm: 148, heightMm: 210, strokes: [])],
      hash: hash,
    );
  }

  /// The reasons `prepare` was called with; [needsReason]: the backend refuses a start without one.
  final reasons = <String?>[];
  bool needsReason = false;

  @override
  Future<TechJob> prepare(int id, {String? reason}) async {
    if (needsReason && reason == null) throw const ConflictException('x', 'START_REASON_REQUIRED');
    reasons.add(reason);
    prepared.add(id);
    return _jobs.firstWhere((j) => j.id == id);
  }

  @override
  Future<TechJob> chooseRobot(int id, int robotId) async {
    chosen.add((id, robotId));
    return _jobs.firstWhere((j) => j.id == id);
  }

  @override
  Future<void> calibrate(int id, Map<String, dynamic> body) async => calibrations.add(body);

  final savedCalibrations = <(int, Map<String, bool>, double?)>[];
  @override
  Future<void> calibrateSaved(int id, {required Map<String, bool> checklist, double? forceZeroOffset}) async {
    if (refuse != null) throw refuse!;
    savedCalibrations.add((id, checklist, forceZeroOffset));
  }

  /// What the backend answers a saved calibration with, instead of taking it.
  NetworkException? refuse;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

/// How far the page is scrolled (the page is the outermost vertical scroll view of [TechPage]).
double _scrolled(WidgetTester tester) => tester
    .state<ScrollableState>(find.descendant(of: find.byType(CustomScrollView), matching: find.byType(Scrollable)).first)
    .position
    .pixels;

/// The step of the journey that is open.
Finder _open(String step) => find.byWidgetPredicate(
    (w) => w is JobJourney && w.steps[w.selected].key == step, description: 'the journey open on $step');

Future<GoRouter> _pump(
  WidgetTester tester,
  Size size,
  String start, {
  Stream<List<TechJob>>? jobs,
  List<RobotStatus> status = const [_danger],
  List<RobotStatus>? mine,
  Stream<TechJobDetail> Function(int id)? detail,
  String lang = 'en',
  TechApi? api,
  JobReference? reference,
  CustomerOriginal original = const CustomerOriginal(),
  List<Map<String, dynamic>> runs = const [],
  LiveView? live,
}) async {
  final my = mine ?? status;
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  FlutterSecureStorage.setMockInitialValues({});
  SharedPreferences.setMockInitialValues({'aivhrs-lang': lang});
  final prefs = await SharedPreferences.getInstance();
  final router = GoRouter(
    initialLocation: start,
    routes: [
      ShellRoute(
        builder: (_, s, child) => TechShell(location: s.uri.toString(), child: child),
        routes: [
          GoRoute(path: '/tech', builder: (_, _) => const TechDashboardScreen()),
          GoRoute(
            path: '/tech/jobs',
            builder: (_, s) => JobsScreen(
              filter: JobFilter.parse(s.uri.queryParameters['filter']),
              robotId: int.tryParse(s.uri.queryParameters['robot'] ?? ''),
            ),
          ),
          GoRoute(
            path: '/tech/jobs/:id',
            builder: (_, s) => JobDetailScreen(
              jobId: int.parse(s.pathParameters['id']!),
              backTo: s.uri.queryParameters['filter'] == null ? '/tech/jobs' : '/tech/jobs?filter=${s.uri.queryParameters['filter']}',
            ),
          ),
          GoRoute(path: '/tech/qc', builder: (_, _) => const JobsScreen(filter: JobFilter.qc)),
          GoRoute(path: '/tech/qc/:id', builder: (_, _) => const Text('photos page')),
          GoRoute(path: '/tech/robot', builder: (_, s) => Text('robot page ${s.uri.query}')),
        ],
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      // The header's notification bell: no call to the real backend from a test.
      notificationsProvider.overrideWith((ref) => Stream.value(const NotificationPage(items: [], unreadCount: 0))),
      techJobsProvider.overrideWith((ref) => jobs ?? Stream.value(_jobs)),
      robotStatusProvider.overrideWith((ref) => Stream.value(status)),
      myRobotsProvider.overrideWith((ref) => Stream.value(MyRobots(
            total: my.length,
            online: my.where((r) => r.online).length,
            active: my.where((r) => r.active).length,
            robots: my,
          ))),
      robotGlanceProvider.overrideWith((ref, id) => live == null ? const Stream<LiveView>.empty() : Stream.value(live)),
      jobCommandsProvider.overrideWith((ref, id) async => const []),
      if (api != null) techApiProvider.overrideWithValue(api),
      techJobProvider.overrideWith((ref, id) => detail?.call(id) ?? Stream.value(_detail(id))),
      jobEventsProvider.overrideWith((ref, id) async => const []),
      jobWritingTimeProvider.overrideWith((ref, id) => Stream.value(WritingTime.fromJson({'runs': runs, 'total': const <String, dynamic>{}}))),
      // An older server has no /reference: the column falls back to the names of the job detail.
      jobReferenceProvider.overrideWith(
          (ref, id) => reference == null ? Stream<JobReference>.error(const NotFoundException('x', 'NOT_FOUND')) : Stream.value(reference)),
      // What the customer sent: nothing unless the test gives it, and its pictures are a 1x1 PNG.
      jobCustomerOriginalProvider.overrideWith((ref, id) async => original),
      customerPictureProvider.overrideWith((ref, k) async => _pixel),
    ],
    child: MaterialApp.router(routerConfig: router),
  ));
  await tester.pumpAndSettle();
  return router;
}

void main() {
  setUpAll(() async {
    for (final l in Lang.values) {
      await initializeDateFormatting(l.locale);
    }
  });

  group('dashboard', () {
    testWidgets('counts, groups and the queue come from the jobs', (tester) async {
      await _pump(tester, const Size(1440, 1400), '/tech');
      expect(find.text('Needs QC'), findsOneWidget);
      expect(find.text('Scheduled and preparing'), findsOneWidget);
      expect(find.text('Photo and QC'), findsOneWidget);
      expect(find.text('Needs attention'), findsOneWidget);
      expect(find.text('7 assigned'), findsOneWidget);
      // 25 + 30 + 40 + 25 minutes wait to start; the groups with no jobs are not shown.
      expect(find.text('120 min'), findsOneWidget);
      expect(find.text('Writing and paused'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('history starts folded and opens on a tap', (tester) async {
      await _pump(tester, const Size(1440, 1400), '/tech');
      expect(find.text('VHRS-279'), findsNothing);
      await tester.tap(find.text('History'));
      await tester.pumpAndSettle();
      expect(find.text('VHRS-279'), findsOneWidget);
    });

    testWidgets('every group starts folded and opens on a tap (owner 2026-12-24)', (tester) async {
      await _pump(tester, const Size(1440, 1400), '/tech');
      expect(find.byType(JobRow), findsNothing);
      for (final (group, job) in [('Photo and QC', 'VHRS-280'), ('Needs attention', 'VHRS-281')]) {
        await tester.tap(find.text(group));
        await tester.pumpAndSettle();
        expect(find.widgetWithText(JobRow, job), findsOneWidget);
      }
      expect(find.byType(JobRow), findsNWidgets(2), reason: 'the groups not tapped stay folded');
    });

    testWidgets('the robot shows the state and the backend sentence', (tester) async {
      await _pump(tester, const Size(1440, 1400), '/tech');
      expect(find.text('Danger'), findsOneWidget);
      expect(find.text('Máy trạm mất kết nối'), findsOneWidget);
    });

    testWidgets('a tile and a row open the right place', (tester) async {
      final router = await _pump(tester, const Size(1440, 1400), '/tech');
      await tester.tap(find.text('VHRS-276').first);
      await tester.pumpAndSettle();
      expect(router.routerDelegate.currentConfiguration.uri.path, '/tech/jobs/276');
      router.go('/tech');
      await tester.pumpAndSettle();
      await tester.tap(find.text('Needs QC'));
      await tester.pumpAndSettle();
      expect(router.routerDelegate.currentConfiguration.uri.path, '/tech/qc');
    });

    testWidgets('a failed load says so instead of showing an empty queue', (tester) async {
      await _pump(tester, const Size(1440, 1000), '/tech', jobs: Stream.error(const NoInternetException()), status: const []);
      expect(find.text('No connection to the server. Check your network.'), findsOneWidget);
      expect(find.text('Nothing assigned yet'), findsNothing);
      expect(find.text('Refresh'), findsNWidgets(2));
    });

    testWidgets('no jobs reads as nothing assigned', (tester) async {
      await _pump(tester, const Size(1440, 1000), '/tech', jobs: Stream.value(const []), status: const []);
      expect(find.text('Nothing assigned yet'), findsOneWidget);
    });

    for (final lang in Lang.values) {
      testWidgets('a phone stacks it without overflow in ${lang.name}', (tester) async {
        await _pump(tester, const Size(390, 844), '/tech', lang: lang.name);
        expect(tester.takeException(), isNull);
        expect(find.byType(NavigationBar), findsOneWidget);
      });
    }
  });

  group('job list', () {
    testWidgets('the filters split the jobs, and the QC tab carries a count', (tester) async {
      final router = await _pump(tester, const Size(1440, 1000), '/tech/jobs');
      expect(find.text('VHRS-276'), findsOneWidget);
      expect(find.text('VHRS-280'), findsNothing);
      expect(find.text('In progress · 4'), findsOneWidget);
      expect(find.text('History · 2'), findsOneWidget);

      await tester.tap(find.text('History · 2'));
      await tester.pumpAndSettle();
      expect(router.routerDelegate.currentConfiguration.uri.toString(), '/tech/jobs?filter=history');
      expect(find.text('VHRS-279'), findsOneWidget);
      expect(find.text('VHRS-281'), findsOneWidget);
      expect(find.text('VHRS-276'), findsNothing);

      await tester.tap(find.text('Needs QC · 1'));
      await tester.pumpAndSettle();
      expect(router.routerDelegate.currentConfiguration.uri.path, '/tech/qc');
      expect(find.text('VHRS-280'), findsOneWidget);
      expect(find.text('1'), findsOneWidget); // the rail's QC badge
    });

    testWidgets('history lists the latest day first, without the assigned count (owner 2026-12-24)', (tester) async {
      final past = [
        _job(301, JobStatus.done, start: DateTime.utc(2026, 11, 2)),
        _job(302, JobStatus.done, start: DateTime.utc(2026, 10, 1)),
        _job(303, JobStatus.failed, start: DateTime.utc(2026, 12, 5)),
      ];
      List<int> shown() => [for (final r in tester.widgetList<JobRow>(find.byType(JobRow))) r.job.id];
      final router = await _pump(tester, const Size(1440, 1400), '/tech/jobs?filter=history', jobs: Stream.value(past));
      expect(shown(), [303, 301, 302]);
      expect(find.text('3 assigned'), findsNothing);

      router.go('/tech');
      await tester.pumpAndSettle();
      await tester.tap(find.text('History'));
      await tester.pumpAndSettle();
      expect(shown().where((id) => id != 303), [301, 302]);
    });

    // Owner 2026-12-24: a missed job looked like any scheduled one and was counted as work in progress.
    final withMissed = [_job(275, JobStatus.scheduled), _job(276, JobStatus.writing), _job(277, JobStatus.scheduled, slot: 'MISSED')];

    testWidgets('a missed job is out of In progress, below it, with a red label', (tester) async {
      final router = await _pump(tester, const Size(1440, 1000), '/tech/jobs', jobs: Stream.value(withMissed));
      expect(find.text('In progress · 2'), findsOneWidget);
      expect(find.text('Waiting for the manager to reschedule · 1'), findsOneWidget);
      final pill = find.descendant(of: find.widgetWithText(JobRow, 'VHRS-277'), matching: find.byType(StatusPill));
      expect(tester.widget<StatusPill>(pill).label, 'Slot missed');
      expect(tester.widget<StatusPill>(pill).color, AppColors.error);
      expect(tester.getTopLeft(find.text('VHRS-277')).dy, greaterThan(tester.getTopLeft(find.text('VHRS-275')).dy));

      await tester.enterText(find.byType(TextFormField), '277');
      await tester.pumpAndSettle();
      expect(find.text('VHRS-277'), findsOneWidget);
      expect(find.text('No job matches this search.'), findsNothing);
      router.go('/tech/jobs?filter=history');
      await tester.pumpAndSettle();
      expect(find.textContaining('Waiting for the manager'), findsNothing);
    });

    for (final lang in Lang.values) {
      testWidgets('only missed jobs: the list says none can be started, on a phone in ${lang.name}', (tester) async {
        await _pump(tester, const Size(390, 844), '/tech/jobs', lang: lang.name, jobs: Stream.value([withMissed.last]));
        expect(find.text(techDictionaries[lang]!['dk.jobs.noneReady']!), findsOneWidget);
        expect(find.text('VHRS-277'), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('the dashboard leaves a missed job out of the queue and its minutes', (tester) async {
      await _pump(tester, const Size(1440, 1400), '/tech', jobs: Stream.value(withMissed));
      await tester.tap(find.text('Waiting for the manager to reschedule'));
      await tester.pumpAndSettle();
      expect(find.text('Slot missed'), findsOneWidget);
      expect(find.text('25 min'), findsNWidgets(2), reason: 'the total and the one queued job, not 50');
      expect(find.text('50 min'), findsNothing);
    });

    testWidgets('search finds by order code and job number', (tester) async {
      await _pump(tester, const Size(1440, 1000), '/tech/jobs');
      await tester.enterText(find.byType(TextFormField), 'vhrs-275');
      await tester.pumpAndSettle();
      expect(find.text('VHRS-275'), findsOneWidget);
      expect(find.text('VHRS-276'), findsNothing);
      await tester.enterText(find.byType(TextFormField), '277');
      await tester.pumpAndSettle();
      expect(find.text('VHRS-277'), findsOneWidget);
      await tester.enterText(find.byType(TextFormField), 'nope');
      await tester.pumpAndSettle();
      expect(find.text('No job matches this search.'), findsOneWidget);
    });

    for (final size in const [Size(1440, 1000), Size(390, 844)]) {
      testWidgets('at ${size.width}: list and job are separate pages, and back keeps the filter', (tester) async {
        final router = await _pump(tester, size, '/tech/jobs?filter=history');
        expect(find.text('Final sketch'), findsNothing);
        await tester.tap(find.text('VHRS-279'));
        await tester.pumpAndSettle();
        expect(router.routerDelegate.currentConfiguration.uri.toString(), '/tech/jobs/279?filter=history');
        expect(find.text('Job for VHRS-279'), findsOneWidget);
        expect(find.text('Job event history'), findsNothing, reason: 'removed by the owner 2026-12-22');
        expect(find.text('Final sketch'), findsOneWidget, reason: 'the reference column stays beside the steps');
        expect(find.text('Find a job'), findsNothing);
        expect(tester.takeException(), isNull);
        await tester.tap(find.text('Back to jobs'));
        await tester.pumpAndSettle();
        expect(router.routerDelegate.currentConfiguration.uri.toString(), '/tech/jobs?filter=history');
        expect(find.text('Find a job'), findsOneWidget);
      });
    }

    testWidgets('a job that is not mine reads as not found', (tester) async {
      await _pump(tester, const Size(1440, 1000), '/tech/jobs/999',
          detail: (_) => Stream.error(const NotFoundException('x', 'JOB_NOT_FOUND')));
      expect(find.text('This job does not exist or is not assigned to you.'), findsOneWidget);
    });

    testWidgets('a written job in the QC list opens its photos page', (tester) async {
      final router = await _pump(tester, const Size(1440, 1000), '/tech/qc');
      await tester.tap(find.text('VHRS-280'));
      await tester.pumpAndSettle();
      // A written job opens its photos page, which lives under /tech/qc.
      expect(router.routerDelegate.currentConfiguration.uri.toString(), '/tech/qc/280');
    });
  });

  group('job page: steps, step work and the reference column (2026-11-27)', () {
    const ref = JobReference(
      pages: 2,
      pagesAssumed: false,
      sketchVersion: 3,
      paper: RefMaterial(name: 'Art A5', spec: 'A5 · 120 gsm · ART', need: 4, stock: 1),
      pen: RefMaterial(name: 'Gel 0.5', spec: 'GEL · 0.5 mm', need: 1, stock: 12),
      ink: RefMaterial(name: 'Black', spec: '#000000', hex: '#000000', need: 1, stock: 30),
      approachNote: 'Write the signature lower right.',
    );

    testWidgets('robot control is one button in the header: shown always, open only at a robot step', (tester) async {
      const t = T(Lang.en);
      TechButton control() => tester.widget<TechButton>(find.widgetWithText(TechButton, t('rb.title')));
      // Preparing, not calibrated: the job is on Calibrate, robot control waits.
      await _pump(tester, const Size(1440, 2000), '/tech/jobs/276');
      expect(control().onPressed, isNull);
      expect(find.byTooltip(t('dk.ctl.locked')), findsOneWidget);
      // Calibrated: the job is on Start writing, robot control opens; the step has its own button there too.
      await tester.pumpWidget(const SizedBox());
      await _pump(tester, const Size(1440, 2000), '/tech/jobs/276',
          detail: (id) => Stream.value(_detail(id, calibration: Calibration(id: 9, isValid: true, createdAt: DateTime.utc(2026)))));
      expect(_open('write'), findsOneWidget);
      expect(control().onPressed, isNotNull);
      // the write step is its two buttons; "Writing done" waits for the writing
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, t('td.flow.finish'))).onPressed, isNull);
      final open = tester.widget<TechButton>(find.widgetWithText(TechButton, t('dk.ws.openControl')));
      expect(open.onPressed, isNotNull);
      // A job without a robot shows the button too, locked.
      await tester.pumpWidget(const SizedBox());
      await _pump(tester, const Size(1440, 2000), '/tech/jobs/282');
      expect(control().onPressed, isNull);
      expect(tester.takeException(), isNull);
    });

    testWidgets('the current step opens and its materials light up; nothing is taken from stock here', (tester) async {
      await _pump(tester, const Size(1440, 2000), '/tech/jobs/276', reference: ref);
      expect(_open('calibrate'), findsOneWidget, reason: 'a preparing job without calibration is on Calibrate');
      expect(find.text('Final sketch'), findsOneWidget);
      expect(find.text('Approved · v3'), findsOneWidget);
      expect(find.text('2 page(s) per copy'), findsOneWidget);
      expect(find.text('Need 4 · in stock 1 · Not enough in stock'), findsOneWidget);
      expect(find.text('Paper · Used in this step'), findsOneWidget);
      expect(find.text('Pen · Used in this step'), findsOneWidget);
      expect(find.text('Ink'), findsWidgets);
      // owner 2026-12-22: no instructions card and no writing progress on this page
      expect(find.text('Write the signature lower right.'), findsNothing);
      expect(find.text(const T(Lang.en)('dk.wt.title')), findsNothing);
      expect(find.text('Paper taken'), findsNothing, reason: 'materials are managed by people (owner 2026-12-21)');

      await tester.tap(find.text('Choose the robot').first);
      await tester.pumpAndSettle();
      expect(_open('robot'), findsOneWidget);
      expect(find.text('This step is done.'), findsOneWidget);
      expect(find.text('Paper · Used in this step'), findsNothing);
      await tester.tap(find.byKey(const ValueKey('step-calibrate')));
      await tester.pumpAndSettle();
      expect(_open('calibrate'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('without /reference the column keeps the names and says what is missing', (tester) async {
      await _pump(tester, const Size(1440, 2000), '/tech/jobs/276');
      expect(find.text('Ballpoint'), findsOneWidget);
      expect(find.text('Quantities and the preview are not available from the server yet.'), findsOneWidget);
      expect(find.text('No preview image. Download the job package to see the writing path.'), findsOneWidget);
    });

    testWidgets('the reference column shows what the customer sent, beside the final sketch', (tester) async {
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/276',
          original: const CustomerOriginal(sketchPages: 2, photos: [
            CustomerPhoto(inputId: 9),
            CustomerPhoto(inputId: 10, isPdf: true, fileUrl: 'https://storage.example/orig.pdf'),
          ]));
      expect(find.text('What the customer sent'), findsOneWidget);
      expect(find.text('Customer sketch, page 1'), findsOneWidget);
      expect(find.text('Customer sketch, page 2'), findsOneWidget);
      expect(find.text('Original photo 1'), findsOneWidget);
      expect(find.text('PDF file 2'), findsOneWidget);
      expect(find.text('For reference only: the robot writes the final sketch above.'), findsOneWidget);
      expect(find.text('Final sketch'), findsOneWidget, reason: 'the final sketch stays as it was');
      await tester.tap(find.bySemanticsLabel('Original photo 1').first);
      await tester.pumpAndSettle();
      expect(find.byType(InteractiveViewer), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('an order sent without a sketch or photo says so', (tester) async {
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/276');
      expect(find.text('The customer sent no sketch or photo with this order.'), findsOneWidget);
    });

    testWidgets('a scheduled job without its package cannot start, and has nothing to take from stock', (tester) async {
      final api = _Api();
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/282', api: api, mine: const [_danger, _writer]);
      expect(find.text('Take materials from stock'), findsNothing);
      await tester.tap(find.text('Choose the robot').first);
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('step-calibrate')));
      await tester.pumpAndSettle();
      expect(_open('calibrate'), findsOneWidget);
      // the package is not verified on this screen yet: the job cannot start, and says why
      expect(find.text(const T(Lang.en)('dk.ws.downloadFirst')), findsOneWidget);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Begin preparation')).onPressed, isNull);
      expect(api.prepared, isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('opening a scheduled job only fetches its package; it starts on the button (owner 2026-12-23)', (tester) async {
      final api = _Api()..packageHash = 'abc';
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/275', api: api, detail: (id) => Stream.value(_ready(id, robot: 46)));
      expect(api.downloaded, [275]);
      expect(api.prepared, isEmpty, reason: 'a job only looked at stays SCHEDULED and does not take the robot');
      expect(_open('calibrate'), findsOneWidget);
      final start = find.widgetWithText(TechButton, 'Begin preparation');
      expect(tester.widget<TechButton>(start).onPressed, isNotNull);
      await tester.tap(start);
      await tester.pumpAndSettle();
      expect(api.prepared, [275]);
      expect(api.chosen, isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('a job off its schedule starts only with a reason; no answer leaves it alone (owner 2026-12-23)', (tester) async {
      final api = _Api()
        ..packageHash = 'abc'
        ..needsReason = true;
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/275', api: api, detail: (id) => Stream.value(_ready(id, robot: 46)));
      final start = find.widgetWithText(TechButton, 'Begin preparation');
      await tester.tap(start);
      await tester.pumpAndSettle();
      expect(find.byType(Dialog), findsOneWidget);
      await tester.tap(find.descendant(of: find.byType(Dialog), matching: find.text('Cancel')));
      await tester.pumpAndSettle();
      expect(api.prepared, isEmpty);

      await tester.tap(start);
      await tester.pumpAndSettle();
      final go = find.descendant(of: find.byType(Dialog), matching: find.widgetWithText(TechButton, 'Begin preparation'));
      expect(tester.widget<TechButton>(go).onPressed, isNull, reason: 'a reason is needed first');
      await tester.enterText(find.descendant(of: find.byType(Dialog), matching: find.byType(EditableText)), 'Customer is waiting');
      await tester.pumpAndSettle();
      await tester.tap(go);
      await tester.pumpAndSettle();
      expect(api.prepared, [275]);
      expect(api.reasons, ['Customer is waiting']);
      expect(tester.takeException(), isNull);
    });

    testWidgets('the only robot in service is attached on the button, not on opening', (tester) async {
      final api = _Api()..packageHash = 'abc';
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/282',
          api: api, mine: const [_writer, _broken], detail: (id) => Stream.value(_ready(id)));
      expect(api.chosen, isEmpty);
      expect(api.prepared, isEmpty);
      await tester.tap(find.widgetWithText(TechButton, 'Begin preparation'));
      await tester.pumpAndSettle();
      expect(api.chosen, [(282, 47)]);
      expect(api.prepared, [282]);
    });

    testWidgets('picking a robot with the package verified does not start the job', (tester) async {
      final api = _Api()..packageHash = 'abc';
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/282',
          api: api, mine: const [_danger, _writer], detail: (id) => Stream.value(_ready(id)));
      await tester.tap(find.text('FR3-02').last);
      await tester.pumpAndSettle();
      final choose = find.widgetWithText(TechButton, 'Choose this robot');
      await tester.ensureVisible(choose);
      await tester.tap(choose);
      await tester.pumpAndSettle();
      expect(api.chosen, [(282, 47)]);
      expect(api.prepared, isEmpty);
    });

    for (final w in [1000.0, 390.0]) {
      testWidgets('the three parts fit a $w window', (tester) async {
        await _pump(tester, Size(w, 4000), '/tech/jobs/276', reference: ref);
        expect(find.text('Final sketch'), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('the job a robot is writing', () {
    RobotStatus robot({OpenRun? run, List<RobotAlert> alerts = const []}) => RobotStatus(
          robotId: 46, robotCode: 'ROB-01', station: 'Desk 1', state: RobotHealth.pausedSafe, headline: 'Đã dừng an toàn: kiểm tra rồi mới tiếp tục',
          level: 3, connection: 'ONLINE', active: true, enabledModes: const ['MOCK', 'SIM', 'REAL'], jobId: 276, jobStatus: 'WRITING', openRun: run, alerts: alerts);
    final jobs = [_job(275, JobStatus.scheduled), _job(276, JobStatus.writing), _job(277, JobStatus.scheduled)];
    final alert = RobotAlert(id: 1, robotId: 46, code: 'X', level: 3, title: 'Lực quá lớn', action: '', estopAdvised: false, occurrences: 1, raisedAt: DateTime.utc(2026, 12, 22));
    final runs = [
      {'run_id': 'a', 'mode': 'REAL', 'counts': true, 'result': 'UNKNOWN', 'started_at': '2026-12-22T07:00:00Z', 'completed_strokes': 59, 'total_strokes': 601},
    ];
    LiveView live({int job = 276, String state = 'WRITING'}) {
      final f = LiveFrame.fromJson({'seq': 1, 'state': state, 'job_id': job, 'stroke': 301, 'total_strokes': 601});
      return LiveView(Live(robotId: 46, robotCode: 'ROB-01', online: true, status: const AgentStatus(), lastSeq: 1, frames: [f]), f);
    }

    const open = OpenRun(runId: 'b', mode: 'REAL', dryRun: false, completedStrokes: 0, totalStrokes: 601);

    testWidgets('stopped: the card shows the order, where it stopped, the alerts and the way to Robot control', (tester) async {
      final router = await _pump(tester, const Size(1440, 1400), '/tech', jobs: Stream.value(jobs), status: [robot(alerts: [alert])], runs: runs);
      Finder on(String s) => find.descendant(of: find.byType(RobotCard), matching: find.text(s));
      expect(on('VHRS-276'), findsOneWidget);
      expect(on('Stopped at stroke 59 / 601'), findsOneWidget);
      expect(on('9%'), findsOneWidget);
      expect(find.textContaining('Đã dừng an toàn'), findsNothing);
      expect(find.text('Mock'), findsNothing);
      await tester.tap(on('1 alerts, level 3'));
      await tester.pumpAndSettle();
      expect(find.text('Lực quá lớn'), findsOneWidget);
      await tester.tapAt(const Offset(5, 5));
      await tester.pumpAndSettle();
      await tester.tap(on('VHRS-276'));
      await tester.pumpAndSettle();
      expect(router.routerDelegate.currentConfiguration.uri.toString(), '/tech/jobs/276');
    });

    testWidgets('writing: the strokes are the live ones, and only of this job', (tester) async {
      await _pump(tester, const Size(1440, 1400), '/tech', jobs: Stream.value(jobs), status: [robot(run: open)], runs: runs, live: live());
      expect(find.text('Stroke 301 / 601'), findsOneWidget);
      expect(find.text('50%'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      await _pump(tester, const Size(1440, 1400), '/tech', jobs: Stream.value(jobs), status: [robot(run: open)], runs: runs, live: live(job: 1));
      expect(find.textContaining('/ 601'), findsNothing);
    });

    testWidgets('the job list has the writing job on ink, the others not', (tester) async {
      await _pump(tester, const Size(390, 1000), '/tech/jobs', jobs: Stream.value(jobs));
      Color? fill(String code) => (tester
              .widget<Container>(find.descendant(of: find.widgetWithText(JobRow, code), matching: find.byType(Container)).first)
              .decoration as BoxDecoration?)
          ?.color;
      expect(fill('VHRS-276'), AppColors.ink);
      expect(tester.widget<Text>(find.text('VHRS-276')).style!.color, AppColors.onInk);
      expect(fill('VHRS-275'), AppColors.background);
      expect(tester.takeException(), isNull);
    });
  });

  testWidgets('a chosen filter chip can be read: its text is light on ink', (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(
        body: Row(children: [
          ChoiceChip(label: const Text('chosen'), selected: true, onSelected: (_) {}),
          FilterChip(label: const Text('filter'), selected: true, onSelected: (_) {}),
          ChoiceChip(label: const Text('other'), selected: false, onSelected: (_) {}),
        ]),
      ),
    ));
    Color? ink(String s) => tester.widget<RichText>(find.descendant(of: find.text(s), matching: find.byType(RichText))).text.style!.color;
    expect(ink('chosen'), AppColors.onInk);
    expect(ink('filter'), AppColors.onInk);
    expect(ink('other'), AppColors.textPrimary);
  });

  group('my robots and the robot choice (migration 0032)', () {
    testWidgets('the dashboard lists the robots given to me with the connected and working counts', (tester) async {
      final router = await _pump(tester, const Size(1440, 1400), '/tech', mine: const [_danger, _writer, _broken]);
      expect(find.text('My robots'), findsOneWidget);
      expect(find.text('Connected 1 / 3 · Working 1'), findsOneWidget);
      expect(find.text('Connected'), findsOneWidget);
      expect(find.text('Disconnected'), findsOneWidget);
      expect(find.text('Never connected'), findsOneWidget);
      expect(find.text('Under maintenance'), findsOneWidget);
      expect(find.text('Real robot'), findsNothing, reason: 'no agent modes on the card (owner 2026-12-22)');

      await tester.tap(find.text('FR3-01'));
      await tester.pumpAndSettle();
      expect(router.routerDelegate.currentConfiguration.uri.toString(), '/tech/jobs?robot=46');
      expect(find.text('Showing the jobs of FR3-01.'), findsOneWidget);
      expect(find.text('VHRS-276'), findsOneWidget);
      expect(find.text('VHRS-282'), findsNothing, reason: 'a job without a robot is not on FR3-01');
      await tester.tap(find.text('Show all'));
      await tester.pumpAndSettle();
      expect(find.text('VHRS-282'), findsOneWidget);
      expect(find.textContaining('No robot chosen'), findsOneWidget);
    });

    testWidgets('no robot given yet says to ask the manager', (tester) async {
      await _pump(tester, const Size(1440, 1400), '/tech', mine: const []);
      expect(find.text('No robot is assigned to you yet. Ask the manager to assign one.'), findsOneWidget);
    });

    testWidgets('a scheduled job without a robot: pick one of mine, not one in maintenance', (tester) async {
      final api = _Api();
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/282', mine: const [_danger, _writer, _broken], api: api);
      expect(find.text('No robot chosen'), findsWidgets);
      expect(find.text('Download the job package first.'), findsOneWidget, reason: 'the step list says why Prepare waits');
      // The robot choice is the first step now (owner 2026-12-21: the package is fetched by itself): it opens at once.
      final choose = find.widgetWithText(TechButton, 'Choose this robot');
      expect(tester.widget<TechButton>(choose).onPressed, isNull);

      await tester.tap(find.text('FR3-03'));
      await tester.pumpAndSettle();
      expect(tester.widget<TechButton>(choose).onPressed, isNull, reason: 'a robot in maintenance cannot be chosen');

      await tester.tap(find.text('FR3-01').last);
      await tester.pumpAndSettle();
      expect(find.textContaining('FR3-01 is not connected now'), findsOneWidget);
      await tester.ensureVisible(choose);
      await tester.tap(choose);
      await tester.pumpAndSettle();
      expect(api.chosen, [(282, 46)]);
      expect(api.prepared, isEmpty, reason: 'no verified package yet: the job stays SCHEDULED');
    });

    testWidgets('one robot in service: no robot to pick, preparing attaches it (owner 2026-11-30)', (tester) async {
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/282', mine: const [_writer, _broken], api: _Api());
      final steps = jobSteps(_detail(282), verified: true, soleRobot: _writer);
      expect(steps.firstWhere((s) => s.key == 'robot').done, isTrue);
      expect(jobSteps(_detail(282), verified: true).firstWhere((s) => s.key == 'robot').done, isFalse);
    });

    testWidgets('two robots in service: the technician still picks', (tester) async {
      await _pump(tester, const Size(1440, 2400), '/tech/jobs/282', mine: const [_danger, _writer], api: _Api());
      expect(find.textContaining('your only robot in service'), findsNothing);
    });

    testWidgets('a preparing job takes a calibration typed by hand once P0 to P2 span the paper', (tester) async {
      final api = _Api();
      await _pump(tester, const Size(1440, 3000), '/tech/jobs/276', api: api);
      await tester.tap(find.text('Enter by hand'));
      await tester.pumpAndSettle();
      // owner 2026-11-30: one tick for the three checks (each is still sent to the backend)
      await tester.tap(find.text('Frame mounted, paper clamped, force zeroed'));
      final fields = find.descendant(of: find.byType(CalibrationCard), matching: find.byType(TextFormField));
      expect(fields, findsNWidgets(10));
      final values = ['0.1', '0', '0', '0', '100', '0', '0', '0', '100', '0'];
      for (var i = 0; i < 10; i++) {
        await tester.enterText(fields.at(i), values[i]);
      }
      await tester.pumpAndSettle();
      final send = find.widgetWithText(TechButton, 'Send calibration');
      await tester.ensureVisible(send);
      await tester.tap(send);
      await tester.pumpAndSettle();
      expect(api.calibrations, hasLength(1));
      expect(api.calibrations.single['probe_points'], [
        {'x': 0.0, 'y': 0.0, 'z': 0.0},
        {'x': 100.0, 'y': 0.0, 'z': 0.0},
        {'x': 0.0, 'y': 100.0, 'z': 0.0},
      ]);
      expect((api.calibrations.single['checklist'] as Map).values.every((v) => v == true), isTrue);
    });

    testWidgets('a saved position is the default and is sent with the checklist and an optional force zero', (tester) async {
      final api = _Api();
      final saved = SavedPosition(id: 11, probes: 4, hasMotion: true, measuredAt: DateTime.utc(2026, 11, 29, 2), measuredByName: 'Technical Staff');
      await _pump(tester, const Size(1440, 3000), '/tech/jobs/276', api: api, detail: (id) => Stream.value(_detail(id, saved: saved)));
      expect(find.textContaining('measured'), findsWidgets);
      expect(find.textContaining('Technical Staff'), findsWidgets);
      final use = find.widgetWithText(TechButton, 'Use the saved position');
      expect(tester.widget<TechButton>(use).onPressed, isNull, reason: 'the checklist comes first');
      // owner 2026-11-30: one tick for the three checks (each is still sent to the backend)
      await tester.tap(find.text('Frame mounted, paper clamped, force zeroed'));
      final offset = find.descendant(of: find.byType(CalibrationCard), matching: find.byType(TextFormField));
      expect(offset, findsOneWidget);
      await tester.enterText(offset, 'abc');
      await tester.pumpAndSettle();
      expect(tester.widget<TechButton>(use).onPressed, isNull, reason: 'a force zero that is not a number');
      await tester.enterText(offset, '0,2');
      await tester.pumpAndSettle();
      await tester.ensureVisible(use);
      await tester.tap(use);
      await tester.pumpAndSettle();
      expect(api.savedCalibrations, hasLength(1));
      final (job, checks, zero) = api.savedCalibrations.single;
      expect((job, zero), (276, 0.2));
      expect(checks.values.every((v) => v), isTrue);
      expect(api.calibrations, isEmpty);
    });

    // Owner 2026-12-22: an accepted calibration opens the next step at the top of the page.
    Future<_Api> sendSaved(WidgetTester tester, {JobStatus? status, NetworkException? refuse, bool passes = true}) async {
      final api = _Api()..refuse = refuse;
      final saved = SavedPosition(id: 11, probes: 4, hasMotion: true, measuredAt: DateTime.utc(2026, 11, 29, 2));
      await _pump(tester, const Size(1440, 700), '/tech/jobs/276', api: api,
          detail: (id) => Stream.value(_detail(id, saved: saved, status: status,
              calibration: api.savedCalibrations.isEmpty ? null : Calibration(id: 9, isValid: passes, createdAt: DateTime.utc(2026)))));
      if (status == JobStatus.paused) {
        await tester.tap(find.byKey(const ValueKey('step-calibrate')));
        await tester.pumpAndSettle();
      }
      final tick = find.text('Frame mounted, paper clamped, force zeroed');
      await tester.ensureVisible(tick);
      await tester.pumpAndSettle();
      await tester.tap(tick);
      await tester.pumpAndSettle();
      final use = find.widgetWithText(TechButton, 'Use the saved position');
      await tester.ensureVisible(use);
      await tester.pumpAndSettle();
      expect(_scrolled(tester), greaterThan(0));
      await tester.tap(use);
      await tester.pumpAndSettle();
      return api;
    }

    testWidgets('an accepted calibration opens the next step at the top of the page', (tester) async {
      final api = await sendSaved(tester);
      expect(api.savedCalibrations, hasLength(1));
      expect(_open('write'), findsOneWidget);
      expect(_scrolled(tester), 0);
      expect(find.textContaining('Job data has been refreshed'), findsNothing);
    });

    testWidgets('a PAUSED job calibrated again goes on to Start writing', (tester) async {
      await sendSaved(tester, status: JobStatus.paused);
      expect(_open('write'), findsOneWidget);
      expect(_scrolled(tester), 0);
    });

    testWidgets('a refused calibration stays on the step, with the reason beside the button', (tester) async {
      await sendSaved(tester, refuse: const NotFoundException('x', 'NOT_FOUND'));
      expect(_open('calibrate'), findsOneWidget);
      expect(_scrolled(tester), greaterThan(0));
      final error = find.descendant(of: find.byType(CalibrationCard),
          matching: find.text(techErrorText(const T(Lang.en), const NotFoundException('x', 'NOT_FOUND'))));
      expect(error, findsOneWidget);
    });

    testWidgets('a calibration that did not pass stays on the step', (tester) async {
      await sendSaved(tester, passes: false);
      expect(_open('calibrate'), findsOneWidget);
      expect(_scrolled(tester), greaterThan(0));
    });

    testWidgets('four steps, and the QC one leads to the QC tab once written (owner 2026-12-22)', (tester) async {
      const t = T(Lang.en);
      TechButton qc() => tester.widget<TechButton>(find.widgetWithText(TechButton, t('dk.ws.openPhotos')));
      await _pump(tester, const Size(1440, 2000), '/tech/jobs/276');
      expect([for (final s in tester.widget<JobJourney>(find.byType(JobJourney)).steps) s.key], ['robot', 'calibrate', 'write', 'photos']);
      await tester.tap(find.byKey(const ValueKey('step-photos')));
      await tester.pumpAndSettle();
      expect(qc().onPressed, isNull);
      await tester.pumpWidget(const SizedBox());
      final router = await _pump(tester, const Size(1440, 2000), '/tech/jobs/276',
          detail: (id) => Stream.value(_detail(id, status: JobStatus.written)));
      expect(_open('photos'), findsOneWidget);
      qc().onPressed!();
      await tester.pumpAndSettle();
      expect(router.routerDelegate.currentConfiguration.uri.toString(), '/tech/qc/276');
    });

    testWidgets('no saved position: measuring the 4 corners is the default, and the saved tab leads to the Robot page', (tester) async {
      final router = await _pump(tester, const Size(1440, 3000), '/tech/jobs/276');
      // 0041: the corners of the order's real sheet are measured in the job and saved for the robot (save_position)
      final open = find.byKey(const ValueKey('cal-corners-open'));
      expect(tester.widget<TechButton>(open).onPressed, isNull, reason: 'the checklist comes first');
      // owner 2026-11-30: one tick for the three checks (each is still sent to the backend)
      await tester.tap(find.text('Frame mounted, paper clamped, force zeroed'));
      await tester.pumpAndSettle();
      expect(tester.widget<TechButton>(open).onPressed, isNotNull);
      await tester.tap(find.widgetWithText(TechButton, 'Calibration file'));
      await tester.pumpAndSettle();
      expect(find.text('Choose calibration.json'), findsOneWidget);
      await tester.tap(find.text('Saved position'));
      await tester.pumpAndSettle();
      expect(find.textContaining('has no saved position for size A5'), findsOneWidget);
      await tester.tap(find.widgetWithText(TechButton, 'Measure this size'));
      await tester.pumpAndSettle();
      expect(router.routerDelegate.currentConfiguration.uri.toString(), '/tech/robot?robot=46&size=A5');
    });

    for (final lang in Lang.values) {
      testWidgets('the robot strip and the job steps fit a phone in ${lang.name}', (tester) async {
        await _pump(tester, const Size(390, 844), '/tech', lang: lang.name, mine: const [_danger, _writer, _broken]);
        expect(tester.takeException(), isNull);
        await _pump(tester, const Size(390, 844), '/tech/jobs/282', lang: lang.name, mine: const [_danger, _writer, _broken]);
        expect(tester.takeException(), isNull);
      });
    }
  });

  test('a job without a robot reads, waits for one before Prepare, and is labelled', () {
    final j = TechJob.fromJson({
      'id': 5, 'order_id': 9, 'order_code': 'VHRS-5', 'robot_id': null, 'robot_code': '', 'technician_id': 4, 'status': 'SCHEDULED',
      'is_rewrite': false, 'slot_start': '2026-11-26T01:00:00Z', 'slot_end': '2026-11-26T02:00:00Z', 'estimated_duration_min': 60,
      'package_hash': 'a', 'downloaded_at': '2026-11-26T00:00:00Z',
    });
    expect(j.robotId, isNull);
    expect(jobRobotLabel(const T(Lang.en), j), 'No robot chosen');
    final d = TechJobDetail(job: j, orderType: 'OT3_TEMPLATE', quantity: 1, canStart: false, incidents: const []);
    expect(d.permissions('a').chooseRobot, isTrue);
    expect(d.permissions('a').prepare, isFalse);
    final withRobot = TechJobDetail(
      job: TechJob.fromJson({...{
        'id': 5, 'order_id': 9, 'technician_id': 4, 'status': 'SCHEDULED', 'is_rewrite': false, 'slot_start': '2026-11-26T01:00:00Z',
        'slot_end': '2026-11-26T02:00:00Z', 'estimated_duration_min': 60, 'package_hash': 'a', 'downloaded_at': '2026-11-26T00:00:00Z',
      }, 'robot_id': 46}),
      orderType: 'OT3_TEMPLATE', quantity: 1, canStart: false, incidents: const [],
    );
    expect(withRobot.permissions('a').prepare, isTrue);
    expect(withRobot.permissions('a').calibrate, isFalse);
  });

  test('the step list ticks what is done and says why the next steps wait', () {
    final cal = Calibration(id: 1, isValid: true, createdAt: DateTime.utc(2026, 11, 26, 1));
    final none = jobSteps(_detail(282), verified: false);
    expect(none.map((s) => s.key), ['robot', 'calibrate', 'write', 'photos']);
    expect(none.firstWhere((s) => s.key == 'robot').done, isFalse);
    expect(none.firstWhere((s) => s.key == 'calibrate').why, 'tw.why.download');

    final preparing = jobSteps(_detail(276), verified: true);
    expect(preparing.firstWhere((s) => s.key == 'write').why, 'tw.why.calibrate');
    final calibrated = jobSteps(_detail(276, calibration: cal), verified: true);
    expect([for (final s in calibrated) s.done], [true, true, false, false]);
    expect([for (final s in calibrated) s.why], [null, null, null, 'tw.why.photos']);
    expect(realEnableCommand(276), 'real-enable --config agent.json --job 276 --minutes 120');
  });

  // Owner 2026-12-22: "Start and write" was ticked at stroke 0, as soon as the start was recorded.
  Map<String, dynamic> run(String result, {bool counts = true, bool backfilled = false}) => {
        'run_id': result, 'mode': 'REAL', 'counts': counts, 'result': result, 'started_at': '2026-12-22T07:03:47Z', 'backfilled': backfilled,
      };

  test('a job is written once every copy has its finished run and none is open, as the backend counts', () {
    bool wrote(List<Map<String, dynamic>> runs) => WritingTime.fromJson({'runs': runs}).wrote(2);
    final done = run('DONE');
    expect(wrote([]), isFalse);
    expect(wrote([done]), isFalse, reason: 'one of two copies');
    expect(wrote([done, run('STOPPED')]), isFalse);
    expect(wrote([done, run('DONE', counts: false)]), isFalse, reason: 'a simulated run writes nothing');
    expect(wrote([done, run('DONE', backfilled: true)]), isFalse);
    expect(wrote([done, run('STOPPED'), done]), isTrue);
    expect(wrote([done, done, run('OPEN')]), isFalse, reason: 'written again: the arm is moving');
  });

  test('the write step is ticked by Writing done, not by the recorded start', () {
    JobStep step(JobStatus s, String k) => jobSteps(_detail(276, status: s), verified: true).firstWhere((x) => x.key == k);
    for (final s in [JobStatus.writing, JobStatus.paused]) {
      expect((step(s, 'write').done, step(s, 'write').why), (false, null));
      expect(step(s, 'photos').why, 'tw.why.photos');
    }
    expect((step(JobStatus.written, 'write').done, step(JobStatus.written, 'photos').why), (true, null));
    expect(step(JobStatus.photoUploaded, 'photos').done, isTrue);
  });

  testWidgets('while the robot writes the job stays on Start writing; Writing done works after the last copy', (tester) async {
    const t = T(Lang.en);
    TechButton button(String key) => tester.widget<TechButton>(find.widgetWithText(TechButton, t(key)));
    Stream<TechJobDetail> writing(int id) => Stream.value(_detail(id, status: JobStatus.writing));
    await _pump(tester, const Size(1440, 2000), '/tech/jobs/276', detail: writing, runs: [run('DONE'), run('OPEN')]);
    expect(_open('write'), findsOneWidget);
    expect(find.byTooltip(t('dk.ws.why.finish')), findsOneWidget);
    expect((button('td.flow.finish').onPressed, button('dk.ws.openControl').onPressed == null), (null, false));
    await tester.pumpWidget(const SizedBox());
    await _pump(tester, const Size(1440, 2000), '/tech/jobs/276', detail: writing, runs: [run('DONE'), run('DONE')]);
    expect(_open('write'), findsOneWidget);
    expect(button('td.flow.finish').onPressed, isNotNull);
    expect(tester.takeException(), isNull);
  });

  test('calibration.json is read like robot_console.py: notes dropped, unmeasured values refused with their paths', () {
    final body = readCalibrationFile('﻿{"_help":"x","checklist":{"frame_mounted":true,"_n":"y"},"force_zero_offset":0.2,'
        '"probe_points":[{"x":1,"y":2,"z":3}],"frame_transform":{"_note":"z","motion":{"a":1}}}');
    expect(body.containsKey('_help'), isFalse);
    expect(body['checklist'], {'frame_mounted': true});
    expect(body['frame_transform'], {'motion': {'a': 1}});
    expect(
      () => readCalibrationFile('{"checklist":{},"force_zero_offset":0,"probe_points":[{"x":"<P0 x>","y":null,"z":1}]}'),
      throwsA(isA<CalibrationFileError>().having((e) => e.paths, 'paths', ['probe_points[0].x', 'probe_points[0].y'])),
    );
    expect(() => readCalibrationFile('not json'), throwsA(isA<CalibrationFileError>().having((e) => e.key, 'key', 'td.cal.notJson')));
    expect(() => readCalibrationFile('{"checklist":{}}'), throwsA(isA<CalibrationFileError>().having((e) => e.key, 'key', 'td.cal.shape')));
    expect(probePlaneValid([(x: 0, y: 0, z: 0), (x: 100, y: 0, z: 0), (x: 0, y: 100, z: 0)]), isTrue);
    expect(probePlaneValid([(x: 0, y: 0, z: 0), (x: 50, y: 0, z: 0), (x: 100, y: 0, z: 0)]), isFalse);
  });

  test('times read on the workshop clock, and API errors translate', () {
    const t = T(Lang.en);
    expect(jobStamp(t, DateTime.utc(2026, 10, 23, 7, 50)), '14:50 23/10');
    expect(techErrorText(t, const ConflictException('x', 'JOB_NOT_ACTIVE')), 'This job is no longer active.');
    expect(techErrorText(t, const ConflictException('Lỗi lạ', 'SOME_NEW_CODE')), 'Lỗi lạ');
    expect(techErrorText(t, const ServerException('x', 500)), 'The server had a problem. Try again later.');
  });

  test('a PAUSED job calibrated again is stale until a new simulation is recorded', () {
    JobEvent e(int id, String type) => JobEvent(id: id, eventType: type, occurredAt: DateTime.utc(2026, 11, 26, 0, id));
    // Latest first, as TechApi.allEvents returns them.
    expect(simulationStale([e(3, 'CALIBRATED'), e(2, 'PAUSE'), e(1, 'SIMULATED')]), isTrue);
    expect(simulationStale([e(4, 'SIMULATED'), e(3, 'CALIBRATED'), e(1, 'SIMULATED')]), isFalse);
    expect(simulationStale([e(2, 'PROGRESS')]), isFalse);
  });

  test('the simulation can be recorded while PAUSED, as the backend allows after a recalibration', () {
    TechJobDetail paused(JobStatus s) => TechJobDetail(
          job: TechJob(
            id: 1, orderId: 2, orderCode: 'V', robotId: 46, robotCode: 'R', technicianId: 4, technicianName: 'T', status: s,
            isRewrite: false, slotStart: DateTime.utc(2026), slotEnd: DateTime.utc(2026), durationMin: 5, packageHash: 'abc',
            downloadedAt: DateTime.utc(2026), simulationPassed: true,
          ),
          orderType: 'OT3_TEMPLATE', quantity: 1, canStart: false, incidents: const [],
          calibration: Calibration(id: 9, isValid: true, createdAt: DateTime.utc(2026)),
        );
    expect(paused(JobStatus.paused).permissions('abc').simulate, isTrue);
    expect(paused(JobStatus.preparing).permissions('abc').simulate, isTrue);
    expect(paused(JobStatus.writing).permissions('abc').simulate, isFalse);
    expect(paused(JobStatus.paused).permissions('other').simulate, isFalse);
  });
}
