import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/core/network/network_exceptions.dart';
import 'package:ai_vhrs_mobile/core/widgets/custom_button.dart';
import 'package:ai_vhrs_mobile/features/tech/data/agent_process.dart';
import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/data/providers.dart';
import 'package:ai_vhrs_mobile/features/tech/data/station_limits.dart';
import 'package:ai_vhrs_mobile/features/tech/data/tech_api.dart';
import 'package:ai_vhrs_mobile/features/tech/data/tool_setup.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/notification.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/paper_position.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/robot.dart';
import 'package:ai_vhrs_mobile/features/tech/i18n/tech_strings.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/robot_screen.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_shell.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/tech_ui.dart';

const _motion = {
  'schema': 'vhrs-motion/1',
  'tool_frame': {'id': 1, 'name': 'pen'},
  'speed_pct': 20,
};

Map<String, dynamic> _papersJson({bool measured = true, bool motion = true}) => {
      'robot_id': 46,
      'robot_code': 'FR3-01',
      'size_tolerance_mm': 10,
      // 0037: a position belongs to a size; every paper of that size takes it.
      'sizes': [
        {'size': 'A4', 'width_mm': 210, 'height_mm': 297, 'has_position': false, 'papers': ['Plain A4']},
        {'size': 'A5', 'width_mm': 148, 'height_mm': 210, 'has_position': measured, 'papers': ['Art A5', 'Gloss A5']},
        {'size': 'A6', 'width_mm': 105, 'height_mm': 148, 'has_position': false, 'papers': []},
      ],
      'positions': [
        if (measured)
          {
            'id': 11,
            'paper_size': 'A5',
            'paper_type_id': null,
            'probe_points': [
              {'x': 0, 'y': 0, 'z': 0},
              {'x': 148, 'y': 0, 'z': 0},
              {'x': 0, 'y': 210, 'z': 0},
              {'x': 148, 'y': 210, 'z': 0},
            ],
            'frame_transform': motion ? _motion : null,
            'has_motion': motion,
            'note': 'left guide',
            'is_active': true,
            'measured_by_name': 'Technical Staff',
            'created_at': '2026-11-29T02:00:00Z',
          },
        // An earlier one, taken out of use: never the one shown.
        {
          'id': 9,
          'paper_size': 'A4',
          'paper_type_id': 4,
          'paper_name': 'Plain A4',
          'probe_points': [],
          'has_motion': false,
          'is_active': false,
        },
      ],
    };

class _Api implements TechApi {
  final saved = <(int, String, List<Mm3>, Map<String, dynamic>?, String?)>[];
  final retired = <(int, String)>[];
  Object? saveError;
  /// 0038 check answer; null = an older server without the check route.
  SheetCheck? check;
  final checked = <List<Mm3>>[];

  @override
  Future<SheetCheck?> checkPaperPosition(int robotId, {required String paperSize, required List<Mm3> points}) async {
    checked.add(points);
    return check;
  }

  @override
  Future<void> savePaperPosition(int robotId,
      {required String paperSize, required List<Mm3> points, Map<String, dynamic>? frameTransform, String? note}) async {
    if (saveError != null) throw saveError!;
    saved.add((robotId, paperSize, points, frameTransform, note));
  }

  @override
  Future<void> retirePaperPosition(int id, String reason) async => retired.add((id, reason));

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

/// The agent's local API with the pen tip at the points given, one per read.
class _Agent extends AgentLocalApi {
  final List<Mm3> tips;
  final modes = <String>[];
  final ToolReading? tool;
  int toolReads = 0;
  _Agent(this.tips, {this.tool}) : super(base: 'http://127.0.0.1:8765/', code: 'x');

  @override
  Future<ToolReading> toolSetup() async {
    toolReads++;
    return tool!;
  }

  /// The angle from the writing direction the agent reports at each read (null = it reports none).
  List<double?> offs = const [];

  @override
  Future<PenReading> penReading(String mode) async {
    modes.add(mode);
    final i = modes.length - 1;
    return (tip: tips[i], offDeg: i < offs.length ? offs[i] : null, limitDeg: 3.0);
  }
}

const _fr3 = RobotStatus(robotId: 46, robotCode: 'FR3-01', state: RobotHealth.idle, headline: '', level: 1, connection: 'ONLINE', alerts: []);
const _fr4 = RobotStatus(robotId: 47, robotCode: 'FR3-02', state: RobotHealth.idle, headline: '', level: 1, connection: 'ONLINE', alerts: []);

/// Opens one of the Robot page's setup steps (tcp, limits, papers).
Future<void> _openStep(WidgetTester tester, String step) async {
  await tester.tap(find.byKey(ValueKey('step-$step')));
  await tester.pumpAndSettle();
}

Future<GoRouter> _pump(
  WidgetTester tester,
  String start, {
  Map<String, dynamic> Function(int id)? papers,
  List<RobotStatus> mine = const [_fr3],
  _Api? api,
  AgentLocalApi? agent,
  String? agentDir,
  Size size = const Size(1440, 1400),
  String lang = 'en',
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  FlutterSecureStorage.setMockInitialValues({});
  SharedPreferences.setMockInitialValues({'aivhrs-lang': lang});
  final prefs = await SharedPreferences.getInstance();
  final router = GoRouter(
    initialLocation: start,
    routes: [
      ShellRoute(
        builder: (_, s, child) => TechShell(location: s.uri.toString(), child: child),
        routes: [
          GoRoute(path: '/tech', builder: (_, _) => const Text('dashboard page')),
          GoRoute(path: '/tech/jobs', builder: (_, _) => const Text('jobs page')),
          GoRoute(path: '/tech/qc', builder: (_, _) => const Text('qc page')),
          GoRoute(
            path: '/tech/robot',
            builder: (_, s) => RobotScreen(
              robotId: int.tryParse(s.uri.queryParameters['robot'] ?? ''),
              paperSize: s.uri.queryParameters['size'],
            ),
          ),
          GoRoute(path: '/settings', builder: (_, _) => const Text('settings page')),
        ],
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      notificationsProvider.overrideWith((ref) => Stream.value(const NotificationPage(items: [], unreadCount: 0))),
      techJobsProvider.overrideWith((ref) => Stream.value(const [])),
      robotStatusProvider.overrideWith((ref) => Stream.value(mine)),
      myRobotsProvider.overrideWith((ref) => Stream.value(MyRobots(total: mine.length, online: mine.length, active: 0, robots: mine))),
      paperPositionsProvider.overrideWith((ref, id) async => RobotPapers.fromJson(papers?.call(id) ?? _papersJson())),
      if (api != null) techApiProvider.overrideWithValue(api),
      if (agentDir != null) agentControllerProvider.overrideWith((ref) => AgentController(dir: agentDir)),
      agentLocalApiProvider.overrideWithValue(agent),
    ],
    child: MaterialApp.router(routerConfig: router),
  ));
  await tester.pumpAndSettle();
  return router;
}

Directory _agentDir({int robot = 46, List<String> modes = const ['sim', 'real'], Map<String, dynamic>? calibration}) {
  final d = Directory.systemTemp.createTempSync('robot-screen');
  addTearDown(() => d.deleteSync(recursive: true));
  File('${d.path}/agent.json').writeAsStringSync(jsonEncode({'robot_id': robot, 'modes': modes}));
  if (calibration != null) File('${d.path}/calibration.json').writeAsStringSync(jsonEncode(calibration));
  return d;
}

const _a5 = [
  (x: 10.0, y: 20.0, z: 1.0),
  (x: 158.0, y: 20.0, z: 1.0),
  (x: 10.0, y: 230.0, z: 1.0),
  (x: 158.0, y: 230.0, z: 1.0),
];

void main() {
  setUpAll(() async {
    for (final l in Lang.values) {
      await initializeDateFormatting(l.locale);
    }
  });

  group('paper positions, the data', () {
    test('the list reads the sizes, the position in use and a motion block to reuse', () {
      final d = RobotPapers.fromJson(_papersJson());
      expect(d.robotCode, 'FR3-01');
      expect(d.sizes.map((p) => p.size), ['A4', 'A5', 'A6']);
      expect(d.sizes[1].papers, ['Art A5', 'Gloss A5']);
      expect(d.activeFor('A5')!.id, 11);
      expect(d.activeFor('A5')!.paperTypeId, isNull, reason: 'measured for the size, not a paper type');
      expect(d.activeFor('A5')!.points[3], (x: 148.0, y: 210.0, z: 0.0));
      expect(d.activeFor('A4'), isNull, reason: 'the A4 one was taken out of use');
      expect(d.anyMotion, _motion);
      expect(RobotPapers.fromJson(_papersJson(motion: false)).anyMotion, isNull);
    });

    test('a backend from before 0037 (no sizes) still lists A4, A5, A6 with its papers', () {
      final old = _papersJson()..remove('sizes');
      old['papers'] = [
        {'id': 3, 'name': 'Art A5', 'size': 'A5', 'width_mm': 148, 'height_mm': 210, 'has_position': true},
        {'id': 4, 'name': 'Plain A4', 'size': 'A4', 'width_mm': 210, 'height_mm': 297, 'has_position': false},
      ];
      final d = RobotPapers.fromJson(old);
      expect(d.sizes.map((p) => '${p.size} ${p.widthMm} ${p.papers.join('+')}'), ['A4 210.0 Plain A4', 'A5 148.0 Art A5', 'A6 105.0 ']);
      expect(d.activeFor('A5')!.id, 11);
    });

    test('P0-P1 and P0-P2 are checked against the sheet with the backend tolerance', () {
      const a5 = PaperKind(size: 'A5', widthMm: 148, heightMm: 210);
      expect(sheetSpan([_a5[0], _a5[1], null, null], a5, 10), isNull);
      final ok = sheetSpan(_a5, a5, 10)!;
      expect(ok.across, closeTo(148, 1e-9));
      expect(ok.down, closeTo(210, 1e-9));
      expect(ok.fits, isTrue);
      // An A4 sheet measured while A5 is chosen.
      final wrong = sheetSpan([_a5[0], (x: 220.0, y: 20.0, z: 1.0), (x: 10.0, y: 317.0, z: 1.0), null], a5, 10)!;
      expect(wrong.fits, isFalse);
      expect(sheetSpan(_a5, const PaperKind(size: 'x'), 10)!.fits, isTrue, reason: 'no size to check against');
    });

    test('the motion block of calibration.json: notes dropped, placeholders and other schemas refused', () {
      final file = {
        '_note': 'for people',
        'frame_transform': {
          'schema': 'vhrs-motion/1',
          '_how': 'measured with the jig',
          'tool_frame': {'id': 1, '_unit': 'mm'},
          'speed_pct': 20,
        },
      };
      expect(readMotionBlock('﻿${jsonEncode(file)}'), {
        'schema': 'vhrs-motion/1',
        'tool_frame': {'id': 1},
        'speed_pct': 20,
      });
      expect(readMotionBlock(jsonEncode({'frame_transform': {'schema': 'vhrs-motion/1', 'speed_pct': '<measure>'}})), isNull);
      expect(readMotionBlock(jsonEncode({'frame_transform': {'schema': 'vhrs-motion/1', 'speed_pct': null}})), isNull);
      expect(readMotionBlock(jsonEncode({'frame_transform': {'schema': 'other/2'}})), isNull);
      expect(readMotionBlock(jsonEncode({'probe_points': []})), isNull);
      expect(readMotionBlock('not json'), isNull);
    });

    test('the safe box follows the sheet corners (owner 2026-12-10)', () {
      final motion = {
        'schema': 'vhrs-motion/1',
        'motion': {'speed_pct': 20},
        'workspace': {'box_min_mm': [-133.0, 263.0, -7.0], 'box_max_mm': [90.0, 575.0, 135.0], 'edge_margin_mm': 5.0},
      };
      // the sheet of job 6389, 2026-12-10: three of its corners were outside the fixed box
      const corners = [
        (x: -116.883, y: 557.448, z: 9.483),
        (x: 93.045, y: 552.309, z: 7.578),
        (x: -124.185, y: 260.561, z: 5.772),
        (x: 85.743, y: 255.422, z: 3.867),
      ];
      final out = motionForSheet(motion, corners, startPoint: [-27.4, 379.863, 130.16])!;
      expect(out['workspace'], {
        'box_min_mm': [-134.19, 245.42, -7.0],                // x, y: corners - 10 mm; z as the file gives it
        'box_max_mm': [103.05, 567.45, 135.0],
        'edge_margin_mm': 5.0,
      });
      expect(out['motion'], motion['motion']);
      expect((motion['workspace'] as Map)['box_max_mm'], [90.0, 575.0, 135.0], reason: 'the file block is not changed');

      // a start point outside the sheet's band widens the box just to it
      final far = motionForSheet(motion, corners, startPoint: [150.0, 600.0, 130.0])!['workspace'] as Map;
      expect(far['box_max_mm'], [150.0, 600.0, 135.0]);
      expect(far['box_min_mm'], [-134.19, 245.42, -7.0]);

      // the start point is the box's edge: rounded outwards, it stays inside (2026-12-21: 379.863 was cut to 379.86)
      final edge = motionForSheet(motion, corners, startPoint: [-27.4, 579.863, 130.16])!['workspace'] as Map;
      expect((edge['box_max_mm'] as List)[1], 579.87);
      expect((edge['box_max_mm'] as List)[1], greaterThanOrEqualTo(579.863));

      // nothing to build on: left as it is
      expect(motionForSheet(null, corners), isNull);
      expect(motionForSheet({'schema': 'vhrs-motion/1'}, corners), {'schema': 'vhrs-motion/1'});
      expect(motionForSheet(motion, corners.sublist(0, 3)), same(motion));
      final noZ = {'workspace': {'box_min_mm': null, 'box_max_mm': null}};
      expect(motionForSheet(noZ, corners), same(noZ));
    });
  });

  group('Robot page', () {
    testWidgets('the rail has Robot; the page lists every size, measured or not, with its papers', (tester) async {
      final router = await _pump(tester, '/tech');
      await tester.tap(find.text('Robot'));
      await tester.pumpAndSettle();
      expect(router.routerDelegate.currentConfiguration.uri.toString(), '/tech/robot');
      expect(find.text('Size A5'), findsOneWidget);
      expect(find.text('Measured'), findsOneWidget);
      expect(find.text('Not measured'), findsNWidgets(2));
      expect(find.text('Used by Art A5, Gloss A5'), findsOneWidget);
      expect(find.text('No paper of this size is on sale yet; it can be measured already.'), findsOneWidget, reason: 'A6');
      expect(find.textContaining('Technical Staff'), findsOneWidget);
      expect(find.textContaining('left guide'), findsOneWidget);
      expect(find.widgetWithText(TechButton, 'Measure again'), findsOneWidget);
      expect(find.widgetWithText(TechButton, 'Measure'), findsNWidgets(2));
      expect(find.byTooltip('More actions'), findsOneWidget, reason: 'only a position in use can be stopped');
      expect(find.widgetWithText(TechButton, 'Compute from the CNC block'), findsOneWidget);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Compute from the CNC block')).style, CustomButtonStyle.outline,
          reason: 'the CNC block is optional (owner 2026-12-08)');
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Measure again')).style, CustomButtonStyle.outline);
      expect(find.text('3 · Paper positions'), findsOneWidget);
      expect(find.text('Only on the computer wired to this robot'), findsNWidgets(2), reason: 'no agent here: TCP and limits closed');
      expect(find.text('No motion settings: a REAL run will be refused'), findsNothing);
    });

    testWidgets('a position saved without motion settings says REAL will be refused', (tester) async {
      await _pump(tester, '/tech/robot', papers: (_) => _papersJson(motion: false));
      expect(find.text('No motion settings: a REAL run will be refused'), findsOneWidget);
    });

    testWidgets('with no robot of mine the page says so', (tester) async {
      await _pump(tester, '/tech/robot', mine: const []);
      expect(find.byType(PaperPositionsCard), findsNothing);
    });

    testWidgets('two robots: the chosen one is shown, and the job link picks its robot', (tester) async {
      final asked = <int>[];
      await _pump(tester, '/tech/robot?robot=47', mine: const [_fr3, _fr4], papers: (id) {
        asked.add(id);
        return {..._papersJson(), 'robot_id': id, 'robot_code': id == 47 ? 'FR3-02' : 'FR3-01'};
      });
      expect(asked, [47]);
      expect(find.textContaining('FR3-02'), findsWidgets);
      await tester.tap(find.widgetWithText(TechButton, 'FR3-01'));
      await tester.pumpAndSettle();
      expect(asked, [47, 46]);
    });

    testWidgets('without the agent on this robot the corners cannot be read', (tester) async {
      await _pump(tester, '/tech/robot?size=A4');
      expect(find.byType(MeasurePaperDialog), findsOneWidget, reason: 'the job link opens the measure dialog for its size');
      expect(find.textContaining('The Robot Agent on this computer is not running'), findsOneWidget);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Read P0')).onPressed, isNull);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Save position')).onPressed, isNull);
    });

    testWidgets('the agent on another robot cannot read this one', (tester) async {
      await _pump(tester, '/tech/robot?size=A4', agent: _Agent(_a5), agentDir: _agentDir(robot: 47).path);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Read P0')).onPressed, isNull);
    });

    testWidgets('four corners read from the robot are saved with the workstation motion block', (tester) async {
      final api = _Api();
      final agent = _Agent(_a5);
      final dir = _agentDir(calibration: {'frame_transform': _motion});
      await _pump(tester, '/tech/robot', api: api, agent: agent, agentDir: dir.path, size: const Size(1440, 1600));
      await tester.tap(find.widgetWithText(TechButton, 'Measure again'));
      await tester.pumpAndSettle();
      expect(find.textContaining('replaces'), findsWidgets);
      final save = find.widgetWithText(TechButton, 'Save position');
      for (var i = 0; i < 4; i++) {
        expect(tester.widget<TechButton>(save).onPressed, isNull);
        await tester.tap(find.widgetWithText(TechButton, 'Read P$i'));
        await tester.pumpAndSettle();
      }
      expect(agent.modes, ['real', 'real', 'real', 'real'], reason: 'read in REAL when this workstation allows it');
      expect(find.text('10.0, 20.0, 1.0'), findsOneWidget);
      expect(find.textContaining('Matches the sheet size'), findsOneWidget);
      await tester.enterText(find.descendant(of: find.byType(MeasurePaperDialog), matching: find.byType(TextFormField)), ' new clamp ');
      await tester.ensureVisible(save);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(api.saved, hasLength(1));
      final (robot, paper, points, motion, note) = api.saved.single;
      expect((robot, paper, note), (46, 'A5', 'new clamp'));
      expect(points, _a5);
      expect(motion, _motion);
      expect(find.byType(MeasurePaperDialog), findsNothing);
      expect(find.text('Paper position saved.'), findsOneWidget);
    });

    testWidgets('a corner read with the pen turned from the writing direction is flagged, and can still be saved', (tester) async {
      final api = _Api();
      final agent = _Agent(_a5)..offs = [0.4, 12.3, null, 2.9];
      final dir = _agentDir(calibration: {'frame_transform': _motion});
      await _pump(tester, '/tech/robot', api: api, agent: agent, agentDir: dir.path, size: const Size(1440, 1600));
      await tester.tap(find.widgetWithText(TechButton, 'Measure again'));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(TechButton, 'Read P0'));
      await tester.pumpAndSettle();
      expect(find.textContaining('from the writing direction'), findsNothing);
      for (var i = 1; i < 4; i++) {
        await tester.tap(find.widgetWithText(TechButton, 'Read P$i'));
        await tester.pumpAndSettle();
      }
      expect(find.textContaining('Pen turned 12.3° from the writing direction'), findsOneWidget);
      expect(find.textContaining('without turning the wrist'), findsOneWidget);
      final save = find.widgetWithText(TechButton, 'Save position');
      expect(tester.widget<TechButton>(save).onPressed, isNotNull, reason: 'a warning, not a refusal');
    });

    testWidgets('0041: opened from a job, the four corners go with the job calibration, not to the position list', (tester) async {
      final api = _Api();
      final agent = _Agent(_a5);
      final dir = _agentDir(calibration: {'frame_transform': _motion});
      tester.view.physicalSize = const Size(1440, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      SharedPreferences.setMockInitialValues({'aivhrs-lang': 'en'});
      final prefs = await SharedPreferences.getInstance();
      final sent = <(List<Mm3>, Map<String, dynamic>?)>[];
      await tester.pumpWidget(ProviderScope(
        overrides: [
          prefsProvider.overrideWithValue(prefs),
          techApiProvider.overrideWithValue(api),
          agentControllerProvider.overrideWith((ref) => AgentController(dir: dir.path)),
          agentLocalApiProvider.overrideWithValue(agent),
        ],
        child: MaterialApp(
          home: Scaffold(
            body: MeasurePaperDialog(
              data: RobotPapers.fromJson(_papersJson()),
              paper: const PaperKind(size: 'A5', widthMm: 148, heightMm: 210),
              saveForJob: (corners, motion) async => sent.add((corners, motion)),
            ),
          ),
        ),
      ));
      await tester.pumpAndSettle();
      expect(find.byType(TextFormField), findsNothing, reason: 'no note: the job keeps its own record');
      final save = find.widgetWithText(TechButton, 'Calibrate the job and save the corners');
      for (var i = 0; i < 4; i++) {
        expect(tester.widget<TechButton>(save).onPressed, isNull);
        await tester.tap(find.widgetWithText(TechButton, 'Read P$i'));
        await tester.pumpAndSettle();
      }
      await tester.ensureVisible(save);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(sent, hasLength(1));
      expect(sent.single.$1, _a5);
      expect(sent.single.$2, _motion);
      expect(api.saved, isEmpty, reason: 'the backend saves the position with the job calibration (save_position)');
    });

    SheetCheck sheet({required bool ok, String? suspect}) => SheetCheck.fromJson({
          'probe_points': [for (final p in _a5) {'x': p.x, 'y': p.y, 'z': p.z}],
          'corners': [
            for (final (i, d) in [1.2, 0.8, 2.6, 1.9].indexed)
              {'corner': 'P$i', 'deviation_mm': ok ? d : d + 1.5, 'ok': ok || i != 2},
          ],
          'max_deviation_mm': ok ? 2.6 : 4.1,
          'limit_mm': 3,
          'ok': ok,
          'suspect': suspect,
        });

    Future<void> readAll(WidgetTester tester) async {
      await tester.tap(find.widgetWithText(TechButton, 'Measure again'));
      await tester.pumpAndSettle();
      for (var i = 0; i < 4; i++) {
        await tester.tap(find.widgetWithText(TechButton, 'Read P$i'));
        await tester.pumpAndSettle();
      }
    }

    testWidgets('0038: the four corners are fitted to the sheet; each shows how far it is off', (tester) async {
      final api = _Api()..check = sheet(ok: true);
      await _pump(tester, '/tech/robot', api: api, agent: _Agent(_a5), agentDir: _agentDir().path, size: const Size(1440, 1600));
      await readAll(tester);
      expect(api.checked.single, _a5, reason: 'checked once, when the fourth corner is in');
      expect(find.text('2.6 mm off the fitted sheet'), findsOneWidget);
      expect(find.textContaining('The sheet fits: corners at most 2.6 mm off (limit 3 mm)'), findsOneWidget);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Save position')).onPressed, isNotNull);
    });

    testWidgets('0038: a corner too far off names the one to read again and blocks saving', (tester) async {
      final api = _Api()..check = sheet(ok: false, suspect: 'P2');
      await _pump(tester, '/tech/robot', api: api, agent: _Agent([..._a5, ..._a5]), agentDir: _agentDir().path,
          size: const Size(1440, 1600));
      await readAll(tester);
      expect(find.textContaining('most likely set down wrong'), findsOneWidget);
      expect(find.textContaining('read P2 again first'), findsOneWidget);
      final save = find.widgetWithText(TechButton, 'Save position');
      expect(tester.widget<TechButton>(save).onPressed, isNull);
      expect(tester.widget<TechButton>(find.widgetWithText(TechButton, 'Read again').at(2)).style, CustomButtonStyle.primary);
      api.check = sheet(ok: true);                                       // P2 read again, now it fits
      await tester.tap(find.widgetWithText(TechButton, 'Read again').at(2));
      await tester.pumpAndSettle();
      expect(api.checked, hasLength(2));
      expect(tester.widget<TechButton>(save).onPressed, isNotNull);
    });

    testWidgets('a refused save stays open with the reason', (tester) async {
      final api = _Api()..saveError = const BadRequestException('mismatch', null, 'SHEET_SIZE_MISMATCH');
      await _pump(tester, '/tech/robot?size=A4', api: api, agent: _Agent(_a5), agentDir: _agentDir(modes: ['sim']).path, size: const Size(1440, 1600));
      for (var i = 0; i < 4; i++) {
        await tester.tap(find.widgetWithText(TechButton, 'Read P$i'));
        await tester.pumpAndSettle();
      }
      expect(find.textContaining('Matches the sheet size'), findsNothing, reason: 'an A5 span for an A4 sheet');
      final save = find.widgetWithText(TechButton, 'Save position');
      await tester.ensureVisible(save);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(find.byType(MeasurePaperDialog), findsOneWidget);
      expect(find.text(const T(Lang.en)('td.flow.error.SHEET_SIZE_MISMATCH')), findsOneWidget);
    });

    testWidgets('stopping a position needs a reason of five characters', (tester) async {
      final api = _Api();
      await _pump(tester, '/tech/robot', api: api);
      await tester.tap(find.byTooltip('More actions'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Stop using'));
      await tester.pumpAndSettle();
      final stop = find.descendant(of: find.byType(RetirePositionDialog), matching: find.widgetWithText(TechButton, 'Stop using'));
      await tester.enterText(find.byType(TextFormField), 'move');
      await tester.pump();
      expect(tester.widget<TechButton>(stop).onPressed, isNull);
      await tester.enterText(find.byType(TextFormField), 'board moved');
      await tester.pump();
      await tester.tap(stop);
      await tester.pumpAndSettle();
      expect(api.retired, [(11, 'board moved')]);
      expect(find.text('This position is no longer used.'), findsOneWidget);
    });

    for (final lang in Lang.values) {
      testWidgets('the page and the measure dialog fit a phone in ${lang.name}', (tester) async {
        await _pump(tester, '/tech/robot?size=A5', size: const Size(390, 844), lang: lang.name);
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('workstation hard limits (station_limits of agent.json)', () {
    test('saving keeps every other setting, leaves a backup and reads back', () {
      final d = Directory.systemTemp.createTempSync('station-limits');
      addTearDown(() => d.deleteSync(recursive: true));
      final f = File('${d.path}/agent.json')
        ..writeAsStringSync('﻿${jsonEncode({'robot_id': 46, 'agent_key': 'k', 'station_limits': null, 'fairino': {'ip': '1.2.3.4'}})}');
      expect(readStationLimits(d.path).configured, isFalse);
      writeStationLimits(d.path, zFloorMm: -1.5, maxPressMm: 2);
      final j = jsonDecode(f.readAsStringSync()) as Map<String, dynamic>;
      expect(j['station_limits'], {'z_floor_mm': -1.5, 'max_press_mm': 2.0});
      expect([j['robot_id'], j['agent_key'], j['fairino']], [46, 'k', {'ip': '1.2.3.4'}]);
      expect(File('${d.path}/agent.json.bak').readAsStringSync(), contains('"station_limits":null'));
      expect(File('${d.path}/agent.json.tmp').existsSync(), isFalse);
      final back = readStationLimits(d.path);
      expect((back.zFloorMm, back.maxPressMm, back.configured), (-1.5, 2.0, true));
      expect(() => writeStationLimits(d.path, zFloorMm: 1, maxPressMm: 0), throwsArgumentError);
    });

    testWidgets("this machine's robot: read the pen tip, type the press, save after a confirm", (tester) async {
      final dir = _agentDir();
      final agent = _Agent([(x: 1.0, y: 2.0, z: -0.85)]);
      await _pump(tester, '/tech/robot', agent: agent, agentDir: dir.path);
      expect(find.text('Workstation hard limits'), findsNothing, reason: 'the page opens on the paper positions');
      await _openStep(tester, 'limits');
      expect(find.text('Workstation hard limits'), findsOneWidget);
      expect(find.text('Not set'), findsNWidgets(2), reason: 'on the step and on the card');
      final save = find.widgetWithText(TechButton, 'Save to this workstation');
      expect(tester.widget<TechButton>(save).onPressed, isNull);

      await tester.ensureVisible(find.text('Read the pen tip'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Read the pen tip'));
      await tester.pumpAndSettle();
      expect(agent.modes, ['real'], reason: 'read only, in the mode this workstation allows');
      expect(find.text('-0.85'), findsOneWidget);
      await tester.enterText(find.byType(TextField).last, '1,5');
      await tester.pumpAndSettle();
      await tester.ensureVisible(save);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(readStationLimits(dir.path).configured, isFalse, reason: 'nothing written before the confirm');
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      final now = readStationLimits(dir.path);
      expect((now.zFloorMm, now.maxPressMm), (-0.85, 1.5));
      expect(find.text('Set'), findsNWidgets(2), reason: 'the step reads agent.json again after the save');
      expect(find.text('Floor -0.85 · press 1.5 mm'), findsOneWidget);
      expect(find.textContaining('Saved in agent.json'), findsOneWidget);
    });

    testWidgets('a floor above the measured paper is flagged', (tester) async {
      await _pump(tester, '/tech/robot', agentDir: _agentDir().path);
      await _openStep(tester, 'limits');
      await tester.enterText(find.byType(TextField).first, '3');
      await tester.pumpAndSettle();
      expect(find.textContaining('The floor is above the lowest point a plan reaches (0.00 mm'), findsOneWidget);
    });

    testWidgets('the floor is checked against the lowest corner minus the press, and a tight floor is flagged', (tester) async {
      await _pump(tester, '/tech/robot', agentDir: _agentDir().path);
      await _openStep(tester, 'limits');
      await tester.enterText(find.byType(TextField).at(1), '0.32');
      await tester.enterText(find.byType(TextField).first, '-0.1');            // under the corner, above corner - press
      await tester.pumpAndSettle();
      expect(find.textContaining('The floor is above the lowest point a plan reaches (-0.32 mm'), findsOneWidget);
      expect(find.textContaining('Lowest point a plan can reach: z = -0.32 mm'), findsOneWidget);
      await tester.enterText(find.byType(TextField).first, '-0.5');            // 0.18 mm under it
      await tester.pumpAndSettle();
      expect(find.textContaining('The floor is only 0.18 mm under'), findsOneWidget);
      await tester.enterText(find.byType(TextField).first, '-1.5');
      await tester.pumpAndSettle();
      expect(find.textContaining('The floor is only'), findsNothing);
      expect(find.textContaining('The floor is above'), findsNothing);
    });

    testWidgets("another computer's robot shows no hard limits", (tester) async {
      await _pump(tester, '/tech/robot', agentDir: _agentDir(robot: 47).path);
      expect(find.text('Workstation hard limits'), findsNothing);
    });
  });

  group('pen TCP and pen direction (fairino of agent.json, 2026-12-07)', () {
    const reading = ToolReading(activeToolId: 3, flangeToTcpMm: 180.12, orientationDeg: [0.37, -2.108, -26.69]);
    Map<String, dynamic> fairino() => {'ip': '1.2.3.4', 'tool_id': 2, 'tcp_offset_mm': 175.73, 'orientation_deg': [0.37, -2.108, -36.69],
                                       'servo_cmd_period_s': 0.008};

    Directory dirWithRobot() {
      final d = _agentDir();
      final f = File('${d.path}/agent.json');
      final j = jsonDecode(f.readAsStringSync()) as Map<String, dynamic>..['fairino'] = fairino()..['agent_key'] = 'k';
      f.writeAsStringSync(jsonEncode(j));
      return d;
    }

    test('the direction difference uses Rz @ Ry @ Rx', () {
      expect(orientationDiffDeg([0.37, -2.108, -36.69], [0.37, -2.108, -36.69]), closeTo(0, 1e-6));
      expect(orientationDiffDeg([0.37, -2.108, -36.69], [0.37, -2.108, -26.69]), closeTo(10, 1e-6));
      expect(orientationDiffDeg([180, 0, 0], [-180, 0, 0]), closeTo(0, 1e-6));     // the same pose written two ways
    });

    test('the waiting point read from the robot is written with a backup, every other setting kept (2026-12-21)', () {
      final d = dirWithRobot();
      expect(readStartPoint(d.path), isNull);
      expect(() => writeStartPoint(d.path, [1, 2]), throwsArgumentError);
      expect(File('${d.path}/agent.json.bak').existsSync(), isFalse, reason: 'nothing written on a refusal');
      writeStartPoint(d.path, [35.12345, -390.5, 130.16], now: DateTime.utc(2026, 12, 21, 10));
      expect(readStartPoint(d.path), [35.123, -390.5, 130.16]);
      final j = jsonDecode(File('${d.path}/agent.json').readAsStringSync()) as Map<String, dynamic>;
      expect([j['robot_id'], j['agent_key']], [46, 'k']);
      expect(j['fairino'], fairino());
      expect(j['_start_point_setup']['set_at'], '2026-12-21T10:00:00.000Z');
      expect(File('${d.path}/agent.json.bak').existsSync(), isTrue);
      writeStartPoint(d.path, [0, 0, 100]);
      expect((jsonDecode(File('${d.path}/agent.json').readAsStringSync()) as Map)['_start_point_setup']['previous'],
          [35.123, -390.5, 130.16]);
    });

    test('saving keeps every other setting, leaves a backup and refuses a length the controller does not report', () {
      final d = dirWithRobot();
      expect(toolLengthProblem(181.5, reading), 'disagrees');
      expect(toolLengthProblem(30, reading), 'out_of_range');
      expect(toolLengthProblem(null, reading), 'not_number');
      expect(toolLengthProblem(180.5, reading), isNull);
      expect(() => writeToolSetup(d.path, toolId: 3, tcpOffsetMm: 181.5, reading: reading), throwsArgumentError);
      expect(File('${d.path}/agent.json.bak').existsSync(), isFalse, reason: 'nothing written on a refusal');

      writeToolSetup(d.path, toolId: 3, tcpOffsetMm: 180.5, reading: reading, now: DateTime.utc(2026, 12, 7, 8));
      final j = jsonDecode(File('${d.path}/agent.json').readAsStringSync()) as Map<String, dynamic>;
      expect(j['fairino'], {...fairino(), 'tool_id': 3, 'tcp_offset_mm': 180.5});      // direction kept
      expect([j['robot_id'], j['agent_key']], [46, 'k']);
      expect(j['_tool_setup']['set_at'], '2026-12-07T08:00:00.000Z');
      expect(j['_tool_setup']['controller_flange_to_tcp_mm'], 180.12);
      expect(File('${d.path}/agent.json.bak').readAsStringSync(), contains('175.73'));
      final back = readToolSetup(d.path);
      expect((back.toolId, back.tcpOffsetMm, back.setAt), (3, 180.5, DateTime.utc(2026, 12, 7, 8)));

      writeToolSetup(d.path, toolId: 3, tcpOffsetMm: 180.5, reading: reading, orientationDeg: reading.orientationDeg);
      expect(readToolSetup(d.path).orientationDeg, [0.37, -2.108, -26.69]);
      final bare = _agentDir();                                                      // no fairino block: not a REAL station
      expect(() => writeToolSetup(bare.path, toolId: 3, tcpOffsetMm: 180.5, reading: reading), throwsStateError);
    });

    testWidgets('read from the robot, type the ruler length, save after a confirm, then the old paper positions are listed',
        (tester) async {
      final dir = dirWithRobot();
      final agent = _Agent(const [], tool: reading);
      final api = _Api();
      await _pump(tester, '/tech/robot', agent: agent, api: api, agentDir: dir.path, size: const Size(1440, 2200));
      expect(find.text('Slot 2 · 175.73 mm'), findsOneWidget, reason: 'the step shows what agent.json holds');
      await _openStep(tester, 'tcp');
      expect(find.text('Pen TCP and pen direction'), findsOneWidget);
      expect(find.text('Not read yet'), findsOneWidget);
      final save = find.widgetWithText(TechButton, 'Save the TCP to this workstation');
      expect(tester.widget<TechButton>(save).onPressed, isNull);

      await tester.ensureVisible(find.text('Read from the robot'));
      await tester.tap(find.text('Read from the robot'));
      await tester.pumpAndSettle();
      expect(agent.toolReads, 1);
      expect(find.text('Needs updating'), findsOneWidget);
      expect(find.text('robot: 180.12 mm'), findsOneWidget);
      expect(find.textContaining('The two directions differ by 10.00°'), findsOneWidget);

      final ruler = find.byType(TextField).first;
      await tester.enterText(ruler, '182');
      await tester.pumpAndSettle();
      expect(find.textContaining('The controller reports 180.12 mm'), findsOneWidget);
      expect(tester.widget<TechButton>(save).onPressed, isNull);
      await tester.enterText(ruler, '180,4');
      await tester.pumpAndSettle();
      await tester.ensureVisible(save);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(readToolSetup(dir.path).tcpOffsetMm, 175.73, reason: 'nothing written before the confirm');
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      final now = readToolSetup(dir.path);
      expect((now.toolId, now.tcpOffsetMm), (3, 180.4));
      expect(now.orientationDeg, [0.37, -2.108, -26.69]);
      expect(find.text('Matches the robot'), findsOneWidget);
      expect(find.textContaining('Saved in agent.json'), findsOneWidget);
      // A (owner 2026-12-08): the slot and length changed, so the saved positions were touched with the old TCP and stop being used
      expect(find.textContaining('Paper positions A5 are no longer used'), findsOneWidget);
      expect(api.retired.map((r) => r.$1), [11]);
      expect(api.retired.single.$2, contains('TCP'));
    });

    test('a save that moves the pen tip is told apart from one that does not (A, 2026-12-08)', () {
      const off = [12.157, -6.317, 175.199, 179.659, 0.533, -53.031];
      const r = ToolReading(activeToolId: 2, flangeToTcpMm: 175.73, orientationDeg: [0.37, -2.108, -36.69], toolOffset: off);
      const same = ToolSetup(toolId: 2, tcpOffsetMm: 175.73, orientationDeg: [0.37, -2.108, -36.69], toolOffset: off);
      expect(toolSetupChanges(same, r, 175.73, null), isFalse);
      expect(toolSetupChanges(same, r, 175.73, const [0.37, -2.108, -36.69]), isFalse);
      expect(toolSetupChanges(same, r, 175.2, null), isTrue);                                    // another ruler length
      expect(toolSetupChanges(same, r, 175.73, const [0.37, -2.108, 53.31]), isTrue);            // another writing direction
      const moved = ToolSetup(toolId: 2, tcpOffsetMm: 175.73, toolOffset: [12.157, -6.317, 179.62, 179.659, 0.533, -53.031]);
      expect(toolSetupChanges(moved, r, 175.73, null), isTrue);                                  // taught again on the controller
      expect(toolSetupChanges(const ToolSetup(toolId: 2, tcpOffsetMm: 175.73), r, 175.73, null), isTrue);   // nothing saved yet
      expect(toolSetupChanges(const ToolSetup(toolId: 1, tcpOffsetMm: 175.73, toolOffset: off), r, 175.73, null), isTrue);
    });

    test("the controller's tool offset is written for the agent to compare (C, 2026-12-08)", () {
      final d = dirWithRobot();
      const r = ToolReading(activeToolId: 2, flangeToTcpMm: 175.73, orientationDeg: [0.37, -2.108, -36.69],
          toolOffset: [12.157, -6.317, 175.199, 179.659, 0.533, -53.031]);
      writeToolSetup(d.path, toolId: 2, tcpOffsetMm: 175.73, reading: r);
      final j = jsonDecode(File('${d.path}/agent.json').readAsStringSync()) as Map<String, dynamic>;
      expect(j['fairino']['tool_offset_mm_deg'], [12.157, -6.317, 175.199, 179.659, 0.533, -53.031]);
      expect(readToolSetup(d.path).toolOffset, [12.157, -6.317, 175.199, 179.659, 0.533, -53.031]);
      final parsed = ToolReading.fromJson({
        'robot': {'active_tool_id': 2, 'flange_to_tcp_mm': 175.73, 'tcp_pose': [1, 2, 3, 0.37, -2.108, -36.69],
                  'tool_offset_mm_deg': [12.157, -6.317, 175.199, 179.659, 0.533, -53.031]},
        'tolerance_mm': 1.0,
      });
      expect(parsed.toolOffset, hasLength(6));
    });

    testWidgets("another computer's robot shows no TCP card", (tester) async {
      await _pump(tester, '/tech/robot', agentDir: _agentDir(robot: 47).path);
      expect(find.text('Pen TCP and pen direction'), findsNothing);
    });
  });
}
