import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../i18n/tech_strings.dart';
import 'job_widgets.dart';

/// How the last run ended, in a few lines instead of the agent's raw answer (owner 2026-12-24). [last] is `status.last` of the
/// Robot Agent, with its `result` (`RunResult` in robot_agent). A value the agent did not send has no line.
class LastRunSummary extends ConsumerWidget {
  final Map<String, dynamic> last;
  const LastRunSummary({super.key, required this.last});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final r = last['result'];
    if (r is! Map<String, dynamic>) return const SizedBox.shrink();
    double? number(Object? v) => v is num ? v.toDouble() : null;
    DateTime? clock(Object? v) => v is num ? DateTime.fromMillisecondsSinceEpoch((v * 1000).round(), isUtc: true) : null;

    final state = '${r['state']}';
    final dry = last['dry_run'] == true || state == 'DRY_RUN_DONE';
    final duration = number(r['duration_s']);
    final writing = number(r['writing_s']) ?? 0, penUp = number(r['pen_up_s']) ?? 0, wait = number(r['wait_s']) ?? 0;
    final from = clock(r['first_write_at']), to = clock(r['last_write_at']);
    final reason = [
      if ('${r['reason'] ?? ''}'.isNotEmpty) '${r['reason']}',
      if (r['fault'] != null) '(${r['fault']})',
    ].join(' ');
    final force = r['force_summary'];
    final mean = force is Map ? number(force['f_mean']) : null, max = force is Map ? number(force['f_max']) : null;

    const plain = TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.5);
    const strong = TextStyle(fontSize: 13, color: AppColors.textPrimary, height: 1.5);
    const problem = TextStyle(fontSize: 13, color: AppColors.error, height: 1.5);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          [
            t(dry ? 'dk.hist.kind.dry' : 'dk.hist.kind.write'),
            t('dk.hist.result.$state'),
            if (r['completed_strokes'] != null && r['total_strokes'] != null)
              t('dk.hist.strokes', {'a': r['completed_strokes'], 'b': r['total_strokes']}),
            if (duration != null && duration > 0) historyDuration(t, duration),
          ].join(' · '),
          style: strong,
        ),
        if (reason.isNotEmpty) SelectableText(reason, style: problem),
        // The same number the "Resume from stroke" box takes.
        if (r['interrupted_stroke'] != null) Text(t('dk.last.stoppedAt', {'n': r['interrupted_stroke']}), style: problem),
        if (!dry && writing > 0)
          Text(
            [
              t('dk.last.writing', {'d': historyDuration(t, writing)}),
              t('dk.last.penUp', {'d': historyDuration(t, penUp)}),
              if (wait >= 1) t('dk.last.wait', {'d': historyDuration(t, wait)}),
            ].join(' · '),
            style: plain,
          ),
        if (!dry && from != null && to != null) Text(t('dk.last.clock', {'from': jobStamp(t, from), 'to': jobStamp(t, to)}), style: plain),
        if (mean != null && max != null)
          Text(t('dk.last.force', {'mean': mean.toStringAsFixed(2), 'max': max.toStringAsFixed(2)}), style: plain),
      ],
    );
  }
}
