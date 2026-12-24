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

  final overlays = <(int, int)>[];
  Object? overlayError;
  CompareResult? result = const CompareResult(verdict: CompareVerdict.pass);

  @override
  Future<PhotoOverlay> photoOverlay(int id, int photoId, {int page = 1}) async {
    overlays.add((photoId, page));
    if (overlayError case final e?) throw e;
    return PhotoOverlay(url: 'https://example.test/overlay_$page.jpg', productColor: 0xFFFF00FF, originalColor: 0xFF222222, result: result);
  }

  bool original = true;

  @override
  Future<CustomerOriginal> customerOriginal(int id) async =>
      CustomerOriginal(sketchPages: 2, photos: [if (original) CustomerPhoto.fromJson(const {'input_id': 5, 'mime_type': 'image/jpeg', 'is_pdf': false})]);

  @override
  Future<JobReference> reference(int id) async => const JobReference(pages: 2, pagesAssumed: false);

  final passed = <int>[];
  bool refuse = false;

  @override
  Future<ProductPhoto> setPhotoQc(int id, int photoId, QcResult result, {String? note}) async {
    expect(result, QcResult.pass);
    passed.add(photoId);
    return _photo(photoId);
  }

  @override
  Future<TechJob> submitPhotos(int id, {int? copiesChecked}) async {
    if (refuse) throw const ConflictException('refused', 'PHOTO_REQUIREMENTS_NOT_MET');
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
    ProductPhoto(id: id, kind: PhotoKind.overall, url: 'https://example.test/photo_$id.jpg', urlExpiresIn: 0, createdAt: DateTime.utc(2026));

Future<_Api> _pump(WidgetTester tester, int quantity, {int photos = 1, Object? overlayError, bool original = true, CompareResult? result = const CompareResult(verdict: CompareVerdict.pass)}) async {
  tester.view.physicalSize = const Size(1440, 2400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'aivhrs-lang': 'en'});
  final prefs = await SharedPreferences.getInstance();
  final api = _Api()
    ..overlayError = overlayError
    ..result = result
    ..original = original;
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
    expect(_in(find.text('Photo sent to the customer')), findsOneWidget);
    expect(_in(find.textContaining('VHRS-90')), findsOneWidget);
    await tester.tap(_in(find.text('Close')));
    await tester.pumpAndSettle();
    expect(find.byType(Dialog), findsNothing);
  });

  testWidgets('a refused photo is not announced as sent', (tester) async {
    final api = await _pump(tester, 1);
    api.refuse = true;
    await _tap(tester, pass);
    await tester.tap(_in(find.text('Send')));
    await tester.pumpAndSettle();
    expect(find.byType(Dialog), findsNothing);
    expect(find.textContaining('at least one product photo'), findsOneWidget);
  });

  testWidgets('the product on the original is made at once and shown on demand, page by page', (tester) async {
    final api = await _pump(tester, 1);
    expect(api.overlays, [(1, 1)], reason: 'made in the background');
    expect(find.text('Lines of the original'), findsNothing);
    await tester.tap(find.text('Compare with the original'));
    await tester.pumpAndSettle();
    expect(find.text('Lines of the original'), findsOneWidget);
    expect(find.byKey(const ValueKey('https://example.test/overlay_1.jpg')), findsOneWidget);
    await tester.tap(find.text('1 / 2'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('2 / 2').last);
    await tester.pumpAndSettle();
    expect(api.overlays.last, (1, 2));
    expect(api.overlays, hasLength(2));
  });

  Finder box(Finder inner) => find.descendant(of: find.byKey(const Key('qc-result')), matching: inner);

  testWidgets('the result says pass and by which rule', (tester) async {
    await _pump(tester, 1);
    expect(box(find.text('Pass')), findsOneWidget);
    expect(box(find.text('None')), findsNWidgets(2));
    expect(find.text('Show the ringed places'), findsNothing);
    expect(find.textContaining('more than 10%'), findsNothing);
    await tester.tap(find.text('When it passes, when it does not'));
    await tester.pumpAndSettle();
    expect(find.textContaining('more than 10%'), findsOneWidget);
  });

  testWidgets('a difference asks to look again, shows where, and does not hold back the answer', (tester) async {
    final api = await _pump(tester, 1,
        result: CompareResult.fromJson(const {'verdict': 'NEEDS_REVIEW', 'reasons': ['MISSING'], 'missing_places': 2, 'extra_places': 0, 'missing_pct': 1.4, 'extra_pct': 0.0}));
    expect(box(find.text('Look again')), findsOneWidget);
    expect(box(find.text('2 places (2%)')), findsOneWidget);
    await _tap(tester, 'Show the ringed places');
    expect(find.text('Different places'), findsOneWidget);
    expect(find.byKey(const ValueKey('https://example.test/overlay_1.jpg')), findsOneWidget);
    await _tap(tester, pass);
    await tester.tap(_in(find.text('Send')));
    await tester.pumpAndSettle();
    expect(api.sent, [null]);
  });

  testWidgets('an unclear original gets no verdict; an older server gives no box', (tester) async {
    await _pump(tester, 1, result: CompareResult.fromJson(const {'verdict': 'NEEDS_REVIEW', 'reasons': ['MISSING', 'ORIGINAL_UNCLEAR'], 'missing_places': 9}));
    expect(box(find.textContaining('not clear enough')), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await _pump(tester, 1, result: null);
    expect(find.byKey(const Key('qc-result')), findsNothing);
  });

  testWidgets('the sketch opens on the right and leaves the page usable', (tester) async {
    const panel = Key('qc-sketch-panel');
    final api = await _pump(tester, 1);
    expect(find.text('Product and original'), findsOneWidget);
    expect(find.text('Customer sketch, page 1'), findsNothing);
    await _tap(tester, 'Show sketch');
    expect(find.byKey(panel), findsOneWidget);
    expect(find.text('Customer sketch, page 1'), findsOneWidget);
    expect(tester.getTopLeft(find.byKey(panel)).dx, greaterThan(720));
    await tester.tap(find.byTooltip('Next page'));
    await tester.pumpAndSettle();
    expect(find.text('Customer sketch, page 2'), findsOneWidget);
    await tester.tap(find.text('Compare with the original'));
    await tester.pumpAndSettle();
    expect(find.text('Lines of the original'), findsOneWidget, reason: 'the page behind still answers');
    expect(find.byKey(panel), findsOneWidget);
    await _tap(tester, pass);
    await tester.tap(_in(find.text('Send')));
    await tester.pumpAndSettle();
    expect(api.sent, [null], reason: 'the answers are not covered');
    await tester.tap(_in(find.text('Close')));
    await tester.pumpAndSettle();
    await tester.tap(find.descendant(of: find.byKey(panel), matching: find.byTooltip('Close')));
    await tester.pumpAndSettle();
    expect(find.byKey(panel), findsNothing);
  });

  testWidgets('an order without an original picture has only the photo', (tester) async {
    final api = await _pump(tester, 1, original: false);
    expect(find.text('Compare with the original'), findsNothing);
    expect(find.text('Show sketch'), findsNothing);
    expect(find.text('Customer sketch, page 1'), findsOneWidget, reason: 'nothing else to compare with');
    expect(api.overlays, isEmpty);
  });

  testWidgets('a photo that cannot be compared says why and can still pass', (tester) async {
    final api = await _pump(tester, 1, overlayError: const ConflictException('no match', 'WRITING_NOT_MATCHED'));
    expect(box(find.text('Cannot be compared')), findsOneWidget);
    await tester.tap(find.text('Compare with the original'));
    await tester.pumpAndSettle();
    expect(find.textContaining('could not be read as this page'), findsOneWidget);
    expect(find.text('Lines of the original'), findsNothing);
    await _tap(tester, pass);
    await tester.tap(_in(find.text('Send')));
    await tester.pumpAndSettle();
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
