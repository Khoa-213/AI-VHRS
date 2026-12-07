/// Technician jobs as the backend sends them (`/technician/jobs`, FE `services/technician.ts`).
library;

import 'dart:typed_data';

import 'paper_position.dart';

enum JobStatus {
  scheduled('SCHEDULED'),
  preparing('PREPARING'),
  writing('WRITING'),
  paused('PAUSED'),
  written('WRITTEN'),
  photoUploaded('PHOTO_UPLOADED'),
  done('DONE'),
  failed('FAILED'),
  rewriteRequired('REWRITE_REQUIRED'),
  cancelled('CANCELLED'),

  /// A status newer than this build. Allows nothing, but the job still lists.
  unknown('UNKNOWN');

  final String code;
  const JobStatus(this.code);

  static JobStatus parse(String? code) =>
      values.firstWhere((s) => s.code == code, orElse: () => unknown);
}

const activeJobStatuses = [
  JobStatus.scheduled,
  JobStatus.preparing,
  JobStatus.writing,
  JobStatus.paused,
  JobStatus.written,
];
const previewJobStatuses = [JobStatus.scheduled, JobStatus.preparing, JobStatus.writing, JobStatus.paused];

DateTime? _time(Object? v) => v is String ? DateTime.tryParse(v) : null;
double? _double(Object? v) => v is num ? v.toDouble() : null;

class TechJob {
  final int id;
  final int orderId;
  final String orderCode;
  /// Null until the technician picks one of their robots (job SCHEDULED, migration 0032).
  final int? robotId;
  final String robotCode;
  final int technicianId;
  final String technicianName;
  final JobStatus status;
  final bool isRewrite;
  final DateTime slotStart;
  final DateTime slotEnd;
  final int durationMin;
  final double? progress;
  final DateTime? downloadedAt;
  final DateTime? startedAt;
  final DateTime? finishedAt;
  final bool? simulationPassed;
  final String? packageHash;

  const TechJob({
    required this.id,
    required this.orderId,
    required this.orderCode,
    required this.robotId,
    required this.robotCode,
    required this.technicianId,
    required this.technicianName,
    required this.status,
    required this.isRewrite,
    required this.slotStart,
    required this.slotEnd,
    required this.durationMin,
    this.progress,
    this.downloadedAt,
    this.startedAt,
    this.finishedAt,
    this.simulationPassed,
    this.packageHash,
  });

  factory TechJob.fromJson(Map<String, dynamic> j) => TechJob(
        id: j['id'] as int,
        orderId: j['order_id'] as int,
        orderCode: j['order_code'] as String? ?? '',
        robotId: j['robot_id'] as int?,
        robotCode: j['robot_code'] as String? ?? '',
        technicianId: j['technician_id'] as int,
        technicianName: j['technician_name'] as String? ?? '',
        status: JobStatus.parse(j['status'] as String?),
        isRewrite: j['is_rewrite'] as bool? ?? false,
        slotStart: DateTime.parse(j['slot_start'] as String),
        slotEnd: DateTime.parse(j['slot_end'] as String),
        durationMin: j['estimated_duration_min'] as int,
        progress: _double(j['progress_pct']),
        downloadedAt: _time(j['downloaded_at']),
        startedAt: _time(j['started_at']),
        finishedAt: _time(j['finished_at']),
        simulationPassed: j['simulation_passed'] as bool?,
        packageHash: j['package_hash'] as String?,
      );
}

class Calibration {
  final int id;
  final bool isValid;
  final DateTime createdAt;
  final double? forceZeroOffset;

  const Calibration({required this.id, required this.isValid, required this.createdAt, this.forceZeroOffset});

  factory Calibration.fromJson(Map<String, dynamic> j) => Calibration(
        id: j['id'] as int,
        isValid: j['is_valid'] as bool,
        createdAt: DateTime.parse(j['created_at'] as String),
        forceZeroOffset: _double(j['force_zero_offset']),
      );
}

class Incident {
  final int id;
  final String type;
  final String description;
  final DateTime? resolvedAt;
  final DateTime createdAt;

  const Incident({
    required this.id,
    required this.type,
    required this.description,
    required this.createdAt,
    this.resolvedAt,
  });

  factory Incident.fromJson(Map<String, dynamic> j) => Incident(
        id: j['id'] as int,
        type: j['type'] as String,
        description: j['description'] as String,
        resolvedAt: _time(j['resolved_at']),
        createdAt: DateTime.parse(j['created_at'] as String),
      );
}

/// One printed line of a ruled paper, where the pen tip meets its two ends on the robot (backend 0041, from this job's
/// calibration): `y_mm` from the sheet's top edge, `start` / `end` in the robot base frame (mm).
class RuledLine {
  final int no;
  final double yMm;
  final ({double x, double y, double z}) start;
  final ({double x, double y, double z}) end;
  const RuledLine({required this.no, required this.yMm, required this.start, required this.end});

  static ({double x, double y, double z}) _p(Object? v) {
    final m = v is Map ? v : const {};
    double n(Object? x) => x is num ? x.toDouble() : double.nan;
    return (x: n(m['x']), y: n(m['y']), z: n(m['z']));
  }

  factory RuledLine.fromJson(Map<String, dynamic> j) =>
      RuledLine(no: j['no'] as int? ?? 0, yMm: (j['y_mm'] as num?)?.toDouble() ?? 0, start: _p(j['start']), end: _p(j['end']));
}

class TechJobDetail {
  final TechJob job;
  final String orderType;
  final int quantity;
  final DateTime? eta;
  final String? paper;
  final String? pen;
  final String? ink;
  final String? note;
  final bool canStart;
  final Calibration? calibration;
  final List<Incident> incidents;

  /// The order's paper (`paper_type_id`, `paper_size`) and the position saved for it on this job's robot (migration 0036).
  final int? paperTypeId;
  final String? paperSize;
  final SavedPosition? savedPosition;

  /// The sheet the job calibrates and writes on (backend 0041): `sheet` name, width and height (mm), measured or the size's
  /// standard; and on a ruled paper with a valid calibration, every printed line on the robot.
  final ({String sheet, double widthMm, double heightMm, bool measured})? sheet;
  final List<RuledLine> ruledLines;

  /// Backend 2026-12-06: `{sketch: [sheet names the trajectory is laid out for], paper: the paper's sheet now}` when they
  /// differ (the paper was measured again after the sketch); the job will not calibrate until the sketch is made again.
  final Map<String, dynamic>? sheetMismatch;

  const TechJobDetail({
    required this.job,
    required this.orderType,
    required this.quantity,
    required this.canStart,
    required this.incidents,
    this.eta,
    this.paper,
    this.pen,
    this.ink,
    this.note,
    this.calibration,
    this.paperTypeId,
    this.paperSize,
    this.savedPosition,
    this.sheet,
    this.ruledLines = const [],
    this.sheetMismatch,
  });

  factory TechJobDetail.fromJson(Map<String, dynamic> j) => TechJobDetail(
        job: TechJob.fromJson(j),
        orderType: j['order_type'] as String? ?? '',
        quantity: j['quantity'] as int? ?? 1,
        eta: _time(j['eta']),
        paper: j['paper_name'] as String?,
        pen: j['pen_name'] as String?,
        ink: j['ink_name'] as String?,
        note: j['approach_note'] as String?,
        canStart: j['can_start'] as bool? ?? false,
        calibration: j['calibration'] == null ? null : Calibration.fromJson(j['calibration'] as Map<String, dynamic>),
        incidents: [
          for (final i in (j['incidents'] as List<dynamic>? ?? const [])) Incident.fromJson(i as Map<String, dynamic>),
        ],
        paperTypeId: j['paper_type_id'] as int?,
        paperSize: j['paper_size'] as String?,
        savedPosition: j['saved_position'] == null ? null : SavedPosition.fromJson(j['saved_position'] as Map<String, dynamic>),
        sheet: j['sheet'] is Map
            ? (
                sheet: '${(j['sheet'] as Map)['sheet'] ?? ''}',
                widthMm: ((j['sheet'] as Map)['width_mm'] as num?)?.toDouble() ?? 0,
                heightMm: ((j['sheet'] as Map)['height_mm'] as num?)?.toDouble() ?? 0,
                measured: (j['sheet'] as Map)['measured'] == true,
              )
            : null,
        ruledLines: [
          for (final l in (j['ruled_lines'] as List<dynamic>? ?? const []))
            if (l is Map<String, dynamic>) RuledLine.fromJson(l),
        ],
        sheetMismatch: j['sheet_mismatch'] is Map ? Map<String, dynamic>.from(j['sheet_mismatch'] as Map) : null,
      );

  /// What the technician may do now. [hash] is the SHA-256 of the package this client verified.
  JobPermissions permissions([String? hash]) {
    final s = job.status;
    final verified = hash != null && job.packageHash != null && hash == job.packageHash;
    final calibrated = calibration?.isValid ?? false;
    return JobPermissions(
      download: previewJobStatuses.contains(s),
      // A SCHEDULED job may have no robot yet (0032): the technician picks one of theirs before preparing.
      chooseRobot: s == JobStatus.scheduled,
      prepare: s == JobStatus.scheduled && verified && job.downloadedAt != null && job.robotId != null,
      // PAUSED too: recalibrating a paused job makes its simulation stale (SIMULATION_STALE).
      calibrate: s == JobStatus.preparing || s == JobStatus.paused,
      // PAUSED too: after a recalibration the backend wants a new passed simulation before writing on (SIMULATION_STALE).
      simulate: (s == JobStatus.preparing || s == JobStatus.paused) && verified && calibrated,
      start: s == JobStatus.preparing &&
          verified &&
          job.downloadedAt != null &&
          calibrated &&
          job.simulationPassed == true &&
          canStart,
      finish: s == JobStatus.writing,
      incident: s == JobStatus.preparing || s == JobStatus.writing || s == JobStatus.paused,
      photos: s == JobStatus.written,
    );
  }
}

class JobPermissions {
  final bool download, chooseRobot, prepare, calibrate, simulate, start, finish, incident, photos;
  const JobPermissions({
    required this.download,
    required this.chooseRobot,
    required this.prepare,
    required this.calibrate,
    required this.simulate,
    required this.start,
    required this.finish,
    required this.incident,
    required this.photos,
  });
}

class JobPage {
  final List<TechJob> items;
  final int total, page, pageSize;
  const JobPage({required this.items, required this.total, required this.page, required this.pageSize});
}

// ─── Package ─────────────────────────────────────────────────────────

class PackagePaper {
  final String name, size;
  final int gsm;
  const PackagePaper({required this.name, required this.size, required this.gsm});

  factory PackagePaper.fromJson(Map<String, dynamic> j) =>
      PackagePaper(name: j['name'] as String, size: j['size'] as String, gsm: j['gsm'] as int);
}

class PackagePen {
  final String name;
  final double fTargetN, fMinN, fMaxN, fHardN, vMaxMmS;
  const PackagePen({
    required this.name,
    required this.fTargetN,
    required this.fMinN,
    required this.fMaxN,
    required this.fHardN,
    required this.vMaxMmS,
  });

  factory PackagePen.fromJson(Map<String, dynamic> j) => PackagePen(
        name: j['name'] as String,
        fTargetN: (j['f_target_n'] as num).toDouble(),
        fMinN: (j['f_min_n'] as num).toDouble(),
        fMaxN: (j['f_max_n'] as num).toDouble(),
        fHardN: (j['f_hard_n'] as num).toDouble(),
        vMaxMmS: (j['v_max_mm_s'] as num).toDouble(),
      );
}

class JobPackage {
  final int jobId;
  final String orderCode, packageHash, trajectoryUrl, trajectoryFormat;
  final int trajectoryUrlExpiresIn, pages;
  final PackagePaper? paper;
  final PackagePen? pen;
  final String? previewUrl;

  /// U1: the package is a signed production snapshot (materials locked). False for an older job with only the hash.
  final bool signed;

  /// U1: catalog changes made after the materials were locked (backend sentences, Vietnamese). The job keeps the locked values.
  final List<String> materialDrift;

  const JobPackage({
    required this.jobId,
    required this.orderCode,
    required this.packageHash,
    required this.trajectoryUrl,
    required this.trajectoryFormat,
    required this.trajectoryUrlExpiresIn,
    required this.pages,
    this.paper,
    this.pen,
    this.previewUrl,
    this.signed = false,
    this.materialDrift = const [],
  });

  factory JobPackage.fromJson(Map<String, dynamic> j) => JobPackage(
        jobId: j['job_id'] as int,
        orderCode: j['order_code'] as String,
        packageHash: j['package_hash'] as String,
        trajectoryUrl: j['trajectory_url'] as String,
        trajectoryFormat: j['trajectory_format'] as String,
        trajectoryUrlExpiresIn: j['trajectory_url_expires_in'] as int,
        pages: j['pages'] as int,
        paper: j['paper'] == null ? null : PackagePaper.fromJson(j['paper'] as Map<String, dynamic>),
        pen: j['pen'] == null ? null : PackagePen.fromJson(j['pen'] as Map<String, dynamic>),
        previewUrl: j['preview_url'] as String?,
        signed: j['snapshot'] is Map,
        materialDrift: [for (final d in (j['material_drift'] as List<dynamic>? ?? const [])) '$d'],
      );
}

class TrajectoryPage {
  final double widthMm, heightMm;

  /// Each stroke is a list of points; a point has at least x and y.
  final List<List<List<double>>> strokes;
  const TrajectoryPage({required this.widthMm, required this.heightMm, required this.strokes});
}

class VerifiedPackage {
  final JobPackage info;
  final Uint8List bytes;
  final List<TrajectoryPage> pages;
  final String hash;
  const VerifiedPackage({required this.info, required this.bytes, required this.pages, required this.hash});
}

// ─── Events ──────────────────────────────────────────────────────────

enum ClientEvent {
  progress('PROGRESS'),
  pause('PAUSE'),
  resume('RESUME'),
  estop('ESTOP'),
  overForce('OVER_FORCE'),
  strokeLost('STROKE_LOST'),
  sensorLost('SENSOR_LOST'),
  forceSummary('FORCE_SUMMARY');

  final String code;
  const ClientEvent(this.code);

  /// Which job status accepts this event.
  bool allowedIn(JobStatus s) => switch (this) {
        progress || pause => s == JobStatus.writing,
        resume => s == JobStatus.paused,
        forceSummary => s == JobStatus.writing || s == JobStatus.paused || s == JobStatus.written,
        _ => s == JobStatus.writing || s == JobStatus.paused,
      };
}

/// True when the job was calibrated again after its last recorded simulation ([events] latest first). The backend then
/// refuses RUN and RESUME on a PAUSED job (`SIMULATION_STALE`) until a new passed simulation is recorded.
bool simulationStale(List<JobEvent> events) {
  for (final e in events) {
    if (e.eventType == 'SIMULATED') return false;
    if (e.eventType == 'CALIBRATED') return true;
  }
  return false;
}

class JobEvent {
  final int id;
  final String eventType;
  final DateTime occurredAt;
  final int? strokeIndex;
  final Map<String, dynamic>? forceSummary;
  final Map<String, dynamic>? payload;

  const JobEvent({
    required this.id,
    required this.eventType,
    required this.occurredAt,
    this.strokeIndex,
    this.forceSummary,
    this.payload,
  });

  factory JobEvent.fromJson(Map<String, dynamic> j) => JobEvent(
        id: j['id'] as int,
        eventType: j['event_type'] as String,
        occurredAt: DateTime.parse(j['occurred_at'] as String),
        strokeIndex: j['stroke_index'] as int?,
        forceSummary: j['force_summary'] as Map<String, dynamic>?,
        payload: j['payload'] as Map<String, dynamic>?,
      );
}

enum IncidentType {
  robot('ROBOT'),
  material('MATERIAL'),
  forceModule('FORCE_MODULE'),
  other('OTHER');

  final String code;
  const IncidentType(this.code);
}

// ─── Photos ──────────────────────────────────────────────────────────

enum PhotoKind {
  overall('OVERALL'),
  closeUp('CLOSE_UP'),
  other('OTHER');

  final String code;
  const PhotoKind(this.code);

  static PhotoKind parse(String? code) => values.firstWhere((k) => k.code == code, orElse: () => other);
}

enum QcResult {
  pass('PASS'),
  fail('FAIL');

  final String code;
  const QcResult(this.code);

  static QcResult? parse(String? code) {
    for (final r in values) {
      if (r.code == code) return r;
    }
    return null;
  }
}

class ProductPhoto {
  final int id;
  final PhotoKind kind;
  final QcResult? qcResult;
  final String? qcNote;
  final String? url;
  final int urlExpiresIn;
  final DateTime createdAt;

  const ProductPhoto({
    required this.id,
    required this.kind,
    required this.urlExpiresIn,
    required this.createdAt,
    this.qcResult,
    this.qcNote,
    this.url,
  });

  factory ProductPhoto.fromJson(Map<String, dynamic> j) => ProductPhoto(
        id: j['id'] as int,
        kind: PhotoKind.parse(j['kind'] as String?),
        qcResult: QcResult.parse(j['qc_result'] as String?),
        qcNote: j['qc_note'] as String?,
        url: j['url'] as String?,
        urlExpiresIn: j['url_expires_in'] as int? ?? 0,
        createdAt: DateTime.parse(j['created_at'] as String),
      );
}

class PhotoTicket {
  final String photoKey, uploadUrl, method;
  final int expiresIn;
  const PhotoTicket({required this.photoKey, required this.uploadUrl, required this.method, required this.expiresIn});

  factory PhotoTicket.fromJson(Map<String, dynamic> j) => PhotoTicket(
        photoKey: j['photo_key'] as String,
        uploadUrl: j['upload_url'] as String,
        method: j['method'] as String? ?? 'PUT',
        expiresIn: j['expires_in'] as int? ?? 0,
      );
}

/// 2 to 10 photos, an overall and a close-up among them, all passed.
bool photosReady(List<ProductPhoto> photos) =>
    photos.length >= 2 &&
    photos.length <= 10 &&
    photos.any((p) => p.kind == PhotoKind.overall) &&
    photos.any((p) => p.kind == PhotoKind.closeUp) &&
    photos.every((p) => p.qcResult == QcResult.pass);

// ─── Quality evaluation (Service G) ──────────────────────────────────

/// One Service G result (`QualityOut`): a product photo compared with a page of the approved sketch. [verdict] is PASS,
/// NEEDS_REVIEW or FAIL as the backend decided with thresholds it marks unvalidated; the app shows it and never derives its
/// own. [advisory] is Vietnamese text from the backend. It does not change the photo's QC result.
class QualityEvaluation {
  final int id;
  final int photoId;
  final int jobId;
  final int page;
  final String method;
  final String verdict;
  final Map<String, dynamic> metrics;
  final String? overlayUrl;
  final DateTime createdAt;
  final String advisory;

  const QualityEvaluation({
    required this.id,
    required this.photoId,
    required this.jobId,
    required this.page,
    required this.method,
    required this.verdict,
    required this.metrics,
    required this.createdAt,
    required this.advisory,
    this.overlayUrl,
  });

  factory QualityEvaluation.fromJson(Map<String, dynamic> j) => QualityEvaluation(
        id: j['id'] as int,
        photoId: j['photo_id'] as int,
        jobId: j['job_id'] as int,
        page: j['page'] as int? ?? 1,
        method: j['method'] as String? ?? '',
        verdict: j['verdict'] as String? ?? '',
        metrics: j['metrics'] as Map<String, dynamic>? ?? const {},
        overlayUrl: j['overlay_url'] as String?,
        createdAt: DateTime.parse(j['created_at'] as String),
        advisory: j['advisory'] as String? ?? '',
      );

  /// Measurements shown, in this order, when the backend sent them as numbers: (key, unit).
  static const shownMetrics = [
    ('coverage_pct', '%'),
    ('extra_ink_pct', '%'),
    ('chamfer_mm', 'mm'),
    ('hd95_mm', 'mm'),
    ('hausdorff_mm', 'mm'),
    ('tol_mm', 'mm'),
  ];

  List<(String, num, String)> get numbers => [
        for (final (k, unit) in shownMetrics)
          if (metrics[k] case final num v) (k, v, unit),
      ];

  List<String> get warnings => [for (final w in (metrics['warnings'] as List<dynamic>? ?? const [])) if (w is String) w];
}

// ─── Reference beside the steps ──────────────────────────────────────

/// One material of the job as `GET /technician/jobs/{id}/reference` gives it: what this job uses up ([need], what finishing
/// deducts) against the catalog stock now.
class RefMaterial {
  final String name;
  final String spec;
  final String? hex;
  final int need, stock;
  const RefMaterial({required this.name, this.spec = '', this.hex, required this.need, required this.stock});

  bool get short => stock < need;
}

/// The approved sketch, the materials and the instructions kept beside the job steps (read only, no DOWNLOADED event).
class JobReference {
  final int pages;
  final bool pagesAssumed;
  final String? previewUrl;
  final int? sketchVersion;
  final RefMaterial? paper, pen, ink;
  final String? approachNote;
  const JobReference({
    this.pages = 1,
    this.pagesAssumed = true,
    this.previewUrl,
    this.sketchVersion,
    this.paper,
    this.pen,
    this.ink,
    this.approachNote,
  });

  factory JobReference.fromJson(Map<String, dynamic> j) {
    int n(Object? v) => (v as num?)?.toInt() ?? 0;
    String spec(List<Object?> parts) => parts.where((p) => p != null && '$p'.isNotEmpty).join(' · ');
    final paper = j['paper'] as Map<String, dynamic>?;
    final pen = j['pen'] as Map<String, dynamic>?;
    final ink = j['ink'] as Map<String, dynamic>?;
    return JobReference(
      pages: n(j['pages']).clamp(1, 999),
      pagesAssumed: j['pages_assumed'] as bool? ?? true,
      previewUrl: j['preview_url'] as String?,
      sketchVersion: (j['sketch_version'] as num?)?.toInt(),
      paper: paper == null
          ? null
          : RefMaterial(
              name: paper['name'] as String,
              spec: spec([paper['size'], paper['gsm'] == null ? null : '${paper['gsm']} gsm', paper['surface']]),
              need: n(paper['need']),
              stock: n(paper['stock']),
            ),
      pen: pen == null
          ? null
          : RefMaterial(
              name: pen['name'] as String,
              spec: spec([pen['category'], pen['stroke_width_mm'] == null ? null : '${pen['stroke_width_mm']} mm']),
              need: n(pen['need']),
              stock: n(pen['stock']),
            ),
      ink: ink == null
          ? null
          : RefMaterial(name: ink['name'] as String, spec: ink['hex'] as String? ?? '', hex: ink['hex'] as String?,
              need: n(ink['need']), stock: n(ink['stock'])),
      approachNote: j['approach_note'] as String?,
    );
  }
}

/// One material of a job's stock sheet (`GET /technician/jobs/{id}/stock`, migration 0033).
class StockLine {
  final String kind; // PAPER | PEN | INK
  final int itemId;
  final String name, spec, unit;
  final String? hex;
  final int need, issued, stock;
  const StockLine({
    required this.kind,
    required this.itemId,
    required this.name,
    this.spec = '',
    required this.unit,
    this.hex,
    required this.need,
    required this.issued,
    required this.stock,
  });

  factory StockLine.fromJson(Map<String, dynamic> j) => StockLine(
        kind: j['item_kind'] as String,
        itemId: (j['item_id'] as num).toInt(),
        name: j['name'] as String? ?? '',
        spec: j['spec'] as String? ?? '',
        unit: j['unit'] as String? ?? '',
        hex: j['hex_code'] as String?,
        need: (j['need'] as num?)?.toInt() ?? 0,
        issued: (j['issued'] as num?)?.toInt() ?? 0,
        stock: (j['stock'] as num?)?.toInt() ?? 0,
      );
}

/// What a job has taken from the shelf. Prepare opens once [issued] (the paper it needs is taken).
class JobStock {
  final int pages;
  final bool pagesAssumed, issued, canIssue;
  final List<StockLine> lines;
  const JobStock({this.pages = 1, this.pagesAssumed = true, required this.issued, required this.canIssue, this.lines = const []});

  StockLine? line(String kind) {
    for (final l in lines) {
      if (l.kind == kind) return l;
    }
    return null;
  }

  StockLine? get paper => line('PAPER');

  factory JobStock.fromJson(Map<String, dynamic> j) => JobStock(
        pages: (j['pages'] as num?)?.toInt() ?? 1,
        pagesAssumed: j['pages_assumed'] as bool? ?? true,
        issued: j['issued'] as bool? ?? false,
        canIssue: j['can_issue'] as bool? ?? false,
        lines: [for (final l in j['lines'] as List<dynamic>? ?? const []) StockLine.fromJson(l as Map<String, dynamic>)],
      );
}

// ─── What the customer sent ──────────────────────────────────────────

/// One original the customer uploaded with the order. A photo is fetched as bytes from the job
/// (`.../customer-original/photos/{inputId}`), turned and cropped as the customer set it; a PDF only
/// has a signed link ([fileUrl], 10 minutes).
class CustomerPhoto {
  final int inputId;
  final bool isPdf;
  final String? fileUrl;
  const CustomerPhoto({required this.inputId, this.isPdf = false, this.fileUrl});

  factory CustomerPhoto.fromJson(Map<String, dynamic> j) => CustomerPhoto(
        inputId: (j['input_id'] as num).toInt(),
        isPdf: j['is_pdf'] as bool? ?? false,
        fileUrl: j['file_url'] as String?,
      );
}

/// `GET /technician/jobs/{id}/customer-original`: the sketch the customer sent with the order (drawn
/// in the order's paper, pen and ink; [sketchPages] is 0 when it was sent without one) and their
/// original photos. Read only.
class CustomerOriginal {
  final int sketchPages;
  final List<CustomerPhoto> photos;
  const CustomerOriginal({this.sketchPages = 0, this.photos = const []});

  bool get isEmpty => sketchPages == 0 && photos.isEmpty;

  factory CustomerOriginal.fromJson(Map<String, dynamic> j) {
    final sketch = j['sketch'] as Map<String, dynamic>?;
    return CustomerOriginal(
      sketchPages: (sketch?['pages'] as num?)?.toInt() ?? 0,
      photos: [for (final p in (j['photos'] as List? ?? const [])) CustomerPhoto.fromJson(p as Map<String, dynamic>)],
    );
  }
}

// ─── AI check of a product photo (suggestions only) ──────────────────

/// One difference between the text the robot was to write and what the AI read: MISSING, EXTRA, CHANGED or DIACRITIC.
class AiTextDiff {
  final String kind;
  final int atWord;
  final String? expected, read;
  const AiTextDiff({required this.kind, required this.atWord, this.expected, this.read});

  factory AiTextDiff.fromJson(Map<String, dynamic> j) => AiTextDiff(
        kind: j['kind'] as String? ?? '',
        atWord: (j['at_word'] as num?)?.toInt() ?? 0,
        expected: j['expected'] as String?,
        read: j['read'] as String?,
      );
}

/// `POST/GET .../ai-check(s)`: a [QualityEvaluation] whose metrics hold the AI's look at the photo. [finding] is the AI's
/// own word (NOTHING_FOUND, LOOK_CLOSER, NOT_CHECKED); it never fails a sheet.
class AiCheck {
  final QualityEvaluation row;
  const AiCheck(this.row);

  Map<String, dynamic> get _m => row.metrics;
  String get finding => _m['finding'] as String? ?? '';
  String get status => _m['status'] as String? ?? '';
  List<String> get issueTexts => [for (final x in (_m['issue_texts'] as List? ?? const [])) '$x'];
  String? get view => _m['view'] as String?;
  String? get label => _m['label'] as String?;
  bool? get labelMatches => _m['label_matches'] as bool?;
  String? get expectedSource => _m['expected_source'] as String?;
  String? get provider => _m['provider'] as String?;
  Map<String, dynamic>? get _text => _m['text'] as Map<String, dynamic>?;
  bool get textCompared => _text != null;
  int get wordsUnread => (_text?['words_unread'] as num?)?.toInt() ?? 0;
  List<AiTextDiff> get differences =>
      [for (final d in (_text?['differences'] as List? ?? const [])) AiTextDiff.fromJson(d as Map<String, dynamic>)];
}

/// `GET /technician/ai-check/status`.
class AiCheckStatus {
  final bool enabled, available;
  final int dailyCap, usedToday;
  const AiCheckStatus({this.enabled = false, this.available = false, this.dailyCap = 0, this.usedToday = 0});

  factory AiCheckStatus.fromJson(Map<String, dynamic> j) => AiCheckStatus(
        enabled: j['enabled'] as bool? ?? false,
        available: j['available'] as bool? ?? false,
        dailyCap: (j['daily_cap'] as num?)?.toInt() ?? 0,
        usedToday: (j['used_today'] as num?)?.toInt() ?? 0,
      );
}
