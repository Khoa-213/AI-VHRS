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

  test('a duration reads in plain words', () {
    const t = T(Lang.vi);
    expect(historyDuration(t, 5), '5 giây');
    expect(historyDuration(t, 101.7), '1 phút 42 giây');
    expect(historyDuration(t, 3 * 3600 + 120), '3 giờ 2 phút');
    expect(historyDuration(t, null), '–');
  });
}
