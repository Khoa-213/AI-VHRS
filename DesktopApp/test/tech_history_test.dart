import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/data/robot_api.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/activity.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/notification.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/robot.dart';
import 'package:ai_vhrs_mobile/features/tech/i18n/tech_strings.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/robot_history_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/job_widgets.dart' show historyDuration;
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_ui.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/writing_time_card.dart';

/// The robot log (owner 2026-11-30: "không biết được robot đã làm được những gì"), against a fake backend answer.
Map<String, dynamic> _page({int total = 3}) => {
      'since': '2026-11-01',
      'until': '2026-11-30',
      'summary': {
        'real': {'write_runs': 1, 'strokes_written': 56, 'write_seconds': 101.7, 'dry_runs': 1, 'pen_moves': 1, 'refused': 1, 'faults': 0},
        'by_day': [
          {'date': '2026-11-29', 'write_runs': 1, 'strokes_written': 56, 'write_seconds': 101.7, 'dry_runs': 1, 'pen_moves': 1,
           'refused': 1, 'faults': 0},
        ],
      },
      'items': [
        {'key': 'run:a', 'kind': 'WRITE', 'at': '2026-11-29T15:34:32Z', 'ended_at': '2026-11-29T15:36:14Z', 'duration_s': 101.7,
         'robot_id': 46, 'robot_code': 'ROB-01', 'job_id': 5192, 'order_id': 9, 'order_code': 'ORD-0042', 'mode': 'REAL',
         'result': 'DONE', 'completed_strokes': 56, 'total_strokes': 56, 'reason': null, 'by': 'Kỹ thuật viên A',
         'run_id': 'a', 'command_id': null, 'corner': null, 'distance_mm': null, 'backfilled': false},
        {'key': 'cmd:b', 'kind': 'PEN_TO_CORNER', 'at': '2026-11-29T15:20:00Z', 'ended_at': null, 'duration_s': 8.0,
         'robot_id': 46, 'robot_code': 'ROB-01', 'job_id': 5192, 'order_id': 9, 'order_code': 'ORD-0042', 'mode': 'REAL',
         'result': 'DONE', 'completed_strokes': null, 'total_strokes': null, 'reason': null, 'by': 'Kỹ thuật viên A',
         'run_id': null, 'command_id': 'b', 'corner': 'TL', 'distance_mm': 10.46, 'backfilled': true},
        {'key': 'cmd:c', 'kind': 'COMMAND_REFUSED', 'at': '2026-11-29T15:10:00Z', 'ended_at': null, 'duration_s': null,
         'robot_id': 46, 'robot_code': 'ROB-01', 'job_id': 5192, 'order_id': 9, 'order_code': 'ORD-0042', 'mode': 'REAL',
         'result': 'FAILED', 'completed_strokes': null, 'total_strokes': null, 'reason': 'PARTIAL_JOB_EXISTS: đã viết dở',
         'by': 'Kỹ thuật viên A', 'run_id': null, 'command_id': 'c', 'corner': null, 'distance_mm': null, 'backfilled': false,
         'kind_detail': 'RUN'},
      ],
      'total': total,
      'page': 1,
      'page_size': 50,
    };

class _RobotApi implements RobotApi {
  final calls = <({bool realOnly, DateTime? since, DateTime? until, int page})>[];

  @override
  Future<ActivityPage> activity({int? robotId, bool realOnly = false, DateTime? since, DateTime? until, int page = 1,
      int pageSize = 50}) async {
    calls.add((realOnly: realOnly, since: since, until: until, page: page));
    return ActivityPage.fromJson(_page());
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<_RobotApi> _pump(WidgetTester tester, {String lang = 'en'}) async {
  tester.view.physicalSize = const Size(1440, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'aivhrs-lang': lang});
  final prefs = await SharedPreferences.getInstance();
  final api = _RobotApi();
  await tester.pumpWidget(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      robotApiProvider.overrideWithValue(api),
      robotStatusProvider.overrideWith((ref) => Stream.value(const <RobotStatus>[])),
      notificationsProvider.overrideWith((ref) => Stream.value(const NotificationPage(items: [], unreadCount: 0))),
    ],
    child: const MaterialApp(home: Scaffold(body: RobotHistoryScreen())),
  ));
  await tester.pumpAndSettle();
  return api;
}

void main() {
  setUpAll(() async {
    for (final l in Lang.values) {
      await initializeDateFormatting(l.locale);
    }
  });

  testWidgets('the log shows what the real robot did, day by day and one thing at a time', (tester) async {
    final api = await _pump(tester);
    expect(api.calls.single.realOnly, isTrue);                                     // the real robot first
    expect(api.calls.single.until!.difference(api.calls.single.since!).inDays, 29);  // the last 30 days
    expect(find.text('Robot log'), findsWidgets);
    expect(find.text('56'), findsWidgets);                                         // strokes written
    expect(find.text('Writing run'), findsOneWidget);
    expect(find.text('Pen down to corner TL'), findsOneWidget);
    expect(find.text('from the workstation log'), findsOneWidget);
    expect(find.text('Run command refused'), findsOneWidget);
    expect(find.text('PARTIAL_JOB_EXISTS: đã viết dở'), findsOneWidget);
    expect(find.textContaining('56/56 strokes'), findsOneWidget);
    expect(find.textContaining('1 min 42 s'), findsWidgets);
    expect(find.text('Show more'), findsNothing);                                  // all 3 are shown
    expect(tester.takeException(), isNull);
  });

  testWidgets('changing the period or showing the simulator asks again', (tester) async {
    final api = await _pump(tester);
    await tester.tap(find.text('7 days'));
    await tester.pumpAndSettle();
    expect(api.calls.last.until!.difference(api.calls.last.since!).inDays, 6);
    await tester.tap(find.text('Real robot only'));
    await tester.pumpAndSettle();
    expect(api.calls.last.realOnly, isFalse);
  });

  testWidgets('the log reads in Vietnamese', (tester) async {
    await _pump(tester, lang: 'vi');
    expect(find.text('Nhật ký robot'), findsWidgets);
    expect(find.text('Hạ bút xuống góc TL'), findsOneWidget);
    expect(find.text('từ log máy trạm'), findsOneWidget);
  });

  writingTimeTests();

  test('a duration reads in plain words', () {
    const t = T(Lang.vi);
    expect(historyDuration(t, 5), '5 giây');
    expect(historyDuration(t, 101.7), '1 phút 42 giây');
    expect(historyDuration(t, 3 * 3600 + 120), '3 giờ 2 phút');
    expect(historyDuration(t, null), '–');
  });
}

Map<String, dynamic> _writing() => {
      'job_id': 5192,
      'runs': [
        {'run_id': 'old', 'mode': 'REAL', 'counts': true, 'result': 'STOPPED', 'started_at': '2026-11-29T15:00:00Z',
         'ended_at': '2026-11-29T15:00:40Z', 'completed_strokes': 4, 'total_strokes': 56, 'duration_s': 40.0, 'writing_s': null,
         'pen_up_s': null, 'wait_s': null, 'first_write_at': null, 'last_write_at': null, 'measured': false, 'backfilled': false,
         'reason': 'operator STOP'},
        {'run_id': 'new', 'mode': 'REAL', 'counts': true, 'result': 'DONE', 'started_at': '2026-11-29T15:34:32Z',
         'ended_at': '2026-11-29T15:36:42Z', 'completed_strokes': 52, 'total_strokes': 56, 'duration_s': 130.0, 'writing_s': 90.5,
         'pen_up_s': 31.0, 'wait_s': 8.5, 'first_write_at': '2026-11-29T15:34:37+00:00', 'last_write_at': '2026-11-29T15:36:37+00:00',
         'measured': true, 'backfilled': false, 'reason': null},
      ],
      'total': {'runs': 2, 'measured_runs': 1, 'strokes_written': 56, 'duration_s': 170.0, 'writing_s': 90.5, 'pen_up_s': 31.0,
                'wait_s': 8.5, 'strokes_per_min': 37.1},
      'first_write_at': '2026-11-29T15:00:00+00:00',
      'last_write_at': '2026-11-29T15:36:37+00:00',
    };

void writingTimeTests() {
  Map<String, dynamic> body(List<Map<String, dynamic>> runs) => {'runs': runs, 'total': {'runs': runs.length}};
  final stopped = (_writing()['runs'] as List)[0] as Map<String, dynamic>;
  final done = (_writing()['runs'] as List)[1] as Map<String, dynamic>;
  // A run going on: the backend knows nothing of it until it is closed, only the agent's live frames do.
  const open = {
    'run_id': 'r2', 'mode': 'REAL', 'counts': true, 'result': 'OPEN', 'started_at': '2026-12-22T07:03:47Z', 'ended_at': null,
    'completed_strokes': 0, 'total_strokes': 336, 'measured': false,
  };
  Map<String, dynamic> frame({String? run = 'r2', double? writing = 42, int stroke = 12, String state = 'WRITING', int job = 5192}) => {
        'seq': stroke, 'state': state, 'mode': 'REAL', 'job_id': job, 'stroke': stroke, 'total_strokes': 336, 'progress_pct': 3.5,
        'run_id': ?run, 'writing_s': writing, 'pen_up_s': writing == null ? null : 20.0, 'wait_s': writing == null ? null : 3.0,
      };

  Future<StreamController<LiveView>> pumpCard(WidgetTester tester, List<Map<String, dynamic>> runs,
      {Lang lang = Lang.vi, Size size = const Size(1440, 1000), List<RobotCommand> commands = const []}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final frames = StreamController<LiveView>();
    addTearDown(frames.close);
    await tester.pumpWidget(ProviderScope(
      key: UniqueKey(),
      overrides: [
        tProvider.overrideWithValue(T(lang)),
        jobWritingTimeProvider.overrideWith((ref, id) => Stream.value(WritingTime.fromJson(body(runs)))),
        robotLiveProvider.overrideWith((ref, id) => frames.stream),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(child: WritingTimeCard(jobId: 5192, live: robotLiveProvider(46), commands: commands)),
        ),
      ),
    ));
    await tester.pump();
    await tester.pump();
    return frames;
  }

  Future<void> send(WidgetTester tester, StreamController<LiveView> c, Map<String, dynamic> f, {bool online = true}) async {
    final live = Live(robotId: 46, robotCode: 'ROB-01', online: online, status: const AgentStatus(busy: true), lastSeq: 1, frames: const []);
    c.add(LiveView(live, LiveFrame.fromJson(f)));
    await tester.pump();
    await tester.pump();
  }

  testWidgets('the box shows the last run: its progress and its time, no tiles', (tester) async {
    await pumpCard(tester, [stopped, done]);
    expect(find.text('Tiến độ viết'), findsOneWidget);
    expect(find.text('02:10'), findsOneWidget);
    expect(find.text('Xong'), findsOneWidget);
    expect(find.text('92%'), findsOneWidget);
    expect(find.text('Nét 52 / 56'), findsOneWidget);
    expect(find.byType(KpiTile), findsNothing);
  });

  testWidgets('the clock follows the agent and goes on by itself every second', (tester) async {
    final c = await pumpCard(tester, [stopped, open]);
    expect(find.text('–'), findsOneWidget, reason: 'nothing known yet is not 0');
    await send(tester, c, frame());
    expect(find.text('01:05'), findsOneWidget); // pen on the paper + between strokes + waiting
    expect(find.text('Đang viết'), findsOneWidget);
    expect(find.text('3%'), findsOneWidget);
    expect(find.text('Nét 12 / 336'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3));
    expect(find.text('01:08'), findsOneWidget);
    await send(tester, c, frame(writing: 44));
    expect(find.text('01:08'), findsOneWidget, reason: 'never goes back');
    await send(tester, c, frame(writing: 50, stroke: 15));
    expect(find.text('01:13'), findsOneWidget);
    // Paused: the agent repeats the same numbers, the run still takes time.
    await send(tester, c, frame(writing: 50, stroke: 15, state: 'PAUSED'));
    await tester.pump(const Duration(seconds: 2));
    expect(find.text('Tạm dừng'), findsOneWidget);
    expect(find.text('01:15'), findsOneWidget);
    // Another run starts its own clock.
    await send(tester, c, frame(run: 'r3', writing: 1, stroke: 0));
    expect(find.text('00:24'), findsOneWidget);
  });

  testWidgets('the clock stands still when the robot cannot be reached or the run is over', (tester) async {
    final c = await pumpCard(tester, [open]);
    await send(tester, c, frame(), online: false);
    await tester.pump(const Duration(seconds: 5));
    expect(find.text('Mất liên lạc'), findsOneWidget);
    expect(find.text('01:05'), findsOneWidget);
    await send(tester, c, frame(state: 'STOPPED'));
    await tester.pump(const Duration(seconds: 5));
    expect(find.text('Đã dừng'), findsOneWidget);
    expect(find.text('01:05'), findsOneWidget);
  });

  // Job 6739 on 2026-12-22: stopped at 323, again from a new sheet to 16, went on from 16 to 408 of 625.
  Map<String, dynamic> real(String id, String at, int done, double writing, double up, {String result = 'STOPPED'}) => {
        'run_id': id, 'mode': 'REAL', 'counts': true, 'result': result, 'started_at': at, 'completed_strokes': done, 'total_strokes': 625,
        'duration_s': writing + up + 5, 'writing_s': writing, 'pen_up_s': up, 'wait_s': 5.0, 'measured': true,
      };
  final sheet = [
    real('a', '2026-12-22T08:46:42Z', 323, 345.98, 316.24),
    real('b', '2026-12-22T09:01:23Z', 16, 19.47, 20.16),
    real('c', '2026-12-22T09:03:25Z', 408, 423.61, 384.42),
  ];
  RobotCommand go(String at, Map<String, dynamic> params) => RobotCommand(id: at, robotId: 46, jobId: 5192, kind: CommandKind.run,
      params: params, status: CommandStatus.done, createdAt: DateTime.parse(at), expiresAt: DateTime.parse(at));

  RobotCommand load(double planned, int strokes) => RobotCommand(id: 'l$strokes', robotId: 46, jobId: 5192, kind: CommandKind.load,
      params: const {}, status: CommandStatus.done, result: {'estimated_seconds': planned, 'strokes': strokes},
      createdAt: DateTime.utc(2026, 12, 22, 7), expiresAt: DateTime.utc(2026, 12, 22, 8));

  test('the expected time is within 5 % of the jobs written in one go', () {
    for (final (planned, strokes, took) in [
      (401.3, 419, 1044.6), (78.7, 88, 202.3), (387.3, 336, 1005.6), (380.1, 542, 1101.2), (114.3, 138, 311.6), (122.0, 151, 331.9),
    ]) {
      expect(expectedSeconds([load(planned, strokes)]), closeTo(took, took * 0.05), reason: '$strokes strokes');
    }
    expect(expectedSeconds([load(400, 419)], strokes: 420), isNull, reason: 'another plan');
  });

  testWidgets('the expected time is set by the LOAD and stays the same while the robot writes (owner 2026-12-22)', (tester) async {
    final commands = [load(387.3, 336)]; // 2.08 x 387.3 + 0.55 x 336 = 990 s
    final c = await pumpCard(tester, [open], commands: commands);
    await send(tester, c, frame());
    expect(find.text('01:05 / ~16:30'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3));
    expect(find.text('01:08 / ~16:30'), findsOneWidget);
    await send(tester, c, frame(writing: 600, stroke: 200));
    expect(find.text('10:23 / ~16:30'), findsOneWidget);
    // known before the first run too, not for a rehearsal
    final d = await pumpCard(tester, const [], commands: commands);
    expect(find.text('– / ~16:30'), findsOneWidget);
    await send(tester, d, frame(state: 'DRY_RUN'));
    expect(find.text('01:05'), findsOneWidget);
  });

  testWidgets('a run that goes on from a stroke is compared with its share of the job', (tester) async {
    // 625 strokes: 1249 s in all, 1217 s from stroke 16 on
    await pumpCard(tester, sheet, commands: [go('2026-12-22T09:03:20Z', {'resume_from': 16}), load(435.1, 625)]);
    expect(find.text('13:33 / ~20:16'), findsOneWidget);
    await pumpCard(tester, [
      real('a', '2026-12-22T08:00:00Z', 625, 600, 600, result: 'DONE'),
      real('b', '2026-12-22T09:00:00Z', 625, 600, 600, result: 'DONE'),
    ], commands: [load(435.1, 625)]);
    expect(find.text('20:05 / ~20:48'), findsOneWidget, reason: 'the second copy is a whole one');
    await pumpCard(tester, sheet, commands: [load(435.1, 625)]);
    expect(find.text('13:33'), findsOneWidget, reason: 'nothing says where it began');
  });

  testWidgets('a rehearsal shows as one, before the first writing run too', (tester) async {
    final c = await pumpCard(tester, const []);
    expect(find.text('Chưa viết'), findsOneWidget);
    await send(tester, c, frame(state: 'DRY_RUN'));
    expect(find.text('Đang chạy thử'), findsOneWidget);
    await send(tester, c, frame(state: 'WRITING', stroke: 13)); // how the agent reports a rehearsal resumed after a pause
    expect(find.text('Đang chạy thử'), findsOneWidget);
    await send(tester, c, frame(state: 'DRY_RUN_DONE', stroke: 336));
    expect(find.text('Chạy thử xong'), findsOneWidget);
    expect(find.text('100%'), findsOneWidget);
  });

  testWidgets('another job and an agent that sends no times', (tester) async {
    final c = await pumpCard(tester, [open]);
    await send(tester, c, frame(job: 1));
    expect(find.text('Nét – / 336'), findsOneWidget);
    await send(tester, c, frame(run: null, writing: null));
    expect(find.text('Nét 12 / 336'), findsOneWidget);
    expect(find.text('–'), findsOneWidget);
  });

  testWidgets('fits a phone in every language', (tester) async {
    for (final l in Lang.values) {
      final c = await pumpCard(tester, [open], lang: l, size: const Size(360, 780));
      await send(tester, c, frame(writing: 4000));
      expect(find.text('1:07:03'), findsOneWidget);
      expect(tester.takeException(), isNull, reason: l.name);
    }
  });
}
