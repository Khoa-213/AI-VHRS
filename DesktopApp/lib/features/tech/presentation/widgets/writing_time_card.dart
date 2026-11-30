import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../../../core/constants/app_colors.dart';
import '../../data/providers.dart';
import '../../domain/activity.dart';
import '../../i18n/tech_strings.dart';
import '../screens/robot_history_screen.dart' show historyDuration;
import 'job_widgets.dart';
import 'tech_ui.dart';

/// How long the robot wrote this job (owner 2026-11-30: "ghi thời gian viết thôi ... đừng tính thời gian lúc bắt đầu job"):
/// only its writing runs, each split into pen on the paper, pen up between strokes, and waiting, as the agent measured them.
/// Nothing is shown until the job has a writing run.
class WritingTimeCard extends ConsumerWidget {
  final int jobId;
  const WritingTimeCard({super.key, required this.jobId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final w = ref.watch(jobWritingTimeProvider(jobId)).valueOrNull;
    if (w == null || w.runs.isEmpty) return const SizedBox.shrink();
    final stamp = DateFormat('HH:mm:ss dd/MM', t.locale);
    final measuredAll = w.measuredRuns == w.countedRuns;
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: TechCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            CardHead(t('dk.wt.title'), tag: t('dk.wt.runs', {'n': w.countedRuns})),
            const SizedBox(height: 4),
            Text(t('dk.wt.sub'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
            const SizedBox(height: 12),
            LayoutBuilder(builder: (context, c) {
              final cols = c.maxWidth >= 720 ? 4 : 2;
              final width = (c.maxWidth - (cols - 1) * 12) / cols;
              final tiles = [
                KpiTile(
                  label: t('dk.wt.writing'),
                  value: historyDuration(t, w.writingS),
                  hint: measuredAll ? t('dk.wt.writingHint') : t('dk.wt.partly', {'a': w.measuredRuns, 'b': w.countedRuns}),
                  accent: true,
                ),
                KpiTile(label: t('dk.wt.penUp'), value: historyDuration(t, w.penUpS), hint: t('dk.wt.penUpHint')),
                KpiTile(label: t('dk.wt.wait'), value: historyDuration(t, w.waitS), hint: t('dk.wt.waitHint')),
                KpiTile(
                  label: t('dk.wt.strokes'),
                  value: '${w.strokesWritten}',
                  hint: w.strokesPerMin == null ? t('dk.wt.total', {'d': historyDuration(t, w.durationS)})
                      : t('dk.wt.rate', {'n': w.strokesPerMin!.toStringAsFixed(1)}),
                ),
              ];
              return Wrap(spacing: 12, runSpacing: 12, children: [for (final k in tiles) SizedBox(width: width, child: k)]);
            }),
            if (w.firstWriteAt != null) ...[
              const SizedBox(height: 10),
              Text(
                t('dk.wt.span', {
                  'a': stamp.format(workshopTime(w.firstWriteAt!)),
                  'b': w.lastWriteAt == null ? '…' : stamp.format(workshopTime(w.lastWriteAt!)),
                }),
                style: const TextStyle(fontSize: 13, color: AppColors.textSecondary),
              ),
            ],
            const SizedBox(height: 12),
            for (final r in w.runs) _RunLine(run: r, stamp: stamp),
          ],
        ),
      ),
    );
  }
}

class _RunLine extends ConsumerWidget {
  final WritingRun run;
  final DateFormat stamp;
  const _RunLine({required this.run, required this.stamp});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    String d(double? s) => s == null ? '–' : historyDuration(t, s);
    final res = t('dk.hist.result.${run.result}');
    final parts = <String>[
      stamp.format(workshopTime(run.startedAt)),
      res == 'dk.hist.result.${run.result}' ? run.result : res,
      t('dk.hist.strokes', {'a': run.completedStrokes, 'b': run.totalStrokes}),
      if (run.measured)
        t('dk.wt.line', {'w': d(run.writingS), 'p': d(run.penUpS), 'x': d(run.waitS)})
      else
        t('dk.wt.lineOld', {'d': d(run.durationS)}),
      if (!run.counts) run.mode,
      if (run.backfilled) t('dk.hist.backfilled'),
    ];
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Text(parts.join(' · '), style: TextStyle(fontSize: 13, color: run.counts ? AppColors.textPrimary : AppColors.textTertiary)),
    );
  }
}
