import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/network/network_exceptions.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/providers.dart';
import '../../data/tech_api.dart';
import '../../domain/job.dart';
import '../../i18n/tech_strings.dart';
import '../widgets/job_flow.dart';
import '../widgets/job_widgets.dart';
import '../widgets/job_workspace.dart';
import '../widgets/tech_shell.dart';
import '../widgets/tech_ui.dart';
import '../widgets/zoomable.dart';

/// Checks a chosen photo before it is sent: JPG or PNG by content, long side at least 1280 px.
/// Answers its MIME type.
Future<String> validateProductPhoto(Uint8List bytes) async {
  final isJpeg = bytes.length > 3 && bytes[0] == 0xFF && bytes[1] == 0xD8 && bytes[2] == 0xFF;
  final isPng = bytes.length > 4 && bytes[0] == 0x89 && bytes[1] == 0x50 && bytes[2] == 0x4E && bytes[3] == 0x47;
  if (!isJpeg && !isPng) throw const TechFlowError('td.flow.invalidPhoto');
  final int width, height;
  try {
    final codec = await ui.instantiateImageCodec(bytes);
    final frame = await codec.getNextFrame();
    width = frame.image.width;
    height = frame.image.height;
    frame.image.dispose();
    codec.dispose();
  } catch (_) {
    throw const TechFlowError('td.flow.invalidPhoto');
  }
  if ((width > height ? width : height) < 1280) throw const TechFlowError('td.flow.photoTooSmall');
  return isJpeg ? 'image/jpeg' : 'image/png';
}

/// QC of a written job (owner 2026-12-24): one photo of the product beside what the customer sent, and two answers.
/// Passed sends the photo to the customer; not passed sends the job back to be written again.
class JobPhotosScreen extends ConsumerStatefulWidget {
  final int jobId;
  const JobPhotosScreen({super.key, required this.jobId});

  @override
  ConsumerState<JobPhotosScreen> createState() => _JobPhotosScreenState();
}

class _JobPhotosScreenState extends ConsumerState<JobPhotosScreen> with JobRunner {
  @override
  int get runnerJobId => widget.jobId;

  int? _progress;

  /// An uploaded photo whose registration failed: retried without uploading it again.
  String? _pending;

  bool get _desktop => !kIsWeb && (Platform.isWindows || Platform.isMacOS || Platform.isLinux);

  Future<void> _upload(Uint8List bytes) async {
    final api = ref.read(techApiProvider);
    final mime = await validateProductPhoto(bytes);
    setState(() => _progress = 0);
    try {
      final ticket = await api.requestPhotoUpload(widget.jobId, mimeType: mime, sizeBytes: bytes.length);
      await api.uploadPhotoBinary(ticket, bytes, mimeType: mime, onProgress: (p) {
        if (mounted) setState(() => _progress = p);
      });
      if (mounted) setState(() => _pending = ticket.photoKey);
      await _register(ticket.photoKey);
    } finally {
      if (mounted) setState(() => _progress = null);
    }
  }

  /// The new photo takes the place of the one before: that one goes only once the new one is saved.
  Future<void> _register(String key) async {
    final api = ref.read(techApiProvider);
    final before = ref.read(jobPhotosProvider(widget.jobId)).valueOrNull ?? const <ProductPhoto>[];
    final photo = await api.registerPhoto(widget.jobId, photoKey: key, kind: PhotoKind.overall);
    if (mounted) setState(() => _pending = null);
    for (final p in before) {
      if (p.id != photo.id) await api.removePhoto(widget.jobId, p.id);
    }
  }

  Future<void> _pick([ImageSource source = ImageSource.gallery]) async {
    final file = _desktop
        ? await openFile(acceptedTypeGroups: const [
            XTypeGroup(label: 'JPG, PNG', extensions: ['jpg', 'jpeg', 'png'], uniformTypeIdentifiers: ['public.jpeg', 'public.png']),
          ])
        : await ImagePicker().pickImage(source: source);
    if (file == null) return;
    final bytes = await file.readAsBytes();
    await run(() => _upload(bytes));
  }

  Future<void> _pass(List<ProductPhoto> photos, int copies, String order) async {
    final t = ref.read(tProvider);
    final ok = await showConfirm(
      context,
      title: t('dk.qc.passTitle'),
      // The photo shows one copy: the technician confirms having looked at all of them (owner 2026-12-22).
      body: copies > 1 ? t('dk.qc.passBodyN', {'n': copies}) : t('dk.qc.passBody'),
      confirm: t('dk.qc.passDo'),
      cancel: t('dk.confirm.cancel'),
    );
    if (!ok || !mounted) return;
    final api = ref.read(techApiProvider);
    final sent = await run(() async {
      for (final p in photos) {
        if (p.qcResult != QcResult.pass) await api.setPhotoQc(widget.jobId, p.id, QcResult.pass);
      }
      await api.submitPhotos(widget.jobId, copiesChecked: copies > 1 ? copies : null);
    });
    if (!sent || !mounted) return;
    final leave = await showDialog<bool>(context: context, builder: (_) => _SentDialog(order: order));
    if (leave == true && mounted) context.go('/tech/qc');
  }

  Future<void> _fail(int copies) async {
    final r = await showDialog<({String reason, int? copies})>(context: context, builder: (_) => _FailDialog(copies: copies));
    if (r == null || !mounted) return;
    await run(() => ref.read(techApiProvider).failQc(widget.jobId, r.reason, copiesFailed: r.copies));
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final id = widget.jobId;
    final q = ref.watch(techJobProvider(id));
    final d = q.valueOrNull;
    final photosQ = ref.watch(jobPhotosProvider(id));
    final photos = photosQ.valueOrNull ?? const <ProductPhoto>[];
    final j = d?.job;
    final editable = j?.status == JobStatus.written;
    final blocked = flowBusy || q.hasError || q.isLoading || photosQ.hasError || !photosQ.hasValue || photosQ.isLoading;
    final copies = d?.quantity ?? 1;
    final height = isCompact(context) ? 280.0 : 420.0;

    final pick = blocked || _pending != null ? null : _pick;
    final pickers = Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        if (_desktop)
          TechButton(t(photos.isEmpty ? 'dk.photo.pickFile' : 'dk.qc.replace'),
              small: true, style: photos.isEmpty ? CustomButtonStyle.primary : CustomButtonStyle.outline, onPressed: pick)
        else ...[
          TechButton(t(photos.isEmpty ? 'dk.photo.camera' : 'dk.qc.retake'),
              small: true,
              style: photos.isEmpty ? CustomButtonStyle.primary : CustomButtonStyle.outline,
              onPressed: pick == null ? null : () => pick(ImageSource.camera)),
          TechButton(t('dk.photo.gallery'), small: true, style: CustomButtonStyle.outline, onPressed: pick),
        ],
      ],
    );

    final product = TechCard(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('dk.qc.product')),
          if (photos.isEmpty)
            Container(
              height: height,
              padding: const EdgeInsets.all(20),
              alignment: Alignment.center,
              decoration: BoxDecoration(color: AppColors.surfaceVariant, borderRadius: BorderRadius.circular(TechRadius.inner)),
              child: photosQ.hasValue
                  ? Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        if (editable) ...[pickers, const SizedBox(height: 12)],
                        Text(t(editable ? 'dk.photo.rules' : 'dk.qc.noPhoto'),
                            textAlign: TextAlign.center, style: const TextStyle(fontSize: 13, color: AppColors.secondaryLight)),
                      ],
                    )
                  : null,
            )
          else
            // One photo; a job from before 2026-12-24 may still hold several, and all of them go to the customer.
            for (final (i, p) in photos.indexed) ...[
              if (i > 0) const SizedBox(height: 12),
              _Photo(key: ValueKey(p.id), jobId: id, photo: p, height: height, prepare: editable, onReload: () => ref.invalidate(jobPhotosProvider(id))),
            ],
          if (_progress != null) ...[
            const SizedBox(height: 12),
            Meter(_progress! / 100, semanticLabel: t('td.flow.uploadProgress')),
          ],
          if (_pending case final key? when !flowBusy) ...[
            const SizedBox(height: 12),
            Text(t('td.flow.registrationPending'), style: const TextStyle(fontSize: 13, color: AppColors.warning, height: 1.4)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, runSpacing: 8, children: [
              TechButton(t('td.flow.retryRegister'), small: true, onPressed: () => run(() => _register(key))),
              TechButton(t('td.flow.discardUpload'),
                  small: true, style: CustomButtonStyle.outline, onPressed: () => setState(() => _pending = null)),
            ]),
          ],
          if (editable && photos.isNotEmpty) ...[const SizedBox(height: 12), pickers],
        ],
      ),
    );

    final decide = LayoutBuilder(builder: (context, c) {
      final wide = c.maxWidth >= 560;
      final fail = TechButton(t('dk.qc.fail'), expand: !wide, style: CustomButtonStyle.outline, onPressed: blocked ? null : () => _fail(copies));
      final pass = TechButton(t('dk.qc.pass'), expand: !wide, onPressed: blocked || _pending != null || photos.isEmpty ? null : () => _pass(photos, copies, j!.orderCode.isEmpty ? '${j.orderId}' : j.orderCode));
      final need = photosQ.hasValue && photos.isEmpty
          ? Text(t('dk.qc.need'), style: const TextStyle(fontSize: 14, color: AppColors.textSecondary, height: 1.4))
          : null;
      if (!wide) {
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (need != null) ...[need, const SizedBox(height: 12)],
          pass,
          const SizedBox(height: 8),
          fail,
        ]);
      }
      return Row(children: [Expanded(child: need ?? const SizedBox()), fail, const SizedBox(width: 12), pass]);
    });

    return TechPage(
      footer: d != null && editable ? decide : null,
      title: d == null ? t('td.flow.photos') : '${t('td.flow.photos')} · ${j!.orderCode.isEmpty ? j.orderId : j.orderCode}',
      actions: [
        TechButton(t('td.api.back'), small: true, style: CustomButtonStyle.outline, icon: Icons.arrow_back_rounded, onPressed: () => context.go('/tech/qc')),
        TechButton(t('td.api.reload'), small: true, style: CustomButtonStyle.outline, onPressed: () => reloadTechData(ref)),
      ],
      body: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          JobFeedback(loading: !q.hasValue && q.isLoading, error: q.hasError ? q.error : null, retry: () => reloadTechData(ref)),
          if (d != null) ...[
            JobFeedback(loading: !photosQ.hasValue && photosQ.isLoading, error: photosQ.hasError ? photosQ.error : null, retry: () => ref.invalidate(jobPhotosProvider(id))),
            FlowMessages(busy: flowBusy, error: flowError),
            if (j?.status == JobStatus.photoUploaded) ...[
              TechCard(
                color: AppColors.success.withValues(alpha: 0.10),
                padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
                child: Row(children: [
                  const Icon(Icons.check_circle_rounded, size: 24, color: AppColors.success),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text(t('td.flow.photosSubmitted'),
                        style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600, color: AppColors.success, height: 1.35)),
                  ),
                ]),
              ),
              const SizedBox(height: 16),
            ],
            LayoutBuilder(builder: (context, c) {
              final wide = c.maxWidth >= 900;
              final original = CustomerOriginalCard(
                jobId: id,
                hintKey: null,
                compareHeight: height,
                products: [
                  for (final p in photos)
                    if (p.url case final url?)
                      (
                        t('dk.qc.product'),
                        (h) => Zoomable(
                              label: t('dk.ref.zoom'),
                              close: t('dk.ref.close'),
                              height: h,
                              child: (fit) => Image.network(url,
                                  key: ValueKey(url),
                                  fit: fit,
                                  semanticLabel: t('dk.qc.product'),
                                  errorBuilder: (_, _, _) => const Center(child: Icon(Icons.broken_image_outlined, color: AppColors.textSecondary))),
                            ),
                      ),
                ],
                sketchButton: _SketchButton(jobId: id, width: wide ? (c.maxWidth - 16) / 2 : null),
              );
              if (!wide) {
                return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [product, const SizedBox(height: 16), original]);
              }
              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [Expanded(child: product), const SizedBox(width: 16), Expanded(child: original)],
              );
            }),
          ],
        ],
      ),
    );
  }
}

/// The whole photo, never cropped: a stroke at the edge of the sheet counts too. A click opens it with pan and zoom.
/// The other view lays its ink on what the customer sent (FR-49, owner 2026-12-24), to see whether the letters came through
/// as they were: a help for the eye, it never holds back the answer. An order without an original picture has no such view.
class _Photo extends ConsumerStatefulWidget {
  final int jobId;
  final ProductPhoto photo;
  final double height;

  /// Have the overlay made at once, so it is there when the technician asks for it.
  final bool prepare;
  final VoidCallback onReload;
  const _Photo({super.key, required this.jobId, required this.photo, required this.height, required this.prepare, required this.onReload});

  @override
  ConsumerState<_Photo> createState() => _PhotoState();
}

class _PhotoState extends ConsumerState<_Photo> {
  bool _overlay = false;
  int _page = 1;

  /// The photo or the sheet itself is the reason: asking again would answer the same.
  static const _final = {'WRITING_NOT_MATCHED', 'ORIGINAL_NOT_MATCHED', 'NO_ORIGINAL_IMAGE', 'PHOTO_UNREADABLE', 'SKETCH_EMPTY', 'NO_APPROVED_SKETCH'};

  Widget _note(String text, {VoidCallback? retry, bool busy = false}) => Container(
        height: widget.height,
        padding: const EdgeInsets.all(20),
        alignment: Alignment.center,
        decoration: BoxDecoration(color: AppColors.surfaceVariant, borderRadius: BorderRadius.circular(TechRadius.inner)),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (busy) ...[
                const SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2)),
                const SizedBox(height: 12),
              ],
              Text(text, textAlign: TextAlign.center, style: const TextStyle(fontSize: 14, color: AppColors.secondaryLight, height: 1.4)),
              if (retry != null) ...[
                const SizedBox(height: 12),
                TechButton(ref.read(tProvider)('td.api.reload'), small: true, style: CustomButtonStyle.outline, onPressed: retry),
              ],
            ],
          ),
        ),
      );

  Widget _picture(String url, String label, VoidCallback reload) {
    final t = ref.read(tProvider);
    return Zoomable(
      label: t('dk.ref.zoom'),
      close: t('dk.ref.close'),
      height: widget.height,
      color: AppColors.surfaceVariant,
      border: false,
      child: (fit) => Image.network(url,
          key: ValueKey(url), fit: fit, semanticLabel: label, errorBuilder: (_, _, _) => _note(t('td.flow.photoLinkExpired'), retry: reload)),
    );
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final sketch = ref.watch(jobReferenceProvider(widget.jobId)).valueOrNull;
    final pages = sketch == null || sketch.pagesAssumed ? 1 : sketch.pages;
    final overlay = photoOverlayProvider((job: widget.jobId, photo: widget.photo.id, page: _page));
    final sent = ref.watch(jobCustomerOriginalProvider(widget.jobId)).valueOrNull;
    final comparable = sent != null && sent.hasImage;
    final q = comparable && (widget.prepare || _overlay) ? ref.watch(overlay) : null;
    void again() => ref.invalidate(overlay);

    final Widget view;
    if (!_overlay) {
      final url = widget.photo.url;
      view = url == null
          ? _note(t('td.flow.photoLinkExpired'), retry: widget.onReload)
          : _picture(url, t('dk.qc.product'), widget.onReload);
    } else if (q == null || q.isLoading) {
      view = _note(t('dk.qc.overlayBusy'), busy: true);
    } else if (q.hasError) {
      final e = q.error;
      view = _note(techErrorText(t, e), retry: e is NetworkException && _final.contains(e.code) ? null : again);
    } else {
      view = _picture(q.requireValue.url, t('dk.qc.viewOverlay'), again);
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (comparable) ...[Wrap(
          spacing: 12,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            SegmentedButton<bool>(
              segments: [
                ButtonSegment(value: false, label: Text(t('dk.qc.viewPhoto'))),
                ButtonSegment(value: true, label: Text(t('dk.qc.viewOverlay'))),
              ],
              selected: {_overlay},
              showSelectedIcon: false,
              onSelectionChanged: (v) => setState(() => _overlay = v.first),
            ),
            if (pages > 1)
              SizedBox(
                width: 150,
                child: FlowSelect<int>(
                  label: t('dk.qc.overlayPage'),
                  value: _page,
                  options: {for (var i = 1; i <= pages; i++) i: '$i / $pages'},
                  onChanged: (v) => setState(() => _page = v),
                ),
              ),
          ],
        ),
        const SizedBox(height: 12)],
        view,
        if (q?.valueOrNull case final o? when _overlay && !q!.isLoading && !q.hasError) ...[
          const SizedBox(height: 10),
          Wrap(spacing: 16, runSpacing: 6, children: [
            _LegendLine(t('dk.qc.lgPhoto'), Color(o.productColor)),
            _LegendLine(t('dk.qc.lgOriginal'), Color(o.originalColor)),
            if ((o.result?.places ?? 0) > 0) _LegendRing(t('dk.qc.lgRing')),
          ]),
        ],
        // In the comparison itself the picture's place already says that it is being made, or why it cannot be.
        if (q != null && !(_overlay && (q.isLoading || q.hasError)) && (q.isLoading || q.hasError || q.requireValue.result != null)) ...[
          const SizedBox(height: 16),
          _ResultBox(
            result: q.isLoading || q.hasError ? null : q.requireValue.result,
            error: !q.isLoading && q.hasError ? techErrorText(t, q.error) : null,
            onShow: _overlay ? null : () => setState(() => _overlay = true),
          ),
        ],
      ],
    );
  }
}

/// What the comparison with the original found, and by which rule (owner 2026-12-25). A suggestion: the two buttons at the
/// foot of the page answer whatever it says.
class _ResultBox extends ConsumerWidget {
  /// Null while it is being made, or when it cannot be ([error]).
  final CompareResult? result;
  final String? error;
  final VoidCallback? onShow;
  const _ResultBox({required this.result, required this.error, required this.onShow});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    const small = TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4);
    final r = result;
    final (String title, Color color, String why) = switch (r?.verdict) {
      null when error == null => (t('dk.qc.resBusy'), AppColors.textSecondary, ''),
      null => (t('dk.qc.resNone'), AppColors.textSecondary, error!),
      CompareVerdict.pass => (t('dk.qc.resPass'), AppColors.success, t('dk.qc.resPassWhy')),
      CompareVerdict.fail => (t('dk.qc.resFail'), AppColors.error, t('dk.qc.resFailWhy')),
      CompareVerdict.review => (t('dk.qc.resReview'), AppColors.warning, t(r!.unclear ? 'dk.qc.resUnclearWhy' : 'dk.qc.resReviewWhy')),
    };
    // Rounded up, so that a value over a limit never reads as the limit itself.
    String count(int n, double pct) => n == 0
        ? t('dk.qc.resNo')
        : [t('dk.qc.resPlaces', {'n': n}), if (pct >= 1) t('dk.qc.resPct', {'n': pct.ceil()})].join(' ');
    Widget row(String label, String value) => Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(child: Text(label, style: const TextStyle(fontSize: 14, color: AppColors.textSecondary, height: 1.4))),
            const SizedBox(width: 12),
            Text(value, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600, height: 1.4)),
          ]),
        );
    return Container(
      key: const Key('qc-result'),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.07),
        borderRadius: BorderRadius.circular(TechRadius.inner),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(t('dk.qc.resTitle'), style: small),
        const SizedBox(height: 2),
        Semantics(liveRegion: true, child: Text(title, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700, color: color, height: 1.3))),
        if (why.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text(why, style: const TextStyle(fontSize: 14, height: 1.45)),
        ],
        if (r != null) ...[
          const SizedBox(height: 6),
          row(t('dk.qc.resMissing'), count(r.missingPlaces, r.missingPct)),
          row(t('dk.qc.resExtra'), count(r.extraPlaces, r.extraPct)),
          if (r.places > 0 && onShow != null) ...[
            const SizedBox(height: 12),
            Align(
              alignment: Alignment.centerLeft,
              child: TechButton(t('dk.qc.resShow'), small: true, style: CustomButtonStyle.outline, onPressed: onShow),
            ),
          ],
          const SizedBox(height: 8),
          HelpToggle(t('dk.qc.resRules', {'m': r.failMissingPct.round(), 'x': r.failExtraPct.round()}), label: t('dk.qc.resRulesTitle')),
          const SizedBox(height: 2),
          Text(t('dk.qc.resAdvice'), style: small),
        ],
      ]),
    );
  }
}

/// Opens the customer's sketch in a panel on the right (owner 2026-12-24). Nothing behind it is dimmed or blocked: the
/// product photo on the left stays in sight and can be enlarged or switched meanwhile.
class _SketchButton extends ConsumerStatefulWidget {
  final int jobId;

  /// The right column's width; null on a narrow window, where the panel takes the lower half.
  final double? width;
  const _SketchButton({required this.jobId, required this.width});

  @override
  ConsumerState<_SketchButton> createState() => _SketchButtonState();
}

class _SketchButtonState extends ConsumerState<_SketchButton> {
  final _panel = OverlayPortalController();
  int _page = 1;

  void _toggle() => setState(_panel.toggle);

  Widget _view(BuildContext context) {
    final t = ref.watch(tProvider);
    final pages = ref.watch(jobCustomerOriginalProvider(widget.jobId)).valueOrNull?.sketchPages ?? 1;
    final q = ref.watch(customerPictureProvider((widget.jobId, _page, null)));
    final Widget picture;
    if (q.valueOrNull case final bytes?) {
      picture = InteractiveViewer(
        key: ValueKey(_page),
        maxScale: 6,
        child: Center(child: Image.memory(bytes, fit: BoxFit.contain, semanticLabel: t('dk.orig.sketch', {'n': _page}))),
      );
    } else {
      picture = Center(
        child: q.hasError
            ? TechButton(t('td.api.reload'),
                small: true,
                style: CustomButtonStyle.outline,
                onPressed: () => ref.invalidate(customerPictureProvider((widget.jobId, _page, null))))
            : const CircularProgressIndicator(strokeWidth: 2),
      );
    }
    void go(int by) => setState(() => _page += by);
    return Material(
      key: const Key('qc-sketch-panel'),
      color: AppColors.surface,
      elevation: 12,
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(side: const BorderSide(color: AppColors.border), borderRadius: BorderRadius.circular(TechRadius.inner)),
      child: Column(children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 8, 8, 8),
          child: Row(children: [
            Expanded(child: Text(t('dk.orig.sketch', {'n': _page}), style: Theme.of(context).textTheme.titleMedium)),
            if (pages > 1) ...[
              IconButton(tooltip: t('dk.qc.prevPage'), onPressed: _page > 1 ? () => go(-1) : null, icon: const Icon(Icons.chevron_left_rounded)),
              Text('$_page / $pages'),
              IconButton(tooltip: t('dk.qc.nextPage'), onPressed: _page < pages ? () => go(1) : null, icon: const Icon(Icons.chevron_right_rounded)),
            ],
            IconButton(tooltip: t('dk.ref.close'), onPressed: _toggle, icon: const Icon(Icons.close_rounded)),
          ]),
        ),
        Expanded(child: ColoredBox(color: AppColors.surfaceVariant, child: SizedBox(width: double.infinity, child: picture))),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    return OverlayPortal(
      controller: _panel,
      // Under the page's own buttons and above the answers at the foot of the window.
      overlayChildBuilder: (context) => LayoutBuilder(builder: (context, c) {
        final width = widget.width;
        return Stack(children: [
          if (width != null)
            Positioned(top: 96, right: 40, bottom: 92, width: width, child: _view(context))
          else
            Positioned(left: 16, right: 16, bottom: 140, height: c.maxHeight * 0.42, child: _view(context)),
        ]);
      }),
      child: TechButton(t(_panel.isShowing ? 'dk.qc.hideSketch' : 'dk.qc.showSketch'), small: true, style: CustomButtonStyle.outline, onPressed: _toggle),
    );
  }
}

/// A line of the overlay and what it means. The backend says which colours it drew with.
class _LegendLine extends StatelessWidget {
  final String label;
  final Color color;
  const _LegendLine(this.label, this.color);

  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
        Container(width: 18, height: 3, color: color),
        const SizedBox(width: 6),
        Text(label, style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
      ]);
}

class _LegendRing extends StatelessWidget {
  final String label;
  const _LegendRing(this.label);

  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
        Container(width: 13, height: 13, decoration: BoxDecoration(shape: BoxShape.circle, border: Border.all(color: Colors.black, width: 2))),
        const SizedBox(width: 6),
        Text(label, style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
      ]);
}

/// The photo has reached the customer (owner 2026-12-24: a popup, the line on the page was easy to miss).
class _SentDialog extends ConsumerWidget {
  final String order;
  const _SentDialog({required this.order});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    return Dialog(
      backgroundColor: AppColors.surface,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 400),
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(32),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Icon(Icons.check_circle_rounded, size: 64, color: AppColors.success),
              const SizedBox(height: 16),
              Text(t('dk.qc.sentTitle'), textAlign: TextAlign.center, style: Theme.of(context).textTheme.headlineMedium),
              const SizedBox(height: 8),
              Text(t('dk.qc.sentBody', {'code': order}),
                  textAlign: TextAlign.center, style: const TextStyle(fontSize: 14, color: AppColors.textSecondary, height: 1.45)),
              const SizedBox(height: 24),
              TechButton(t('td.api.back'), expand: true, onPressed: () => Navigator.of(context).pop(true)),
              const SizedBox(height: 8),
              TechButton(t('dk.ref.close'), expand: true, style: CustomButtonStyle.text, onPressed: () => Navigator.of(context).pop(false)),
            ],
          ),
        ),
      ),
    );
  }
}

/// Why the product did not pass and, for a job of several copies, how many are bad: only those are written again.
class _FailDialog extends ConsumerStatefulWidget {
  final int copies;
  const _FailDialog({required this.copies});

  @override
  ConsumerState<_FailDialog> createState() => _FailDialogState();
}

class _FailDialogState extends ConsumerState<_FailDialog> {
  String _reason = '';
  int? _bad;

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final n = widget.copies;
    final bad = _bad;
    final ready = _reason.trim().length >= 3 && (n <= 1 || (bad != null && bad >= 1 && bad <= n));
    return Dialog(
      backgroundColor: AppColors.surface,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 440),
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(28),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(t('dk.qc.failTitle'), style: Theme.of(context).textTheme.headlineSmall),
              const SizedBox(height: 8),
              Text(t('dk.qc.failBody'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
              const SizedBox(height: 16),
              CustomTextField(label: t('td.flow.reason'), maxLines: 2, maxLength: 500, autofocus: true, onChanged: (v) => setState(() => _reason = v)),
              if (n > 1) ...[
                const SizedBox(height: 12),
                CustomTextField(
                  label: '${t('td.flow.copiesFailed')} (/$n)',
                  keyboardType: TextInputType.number,
                  onChanged: (v) => setState(() => _bad = int.tryParse(v.trim())),
                ),
                const SizedBox(height: 4),
                Text(t('td.flow.copiesFailedHelp'), style: const TextStyle(fontSize: 12, color: AppColors.textSecondary, height: 1.4)),
              ],
              const SizedBox(height: 16),
              Wrap(
                spacing: 12,
                runSpacing: 8,
                children: [
                  TechButton(t('dk.qc.failDo'),
                      small: true, onPressed: ready ? () => Navigator.of(context).pop((reason: _reason.trim(), copies: n > 1 ? bad : null)) : null),
                  TechButton(t('dk.confirm.cancel'), small: true, style: CustomButtonStyle.text, onPressed: () => Navigator.of(context).pop()),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
