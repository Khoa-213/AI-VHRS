import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/core/network/network_exceptions.dart';
import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/data/tech_api.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/job.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/job_ai_check.dart';

/// The AI check card (owner 2026-12-03). The answers are scripted: these tests show how the card reads them, not how
/// well an AI judges a photo.
AiCheck _check(int id, int photo, Map<String, dynamic> metrics) => AiCheck(QualityEvaluation.fromJson({
      'id': id,
      'photo_id': photo,
      'job_id': 9,
      'page': 1,
      'method': 'ai-photo-check/1',
      'verdict': 'NEEDS_REVIEW',
      'metrics': metrics,
      'overlay_url': null,
      'created_at': '2026-12-03T03:00:00Z',
      'advisory': 'Chỉ để tham khảo.',
    }));

class _Api implements TechApi {
  final checks = <AiCheck>[];
  final calls = <(int, int)>[];
  AiCheckStatus status = const AiCheckStatus(enabled: true, available: true, dailyCap: 100, usedToday: 3);
  bool fail = false;

  @override
  Future<AiCheckStatus> aiCheckStatus() async => status;

  @override
  Future<List<AiCheck>> aiChecks(int id) async => List.of(checks.reversed);

  @override
  Future<AiCheck> aiCheck(int id, int photoId, {int page = 1}) async {
    calls.add((photoId, page));
    if (fail) throw const TooManyAttemptsException('cap', 'AI_DAILY_CAP');
    final c = _check(checks.length + 1, photoId, {
      'finding': 'LOOK_CLOSER',
      'status': 'CHECKED',
      'issue_texts': ['Ảnh bị lóa hoặc phản chiếu ánh sáng, che mất một phần nét chữ.'],
      'view': 'CLOSE_UP',
      'label': 'OVERALL',
      'label_matches': false,
      'text': {
        'words_unread': 1,
        'differences': [
          {'kind': 'DIACRITIC', 'at_word': 2, 'expected': 'mừng', 'read': 'mưng'},
          {'kind': 'MISSING', 'at_word': 4, 'expected': 'mới', 'read': null},
        ],
      },
    });
    checks.add(c);
    return c;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

final _photos = [
  ProductPhoto(id: 5, kind: PhotoKind.overall, urlExpiresIn: 0, createdAt: DateTime.utc(2026)),
  ProductPhoto(id: 6, kind: PhotoKind.closeUp, urlExpiresIn: 0, createdAt: DateTime.utc(2026)),
];

Future<void> _pump(WidgetTester tester, _Api api) async {
  tester.view.physicalSize = const Size(1200, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'aivhrs-lang': 'en'});
  final prefs = await SharedPreferences.getInstance();
  await tester.pumpWidget(ProviderScope(
    overrides: [prefsProvider.overrideWithValue(prefs), techApiProvider.overrideWithValue(api)],
    child: MaterialApp(home: Scaffold(body: SingleChildScrollView(child: JobAiCheckCard(jobId: 9, photos: _photos, disabled: false)))),
  ));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('the AI says what to look at; the person still decides', (tester) async {
    final api = _Api();
    await _pump(tester, api);
    expect(find.text('AI check of the photos'), findsOneWidget);
    expect(find.text('Today 3 / 100 photos'), findsOneWidget);
    expect(find.text('Not checked yet'), findsNWidgets(2));
    await tester.tap(find.text('Ask the AI').first);
    await tester.pumpAndSettle();
    expect(api.calls, [(5, 1)]);
    expect(find.text('Look closer'), findsOneWidget);
    expect(find.text('Ảnh bị lóa hoặc phản chiếu ánh sáng, che mất một phần nét chữ.'), findsOneWidget);
    expect(find.text('This photo looks like a Close-up photo: check its label.'), findsOneWidget);
    expect(find.text('Word 2: the marks of "mừng" read as "mưng"'), findsOneWidget);
    expect(find.text('Word 4: "mới" is missing'), findsOneWidget);
    expect(find.text('1 word(s) the AI could not read: check them by eye.'), findsOneWidget);
    expect(find.text('Chỉ để tham khảo.'), findsOneWidget);
    expect(find.text('Ask again'), findsOneWidget);
  });

  testWidgets('a refused check says why under that photo', (tester) async {
    final api = _Api()..fail = true;
    await _pump(tester, api);
    await tester.tap(find.text('Ask the AI').last);
    await tester.pumpAndSettle();
    expect(api.calls, [(6, 1)]);
    expect(find.text('Not checked yet'), findsNWidgets(2));
    expect(tester.takeException(), isNull);
  });

  testWidgets('switched off by the Admin, the card is not shown', (tester) async {
    final api = _Api()..status = const AiCheckStatus();
    await _pump(tester, api);
    expect(find.text('AI check of the photos'), findsNothing);
  });
}
