import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/constants/api_constants.dart';
import '../../auth/domain/models/auth_state.dart';
import '../../auth/presentation/auth_notifier.dart';
import 'tool_setup.dart';

/// The Robot Agent on this workstation, run by the app (owner 2026-11-26: the agent lives inside the desktop app).
///
/// The app starts `robot_agent\.simenv\python.exe -m vhrs_agent.cli serve` with the signed-in technician's
/// account in the environment (never on disk), the workstation screen on 127.0.0.1 only, and a pipe on stdin.
/// A `STOP` line on that pipe (Stop), the pipe closing, or this app's process ending (closed, crashed, killed: the agent
/// watches `--parent-pid`) makes the agent stop any move the normal way, give the robot session back to the backend and
/// exit. A hard kill is the last resort after 40 seconds.
enum AgentPhase { notFound, stopped, starting, running, stopping, failed }

class AgentInfo {
  /// `robot_agent` folder (holds `agent.json` and `.simenv`).
  final String dir;
  final int? robotId;
  final String? robotIp;
  final String? backendUrl;
  final List<String> modes;

  /// `unsensed_gripper` in agent.json: the station writes without a force sensor, so there is no force zero to type.
  final bool unsensedGripper;
  const AgentInfo({required this.dir, this.robotId, this.robotIp, this.backendUrl, this.modes = const [], this.unsensedGripper = false});

  String get python => '$dir${Platform.pathSeparator}.simenv${Platform.pathSeparator}python.exe';

  /// The backend the agent talks to differs from the app's: the robot would show offline in the app.
  bool get backendMismatch {
    final b = backendUrl?.replaceAll(RegExp(r'/+$'), '');
    final app = ApiConstants.baseUrl.replaceAll(RegExp(r'/api/v1/?$'), '').replaceAll(RegExp(r'/+$'), '');
    return b != null && b != app;
  }

  static AgentInfo? read(String dir) {
    final f = File('$dir${Platform.pathSeparator}agent.json');
    if (!f.existsSync()) return null;
    try {
      final j = jsonDecode(f.readAsStringSync()) as Map<String, dynamic>;
      final fairino = j['fairino'];
      return AgentInfo(
        dir: dir,
        robotId: (j['robot_id'] as num?)?.toInt(),
        robotIp: fairino is Map ? fairino['ip'] as String? : null,
        backendUrl: j['backend_url'] as String?,
        modes: [for (final m in (j['modes'] as List? ?? const [])) '$m'],
        unsensedGripper: j['unsensed_gripper'] == true,
      );
    } catch (_) {
      return AgentInfo(dir: dir);
    }
  }
}

/// Finds `robot_agent` next to the app: `--dart-define=AGENT_DIR=...`, else walking up from the executable
/// and from the working folder (a debug build runs from `DesktopApp\build\...` inside the repository).
String? findAgentDir({String? override, List<String>? starts}) {
  const defined = String.fromEnvironment('AGENT_DIR');
  final explicit = override ?? (defined.isEmpty ? null : defined);
  if (explicit != null) return File('$explicit${Platform.pathSeparator}agent.json').existsSync() ? explicit : null;
  for (final start in starts ?? [File(Platform.resolvedExecutable).parent.path, Directory.current.path]) {
    var d = Directory(start).absolute;
    for (var i = 0; i < 8; i++) {
      final cand = '${d.path}${Platform.pathSeparator}robot_agent';
      if (File('$cand${Platform.pathSeparator}agent.json').existsSync()) return cand;
      if (d.parent.path == d.path) break;
      d = d.parent;
    }
  }
  return null;
}

class AgentState {
  final AgentPhase phase;
  final AgentInfo? info;

  /// Translation key or the agent's own words (the last line that explains a failure).
  final String? error;
  final List<String> log;

  /// True once the agent holds the robot session on the backend ("Backend link ON").
  final bool linked;

  /// True once the workstation screen answers on [screenUrl].
  final bool screenReady;

  /// Random code for this run of the agent: the app trades it at `POST /api/screen-login` for a session on the agent's own
  /// API as the technician it started the agent as (the REAL switch uses it).
  final String? screenCode;
  const AgentState({
    required this.phase,
    this.info,
    this.error,
    this.log = const [],
    this.linked = false,
    this.screenReady = false,
    this.screenCode,
  });

  static const host = '127.0.0.1';
  static const port = 8765;
  String get screenUrl => 'http://$host:$port/';

  /// The agent stopped because the backend refused the technician's email / password (agent's `LOGIN_FAILED`).
  bool get passwordRefused => phase == AgentPhase.failed && (error ?? '').contains('LOGIN_FAILED');

  AgentState copyWith({AgentPhase? phase, String? error, bool clearError = false, List<String>? log, bool? linked, bool? screenReady}) =>
      AgentState(
        phase: phase ?? this.phase,
        info: info,
        error: clearError ? null : error ?? this.error,
        log: log ?? this.log,
        linked: linked ?? this.linked,
        screenReady: screenReady ?? this.screenReady,
        screenCode: screenCode,
      );
}

typedef ProcessStarter = Future<Process> Function(String exe, List<String> args, String dir, Map<String, String> env);

Future<Process> _startProcess(String exe, List<String> args, String dir, Map<String, String> env) =>
    Process.start(exe, args, workingDirectory: dir, environment: env);

/// Answers true when the workstation screen is served. Replaced in tests.
typedef ScreenProbe = Future<bool> Function(String url);

Future<bool> _probeScreen(String url) async {
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 2);
  try {
    final r = await (await client.getUrl(Uri.parse(url))).close().timeout(const Duration(seconds: 3));
    await r.drain<void>();
    return r.statusCode == 200;
  } catch (_) {
    return false;
  } finally {
    client.close(force: true);
  }
}

class AgentController extends StateNotifier<AgentState> {
  final ProcessStarter _start;
  final ScreenProbe _probe;
  final Duration stopGrace;
  Process? _proc;
  Timer? _probeTimer;

  /// The technician the running agent works as (S2: a different sign-in stops it, an expired session does not).
  String? owner;

  AgentController({String? dir, ProcessStarter? starter, ScreenProbe? probe, this.stopGrace = const Duration(seconds: 40)})
      : _start = starter ?? _startProcess,
        _probe = probe ?? _probeScreen,
        super(_initial(dir));

  static AgentState _initial(String? dir) {
    final info = dir == null ? null : AgentInfo.read(dir);
    return info == null
        ? const AgentState(phase: AgentPhase.notFound, error: 'dk.agent.err.notFound')
        : AgentState(phase: AgentPhase.stopped, info: info);
  }

  bool get busy => state.phase == AgentPhase.starting || state.phase == AgentPhase.running || state.phase == AgentPhase.stopping;

  void _line(String l) {
    final s = l.trimRight();
    if (s.isEmpty || !mounted) return;
    final log = [...state.log, s];
    var next = state.copyWith(log: log.length > 400 ? log.sublist(log.length - 400) : log);
    if (s.contains('Backend link ON')) next = next.copyWith(linked: true);
    if (s.contains('Cannot take control') || s.contains('LỖI') || s.contains('Traceback') || s.contains('Error:')) {
      next = next.copyWith(error: s);
    }
    state = next;
  }

  /// Starts the agent as [email]. The password goes to the child's environment only.
  ///
  /// [refreshToken] is this app's own sign-in: the agent continues THAT login session instead of opening one of its own, so the
  /// workstation key it takes is bound to the session that sends the REAL commands (D03 / 1a: the backend accepts REAL run, dry
  /// run and align only from the session the agent's key was issued to). Without it the key is bound to the agent's own login
  /// and every REAL motion command from this app is refused with REAL_ONLY_AT_WORKSTATION.
  Future<void> start({required String email, required String password, String? refreshToken}) async {
    final info = state.info;
    if (info == null || busy) return;
    if (!File(info.python).existsSync()) {
      state = state.copyWith(phase: AgentPhase.failed, error: 'dk.agent.err.noPython');
      return;
    }
    final rnd = Random.secure();
    final code = List.generate(32, (_) => rnd.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
    state = AgentState(phase: AgentPhase.starting, info: info, screenCode: code, log: ['> ${info.python} -m vhrs_agent.cli serve ($email)']);
    owner = email;
    try {
      final p = await _start(
        info.python,
        ['-X', 'utf8', '-m', 'vhrs_agent.cli', 'serve', '--config', 'agent.json', '--host', AgentState.host, '--port', '${AgentState.port}',
          '--screen', '--stop-on-stdin-eof', '--parent-pid', '$pid'],
        info.dir,
        {
          'VHRS_TECH_EMAIL': email,
          'VHRS_TECH_PASSWORD': password,
          'VHRS_TECH_REFRESH_TOKEN': refreshToken ?? '',
          'VHRS_AGENT_KEY': '', // a key left in the shell must not replace this technician's session
          'VHRS_SCREEN_CODE': code, // the app's sign-in to the agent's local API as this technician (POST /api/screen-login)
          'PYTHONUNBUFFERED': '1',
          'PYTHONIOENCODING': 'utf-8',
        },
      );
      _proc = p;
      p.stdout.transform(const Utf8Decoder(allowMalformed: true)).transform(const LineSplitter()).listen(_line);
      p.stderr.transform(const Utf8Decoder(allowMalformed: true)).transform(const LineSplitter()).listen(_line);
      unawaited(p.exitCode.then(_exited));
      _probeTimer = Timer.periodic(const Duration(milliseconds: 700), (_) => _checkScreen());
    } catch (e) {
      state = state.copyWith(phase: AgentPhase.failed, error: '$e');
    }
  }

  Future<void> _checkScreen() async {
    if (!mounted || state.phase != AgentPhase.starting || !state.linked) return;
    if (await _probe(state.screenUrl) && mounted && state.phase == AgentPhase.starting) {
      _probeTimer?.cancel();
      state = state.copyWith(phase: AgentPhase.running, screenReady: true, clearError: true);
    }
  }

  void _exited(int code) {
    _probeTimer?.cancel();
    _proc = null;
    owner = null;
    if (!mounted) return;
    final stopping = state.phase == AgentPhase.stopping;
    state = state.copyWith(
      phase: stopping ? AgentPhase.stopped : AgentPhase.failed,
      linked: false,
      screenReady: false,
      error: stopping ? null : state.error ?? 'dk.agent.err.exited',
      clearError: stopping,
      log: [...state.log, '< exit $code'],
    );
  }

  /// Asks the agent to stop the safe way (a STOP line on its stdin), then kills it if it is still there after [stopGrace].
  Future<void> stop() async {
    final p = _proc;
    if (p == null) return;
    state = state.copyWith(phase: AgentPhase.stopping);
    try {
      // A STOP line, not only closing the pipe: on Windows another child of the app may hold the pipe open.
      p.stdin.writeln('STOP');
      await p.stdin.flush();
      await p.stdin.close();
    } catch (_) {}
    final done = await p.exitCode.timeout(stopGrace, onTimeout: () {
      p.kill();
      return -1;
    });
    if (done == -1 && mounted) _line('Agent did not stop in ${stopGrace.inSeconds} s: killed');
  }

  @override
  void dispose() {
    _probeTimer?.cancel();
    // The app is going away: the agent also watches this process id and stops safely on its own.
    try {
      _proc?.stdin.close();
    } catch (_) {}
    super.dispose();
  }
}

/// How long one "Turn REAL on" lasts: the agent's limit (REAL_ENABLE_MAX_MINUTES), so a long job does not run out mid-way
/// (owner 2026-11-30, was 30).
const realMinutes = 120;

final agentControllerProvider = StateNotifierProvider<AgentController, AgentState>((ref) {
  // Under `flutter test` the repository's own robot_agent must not be found (and never started).
  final c = AgentController(dir: !kIsWeb && Platform.isWindows && !Platform.environment.containsKey('FLUTTER_TEST') ? findAgentDir() : null);
  // The agent runs as the signed-in technician. It stops the safe way when that technician signs out, or when somebody else
  // signs in. S2 (2026-12-03): NOT when the app's session merely expires or the server does not answer: the agent holds its own
  // workstation key, and a robot in the middle of a stroke must not be stopped by a token. If that key ends too, the agent
  // pauses after the stroke by its lost-link rule.
  ref.listen<AuthState>(authNotifierProvider, (prev, next) {
    if (agentMustStop(prev, next, c.owner)) c.stop();
  });
  return c;
});

/// S2: whether a change of sign-in ends the agent started as [owner].
bool agentMustStop(AuthState? prev, AuthState next, String? owner) {
  if (prev is AuthAuthenticated && next is AuthUnauthenticated) return true;            // signed out on purpose
  return next is AuthAuthenticated && owner != null && owner.toLowerCase() != next.email.toLowerCase();
}

/// One read-only step of "Check the robot connection".
/// `warning`: the step answered, but what it found stops a job (the robot answers IDENTIFY while the controller holds an
/// error or an E-Stop, so PREFLIGHT would refuse with ROBOT_NOT_READY).
enum CheckState { waiting, running, ok, warning, failed, skipped }

class CheckStep {
  final String key;
  final CheckState state;
  final String? detail;
  const CheckStep(this.key, this.state, [this.detail]);
}

/// Opens a TCP connection to the controller's XML-RPC port (20003) and closes it: no SDK call, nothing moves.
Future<String?> probeController(String ip, {int port = 20003, Duration timeout = const Duration(seconds: 3)}) async {
  try {
    final s = await Socket.connect(ip, port, timeout: timeout);
    s.destroy();
    return null;
  } on SocketException catch (e) {
    return e.osError?.message ?? e.message;
  }
}

/// An error from the agent's local API: its `error.code` and message, or AGENT_UNREACHABLE.
class AgentApiError implements Exception {
  final int status;
  final String code;
  final String message;
  const AgentApiError(this.status, this.code, this.message);
  @override
  String toString() => '$code: $message';
}

/// The agent on this computer (127.0.0.1 only), called as the technician the app started it as: the run's code buys a
/// session once (`POST /api/screen-login`). Used for the REAL switch, which on purpose has no backend API.
class AgentLocalApi {
  final String base;
  final String code;
  final HttpClient Function() _client;
  String? _token;
  AgentLocalApi({required this.base, required this.code, HttpClient Function()? client}) : _client = client ?? HttpClient.new;

  Future<Map<String, dynamic>> _send(String method, String path, {Map<String, dynamic>? body, bool auth = true, bool retry = true}) async {
    final c = _client()..connectionTimeout = const Duration(seconds: 3);
    try {
      final req = await c.openUrl(method, Uri.parse('$base${path.substring(1)}'));
      req.headers.contentType = ContentType.json;
      if (auth) req.headers.set('Authorization', 'Bearer ${await _login()}');
      if (body != null) req.write(jsonEncode(body));
      // real-enable checks the real robot first (SDK connect and reads): give it time.
      final res = await req.close().timeout(const Duration(seconds: 60));
      final text = await res.transform(utf8.decoder).join();
      final j = text.isEmpty ? <String, dynamic>{} : jsonDecode(text) as Map<String, dynamic>;
      if (res.statusCode == 401 && auth && retry) {
        _token = null; // the session ended (agent restarted): sign in again once
        return await _send(method, path, body: body);
      }
      if (res.statusCode >= 400) {
        final e = j['error'] is Map ? j['error'] as Map : const {};
        throw AgentApiError(res.statusCode, '${e['code'] ?? 'HTTP_${res.statusCode}'}', '${e['message'] ?? text}');
      }
      return j;
    } on SocketException catch (e) {
      throw AgentApiError(0, 'AGENT_UNREACHABLE', e.message);
    } on TimeoutException {
      throw const AgentApiError(0, 'AGENT_UNREACHABLE', 'timeout');
    } finally {
      c.close(force: true);
    }
  }

  Future<String> _login() async =>
      _token ??= (await _send('POST', '/api/screen-login', body: {'code': code}, auth: false))['access_token'] as String;

  /// The REAL switch: `{job_id, expires_at, enabled_by, waive_dry_run}` or null when off or expired.
  Future<Map<String, dynamic>?> realState() async => (await _send('GET', '/api/real'))['real_enabled'] as Map<String, dynamic>?;

  /// Checks the real robot read-only, then allows the real arm for [jobId] for [minutes] (502 ROBOT_UNREACHABLE,
  /// 409 ROBOT_CONFIG_MISMATCH, 409 JOB_NOT_LOADED, 409 AGENT_BUSY otherwise).
  /// [waiveDryRun]: the person at the workstation skips the REAL pen-up rehearsal for this job (the pen touches the paper on
  /// the first stroke). The agent asks for the literal confirmation `SKIP-DRY-RUN` and records it in the run log.
  Future<Map<String, dynamic>> realEnable(int jobId, {int minutes = realMinutes, bool waiveDryRun = false}) =>
      _send('POST', '/api/jobs/$jobId/real-enable', body: {
        'minutes': minutes,
        if (waiveDryRun) ...{'waive_dry_run': true, 'confirm_waive': 'SKIP-DRY-RUN'},
      });

  Future<void> realDisable() => _send('DELETE', '/api/real-enable');

  /// Reads where the pen tip is now, in mm in the robot's frame (`POST /api/robot/identify`): read only, the arm does not
  /// move. [mode] is the agent's `real`, `sim` or `mock`. 502 ROBOT_UNREACHABLE, 409 ROBOT_CONFIG_MISMATCH otherwise.
  /// Read only (2026-12-07): the tool slot, flange-to-TCP length and pen direction the FAIRINO controller has now, as the
  /// operator taught them. The arm does not move; only at the workstation.
  Future<ToolReading> toolSetup() async => ToolReading.fromJson(await _send('POST', '/api/robot/tool-setup', body: const {}));

  /// Pure computation (owner 2026-12-08, measure the TCP in the app): the pen tip in the flange frame from flange poses held on
  /// one fixed point. Nothing is sent to the robot.
  Future<TcpSolve> tcpSolve(List<List<double>> flangePoses) async =>
      TcpSolve.fromJson(await _send('POST', '/api/robot/tcp-solve', body: {'flange_poses': flangePoses}));

  /// Writes x, y, z into tool [slot] ON THE CONTROLLER (its rx, ry, rz are kept); the agent keeps the old values, reads the
  /// slot back and puts the old values back when the read-back differs. The arm does not move; only at the workstation.
  Future<Map<String, dynamic>> tcpWrite(int slot, List<double> xyzMm, {int loadNum = 2, Map<String, dynamic>? solve}) =>
      _send('POST', '/api/robot/tcp-write', body: {'slot': slot, 'xyz_mm': xyzMm, 'load_num': loadNum, 'solve': solve});

  Future<List<TcpHistoryEntry>> tcpHistory() async => [
        for (final e in ((await _send('GET', '/api/robot/tcp-history'))['entries'] as List<dynamic>? ?? const []))
          TcpHistoryEntry.fromJson(e as Map<String, dynamic>)
      ];

  /// Puts back the slot values saved before the write [entry].
  Future<Map<String, dynamic>> tcpRestore(String entry) =>
      _send('POST', '/api/robot/tcp-restore', body: {'entry': entry});

  Future<({double x, double y, double z})> penTip(String mode) async => (await penReading(mode)).tip;

  /// The gripper's Hall force sensor as the agent sees it (2026-12-09). [afterSeq]: only samples newer than this one.
  Future<Map<String, dynamic>> gripper({int? afterSeq}) =>
      _send('GET', '/api/gripper${afterSeq == null ? '' : '?after_seq=$afterSeq'}');

  Future<Map<String, dynamic>> gripperCalStart() => _send('POST', '/api/gripper/calibration/start', body: const {});
  Future<Map<String, dynamic>> gripperCalRest() => _send('POST', '/api/gripper/calibration/rest', body: const {});
  Future<Map<String, dynamic>> gripperCalLevel(double forceN, {required String direction, bool check = false}) =>
      _send('POST', '/api/gripper/calibration/level', body: {'force_n': forceN, 'direction': direction, 'check': check});
  Future<Map<String, dynamic>> gripperCalRemove(int index) => _send('DELETE', '/api/gripper/calibration/level/$index');
  Future<Map<String, dynamic>> gripperCalSave(String reference) =>
      _send('POST', '/api/gripper/calibration/save', body: {'reference': reference});
  Future<void> gripperCalCancel() => _send('DELETE', '/api/gripper/calibration');

  /// The pen tip as [penTip], with how far the pen is turned from the writing direction (2026-12-08). [PenReading.offDeg] is
  /// null when the robot reports no direction (sim, mock) or the agent is older.
  Future<PenReading> penReading(String mode) async {
    final r = await _send('POST', '/api/robot/identify', body: {'mode': mode});
    final tcp = [for (final v in r['tcp_mm'] as List<dynamic>) (v as num).toDouble()];
    return (
      tip: (x: tcp[0], y: tcp[1], z: tcp[2]),
      offDeg: (r['orientation_off_deg'] as num?)?.toDouble(),
      limitDeg: (r['orientation_limit_deg'] as num?)?.toDouble(),
    );
  }
}

/// One read of the pen: where its tip is (mm, robot frame) and the angle between the pen now and the writing direction
/// of agent.json (degrees; [limitDeg] is the angle the agent flags from).
typedef PenReading = ({({double x, double y, double z}) tip, double? offDeg, double? limitDeg});

/// The local API of the agent this app runs, while it runs; null otherwise (another computer, stopped, tests).
final agentLocalApiProvider = Provider<AgentLocalApi?>((ref) {
  final (phase, code) = ref.watch(agentControllerProvider.select((a) => (a.phase, a.screenCode)));
  if (phase != AgentPhase.running || code == null) return null;
  return AgentLocalApi(base: 'http://${AgentState.host}:${AgentState.port}/', code: code);
});
