import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../data/providers.dart';
import '../../domain/job.dart';
import '../../i18n/tech_strings.dart';
import 'job_flow.dart';
import 'job_widgets.dart';
import 'tech_ui.dart';

/// The AI's look at each product photo (`POST .../photos/{id}/ai-check`): what is wrong with the photo, whether its label
/// fits, and where the text read differs from the text written. Suggestions only: the technician still sets each photo's
/// QC result. Shown only while the Admin has it on.
class JobAiCheckCard extends ConsumerStatefulWidget {
  final int jobId;
  final List<ProductPhoto> photos;
  final bool disabled;
  const JobAiCheckCard({super.key, required this.jobId, required this.photos, required this.disabled});

  @override
  ConsumerState<JobAiCheckCard> createState() => _JobAiCheckCardState();
}

class _JobAiCheckCardState extends ConsumerState<JobAiCheckCard> {
  int? _busy;
  final Map<int, int> _pages = {};

  /// Sheets in the approved sketch, from the job reference; 10 while it is unknown (not loaded yet, or storage could
  /// not answer), the backend still refusing a page past the end with PAGE_OUT_OF_RANGE.
  int _pageCount({bool watch = true}) {
    final p = jobReferenceProvider(widget.jobId);
    final r = (watch ? ref.watch(p) : ref.read(p)).valueOrNull;
    return r != null && !r.pagesAssumed && r.pages > 0 ? r.pages : 10;
  }

  int _page(int photo, int count) => (_pages[photo] ?? 1).clamp(1, count);
  ({int photo, String text})? _error;

  Future<void> _run(int photo) async {
    if (_busy != null) return;
    final t = ref.read(tProvider);
    setState(() {
      _busy = photo;
      _error = null;
    });
    try {
      await ref.read(techApiProvider).aiCheck(widget.jobId, photo, page: _page(photo, _pageCount(watch: false)));
    } catch (e) {
      if (mounted) setState(() => _error = (photo: photo, text: techErrorText(t, e)));
    }
    if (!mounted) return;
    ref.invalidate(jobAiChecksProvider(widget.jobId));
    setState(() => _busy = null);
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final pageCount = _pageCount();
    final status = ref.watch(aiCheckStatusProvider).valueOrNull;
    if (status == null || !status.available) return const SizedBox.shrink();
    final q = ref.watch(jobAiChecksProvider(widget.jobId));
    final results = q.valueOrNull ?? const <AiCheck>[];
    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('dk.ai.title'), tag: t('dk.ai.used', {'n': status.usedToday, 'cap': status.dailyCap})),
          Text(t('dk.ai.help'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
          const SizedBox(height: 12),
          for (final p in widget.photos) ...[
            _AiPhotoRow(
              label: t('td.flow.photo.${p.kind.code}'),
              latest: results.where((r) => r.row.photoId == p.id).firstOrNull,
              page: _page(p.id, pageCount),
              pageCount: pageCount,
              busy: _busy == p.id,
              locked: widget.disabled || _busy != null,
              error: _error?.photo == p.id ? _error!.text : null,
              onPage: (v) => setState(() => _pages[p.id] = v),
              onRun: () => _run(p.id),
            ),
            const SizedBox(height: 8),
          ],
          JobFeedback(
            loading: !q.hasValue && q.isLoading,
            error: q.hasError ? q.error : null,
            retry: () => ref.invalidate(jobAiChecksProvider(widget.jobId)),
          ),
        ],
      ),
    );
  }
}

class _AiPhotoRow extends ConsumerWidget {
  final String label;
  final AiCheck? latest;
  final int page, pageCount;
  final bool busy, locked;
  final String? error;
  final ValueChanged<int> onPage;
  final VoidCallback onRun;
  const _AiPhotoRow({
    required this.label,
    required this.latest,
    required this.page,
    required this.pageCount,
    required this.busy,
    required this.locked,
    required this.error,
    required this.onPage,
    required this.onRun,
  });

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final r = latest;
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(border: Border.all(color: AppColors.border), borderRadius: BorderRadius.circular(16)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            spacing: 8,
            runSpacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(label, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
              if (r != null)
                StatusPill(
                  t('dk.ai.f.${r.finding}') == 'dk.ai.f.${r.finding}' ? r.finding : t('dk.ai.f.${r.finding}'),
                  switch (r.finding) {
                    'NOTHING_FOUND' => AppColors.success,
                    'LOOK_CLOSER' => AppColors.warning,
                    _ => AppColors.textSecondary,
                  },
                )
              else
                Text(t('dk.ai.notYet'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
            ],
          ),
          if (r != null) ..._details(t, r),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.end,
            children: [
              SizedBox(
                width: 150,
                child: FlowSelect<int>(
                  label: t('tq.page'),
                  value: page,
                  options: {for (var i = 1; i <= pageCount; i++) i: '$i'},
                  onChanged: locked ? null : onPage,
                ),
              ),
              TechButton(t(busy ? 'dk.ai.running' : r != null ? 'dk.ai.again' : 'dk.ai.run'), small: true, onPressed: locked ? null : onRun),
            ],
          ),
          if (error != null) ...[const SizedBox(height: 6), Text(error!, style: const TextStyle(fontSize: 13, color: AppColors.error))],
        ],
      ),
    );
  }

  List<Widget> _details(T t, AiCheck r) {
    const body = TextStyle(fontSize: 13, height: 1.4);
    final lines = <Widget>[];
    if (r.status != 'CHECKED') {
      lines.add(Text(t('dk.ai.notChecked'), style: body.copyWith(color: AppColors.textSecondary)));
    } else {
      for (final s in r.issueTexts) {
        lines.add(Text(s, style: body.copyWith(color: AppColors.warning)));
      }
      if (r.labelMatches == false && r.view != null) {
        lines.add(Text(t('dk.ai.label', {'view': t('td.flow.photo.${r.view}')}), style: body.copyWith(color: AppColors.warning)));
      }
      if (!r.textCompared) {
        lines.add(Text(t('dk.ai.noText'), style: body.copyWith(color: AppColors.textSecondary)));
      } else if (r.differences.isEmpty) {
        lines.add(Text(t('dk.ai.textSame'), style: body));
      } else {
        for (final d in r.differences) {
          lines.add(Text(t('dk.ai.d.${d.kind}', {'n': d.atWord, 'want': d.expected ?? '', 'got': d.read ?? ''}), style: body));
        }
      }
      if (r.wordsUnread > 0) {
        lines.add(Text(t('dk.ai.unread', {'n': r.wordsUnread}), style: body.copyWith(color: AppColors.textSecondary)));
      }
    }
    if (r.row.advisory.isNotEmpty) {
      lines.add(Padding(
        padding: const EdgeInsets.only(top: 4),
        child: Text(r.row.advisory, style: const TextStyle(fontSize: 12, color: AppColors.textSecondary, height: 1.4)),
      ));
    }
    return [const SizedBox(height: 6), ...lines];
  }
}
