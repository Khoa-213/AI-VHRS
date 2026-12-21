import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../data/providers.dart';
import '../../i18n/tech_strings.dart';
import 'tech_ui.dart';

/// Runs an action on the job with the pane's busy flag and error line ([JobRunner.run]).
typedef JobRun = Future<bool> Function(Future<void> Function() action, {String? confirm});

/// Writing done. Materials are managed by people outside the app (owner 2026-12-21): no stock is taken, returned or
/// counted here, so the card only records that the job is written.
class FinishCard extends ConsumerWidget {
  final int jobId;
  final bool disabled;
  final JobRun run;
  const FinishCard({super.key, required this.jobId, required this.disabled, required this.run});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('td.flow.finish')),
          Text(t('td.flow.finishHelp'), style: const TextStyle(fontSize: 13, height: 1.4, color: AppColors.textSecondary)),
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.centerLeft,
            child: TechButton(
              t('td.flow.finish'),
              small: true,
              onPressed: disabled
                  ? null
                  : () => run(() => ref.read(techApiProvider).finish(jobId), confirm: t('td.flow.confirmFinish')),
            ),
          ),
        ],
      ),
    );
  }
}
