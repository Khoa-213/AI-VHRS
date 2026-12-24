import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/providers.dart';
import '../../domain/job.dart';
import '../../i18n/tech_strings.dart';
import 'job_sections.dart';
import 'job_setup.dart';
import 'tech_ui.dart';
import 'zoomable.dart';

// The job page as two parts (owner 2026-12-22): one large journey of four steps with the work of the selected step under it,
// and the reference column (final sketch, the customer's original, materials) that stays in view on the right whatever the step.

/// Materials each step handles, highlighted in the reference column while that step is open.
const stepUses = <String, List<String>>{
  'robot': ['pen'],
  'calibrate': ['paper', 'pen'],
  'write': ['paper', 'pen', 'ink'],
};

/// Steps with a practical tip (`dk.ws.tip.<key>`).
const stepTips = {'calibrate'};

/// Index of the step to work on now: the first one not done and not held; -1 when none.
int currentStepIndex(List<JobStep> steps) => steps.indexWhere((s) => !s.done && s.why == null);

// ─── Journey ─────────────────────────────────────────────────────────

/// The four steps side by side (one under the other on a narrow page), any of them opened with a tap, and what the selected
/// step says and does under them.
class JobJourney extends ConsumerWidget {
  final List<JobStep> steps;
  final int current;
  final int selected;
  final ValueChanged<int> onSelect;

  /// The buttons of a step that is only buttons (write, QC); null shows the step's description instead.
  final List<Widget>? actions;
  const JobJourney({super.key, required this.steps, required this.current, required this.selected, required this.onSelect, this.actions});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    Widget item(int i, {required bool wide}) => _JourneyStep(
          n: i + 1,
          total: steps.length,
          step: steps[i],
          current: i == current,
          selected: i == selected,
          wide: wide,
          before: i == 0 ? null : steps[i - 1].done,
          last: i == steps.length - 1,
          onTap: () => onSelect(i),
        );
    return TechCard(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          LayoutBuilder(builder: (context, c) {
            if (c.maxWidth < 560) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [for (var i = 0; i < steps.length; i++) item(i, wide: false)],
              );
            }
            return IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [for (var i = 0; i < steps.length; i++) Expanded(child: item(i, wide: true))],
              ),
            );
          }),
          const Padding(padding: EdgeInsets.symmetric(vertical: 16), child: Divider(height: 1, color: AppColors.divider)),
          if (actions != null) Wrap(spacing: 12, runSpacing: 12, children: actions!) else _about(t, steps[selected]),
        ],
      ),
    );
  }

  Widget _about(T t, JobStep s) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(t(s.done ? 'dk.ws.doneHere' : 'dk.ws.desc.${s.key}'),
              style: const TextStyle(fontSize: 14, height: 1.5, color: AppColors.secondaryLight)),
          if (stepTips.contains(s.key) && !s.done) ...[
            const SizedBox(height: 12),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.lightbulb_outline_rounded, size: 18, color: AppColors.secondaryLight),
                const SizedBox(width: 8),
                Expanded(child: Text(t('dk.ws.tip.${s.key}'), style: const TextStyle(fontSize: 13, height: 1.45))),
              ],
            ),
          ],
        ],
      );
}

/// ✓ done, the current one in ink, a lock and its reason for one that waits.
class _JourneyStep extends ConsumerWidget {
  final int n, total;
  final JobStep step;
  final bool current, selected, wide, last;

  /// The step before is done (its line is green); null for the first step.
  final bool? before;
  final VoidCallback onTap;
  const _JourneyStep({
    required this.n,
    required this.total,
    required this.step,
    required this.current,
    required this.selected,
    required this.wide,
    required this.before,
    required this.last,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final s = step;
    final locked = !s.done && s.why != null;
    final sub = s.done
        ? t('dk.ws.done')
        : current
            ? t('dk.ws.now')
            : locked
                ? t(s.why!)
                : null;
    final mark = Container(
      width: 48,
      height: 48,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: s.done ? AppColors.success : (current ? AppColors.ink : AppColors.surfaceVariant),
        shape: BoxShape.circle,
      ),
      child: s.done
          ? const Icon(Icons.check_rounded, size: 26, color: AppColors.onInk)
          : locked
              ? const Icon(Icons.lock_outline_rounded, size: 20, color: AppColors.textSecondary)
              : MonoText('$n', size: 20, color: current ? AppColors.onInk : AppColors.textSecondary),
    );
    final words = [
      Text(
        t('tw.step.${s.key}'),
        textAlign: wide ? TextAlign.center : TextAlign.start,
        style: TextStyle(
          fontSize: 17,
          height: 1.3,
          fontWeight: selected || current ? FontWeight.w700 : FontWeight.w600,
          color: s.done || current || selected ? AppColors.textPrimary : AppColors.secondaryLight,
        ),
      ),
      if (sub != null)
        Padding(
          padding: const EdgeInsets.only(top: 2),
          child: Text(
            sub,
            textAlign: wide ? TextAlign.center : TextAlign.start,
            style: TextStyle(fontSize: 13, height: 1.35, color: s.done ? AppColors.success : AppColors.textSecondary),
          ),
        ),
    ];
    Widget line(bool? done) =>
        Expanded(child: Container(height: 3, color: done == null ? Colors.transparent : (done ? AppColors.success : AppColors.border)));

    return Semantics(
      button: true,
      selected: selected,
      label: [t('dk.ws.stepOf', {'n': n, 'total': total}), t('tw.step.${s.key}'), ?sub].join(', '),
      excludeSemantics: true,
      child: Material(
        color: selected ? AppColors.surfaceVariant : Colors.transparent,
        borderRadius: BorderRadius.circular(TechRadius.inner),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          key: ValueKey('step-${s.key}'),
          onTap: onTap,
          child: Padding(
            padding: EdgeInsets.symmetric(vertical: wide ? 16 : 10, horizontal: wide ? 0 : 10),
            child: wide
                ? Column(
                    children: [
                      Row(children: [line(before), const SizedBox(width: 10), mark, const SizedBox(width: 10), line(last ? null : s.done)]),
                      const SizedBox(height: 12),
                      for (final w in words) Padding(padding: const EdgeInsets.symmetric(horizontal: 8), child: w),
                    ],
                  )
                : Row(
                    children: [
                      mark,
                      const SizedBox(width: 14),
                      Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: words)),
                    ],
                  ),
          ),
        ),
      ),
    );
  }
}

// ─── Reference column ────────────────────────────────────────────────

/// The job's approved sketch (or the verified path preview on an older server), zoomable, in the job's reference column.
class JobSketchCard extends ConsumerWidget {
  final int jobId;
  final List<TrajectoryPage>? verifiedPages;
  const JobSketchCard({super.key, required this.jobId, this.verifiedPages});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final r = ref.watch(jobReferenceProvider(jobId)).valueOrNull;
    final url = r?.previewUrl;
    Widget picture;
    if (url != null) {
      picture = Zoomable(
        label: t('dk.ref.zoom'),
        close: t('dk.ref.close'),
        child: (fit) => sketchImage(t, url, fit),
      );
    } else if (verifiedPages != null && verifiedPages!.isNotEmpty) {
      picture = Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TrajectoryPreview(pages: verifiedPages!),
          const SizedBox(height: 6),
          Text(t('dk.ref.pathPreview'), style: const TextStyle(fontSize: 12, color: AppColors.textSecondary)),
        ],
      );
    } else {
      picture = _refPlaceholder(t('dk.ref.noPreview'));
    }
    return TechCard(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('dk.ref.sketch'),
              tag: r?.sketchVersion == null ? t('dk.ref.approved') : t('dk.ref.version', {'v': r!.sketchVersion})),
          picture,
          if (r != null && !r.pagesAssumed) ...[
            const SizedBox(height: 8),
            Text(t('dk.ref.pages', {'n': r.pages}), style: const TextStyle(fontSize: 12, color: AppColors.textSecondary)),
          ],
        ],
      ),
    );
  }
}

/// The same sketch behind a button, opened large (Robot control, owner 2026-12-22: the picture took the place beside the 3D view).
class JobSketchButton extends ConsumerWidget {
  final int jobId;
  final List<TrajectoryPage>? verifiedPages;
  const JobSketchButton({super.key, required this.jobId, this.verifiedPages});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    // read here too, so the picture is ready when the dialog opens
    final url = ref.watch(jobReferenceProvider(jobId)).valueOrNull?.previewUrl;
    return TechButton(
      t('dk.ref.sketch'),
      small: true,
      style: CustomButtonStyle.outline,
      icon: Icons.image_outlined,
      onPressed: () => url != null
          ? showZoom(context, close: t('dk.ref.close'), child: sketchImage(t, url, BoxFit.contain))
          : showDialog<void>(
              context: context,
              builder: (ctx) => Dialog(
                insetPadding: const EdgeInsets.all(32),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 640),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      IconButton(tooltip: t('dk.ref.close'), onPressed: () => Navigator.of(ctx).pop(), icon: const Icon(Icons.close_rounded)),
                      Flexible(child: SingleChildScrollView(child: JobSketchCard(jobId: jobId, verifiedPages: verifiedPages))),
                    ],
                  ),
                ),
              ),
            ),
    );
  }
}

Widget sketchImage(T t, String url, BoxFit fit) => Image.network(
      url,
      fit: fit,
      errorBuilder: (_, _, _) => _refPlaceholder(t('dk.ref.noPreview')),
      loadingBuilder: (_, child, p) => p == null ? child : const Center(child: CircularProgressIndicator(strokeWidth: 2)),
    );

Widget _refPlaceholder(String text) => Container(
        height: 160,
        alignment: Alignment.center,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: AppColors.surfaceVariant,
          borderRadius: BorderRadius.circular(TechRadius.inner),
        ),
        child: Text(text, textAlign: TextAlign.center, style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
      );

/// What the customer sent with the order: their sketch (in the order's paper, pen and ink) and their original photos, as
/// thumbnails that open large. For comparison only; the robot writes the final sketch.
class CustomerOriginalCard extends ConsumerWidget {
  final int jobId;

  /// The line under the pictures: the job workspace points at the final sketch above; QC shows none.
  final String? hintKey;

  /// Large pictures, at most this high, to compare with the photo beside them (QC): one fills the card, several stand
  /// two in a row. Null: small pictures.
  final double? compareHeight;

  /// QC (owner 2026-12-24): the product's pictures, `(label, picture)`, stand beside the customer's photos in place of the
  /// customer's sketch, which [sketchButton] opens. An order without a photo keeps its sketch here: there is nothing else
  /// to compare with.
  final List<(String, Widget Function(double height))>? products;
  final Widget? sketchButton;
  const CustomerOriginalCard({
    super.key,
    required this.jobId,
    this.hintKey = 'dk.orig.hint',
    this.compareHeight,
    this.products,
    this.sketchButton,
  });

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final q = ref.watch(jobCustomerOriginalProvider(jobId));
    final o = q.valueOrNull;
    final swap = products != null && o != null && o.hasImage;
    final Widget body;
    if (o == null) {
      body = q.hasError
          ? _refPlaceholder(t('dk.orig.failed'))
          : const SizedBox(height: 80, child: Center(child: CircularProgressIndicator(strokeWidth: 2)));
    } else if (o.isEmpty) {
      body = Text(t('dk.orig.none'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4));
    } else {
      var photoNo = 0;
      final one = (swap ? products!.length : o.sketchPages) + o.photos.length == 1;
      Widget pictures(Size size) => Wrap(
        spacing: 12,
        runSpacing: 12,
        children: [
          if (swap)
            for (final (label, picture) in products!) _Labelled(label: label, size: size, child: picture(size.height)),
          for (var p = 1; !swap && p <= o.sketchPages; p++)
            _OriginalThumb(jobId: jobId, page: p, label: t('dk.orig.sketch', {'n': p}), size: size),
          for (final ph in o.photos)
            ph.isPdf
                ? _PdfLink(label: t('dk.orig.pdf', {'n': ++photoNo}), url: ph.fileUrl)
                : _OriginalThumb(jobId: jobId, input: ph.inputId, label: t('dk.orig.photo', {'n': ++photoNo}), size: size),
        ],
      );
      final high = compareHeight;
      body = high == null
          ? pictures(const Size(150, 190))
          : LayoutBuilder(builder: (context, c) {
              photoNo = 0;
              final width = one ? c.maxWidth : (c.maxWidth - 12) / 2;
              // A sheet is upright, about 1.45 times as high as wide.
              return pictures(Size(width, one ? high : math.min(high, width * 1.45)));
            });
    }
    return TechCard(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t(swap && products!.isNotEmpty ? 'dk.qc.beside' : 'dk.orig.title'), action: swap && o.sketchPages > 0 ? sketchButton : null),
          body,
          if (hintKey case final hint? when o != null && !o.isEmpty) ...[
            const SizedBox(height: 10),
            Text(t(hint), style: const TextStyle(fontSize: 12, color: AppColors.textSecondary, height: 1.4)),
          ],
        ],
      ),
    );
  }
}

class _OriginalThumb extends ConsumerWidget {
  final int jobId;
  final int? page, input;
  final String label;
  final Size size;
  const _OriginalThumb({required this.jobId, this.page, this.input, required this.label, required this.size});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final q = ref.watch(customerPictureProvider((jobId, page, input)));
    final bytes = q.valueOrNull;
    final Widget picture;
    if (bytes != null) {
      picture = Zoomable(
        label: t('dk.ref.zoom'),
        close: t('dk.ref.close'),
        height: size.height,
        child: (fit) => Image.memory(bytes, fit: fit, semanticLabel: label),
      );
    } else {
      picture = Container(
        alignment: Alignment.center,
        color: AppColors.surfaceVariant,
        child: q.hasError
            ? const Icon(Icons.broken_image_outlined, color: AppColors.textSecondary)
            : const CircularProgressIndicator(strokeWidth: 2),
      );
    }
    return _Labelled(label: label, size: size, child: picture);
  }
}

class _Labelled extends StatelessWidget {
  final String label;
  final Size size;
  final Widget child;
  const _Labelled({required this.label, required this.size, required this.child});

  @override
  Widget build(BuildContext context) => SizedBox(
        width: size.width,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            ClipRRect(
              borderRadius: BorderRadius.circular(TechRadius.inner),
              child: SizedBox.fromSize(size: size, child: child),
            ),
            const SizedBox(height: 6),
            Text(label, style: const TextStyle(fontSize: 12, color: AppColors.textSecondary)),
          ],
        ),
      );
}

class _PdfLink extends ConsumerWidget {
  final String label;
  final String? url;
  const _PdfLink({required this.label, this.url});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    return SizedBox(
      width: 150,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: const TextStyle(fontSize: 13)),
          if (url != null)
            TextButton(
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: url!));
                if (context.mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(t('dk.orig.copied'))));
                }
              },
              child: Text(t('dk.orig.copyLink')),
            ),
        ],
      ),
    );
  }
}

/// Final sketch, materials and instructions, beside every step. Works without `/reference` (older server): names come
/// from the job detail and the sketch from the verified package.
class JobReferenceColumn extends ConsumerWidget {
  final TechJobDetail detail;
  final List<TrajectoryPage>? verifiedPages;
  final Set<String> highlight;
  const JobReferenceColumn({super.key, required this.detail, this.verifiedPages, this.highlight = const {}});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final jobId = detail.job.id;
    final q = ref.watch(jobReferenceProvider(jobId));
    final r = q.valueOrNull;
    final offline = r == null && q.hasError;

    final sketch = JobSketchCard(jobId: jobId, verifiedPages: verifiedPages);

    // ── materials
    final rows = <(String, String?, RefMaterial?)>[
      ('paper', detail.paper, r?.paper),
      ('pen', detail.pen, r?.pen),
      ('ink', detail.ink, r?.ink),
    ];
    final materials = TechCard(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('dk.ref.materials')),
          for (final (key, name, m) in rows) ...[
            _MaterialRow(
              kind: t('po.$key'),
              keyName: key,
              name: m?.name ?? name,
              material: m,
              used: highlight.contains(key),
            ),
            if (key != 'ink') const SizedBox(height: 8),
          ],
          if (offline) ...[
            const SizedBox(height: 10),
            Text(t('dk.ref.offline'), style: const TextStyle(fontSize: 12, color: AppColors.textSecondary, height: 1.4)),
          ],
        ],
      ),
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        sketch,
        const SizedBox(height: 16),
        CustomerOriginalCard(jobId: jobId),
        const SizedBox(height: 16),
        materials,
      ],
    );
  }

}

class _MaterialRow extends StatelessWidget {
  final String kind, keyName;
  final String? name;
  final RefMaterial? material;
  final bool used;
  const _MaterialRow({
    required this.kind,
    required this.keyName,
    required this.name,
    required this.material,
    required this.used,
  });

  @override
  Widget build(BuildContext context) {
    return Consumer(builder: (context, ref, _) {
      final t = ref.watch(tProvider);
      final m = material;
      Color? hex(String? v) {
        final s = (v ?? '').replaceFirst('#', '');
        final n = int.tryParse(s, radix: 16);
        return s.length == 6 && n != null ? Color(0xFF000000 | n) : null;
      }

      final swatch = Container(
        width: 36,
        height: 36,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: switch (keyName) {
            'paper' => const Color(0xFFFBF7EE),
            'pen' => AppColors.ink,
            _ => hex(m?.hex) ?? AppColors.surfaceVariant,
          },
          border: Border.all(color: AppColors.border),
          borderRadius: BorderRadius.circular(8),
        ),
        child: keyName == 'paper'
            ? Text(m?.spec.split(' · ').first ?? '', style: const TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: AppColors.secondaryLight))
            : keyName == 'pen'
                ? const Icon(Icons.edit_rounded, size: 16, color: AppColors.onInk)
                : null,
      );
      return Container(
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          border: Border.all(color: used ? AppColors.ink : AppColors.border, width: used ? 1.5 : 1),
          borderRadius: BorderRadius.circular(TechRadius.inner),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            swatch,
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    used ? '$kind · ${t('dk.ref.usedNow')}' : kind,
                    style: TextStyle(fontSize: 11, color: used ? AppColors.textPrimary : AppColors.textSecondary, fontWeight: FontWeight.w600),
                  ),
                  Text(name ?? t('dk.ref.none'), style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600, height: 1.3)),
                  if (m != null && m.spec.isNotEmpty)
                    Text(m.spec, style: const TextStyle(fontSize: 12, color: AppColors.textSecondary, height: 1.35)),
                  if (m != null)
                    Text(
                      m.need == 0
                          ? t('dk.ref.inStock', {'s': m.stock})
                          : m.short
                              ? '${t('dk.ref.need', {'n': m.need, 's': m.stock})} · ${t('dk.ref.short')}'
                              : t('dk.ref.need', {'n': m.need, 's': m.stock}),
                      style: TextStyle(fontSize: 12, height: 1.35, color: m.short ? AppColors.error : AppColors.secondaryLight),
                    ),
                ],
              ),
            ),
          ],
        ),
      );
    });
  }
}
