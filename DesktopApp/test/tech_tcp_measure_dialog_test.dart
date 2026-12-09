import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/features/tech/data/agent_process.dart';
import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/data/tool_setup.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tcp_measure_dialog.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_ui.dart';

Map<String, dynamic> _solveJson({bool ok = true}) => {
      'tcp_mm': [-9.311, 3.933, 174.722],
      'tcp_length_mm': 175.01,
      'rms_mm': ok ? 0.12 : 0.45,
      'max_mm': ok ? 0.2 : 0.8,
      'residuals_mm': [0.1, 0.12, 0.2, 0.05, 0.1, 0.08],
      'tilt_spread_deg': 32.0,
      'max_tilt_deg': 22.0,
      'ok': ok,
      'checks': [
        {'name': 'pivot_poses', 'ok': true, 'value': 6, 'limit': '>= 4'},
        {'name': 'pivot_rms_mm', 'ok': ok, 'value': ok ? 0.12 : 0.45, 'limit': '<= 0.3'},
      ],
    };

class _Agent extends AgentLocalApi {
  final int tool;
  bool ok;
  int reads = 0;
  final solves = <List<List<double>>>[];
  final writes = <(int, List<double>, int)>[];
  _Agent({this.tool = 2, this.ok = true}) : super(base: 'http://127.0.0.1:8765/', code: 'x');

  @override
  Future<ToolReading> toolSetup() async {
    reads++;
    return ToolReading(
        activeToolId: tool,
        flangeToTcpMm: 175.0,
        orientationDeg: const [180, 0, 0],
        flangePose: [400.0 + reads, 50.0, 200.0, 180.0 - reads * 3, reads * 2.0, reads * 10.0]);
  }

  @override
  Future<TcpSolve> tcpSolve(List<List<double>> flangePoses) async {
    solves.add(flangePoses);
    return TcpSolve.fromJson(_solveJson(ok: ok));
  }

  @override
  Future<Map<String, dynamic>> tcpWrite(int slot, List<double> xyzMm, {int loadNum = 2, Map<String, dynamic>? solve}) async {
    writes.add((slot, xyzMm, loadNum));
    return {'ok': true};
  }
}

Future<List<bool?>> _pump(WidgetTester tester, _Agent agent) async {
  tester.view.physicalSize = const Size(1200, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'aivhrs-lang': 'en'});
  final prefs = await SharedPreferences.getInstance();
  final d = Directory.systemTemp.createTempSync('tcp-dialog');
  addTearDown(() => d.deleteSync(recursive: true));
  File('${d.path}/agent.json').writeAsStringSync(jsonEncode({'robot_id': 46, 'modes': ['sim', 'real']}));
  final results = <bool?>[];
  await tester.pumpWidget(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      agentControllerProvider.overrideWith((ref) => AgentController(dir: d.path)),
      agentLocalApiProvider.overrideWithValue(agent),
    ],
    child: MaterialApp(
      home: Scaffold(
        body: Builder(
          builder: (context) => TextButton(
            onPressed: () async => results.add(await showDialog<bool>(context: context, builder: (_) => const TcpMeasureDialog(slot: 2))),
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

Future<void> _tap(WidgetTester tester, String label) async {
  final b = find.widgetWithText(TechButton, label);
  await tester.ensureVisible(b);
  await tester.tap(b);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('points are read from the flange, solved, and written to the slot only after the checks pass and a confirm',
      (tester) async {
    final agent = _Agent();
    final results = await _pump(tester, agent);
    final write = find.widgetWithText(TechButton, 'Write to robot (slot 2)');
    expect(tester.widget<TechButton>(write).onPressed, isNull);
    expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Compute')).onPressed, isNull);
    for (var i = 0; i < 6; i++) {
      await _tap(tester, 'Record point');
    }
    expect(find.textContaining('Points: 6'), findsOneWidget);
    // one point removed and recorded again
    await tester.tap(find.byTooltip('Remove this point').first);
    await tester.pumpAndSettle();
    expect(find.textContaining('Points: 5'), findsOneWidget);
    await _tap(tester, 'Record point');
    await _tap(tester, 'Compute');
    expect(agent.solves.single.length, 6);
    expect(find.textContaining('x -9.311, y 3.933, z 174.722'), findsOneWidget);
    expect(find.text('All checks pass.'), findsOneWidget);
    expect(tester.widget<TechButton>(write).onPressed, isNotNull);

    await _tap(tester, 'Write to robot (slot 2)');
    await tester.tap(find.text('Cancel').last); // the confirm: nothing is written
    await tester.pumpAndSettle();
    expect(agent.writes, isEmpty);
    await _tap(tester, 'Write to robot (slot 2)');
    await tester.tap(find.text('Confirm'));
    await tester.pumpAndSettle();
    expect(agent.writes.single.$1, 2);
    expect(agent.writes.single.$2, [-9.311, 3.933, 174.722]);
    expect(agent.writes.single.$3, 2);
    expect(find.textContaining('Written to slot 2'), findsOneWidget);
    expect(tester.widget<TechButton>(write).onPressed, isNull, reason: 'one write per dialog');
    await _tap(tester, 'Close');
    expect(results, [true]);
  });

  testWidgets('a failed check blocks the write and says what to do; another active tool is flagged', (tester) async {
    final agent = _Agent(tool: 3, ok: false);
    final results = await _pump(tester, agent);
    for (var i = 0; i < 4; i++) {
      await _tap(tester, 'Record point');
    }
    expect(find.textContaining('The robot is using tool 3, not slot 2'), findsOneWidget);
    await _tap(tester, 'Compute');
    expect(find.textContaining('do not meet in one spot: RMS 0.45 mm'), findsOneWidget);
    expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Write to robot (slot 2)')).onPressed, isNull);
    await _tap(tester, 'Cancel');
    expect(agent.writes, isEmpty);
    expect(results, [false]);
  });
}
