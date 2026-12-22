import 'dart:math';

import '../../../core/constants/api_constants.dart';
import '../../../core/network/dio_client.dart';
import '../../../core/network/network_exceptions.dart';
import '../domain/activity.dart';
import '../domain/charts.dart';
import '../domain/robot.dart';

/// Robot control, one to one with FE `services/robot.ts`. The app never talks to the workstation:
/// it creates commands on the backend, the Robot Agent pulls and runs them and reports back.
class RobotApi {
  final DioClient _client;
  final Random _random = Random.secure();

  RobotApi({required DioClient client}) : _client = client;

  /// A random UUID v4.
  String _newKey() {
    final b = List<int>.generate(16, (_) => _random.nextInt(256));
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    final h = [for (final x in b) x.toRadixString(16).padLeft(2, '0')].join();
    return '${h.substring(0, 8)}-${h.substring(8, 12)}-${h.substring(12, 16)}-${h.substring(16, 20)}-${h.substring(20)}';
  }

  /// One press of a button: a fresh idempotency key, so a retried request makes one command only.
  Future<RobotCommand> sendCommand(
    CommandKind kind, {
    int? jobId,
    int? robotId,
    Map<String, dynamic> params = const {},
  }) async =>
      RobotCommand.fromJson(await _client.post<Map<String, dynamic>>(ApiConstants.robotCommands, data: {
        'kind': kind.code,
        if (jobId != null) 'job_id': jobId,
        if (robotId != null) 'robot_id': robotId,
        'params': params,
        'idempotency_key': _newKey(),
      }));

  /// `GET /technician/robot-activity`: what my robots really did (runs, pen moves, refused commands), newest first, with a
  /// REAL-only summary per workshop day. Default window: the last 30 days.
  Future<ActivityPage> activity({
    int? robotId,
    bool realOnly = false,
    DateTime? since,
    DateTime? until,
    int page = 1,
    int pageSize = 50,
  }) async {
    String day(DateTime d) => '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
    return ActivityPage.fromJson(await _client.get<Map<String, dynamic>>('/technician/robot-activity', queryParameters: {
      if (robotId != null) 'robot_id': robotId,
      if (realOnly) 'real_only': true,
      if (since != null) 'since': day(since),
      if (until != null) 'until': day(until),
      'page': page,
      'page_size': pageSize,
    }));
  }

  /// `GET /technician/robot-charts`: the robot log as numbers for charts (my runs and commands, strokes of my jobs, alerts
  /// of my robots), per day over [days] (1 to 31) and per ten minutes today.
  Future<RobotCharts> charts({int days = 7, int? robotId}) async =>
      RobotCharts.fromJson(await _client.get<Map<String, dynamic>>('/technician/robot-charts', queryParameters: {
        'days': days,
        if (robotId != null) 'robot_id': robotId,
      }));

  /// `GET /technician/jobs/{id}/writing-time`: how long the robot wrote this job (writing runs only).
  Future<WritingTime> writingTime(int jobId) async =>
      WritingTime.fromJson(await _client.get<Map<String, dynamic>>('${ApiConstants.technicianJobs}/$jobId/writing-time'));

  Future<RobotCommand> getCommand(String id) async => RobotCommand.fromJson(
      await _client.get<Map<String, dynamic>>('${ApiConstants.robotCommands}/${Uri.encodeComponent(id)}'));

  /// The job's commands, newest first. Robot control reads the last LOAD, PREFLIGHT, DRY_RUN and RUN from this list, so when
  /// newer commands (pauses, moves to the ready pose...) push one of them past the first [limit], the longer list is read:
  /// otherwise a loaded job reads "not loaded" and Write is locked (2026-12-22).
  Future<List<RobotCommand>> jobCommands(int jobId, {int limit = 20}) async {
    final recent = await _jobCommands(jobId, limit);
    if (recent.length < limit) return recent;
    const needed = {CommandKind.load, CommandKind.preflight, CommandKind.dryRun, CommandKind.run};
    return recent.map((c) => c.kind).toSet().containsAll(needed) ? recent : _jobCommands(jobId, 200); // the backend's most
  }

  Future<List<RobotCommand>> _jobCommands(int jobId, int limit) async {
    final r = await _client.get<List<dynamic>>(
      '${ApiConstants.technicianJobs}/$jobId/robot-commands',
      queryParameters: {'limit': limit},
    );
    return [for (final c in r) RobotCommand.fromJson(c as Map<String, dynamic>)];
  }

  /// Follows a command until the agent answers (DONE, FAILED) or it lapses (EXPIRED). A network
  /// or server hiccup keeps asking; any other API error is thrown. When [cancelled] turns true
  /// it returns the last state it saw.
  Future<RobotCommand> waitCommand(
    RobotCommand cmd, {
    void Function(RobotCommand)? onUpdate,
    bool Function()? cancelled,
    Duration every = const Duration(milliseconds: 700),
  }) async {
    var current = cmd;
    while (!current.status.isFinal) {
      await Future<void>.delayed(every);
      if (cancelled?.call() ?? false) return current;
      try {
        current = await getCommand(cmd.id);
        onUpdate?.call(current);
      } on ServerException {
        continue;
      } on TimeoutException {
        continue;
      } on NoInternetException {
        continue;
      }
    }
    return current;
  }

  Future<Live> getLive(int robotId, int after) async => Live.fromJson(await _client.get<Map<String, dynamic>>(
        '${ApiConstants.technicianRobots}/$robotId/live',
        queryParameters: {'after': after},
      ));

  /// Read-only 3D page served by the backend. The ticket lasts `expiresIn` seconds.
  Future<ViewTicket> viewTicket(int robotId) async {
    final r = await _client.post<Map<String, dynamic>>('${ApiConstants.technicianRobots}/$robotId/view-ticket');
    final origin = ApiConstants.baseUrl.replaceFirst(RegExp(r'/api/v1$'), '');
    return ViewTicket(url: '$origin${r['viewer_path']}', expiresIn: r['expires_in'] as int);
  }

  Future<List<RobotStatus>> robotStatus() async {
    final r = await _client.get<List<dynamic>>(ApiConstants.robotStatus);
    return [for (final s in r) RobotStatus.fromJson(s as Map<String, dynamic>)];
  }

  /// `GET /technician/robots`: the robots the Manager gave me, with how many are connected and how many work now.
  Future<MyRobots> myRobots() async =>
      MyRobots.fromJson(await _client.get<Map<String, dynamic>>(ApiConstants.technicianRobots));

  Future<RobotAlert> ackAlert(int id) async =>
      RobotAlert.fromJson(await _client.post<Map<String, dynamic>>('${ApiConstants.technicianAlerts}/$id/ack'));

  /// Any level. Closing a red (level 4) alert notifies every Manager with the note (owner 2026-12-08).
  Future<RobotAlert> resolveAlert(int id, String note) async => RobotAlert.fromJson(await _client
      .post<Map<String, dynamic>>('${ApiConstants.technicianAlerts}/$id/resolve', data: {'note': note}));
}
