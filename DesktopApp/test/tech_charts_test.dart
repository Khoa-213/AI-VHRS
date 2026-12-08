import 'package:flutter/material.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/data/robot_api.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/activity.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/charts.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/notification.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/robot.dart';
import 'package:ai_vhrs_mobile/features/tech/i18n/tech_strings.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/robot_history_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/robot_charts.dart';

/// The robot log as charts (`GET /technician/robot-charts`, FE_API_GUIDE 7f.1), against a fake backend answer.
Map<String, dynamic> _charts() {
  final strokes = List<int>.filled(144, 0)..[60] = 12..[61] = 30;
  final done = List<int>.filled(144, 0)..[60] = 3;
  final failed = List<int>.filled(144, 0)..[61] = 1;
  return {
    'scope': 'MINE', 'robot_id': null, 'days': 7, 'tz': 'Asia/Ho_Chi_Minh', 'since': '2026-12-01T00:00:00+07:00',
    'today': '2026-12-07', 'slot_minutes': 10, 'now_slot': 62,
    'runs': {'total': 8, 'done': 5, 'by_result': {'DONE': 4, 'DRY_RUN_DONE': 1, 'STOPPED': 1, 'FAULT': 1, 'REFUSED': 1}},
    'strokes': {'written': 412, 'completed': 300, 'planned': 400},
    'commands': {'total': 40, 'done': 36, 'failed': 4, 'by_kind': [
      {'kind': 'RUN', 'done': 6, 'failed': 3, 'total': 9},
      {'kind': 'PREFLIGHT', 'done': 10, 'failed': 1, 'total': 11},
    ]},
    'alerts': {'total': 4, 'open': 1, 'resolved': 3, 'by_level': {'2': 3, '4': 1},
      'top_codes': [{'code': 'PREFLIGHT_REFUSED', 'title_vi': 'Kiểm tra trước bị từ chối', 'level': 2, 'count': 3}],
      'items': [
        {'id': 9, 'robot_id': 46, 'robot_code': 'ROB-01', 'code': 'TRACKING_ERROR', 'level': 4, 'title_vi': 'Lệch đường đi',
         'occurrences': 1, 'raised_at': '2026-12-07T03:00:00Z', 'acknowledged': false, 'resolved': false},
      ]},
    'daily': [
      for (var d = 1; d <= 7; d++)
        {'date': '2026-12-0$d', 'runs': d == 6 ? {'DONE': 4, 'FAULT': 1} : (d == 7 ? {'STOPPED': 1} : {}), 'strokes': d == 6 ? 370 : 0,
         'alerts': d == 7 ? {'4': 1} : {}},
    ],
    'today_slots': {'strokes': strokes, 'commands_done': done, 'commands_failed': failed},
  };
}

/// A technician with nothing logged yet: every number 0, every list empty.
Map<String, dynamic> _empty() => {
  'scope': 'MINE', 'robot_id': null, 'days': 7, 'tz': 'Asia/Ho_Chi_Minh', 'since': '2026-12-01T00:00:00+07:00',
  'today': '2026-12-07', 'slot_minutes': 10, 'now_slot': 0,
  'runs': {'total': 0, 'done': 0, 'by_result': {}},
  'strokes': {'written': 0, 'completed': 0, 'planned': 0},
  'commands': {'total': 0, 'done': 0, 'failed': 0, 'by_kind': []},
  'alerts': {'total': 0, 'open': 0, 'resolved': 0, 'by_level': {}, 'top_codes': [], 'items': []},
  'daily': [for (var d = 1; d <= 7; d++) {'date': '2026-12-0$d', 'runs': {}, 'strokes': 0, 'alerts': {}}],
  'today_slots': {'strokes': List<int>.filled(144, 0), 'commands_done': List<int>.filled(144, 0),
    'commands_failed': List<int>.filled(144, 0)},
};

class _RobotApi implements RobotApi {
  final calls = <({int days, int? robotId})>[];
  final bool empty;
  _RobotApi({this.empty = false});

  @override
  Future<RobotCharts> charts({int days = 7, int? robotId}) async {
    calls.add((days: days, robotId: robotId));
    return RobotCharts.fromJson(empty ? _empty() : _charts());
  }

  @override
  Future<ActivityPage> activity({int? robotId, bool realOnly = false, DateTime? since, DateTime? until, int page = 1,
          int pageSize = 50}) async =>
      ActivityPage.fromJson(const {'since': '2026-12-01', 'until': '2026-12-07', 'summary': {'real': {}, 'by_day': []},
          'items': [], 'total': 0, 'page': 1, 'page_size': 50});

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<_RobotApi> _pump(WidgetTester tester,
    {String lang = 'en', bool charts = true, bool empty = false, Size size = const Size(1440, 3200)}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'aivhrs-lang': lang});
  final prefs = await SharedPreferences.getInstance();
  final api = _RobotApi(empty: empty);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      robotApiProvider.overrideWithValue(api),
      robotStatusProvider.overrideWith((ref) => Stream.value(const <RobotStatus>[])),
      myRobotsProvider.overrideWith((ref) => Stream.value(const MyRobots(total: 0, online: 0, active: 0, robots: []))),
      notificationsProvider.overrideWith((ref) => Stream.value(const NotificationPage(items: [], unreadCount: 0))),
    ],
    child: MaterialApp(home: Scaffold(body: RobotHistoryScreen(charts: charts))),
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

  test('the backend answer is read in full', () {
    final c = RobotCharts.fromJson(_charts());
    expect(c.runsTotal, 8);
    expect(RunGroup.done.count(c.runsByResult), 5);
    expect(RunGroup.problem.count(c.runsByResult), 3);                // stopped, fault, refused
    expect(c.daily, hasLength(7));
    expect(c.daily[5].runCount, 5);
    expect(c.slotStrokes, hasLength(144));
    expect(c.alerts.single.resolved, isFalse);
    expect(c.commandsByKind.first.kind, 'RUN');
  });

  test('the axis top is a round number', () {
    expect(niceMax(0), 1);
    expect(niceMax(3), 3);
    expect(niceMax(7), 8);
    expect(niceMax(370), 400);
    expect(niceMax(1200), 2000);
  });

  testWidgets('the charts show my numbers for the last 7 days', (tester) async {
    final api = await _pump(tester);
    expect(api.calls.single.days, 7);
    expect(find.text('Runs per day'), findsOneWidget);
    expect(find.text('Today, every 10 minutes'), findsOneWidget);
    expect(find.text('412'), findsOneWidget);                 // strokes written
    expect(find.text('63% finished'), findsOneWidget);        // runs done 5/8
    expect(find.text('4 failed'), findsOneWidget);            // commands
    expect(find.text('How the runs ended'), findsOneWidget);  // donut
    expect(find.text('63%'), findsOneWidget);                 // donut: done 5 of 8
    expect(find.text('38%'), findsOneWidget);                 // donut: did not finish 3 of 8
    expect(find.text('Strokes per day'), findsOneWidget);     // line
    expect(find.text('Lệch đường đi'), findsOneWidget);
    // gauges: commands 36/40, strokes of real runs 300/400, alerts dealt with 3/4
    expect(find.text('How much finished'), findsOneWidget);
    expect(find.text('90%'), findsOneWidget);
    expect(find.text('75%'), findsNWidgets(2));
    expect(find.text('300 of 400'), findsOneWidget);
    // commands by kind, named in the reader's language
    expect(find.text('Commands by kind'), findsOneWidget);
    expect(find.text('Preflight check'), findsOneWidget);
    expect(find.text('6 done · 3 failed'), findsOneWidget);
    // alerts per day and the most frequent ones
    expect(find.text('Alerts per day'), findsOneWidget);
    expect(find.text('Level 4'), findsOneWidget);
    expect(find.text('Most frequent alerts'), findsOneWidget);
    expect(find.text('Kiểm tra trước bị từ chối'), findsOneWidget);
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('30 days'));
    await tester.pumpAndSettle();
    expect(api.calls.last.days, 30);
  });

  testWidgets('hovering a day shows its numbers', (tester) async {
    await _pump(tester);
    final plot = find.byWidgetPredicate((w) => w is Semantics && w.properties.label == 'Runs per day');
    final box = tester.getRect(plot);
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    addTearDown(mouse.removePointer);
    // day 6 of 7 (index 5), after the 36 px axis
    await mouse.moveTo(Offset(box.left + 36 + (box.width - 36) * (5.5 / 7), box.center.dy));
    await tester.pumpAndSettle();
    expect(find.textContaining('06/12'), findsWidgets);
    expect(find.text('Did not finish'), findsWidgets);
  });

  testWidgets('hovering a day of alerts shows them by level', (tester) async {
    await _pump(tester);
    final plot = find.byWidgetPredicate((w) => w is Semantics && w.properties.label == 'Alerts per day');
    final box = tester.getRect(plot);
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    addTearDown(mouse.removePointer);
    // the last day (index 6) has one level-4 alert
    await mouse.moveTo(Offset(box.left + 36 + (box.width - 36) * (6.5 / 7), box.center.dy));
    await tester.pumpAndSettle();
    expect(find.textContaining('07/12'), findsWidgets);
    expect(find.text('Level 4'), findsNWidgets(2));           // legend + tooltip
  });

  testWidgets('nothing logged yet: every chart stays calm, no division by zero', (tester) async {
    await _pump(tester, empty: true);
    expect(tester.takeException(), isNull);
    expect(find.text('–'), findsNWidgets(6));                  // the donut's 3 shares and the 3 gauges
    expect(find.text('Nothing in this period.'), findsNWidgets(3)); // latest alerts, commands by kind, top alerts
  });

  testWidgets('a narrow window stacks the charts without overflow, also in Vietnamese', (tester) async {
    for (final lang in ['en', 'vi']) {
      await _pump(tester, lang: lang, size: const Size(820, 5200));
      expect(tester.takeException(), isNull, reason: lang);
    }
  });

  testWidgets('list and charts switch on the robot log', (tester) async {
    final api = await _pump(tester, charts: false);
    expect(api.calls, isEmpty);
    await tester.tap(find.text('Charts'));
    await tester.pumpAndSettle();
    expect(api.calls, hasLength(1));
    expect(find.text('Runs per day'), findsOneWidget);
  });

  testWidgets('the charts read in Vietnamese', (tester) async {
    await _pump(tester, lang: 'vi');
    expect(find.text('Lần chạy theo ngày'), findsOneWidget);
    expect(find.text('Biểu đồ'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
