import 'dart:convert';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:dio/dio.dart';

import '../../../core/constants/api_constants.dart';
import '../../../core/network/dio_client.dart';
import '../../../core/network/network_exceptions.dart';
import '../domain/job.dart';
import '../domain/paper_position.dart';

/// A failure this client found itself. [key] is a translation key (`td.flow.*`).
class TechFlowError implements Exception {
  final String key;
  const TechFlowError(this.key);

  @override
  String toString() => 'TechFlowError($key)';
}

/// Technician job calls, one to one with FE `services/technician.ts`. The backend scopes every
/// call to the signed-in technician.
class TechApi {
  final DioClient _client;

  /// For signed storage URLs: no base URL, and never the app's bearer token.
  final Dio _storage;

  TechApi({required DioClient client, required Dio storage})
      : _client = client,
        _storage = storage;

  // Avoid hammering technician endpoints while the server's Retry-After window is active.
  DateTime? _rateLimitedUntil;
  TooManyAttemptsException? _rateLimitError;

  Future<T> _guard<T>(Future<T> Function() call) async {
    final until = _rateLimitedUntil;
    if (until != null && DateTime.now().isBefore(until)) throw _rateLimitError!;
    try {
      return await call();
    } on TooManyAttemptsException catch (e) {
      final seconds = e.retryAfterSeconds ?? 30;
      _rateLimitError = e;
      _rateLimitedUntil = DateTime.now().add(Duration(seconds: seconds < 1 ? 1 : seconds));
      rethrow;
    }
  }

  Future<Map<String, dynamic>> _get(String path, [Map<String, dynamic>? query]) =>
      _guard(() => _client.get<Map<String, dynamic>>(path, queryParameters: query));

  Future<Map<String, dynamic>> _post(String path, [Object? body]) =>
      _guard(() => _client.post<Map<String, dynamic>>(path, data: body));

  Future<Map<String, dynamic>> _put(String path, [Object? body]) =>
      _guard(() => _client.put<Map<String, dynamic>>(path, data: body));

  String _job(int id) => '${ApiConstants.technicianJobs}/$id';

  // ─── Jobs ──────────────────────────────────────────────────────────

  Future<JobPage> listJobs({
    List<JobStatus> status = const [],
    DateTime? from,
    DateTime? to,
    int page = 1,
    int pageSize = 50,
  }) async {
    final r = await _get(ApiConstants.technicianJobs, {
      if (status.isNotEmpty) 'status': [for (final s in status) s.code],
      if (from != null) 'from': from.toUtc().toIso8601String(),
      if (to != null) 'to': to.toUtc().toIso8601String(),
      'page': page,
      'page_size': pageSize,
    });
    return JobPage(
      items: [for (final j in r['items'] as List<dynamic>) TechJob.fromJson(j as Map<String, dynamic>)],
      total: r['total'] as int,
      page: r['page'] as int,
      pageSize: r['page_size'] as int,
    );
  }

  /// Every page, so dashboard totals and robot assignments are not cut at one page of jobs.
  Future<List<TechJob>> allJobs() async {
    final jobs = <int, TechJob>{};
    for (var page = 1;; page++) {
      final r = await listJobs(page: page, pageSize: 200);
      for (final j in r.items) {
        jobs[j.id] = j;
      }
      if (r.items.isEmpty || r.page * r.pageSize >= r.total) return jobs.values.toList();
    }
  }

  Future<TechJobDetail> getJob(int id) async {
    if (id <= 0) throw const NotFoundException('Job not found', 'JOB_NOT_FOUND');
    return TechJobDetail.fromJson(await _get(_job(id)));
  }

  /// The sketch, materials and instructions beside the steps. Read only: unlike the package it logs no download.
  Future<JobReference> reference(int id) async => JobReference.fromJson(await _get('${_job(id)}/reference'));

  /// What the customer sent with the order: their sketch and original photos (read only).
  Future<CustomerOriginal> customerOriginal(int id) async =>
      CustomerOriginal.fromJson(await _get('${_job(id)}/customer-original'));

  /// One page of the customer's sketch as JPEG bytes (the app's own token, so not `Image.network`).
  Future<Uint8List> customerSketchPage(int id, int page) =>
      _bytes('${_job(id)}/customer-original/sketch', {'page': page});

  /// One original photo of the customer, turned and cropped as they set it, as JPEG bytes.
  Future<Uint8List> customerPhoto(int id, int inputId) => _bytes('${_job(id)}/customer-original/photos/$inputId');

  Future<Uint8List> _bytes(String path, [Map<String, dynamic>? query]) => _guard(() async {
        final data = await _client.get<List<int>>(
          path,
          queryParameters: query,
          options: Options(responseType: ResponseType.bytes, receiveTimeout: ApiConstants.receiveTimeout),
        );
        return Uint8List.fromList(data);
      });

  Future<TechJob> _action(int id, String action, [Object? body]) async =>
      TechJob.fromJson(await _post('${_job(id)}/$action', body));

  /// `PUT /technician/jobs/{id}/robot`: picks or changes the robot of a SCHEDULED job, one of the robots the Manager gave me.
  Future<TechJob> chooseRobot(int id, int robotId) async => TechJob.fromJson(await _put('${_job(id)}/robot', {'robot_id': robotId}));

  Future<TechJob> prepare(int id) => _action(id, 'prepare');

  /// `POST /technician/jobs/{id}/calibration` (`CalibrationIn`). A new calibration clears the job's earlier simulation result
  /// (on a PAUSED job it makes it stale), so preflight and simulation have to run again.
  Future<void> calibrate(int id, Map<String, dynamic> body) => _post('${_job(id)}/calibration', body);

  /// 0041: the four corners of the order's sheet measured in the job (P0 top-left, P1 top-right, P2 bottom-left, P3
  /// bottom-right). The backend fits the real sheet to them, calibrates the job on it and saves them as the robot's position
  /// for that sheet (`save_position: true`).
  Future<void> calibrateCorners(int id,
          {required Map<String, bool> checklist,
          required double forceZeroOffset,
          required List<Mm3> corners,
          Map<String, dynamic>? frameTransform}) =>
      _post('${_job(id)}/calibration', {
        'save_position': true,
        'checklist': checklist,
        'force_zero_offset': forceZeroOffset,
        'probe_points': [for (final p in corners) {'x': p.x, 'y': p.y, 'z': p.z}],
        if (frameTransform != null) 'frame_transform': frameTransform,
      });

  /// The job takes the saved position of its paper on its robot (only the checklist and the force zero are the job's own).
  Future<void> calibrateSaved(int id, {required Map<String, bool> checklist, double? forceZeroOffset}) =>
      _post('${_job(id)}/calibration/saved', {'checklist': checklist, if (forceZeroOffset != null) 'force_zero_offset': forceZeroOffset});

  // ─── Saved paper positions (migration 0036) ─────────────────────────

  Future<RobotPapers> paperPositions(int robotId) async =>
      RobotPapers.fromJson(await _get('${ApiConstants.technicianRobots}/$robotId/paper-positions'));

  /// Four corners P0 to P3 (top-left, top-right, bottom-left, bottom-right) of a sheet of [paperSize] (A4 / A5 / A6, 0037). A
  /// new one replaces the one in use for that size.
  Future<void> savePaperPosition(int robotId,
          {required String paperSize, required List<Mm3> points, Map<String, dynamic>? frameTransform, String? note}) =>
      _post('${ApiConstants.technicianRobots}/$robotId/paper-positions', {
        'paper_size': paperSize,
        'probe_points': [for (final p in points) {'x': p.x, 'y': p.y, 'z': p.z}],
        'frame_transform': frameTransform,
        'note': note,
      });

  /// Checks the measured corners without saving (0038): the fitted sheet and each corner's deviation. Null when the server
  /// is older than 0038 (no such route): the dialog then saves the corners as measured, as before.
  Future<SheetCheck?> checkPaperPosition(int robotId, {required String paperSize, required List<Mm3> points}) async {
    try {
      return SheetCheck.fromJson(await _post('${ApiConstants.technicianRobots}/$robotId/paper-positions/check', {
        'paper_size': paperSize,
        'probe_points': [for (final p in points) {'x': p.x, 'y': p.y, 'z': p.z}],
      }));
    } on NotFoundException catch (e) {
      if (e.code == null) return null;                                  // no route: an older server
      rethrow;
    }
  }

  /// `PUT /technician/papers/{id}/writing-area` (0040): the real sheet, its margins and its printed ruling, measured on the
  /// sheet. The whole form is sent; a null field is removed. Stored with source MEASURED.
  Future<void> setWritingArea(int paperId, WritingArea area) => _put('/technician/papers/$paperId/writing-area', area.toJson());

  Future<void> retirePaperPosition(int id, String reason) =>
      _post('/technician/paper-positions/$id/retire', {'reason': reason.trim()});
  Future<TechJob> start(int id) => _action(id, 'start');
  /// Writing done. [waste]: sheets spoiled at the robot; the paper the job took and did not use goes back to the stock.
  Future<TechJob> finish(int id, {int waste = 0}) => _action(id, 'finish', {'waste': waste});

  /// `GET /technician/jobs/{id}/stock` (migration 0033): what the job needs and has taken from the shelf.
  Future<JobStock> stock(int id) async => JobStock.fromJson(await _get('${_job(id)}/stock'));

  /// Takes [paper] sheets (and a new pen with its ink when [newPen]) for the job. [seenIssued] is the paper the screen
  /// showed as taken: someone else taking stock meanwhile (a double click too) answers 409 STOCK_CHANGED.
  Future<JobStock> issueStock(int id, {required int paper, bool newPen = false, required int seenIssued}) async =>
      JobStock.fromJson(await _post('${_job(id)}/stock/issue', {'paper': paper, 'new_pen': newPen, 'seen_issued': seenIssued}));
  Future<TechJob> simulate(int id, {required bool passed, List<String> errors = const [], Map<String, dynamic>? report}) =>
      _action(id, 'simulation', {'passed': passed, 'errors': errors, if (report != null) 'report': report});

  // ─── Package ───────────────────────────────────────────────────────

  /// Downloads the job package and checks its SHA-256 against the backend's hash. The bytes are
  /// parsed only after they have been verified.
  Future<VerifiedPackage> downloadPackage(int id) async {
    final info = JobPackage.fromJson(await _get('${_job(id)}/package'));
    final bytes = await _storageBytes(info.trajectoryUrl);
    final hash = verifyPackageBytes(bytes, info.packageHash);
    return VerifiedPackage(info: info, bytes: bytes, hash: hash, pages: parseTrajectory(bytes, info));
  }

  Future<Uint8List> _storageBytes(String url) async {
    try {
      final r = await _storage.get<List<int>>(
        url,
        options: Options(responseType: ResponseType.bytes, receiveTimeout: ApiConstants.receiveTimeout),
      );
      return Uint8List.fromList(r.data ?? const []);
    } on DioException {
      throw const TechFlowError('td.flow.downloadFailed');
    }
  }

  // ─── Events and incidents ──────────────────────────────────────────

  Future<JobEvent> postEvent(
    int id,
    ClientEvent event, {
    double? progressPct,
    int? strokeIndex,
    Map<String, num>? forceSummary,
    Map<String, dynamic>? payload,
  }) async =>
      JobEvent.fromJson(await _post('${_job(id)}/events', {
        'event_type': event.code,
        if (progressPct != null) 'progress_pct': progressPct,
        if (strokeIndex != null) 'stroke_index': strokeIndex,
        if (forceSummary != null) 'force_summary': forceSummary,
        if (payload != null) 'payload': payload,
      }));

  /// The whole history of a job, latest first (the backend pages it oldest first).
  Future<List<JobEvent>> allEvents(int id) async {
    const pageSize = 500;
    final out = <JobEvent>[];
    for (var page = 1;; page++) {
      final r = await _get('${_job(id)}/events', {'page': page, 'page_size': pageSize});
      final items = r['items'] as List<dynamic>;
      out.addAll([for (final e in items) JobEvent.fromJson(e as Map<String, dynamic>)]);
      if (items.isEmpty || page * pageSize >= (r['total'] as int)) break;
    }
    out.sort((a, b) {
      final at = b.occurredAt.compareTo(a.occurredAt);
      return at != 0 ? at : b.id - a.id;
    });
    return out;
  }

  /// [robotStatusAfter] is `MAINTENANCE` or `BROKEN`.
  Future<void> reportIncident(int id, {required IncidentType type, required String description, String? robotStatusAfter}) =>
      _post('${_job(id)}/incidents', {
        'type': type.code,
        'description': description,
        if (robotStatusAfter != null) 'robot_status_after': robotStatusAfter,
      });

  // ─── Photos ────────────────────────────────────────────────────────

  Future<List<ProductPhoto>> photos(int id) async {
    final r = await _guard(() => _client.get<List<dynamic>>('${_job(id)}/photos'));
    return [for (final p in r) ProductPhoto.fromJson(p as Map<String, dynamic>)];
  }

  Future<PhotoTicket> requestPhotoUpload(int id, {required String mimeType, required int sizeBytes}) async =>
      PhotoTicket.fromJson(await _post('${_job(id)}/photos/upload-url', {'mime_type': mimeType, 'size_bytes': sizeBytes}));

  Future<void> uploadPhotoBinary(
    PhotoTicket ticket,
    Uint8List bytes, {
    required String mimeType,
    void Function(int percent)? onProgress,
  }) async {
    try {
      await _storage.request<void>(
        ticket.uploadUrl,
        data: bytes,
        onSendProgress: onProgress == null || bytes.isEmpty ? null : (sent, total) => onProgress(sent * 100 ~/ total),
        options: Options(
          method: ticket.method,
          contentType: mimeType,
          sendTimeout: ApiConstants.receiveTimeout,
          receiveTimeout: ApiConstants.receiveTimeout,
          headers: {Headers.contentLengthHeader: bytes.length},
        ),
      );
    } on DioException {
      throw const TechFlowError('td.flow.uploadFailed');
    }
  }

  Future<ProductPhoto> registerPhoto(int id, {required String photoKey, required PhotoKind kind}) async =>
      ProductPhoto.fromJson(await _post('${_job(id)}/photos', {'photo_key': photoKey, 'kind': kind.code}));

  Future<ProductPhoto> setPhotoQc(int id, int photoId, QcResult result, {String? note}) async {
    final trimmed = note?.trim() ?? '';
    return ProductPhoto.fromJson(await _guard(() => _client.patch<Map<String, dynamic>>(
          '${_job(id)}/photos/$photoId',
          data: {'qc_result': result.code, 'qc_note': trimmed.isEmpty ? null : trimmed},
        )));
  }

  /// Service G: compares the photo with page [page] (1 to 10) of the approved sketch.
  Future<QualityEvaluation> evaluatePhoto(int id, int photoId, {int page = 1}) async =>
      QualityEvaluation.fromJson(await _post('${_job(id)}/photos/$photoId/evaluate', {'page': page}));

  /// Every Service G result of the job, newest first.
  Future<List<QualityEvaluation>> quality(int id) async {
    final r = await _guard(() => _client.get<List<dynamic>>('${_job(id)}/quality'));
    return [for (final q in r) QualityEvaluation.fromJson(q as Map<String, dynamic>)];
  }

  /// AI check of the photos (suggestions only): on or off, today's count against the cap.
  Future<AiCheckStatus> aiCheckStatus() async =>
      AiCheckStatus.fromJson(await _get('/technician/ai-check/status'));

  /// The AI looks at a product photo of page [page]: photo problems, the label, the text read against the text written.
  Future<AiCheck> aiCheck(int id, int photoId, {int page = 1}) async =>
      AiCheck(QualityEvaluation.fromJson(await _post('${_job(id)}/photos/$photoId/ai-check', {'page': page})));

  /// Every AI check of the job, newest first.
  Future<List<AiCheck>> aiChecks(int id) async {
    final r = await _guard(() => _client.get<List<dynamic>>('${_job(id)}/ai-checks'));
    return [for (final q in r) AiCheck(QualityEvaluation.fromJson(q as Map<String, dynamic>))];
  }

  Future<void> removePhoto(int id, int photoId) => _guard(() => _client.delete<void>('${_job(id)}/photos/$photoId'));
  Future<TechJob> submitPhotos(int id) => _action(id, 'photos/submit');
  Future<TechJob> failQc(int id, String note) => _action(id, 'qc-fail', {'note': note.trim()});
}

/// Returns the lowercase SHA-256 of [bytes], or fails when it differs from [expected].
String verifyPackageBytes(List<int> bytes, String expected) {
  final hash = sha256.convert(bytes).toString();
  if (hash != expected.toLowerCase()) {
    throw const ConflictException('td.flow.hashMismatch', 'JOB_HASH_MISMATCH');
  }
  return hash;
}

/// Parses verified package bytes. Anything off the expected shape is `td.flow.invalidPackage`.
List<TrajectoryPage> parseTrajectory(List<int> bytes, JobPackage info) {
  const invalid = TechFlowError('td.flow.invalidPackage');
  final Object? data;
  try {
    data = jsonDecode(utf8.decode(bytes));
  } on FormatException {
    throw invalid;
  }
  if (data is! Map || data['format'] != info.trajectoryFormat) throw invalid;
  final pages = data['pages'];
  if (pages is! List || pages.isEmpty || pages.length != info.pages) throw invalid;

  double size(Object? v) {
    if (v is! num || !v.isFinite || v <= 0) throw invalid;
    return v.toDouble();
  }

  List<double> point(Object? p) {
    if (p is! List || p.length < 2) throw invalid;
    return [
      for (final (i, n) in p.indexed)
        if (n is num && n.isFinite) n.toDouble() else if (i < 2) throw invalid else double.nan,
    ];
  }

  return [
    for (final p in pages)
      () {
        if (p is! Map || p['paper'] is! Map || p['strokes'] is! List) throw invalid;
        return TrajectoryPage(
          widthMm: size(p['paper']['width_mm']),
          heightMm: size(p['paper']['height_mm']),
          strokes: [
            for (final s in p['strokes'] as List)
              () {
                if (s is! Map || s['points'] is! List) throw invalid;
                return [for (final pt in s['points'] as List) point(pt)];
              }(),
          ],
        );
      }(),
  ];
}
