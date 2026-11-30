import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/data/tech_api.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/paper_position.dart';
import 'package:ai_vhrs_mobile/features/tech/i18n/tech_strings.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/robot_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_ui.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/writing_area_dialog.dart';

/// 0040 (owner 2026-11-30): a paper of any size and its writing area. Every number is a TEST FIXTURE: an imaginary
/// 112 x 165 mm kraft letter with printed decoration at the top and the bottom and nine dotted lines between.

Map<String, dynamic> _letterArea({bool assumed = false}) => {
      'sheet_width_mm': 112,
      'sheet_height_mm': 165,
      'margin_top_mm': 45,
      'margin_bottom_mm': 40,
      'margin_left_mm': 10,
      'margin_right_mm': 10,
      'line_pitch_mm': 8,
      'first_line_mm': 52,
      'sources': {'line_pitch_mm': assumed ? 'ASSUMED' : 'MEASURED'},
    };

Map<String, dynamic> _papersJson({bool assumed = false}) => {
      'robot_id': 46,
      'robot_code': 'FR3-01',
      'size_tolerance_mm': 10,
      'sizes': [
        {'size': 'A4', 'standard_size': 'A4', 'custom': false, 'width_mm': 210, 'height_mm': 297, 'has_position': false,
            'papers': [], 'paper_ids': []},
        {'size': 'A5', 'standard_size': 'A5', 'custom': false, 'width_mm': 148, 'height_mm': 210, 'has_position': false,
            'papers': ['Art A5'], 'paper_ids': [3]},
        {'size': 'A6', 'standard_size': 'A6', 'custom': false, 'width_mm': 105, 'height_mm': 148, 'has_position': false,
            'papers': [], 'paper_ids': []},
        {'size': '112x165', 'standard_size': 'A5', 'custom': true, 'width_mm': 112, 'height_mm': 165, 'has_position': false,
            'papers': ['Kraft letter'], 'paper_ids': [7]},
      ],
      'positions': [],
      'papers': [
        {'id': 3, 'code': 'ART-A5', 'name': 'Art A5', 'size': 'A5', 'standard_size': 'A5', 'width_mm': 148, 'height_mm': 210,
            'has_position': false, 'is_active': true, 'writing_area': {'sources': {}}},
        {'id': 7, 'code': 'KRAFT', 'name': 'Kraft letter', 'size': '112x165', 'standard_size': 'A5', 'width_mm': 112,
            'height_mm': 165, 'has_position': false, 'is_active': true, 'writing_area': _letterArea(assumed: assumed)},
      ],
    };

class _Api implements TechApi {
  final areas = <(int, Map<String, dynamic>)>[];

  @override
  Future<void> setWritingArea(int paperId, WritingArea area) async => areas.add((paperId, area.toJson()));

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<void> _pump(WidgetTester tester, {_Api? api, bool assumed = false, String lang = 'en', Size size = const Size(1280, 1400)}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'aivhrs-lang': lang});
  final prefs = await SharedPreferences.getInstance();
  await tester.pumpWidget(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      paperPositionsProvider.overrideWith((ref, id) async => RobotPapers.fromJson(_papersJson(assumed: assumed))),
      techApiProvider.overrideWithValue(api ?? _Api()),
    ],
    child: const MaterialApp(home: Scaffold(body: SingleChildScrollView(child: PaperPositionsCard(robotId: 46)))),
  ));
  await tester.pumpAndSettle();
}

Finder _inDialog(Finder f) => find.descendant(of: find.byType(WritingAreaDialog), matching: f);

Future<void> _type(WidgetTester tester, String key, String text) async {
  final box = find.descendant(of: find.byKey(ValueKey(key)), matching: find.byType(TextFormField));
  await tester.ensureVisible(box);
  await tester.enterText(box, text);
  await tester.pump();
}

void main() {
  setUpAll(() async {
    for (final l in Lang.values) {
      await initializeDateFormatting(l.locale);
    }
  });

  group('the data', () {
    test('a sheet of any size and the papers entered are read with their writing area', () {
      final d = RobotPapers.fromJson(_papersJson());
      final letter = d.sizes.last;
      expect((letter.size, letter.custom, letter.standardSize), ('112x165', true, 'A5'));
      expect(letter.paperIds, [7]);
      expect(d.papersOf('112x165').single.name, 'Kraft letter');
      final a = d.papersOf('112x165').single.area;
      expect((a.marginTopMm, a.marginBottomMm, a.linePitchMm, a.firstLineMm), (45.0, 40.0, 8.0, 52.0));
      expect(a.ruled, isTrue);
      expect(a.lineCount(165), 10, reason: 'lines at 52, 60 ... 124 mm stay above the bottom margin at 125 mm');
      expect(d.papersOf('A5').single.area.isEmpty, isTrue);
      expect(RobotPapers.fromJson(_papersJson()..remove('papers')).papers, isEmpty, reason: 'a server from before 0040');
    });

    test('the form refuses what the backend would refuse', () {
      WritingAreaProblem? p(WritingArea a) => a.problem(standardWidthMm: 148, standardHeightMm: 210);
      const ok = WritingArea(sheetWidthMm: 112, sheetHeightMm: 165, marginTopMm: 45, marginBottomMm: 40, linePitchMm: 8, firstLineMm: 52);
      expect(p(ok), isNull);
      expect(p(const WritingArea(sheetWidthMm: 112)), WritingAreaProblem.sheetIncomplete);
      expect(p(const WritingArea(sheetWidthMm: 160, sheetHeightMm: 220)), WritingAreaProblem.sheetTooLarge);
      expect(p(const WritingArea(sheetWidthMm: 210, sheetHeightMm: 148)), isNull, reason: 'an A5 turned a quarter still fits');
      expect(p(const WritingArea(linePitchMm: 8)), WritingAreaProblem.rulingIncomplete);
      expect(p(const WritingArea(marginTopMm: 100, marginBottomMm: 105)), WritingAreaProblem.areaTooSmall);
      expect(p(const WritingArea(marginTopMm: 45, linePitchMm: 8, firstLineMm: 30)), WritingAreaProblem.rulingOutside);
    });

    test('0041: with the Manager orientation the form checks the class lying that way, as the backend does', () {
      expect(nominalMm('A5', 'PORTRAIT'), (148.0, 210.0));
      expect(nominalMm('A8', 'LANDSCAPE'), (74.0, 52.0));
      expect(nominalMm('SQ150', 'LANDSCAPE'), (150.0, 150.0));
      final (lw, lh) = nominalMm('A5', 'LANDSCAPE');
      WritingAreaProblem? land(double w, double h) =>
          WritingArea(sheetWidthMm: w, sheetHeightMm: h).problem(standardWidthMm: lw, standardHeightMm: lh, orientation: 'LANDSCAPE');
      expect(land(200, 140), isNull);
      expect(land(140, 200), WritingAreaProblem.orientation, reason: 'a landscape sheet is wider than high');
      expect(land(219, 150), isNull, reason: 'up to 10 mm over the class on a side');
      expect(land(221, 150), WritingAreaProblem.overClass);
      final (pw, ph) = nominalMm('A5', 'PORTRAIT');
      expect(const WritingArea(sheetWidthMm: 210, sheetHeightMm: 148).problem(standardWidthMm: pw, standardHeightMm: ph, orientation: 'PORTRAIT'),
          WritingAreaProblem.orientation, reason: 'turned a quarter it is no longer the portrait paper the Manager entered');
      expect(PaperOnRobot.fromJson({'id': 1, 'name': 'x', 'size': 'A5', 'orientation': 'LANDSCAPE'}).orientation, 'LANDSCAPE');
      expect(PaperOnRobot.fromJson({'id': 1, 'name': 'x', 'size': 'A5'}).orientation, isNull, reason: 'an older server');
    });

    test('a sheet is named as the backend names it', () {
      expect(sheetKeyOf(112, 165), '112x165');
      expect(sheetKeyOf(112.3, 165), '112.5x165');
      expect(sheetKeyOf(148, 210), 'A5');
    });
  });

  group('the page', () {
    testWidgets('a sheet of any size is listed and measured like a standard one, with its writing area', (tester) async {
      await _pump(tester);
      expect(find.text('Sheet 112 × 165 mm'), findsOneWidget);
      expect(find.text('112 × 165 mm · fits in A5'), findsOneWidget);
      expect(find.text('Margins: top 45, bottom 40, left 10, right 10 mm'), findsOneWidget);
      expect(find.text('10 printed lines, 8 mm apart, the first 52 mm from the top edge'), findsOneWidget);
      expect(find.text('Writing area not entered: the robot may write anywhere 5 mm from the edges.'), findsOneWidget,
          reason: 'Art A5');
      expect(find.widgetWithText(TechButton, 'Measure'), findsNWidgets(4));
      expect(find.widgetWithText(TechButton, 'Writing area'), findsNWidgets(2));
      expect(find.text('Estimated from a photo, not measured yet: measure it on a real sheet.'), findsNothing);
    });

    testWidgets('a value read from a photo says it is not measured yet', (tester) async {
      await _pump(tester, assumed: true);
      expect(find.text('Estimated from a photo, not measured yet: measure it on a real sheet.'), findsOneWidget);
    });

    testWidgets('the technician makes an A5 paper a smaller ruled letter and saves it', (tester) async {
      final api = _Api();
      await _pump(tester, api: api);
      await tester.tap(find.descendant(of: find.byKey(const ValueKey('area-3')), matching: find.byType(TechButton)));
      await tester.pumpAndSettle();
      expect(find.text('Writing area of Art A5'), findsOneWidget);
      final save = _inDialog(find.widgetWithText(TechButton, 'Save writing area'));
      expect(tester.widget<TechButton>(save).onPressed, isNotNull, reason: 'an empty form is a plain whole A5');

      await tester.tap(find.byKey(const ValueKey('wa-custom')));
      await tester.pump();
      await _type(tester, 'wa-w', '112');
      expect(find.text('Enter both the width and the height of the sheet.'), findsOneWidget);
      expect(tester.widget<TechButton>(save).onPressed, isNull);
      await _type(tester, 'wa-h', '165');
      await _type(tester, 'wa-top', '45');
      await _type(tester, 'wa-bottom', '40');
      await _type(tester, 'wa-left', '10');
      await _type(tester, 'wa-right', '10');
      await tester.ensureVisible(find.byKey(const ValueKey('wa-ruled')));
      await tester.tap(find.byKey(const ValueKey('wa-ruled')));
      await tester.pump();
      await _type(tester, 'wa-pitch', '8');
      await _type(tester, 'wa-first', '30');
      expect(find.text('The first line must lie below the top margin and above the bottom margin.'), findsOneWidget);
      await _type(tester, 'wa-first', '52');
      expect(find.text('10 lines above the bottom margin'), findsOneWidget);
      expect(find.byType(SheetSketch), findsOneWidget);
      expect(tester.takeException(), isNull);

      await tester.ensureVisible(save);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(api.areas.single.$1, 3);
      expect(api.areas.single.$2, {
          'sheet_width_mm': 112.0,
          'sheet_height_mm': 165.0,
          'margin_top_mm': 45.0,
          'margin_bottom_mm': 40.0,
          'margin_left_mm': 10.0,
          'margin_right_mm': 10.0,
          'line_pitch_mm': 8.0,
          'first_line_mm': 52.0,
      });
      expect(find.byType(WritingAreaDialog), findsNothing);
      expect(find.text('Writing area saved. The paper is now Sheet 112 × 165 mm: measure its position on the robot.'), findsOneWidget);
    });

    testWidgets('unticking the lines sends a plain sheet', (tester) async {
      final api = _Api();
      await _pump(tester, api: api);
      await tester.tap(find.descendant(of: find.byKey(const ValueKey('area-7')), matching: find.byType(TechButton)));
      await tester.pumpAndSettle();
      expect(find.text('10 lines above the bottom margin'), findsOneWidget);
      await tester.ensureVisible(find.byKey(const ValueKey('wa-ruled')));
      await tester.tap(find.byKey(const ValueKey('wa-ruled')));
      await tester.pump();
      final save = _inDialog(find.widgetWithText(TechButton, 'Save writing area'));
      await tester.ensureVisible(save);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(api.areas.single.$2['line_pitch_mm'], isNull);
      expect(api.areas.single.$2['first_line_mm'], isNull);
      expect(api.areas.single.$2['sheet_width_mm'], 112.0);
      expect(find.text('Writing area saved.'), findsOneWidget, reason: 'the sheet did not change');
    });

    for (final lang in Lang.values) {
      testWidgets('the page and the dialog fit a phone in ${lang.name}', (tester) async {
        await _pump(tester, lang: lang.name, size: const Size(390, 844));
        await tester.ensureVisible(find.descendant(of: find.byKey(const ValueKey('area-7')), matching: find.byType(TechButton)));
        await tester.pumpAndSettle();
        await tester.tap(find.descendant(of: find.byKey(const ValueKey('area-7')), matching: find.byType(TechButton)));
        await tester.pumpAndSettle();
        expect(find.byType(WritingAreaDialog), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }
  });
}
