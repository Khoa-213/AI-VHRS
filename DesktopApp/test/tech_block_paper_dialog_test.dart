import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/features/tech/data/agent_process.dart';
import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/data/tech_api.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/block_datum.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/paper_position.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/block_paper_dialog.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_ui.dart';

const _motion = {'schema': 'vhrs-motion/1', 'tool_frame': {'id': 2, 'name': 'pen'}, 'speed_pct': 20};

RobotPapers _papers() => RobotPapers.fromJson({
      'robot_id': 46,
      'robot_code': 'FR3-01',
      'size_tolerance_mm': 10,
      'sizes': [
        {'size': 'A4', 'width_mm': 210, 'height_mm': 297, 'has_position': false, 'papers': []},
        {'size': 'A5', 'width_mm': 148, 'height_mm': 210, 'has_position': false, 'papers': []},
        {'size': 'A6', 'width_mm': 105, 'height_mm': 148, 'has_position': false, 'papers': []},
      ],
      'positions': [],
    });

class _Api implements TechApi {
  final saved = <(String, List<Mm3>, Map<String, dynamic>?, String?)>[];
  SheetCheck? check;

  @override
  Future<SheetCheck?> checkPaperPosition(int robotId, {required String paperSize, required List<Mm3> points}) async => check;

  @override
  Future<void> savePaperPosition(int robotId,
          {required String paperSize, required List<Mm3> points, Map<String, dynamic>? frameTransform, String? note}) async =>
      saved.add((paperSize, points, frameTransform, note));

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Agent extends AgentLocalApi {
  final List<Mm3> tips;
  final modes = <String>[];
  /// The angle from the writing direction the agent reports at each read (null = it reports none).
  List<double?> offs = const [];
  _Agent(this.tips) : super(base: 'http://127.0.0.1:8765/', code: 'x');

  @override
  Future<PenReading> penReading(String mode) async {
    modes.add(mode);
    final i = modes.length - 1;
    return (tip: tips[i], offDeg: i < offs.length ? offs[i] : null, limitDeg: 3.0);
  }
}

/// The block on the table, turned 25° and raised: block frame -> robot base.
Mm3 _place(V3 p) {
  const a = 25 * math.pi / 180;
  return (x: p.x * math.cos(a) - p.y * math.sin(a) - 300, y: p.x * math.sin(a) + p.y * math.cos(a) + 150, z: p.z + 90);
}

Directory _dir({String? block}) {
  final d = Directory.systemTemp.createTempSync('block-dialog');
  addTearDown(() => d.deleteSync(recursive: true));
  File('${d.path}/agent.json').writeAsStringSync(jsonEncode({'robot_id': 46, 'modes': ['sim', 'real']}));
  File('${d.path}/calibration.json').writeAsStringSync(jsonEncode({'frame_transform': _motion}));
  if (block != null) File('${d.path}/block_datum.json').writeAsStringSync(block);
  return d;
}

Future<List<int?>> _pump(WidgetTester tester, _Api api, _Agent agent, Directory dir) async {
  tester.view.physicalSize = const Size(1200, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'aivhrs-lang': 'en'});
  final prefs = await SharedPreferences.getInstance();
  final results = <int?>[];
  await tester.pumpWidget(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      techApiProvider.overrideWithValue(api),
      agentControllerProvider.overrideWith((ref) => AgentController(dir: dir.path)),
      agentLocalApiProvider.overrideWithValue(agent),
    ],
    child: MaterialApp(
      home: Scaffold(
        body: Builder(
          builder: (context) => TextButton(
            onPressed: () async => results.add(await showDialog<int>(context: context, builder: (_) => BlockPaperDialog(data: _papers()))),
            child: const Text('open'),
          ),
        ),
      ),
    ),
  ));
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
  return results;
}

Future<void> _readAll(WidgetTester tester, int n) async {
  for (var i = 0; i < n; i++) {
    final b = find.widgetWithText(TechButton, 'Read').first;
    await tester.ensureVisible(b);
    await tester.tap(b);
    await tester.pumpAndSettle();
  }
}

void main() {
  final sockets = [for (final s in blockModel(80, 80, 113.137)) _place(s)];

  testWidgets('three sockets and one touch save every size from the block, with the motion block, and keep a record', (tester) async {
    final api = _Api();
    final agent = _Agent([...sockets, _place((x: 0.5, y: 140.4, z: 2.0))]);
    final dir = _dir();
    final results = await _pump(tester, api, agent, dir);
    final save = find.widgetWithText(TechButton, 'Save 3 sizes');
    expect(tester.widget<TechButton>(save).onPressed, isNull);
    expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Read').at(3)).onPressed, isNull,
        reason: 'the paper touch waits for the block');
    await _readAll(tester, 4);
    expect(agent.modes, ['real', 'real', 'real', 'real']);
    expect(find.textContaining('Matches the caliper'), findsOneWidget);
    expect(find.textContaining('Paper height 2.0 mm'), findsOneWidget);
    await tester.ensureVisible(save);
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(api.saved.map((s) => s.$1), ['A4', 'A5', 'A6']);
    final a4 = api.saved.first;
    final want = PaperStop.ownerLayout.corners(210, 297, 2.0).map(_place).toList();
    for (var i = 0; i < 4; i++) {
      expect(dist3(a4.$2[i], want[i]), lessThan(1e-6));
    }
    expect(a4.$3, _motion);
    expect(a4.$4, contains('CNC block'));
    expect(results, [3]);
    final rec = jsonDecode(File('${dir.path}/block_datum.json').readAsStringSync()) as Map<String, dynamic>;
    expect(rec['sizes'], ['A4', 'A5', 'A6']);
    expect(rec['paper_z_block_mm'], closeTo(2.0, 1e-6));
  });

  testWidgets('a touch far from the block corner blocks saving', (tester) async {
    final api = _Api();
    final agent = _Agent([...sockets, _place((x: -5, y: 140, z: 2.0))]);
    await _pump(tester, api, agent, _dir());
    await _readAll(tester, 4);
    expect(find.textContaining('5.0 mm from the computed corner'), findsOneWidget);
    expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Save 3 sizes')).onPressed, isNull);
  });

  testWidgets('sockets read out of order are refused', (tester) async {
    final agent = _Agent([sockets[0], sockets[2], sockets[1], _place((x: 0, y: 140, z: 2.0))]);
    await _pump(tester, _Api(), agent, _dir(block: '{"block":{"caliper_mm":{"S0-S1":80,"S0-S2":80,"S1-S2":113.137}}}'));
    await _readAll(tester, 3);
    expect(find.textContaining('upside down'), findsOneWidget);
  });

  testWidgets('a sheet the server does not fit stops the saving with its name', (tester) async {
    final api = _Api()
      ..check = const SheetCheck(fitted: [], ok: false, maxDeviationMm: 6.2, limitMm: 3, suspect: 'P3', corners: []);
    final agent = _Agent([...sockets, _place((x: 0, y: 140, z: 2.0))]);
    final results = await _pump(tester, api, agent, _dir());
    await _readAll(tester, 4);
    final save = find.widgetWithText(TechButton, 'Save 3 sizes');
    await tester.ensureVisible(save);
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(api.saved, isEmpty);
    expect(find.textContaining('do not fit the sheet (off 6.2 mm)'), findsOneWidget);
    expect(results, isEmpty, reason: 'the dialog stays open');
  });

  testWidgets('each read shows the pen angle; a socket read with the pen turned blocks saving until read again', (tester) async {
    final api = _Api();
    final agent = _Agent([...sockets, _place((x: 0.5, y: 140.4, z: 2.0)), sockets[1]])..offs = [0.4, 7.5, 1.1, 0.9, 0.6];
    await _pump(tester, api, agent, _dir());
    await _readAll(tester, 4);
    expect(find.text('Pen 0.4° from the writing direction'), findsOneWidget);
    expect(find.textContaining('turned 7.5°'), findsOneWidget);
    expect(find.textContaining('S1 was read with the pen turned more than 3°'), findsOneWidget);
    final save = find.widgetWithText(TechButton, 'Save 3 sizes');
    expect(tester.widget<TechButton>(save).onPressed, isNull);
    final again = find.widgetWithText(TechButton, 'Read again').at(1);
    await tester.ensureVisible(again);
    await tester.tap(again);
    await tester.pumpAndSettle();
    expect(find.textContaining('S1 was read with the pen turned'), findsNothing);
    expect(tester.widget<TechButton>(save).onPressed, isNotNull);
  });

  testWidgets('the caliper values saved last time come back', (tester) async {
    await _pump(tester, _Api(), _Agent(const []),
        _dir(block: '{"block":{"caliper_mm":{"S0-S1":80.03,"S0-S2":79.98,"S1-S2":113.2}}}'));
    expect(find.text('80.03'), findsOneWidget);
    expect(find.text('113.2'), findsOneWidget);
  });
}
