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

/// QC as the owner asked for it on 2026-12-24: one photo, then passed (sent to the customer) or not passed (written again).
/// Since 2026-12-22 every copy of a larger job is looked at, and only the bad ones are written again.
class _Api implements TechApi {
  final sent = <int?>[];
  final failed = <int?>[];

  @override
  Future<TechJob> failQc(int id, String note, {int? copiesFailed}) async {
    failed.add(copiesFailed);
    return _job;
  }

  final passed = <int>[];

  @override
  Future<ProductPhoto> setPhotoQc(int id, int photoId, QcResult result, {String? note}) async {
    expect(result, QcResult.pass);
    passed.add(photoId);
    return _photo(photoId);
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

ProductPhoto _photo(int id) =>
    ProductPhoto(id: id, kind: PhotoKind.overall, urlExpiresIn: 0, createdAt: DateTime.utc(2026));

Future<_Api> _pump(WidgetTester tester, int quantity, {int photos = 1}) async {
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
      jobPhotosProvider.overrideWith((ref, id) => Stream.value([for (var i = 1; i <= photos; i++) _photo(i)])),
    ],
    child: MaterialApp.router(
      routerConfig: GoRouter(routes: [GoRoute(path: '/', builder: (_, _) => const Scaffold(body: JobPhotosScreen(jobId: 9)))]),
    ),
  ));
  await tester.pumpAndSettle();
  return api;
}

Future<void> _tap(WidgetTester tester, String label) async {
  await tester.tap(find.widgetWithText(TechButton, label));
  await tester.pumpAndSettle();
}

Finder _in(Finder inner) => find.descendant(of: find.byType(Dialog), matching: inner);

void main() {
  const pass = 'Passed, send to customer';

  testWidgets('one photo is enough: passed marks it and sends it', (tester) async {
    final api = await _pump(tester, 1);
    await _tap(tester, pass);
    expect(api.sent, isEmpty, reason: 'asked first');
    await tester.tap(_in(find.text('Send')));
    await tester.pumpAndSettle();
    expect(api.passed, [1]);
    expect(api.sent, [null]);
  });

  testWidgets('without a photo nothing can be sent, but the product can still fail', (tester) async {
    final api = await _pump(tester, 1, photos: 0);
    expect(find.text('Add one product photo to send to the customer.'), findsOneWidget);
    await _tap(tester, pass);
    expect(find.byType(Dialog), findsNothing);
    await _tap(tester, 'Not passed');
    await tester.enterText(_in(find.byType(TextFormField)), 'ink spread');
    await tester.pumpAndSettle();
    await _tap(tester, 'Send back to rewrite');
    expect(api.failed, [null]);
    expect(api.sent, isEmpty);
  });

  testWidgets('100 copies: the technician confirms having looked at all of them', (tester) async {
    final api = await _pump(tester, 100);
    await _tap(tester, pass);
    expect(_in(find.textContaining('all 100 passed')), findsOneWidget);
    await tester.tap(_in(find.text('Send')));
    await tester.pumpAndSettle();
    expect(api.sent, [100]);
  });

  testWidgets('3 of 100 copies failed: only those are sent back', (tester) async {
    final api = await _pump(tester, 100);
    await _tap(tester, 'Not passed');
    final fields = _in(find.byType(TextFormField));
    await tester.enterText(fields.first, 'ink spread');
    await tester.enterText(fields.last, '101');
    await tester.pumpAndSettle();
    await _tap(tester, 'Send back to rewrite');
    expect(api.failed, isEmpty, reason: 'more than the job has');
    await tester.enterText(fields.last, '3');
    await tester.pumpAndSettle();
    await _tap(tester, 'Send back to rewrite');
    expect(api.failed, [3]);
  });
}
