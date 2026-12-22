import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/core/network/network_exceptions.dart';
import 'package:ai_vhrs_mobile/core/widgets/widgets.dart';
import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/data/tech_api.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/job.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/job_photos_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_ui.dart';

/// Owner 2026-12-22: a few photos stand for a large order, but every copy is checked before they are sent.
class _Api implements TechApi {
  final sent = <int?>[];
  final failed = <int?>[];

  @override
  Future<TechJob> failQc(int id, String note, {int? copiesFailed}) async {
    failed.add(copiesFailed);
    return _job;
  }

  @override
  Future<TechJob> submitPhotos(int id, {int? copiesChecked}) async {
    sent.add(copiesChecked);
    return _job;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => throw const NotFoundException('not in this test', 'X');
}

final _job = TechJob.fromJson({
  'id': 9,
  'order_id': 90,
  'order_code': 'VHRS-90',
  'robot_id': 1,
  'robot_code': 'FR3-01',
  'technician_id': 7,
  'technician_name': 'T',
  'status': 'WRITTEN',
  'slot_start': '2026-12-22T01:00:00Z',
  'slot_end': '2026-12-22T02:00:00Z',
  'estimated_duration_min': 60,
  'is_rewrite': false,
  'progress_pct': 100,
  'created_at': '2026-12-22T00:00:00Z',
});

ProductPhoto _photo(int id, PhotoKind kind) =>
    ProductPhoto(id: id, kind: kind, qcResult: QcResult.pass, urlExpiresIn: 0, createdAt: DateTime.utc(2026));

Future<_Api> _pump(WidgetTester tester, int quantity) async {
  tester.view.physicalSize = const Size(1440, 2400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'aivhrs-lang': 'en'});
  final prefs = await SharedPreferences.getInstance();
  final api = _Api();
  final detail = TechJobDetail(job: _job, orderType: 'OT3_TEMPLATE', quantity: quantity, canStart: false, incidents: const []);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      techApiProvider.overrideWithValue(api),
      techJobsProvider.overrideWith((ref) => Stream.value([_job])),
      techJobProvider.overrideWith((ref, id) => Stream.value(detail)),
      robotStatusProvider.overrideWith((ref) => Stream.value(const [])),
      myRobotsProvider.overrideWith((ref) => const Stream.empty()),
      notificationsProvider.overrideWith((ref) => const Stream.empty()),
      jobPhotosProvider.overrideWith((ref, id) => Stream.value([_photo(1, PhotoKind.overall), _photo(2, PhotoKind.closeUp)])),
    ],
    child: MaterialApp.router(
      routerConfig: GoRouter(routes: [GoRoute(path: '/', builder: (_, _) => const Scaffold(body: JobPhotosScreen(jobId: 9)))]),
    ),
  ));
  await tester.pumpAndSettle();
  return api;
}

Future<void> _submit(WidgetTester tester) async {
  await tester.tap(find.text('Submit photos to customer').last);
  await tester.pumpAndSettle();
}

void main() {
  const label = 'Copies checked by eye and passed (/100)';
  final field = find.descendant(of: find.widgetWithText(CustomTextField, label), matching: find.byType(TextFormField));

  testWidgets('100 copies: two photos are enough, but all 100 must be checked', (tester) async {
    final api = await _pump(tester, 100);
    expect(find.text(label), findsOneWidget);
    await _submit(tester);
    expect(find.byType(Dialog), findsNothing, reason: 'the button is off until every copy is checked');
    await tester.enterText(field, '99');
    await tester.pumpAndSettle();
    await _submit(tester);
    expect(find.byType(Dialog), findsNothing);
    await tester.enterText(field, '100');
    await tester.pumpAndSettle();
    await _submit(tester);
    await tester.tap(find.descendant(of: find.byType(Dialog), matching: find.byType(TechButton)).first);
    await tester.pumpAndSettle();
    expect(api.sent, [100]);
  });

  testWidgets('3 of 100 copies failed: only those are sent back', (tester) async {
    final api = await _pump(tester, 100);
    Finder input(String l) => find.descendant(of: find.widgetWithText(CustomTextField, l), matching: find.byType(TextFormField));
    Future<void> fail() async {
      await tester.tap(find.widgetWithText(TechButton, 'Product failed QC'));
      await tester.pumpAndSettle();
    }

    await tester.enterText(input('Reason'), 'ink spread');
    await tester.enterText(input('Copies that failed (/100)'), '101');
    await tester.pumpAndSettle();
    await fail();
    expect(find.byType(Dialog), findsNothing);
    await tester.enterText(input('Copies that failed (/100)'), '3');
    await tester.pumpAndSettle();
    await fail();
    await tester.tap(find.descendant(of: find.byType(Dialog), matching: find.byType(TechButton)).first);
    await tester.pumpAndSettle();
    expect(api.failed, [3]);
  });

  testWidgets('one copy: nothing more to fill in', (tester) async {
    await _pump(tester, 1);
    expect(find.textContaining('Copies checked by eye'), findsNothing);
  });
}
