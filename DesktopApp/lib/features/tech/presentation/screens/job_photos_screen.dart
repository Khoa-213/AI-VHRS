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

  Future<void> _pass(List<ProductPhoto> photos, int copies) async {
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
    await run(() async {
      for (final p in photos) {
        if (p.qcResult != QcResult.pass) await api.setPhotoQc(widget.jobId, p.id, QcResult.pass);
      }
      await api.submitPhotos(widget.jobId, copiesChecked: copies > 1 ? copies : null);
    });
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
              _Photo(photo: p, height: height, onReload: () => ref.invalidate(jobPhotosProvider(id))),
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
      final pass = TechButton(t('dk.qc.pass'), expand: !wide, onPressed: blocked || _pending != null || photos.isEmpty ? null : () => _pass(photos, copies));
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
              Text(t('td.flow.photosSubmitted'), style: const TextStyle(fontSize: 14, color: AppColors.success)),
              const SizedBox(height: 16),
            ],
            LayoutBuilder(builder: (context, c) {
              final original = CustomerOriginalCard(jobId: id, hintKey: null, compareHeight: height);
              if (c.maxWidth < 900) {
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
class _Photo extends ConsumerWidget {
  final ProductPhoto photo;
  final double height;
  final VoidCallback onReload;
  const _Photo({required this.photo, required this.height, required this.onReload});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final expired = Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(12),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(t('td.flow.photoLinkExpired'), textAlign: TextAlign.center, style: const TextStyle(fontSize: 13, color: AppColors.secondaryLight)),
            const SizedBox(height: 8),
            TechButton(t('td.api.reload'), small: true, style: CustomButtonStyle.outline, onPressed: onReload),
          ],
        ),
      ),
    );
    if (photo.url case final url?) {
      return Zoomable(
        label: t('dk.ref.zoom'),
        close: t('dk.ref.close'),
        height: height,
        color: AppColors.surfaceVariant,
        border: false,
        child: (fit) => Image.network(url, fit: fit, semanticLabel: t('dk.qc.product'), errorBuilder: (_, _, _) => expired),
      );
    }
    return Container(
      height: height,
      decoration: BoxDecoration(color: AppColors.surfaceVariant, borderRadius: BorderRadius.circular(TechRadius.inner)),
      child: expired,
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
