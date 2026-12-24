import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/network/network_exceptions.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/tech_api.dart';
import '../../domain/job.dart';
import '../../domain/robot.dart';
import '../../i18n/tech_strings.dart';
import 'tech_ui.dart';

String jobPath(int id) => '/tech/jobs/$id';

/// The workshop's clock (Vietnam, UTC+7), whatever the device is set to, as the FE shows it.
DateTime workshopTime(DateTime d) => d.toUtc().add(const Duration(hours: 7));

String jobStamp(T t, DateTime d) => DateFormat('HH:mm dd/MM', t.locale).format(workshopTime(d));

/// `2 min 17 s`, in the reader's language.
String historyDuration(T t, double? s) {
  if (s == null) return '–';
  final total = s.round();
  final h = total ~/ 3600, m = (total % 3600) ~/ 60, sec = total % 60;
  if (h > 0) return t('dk.hist.hm', {'h': h, 'm': m});
  if (m > 0) return t('dk.hist.ms', {'m': m, 's': sec});
  return t('dk.hist.s', {'s': sec});
}

Color jobStatusColor(JobStatus s) => switch (s) {
      JobStatus.written || JobStatus.writing || JobStatus.paused || JobStatus.preparing => AppColors.ink,
      JobStatus.photoUploaded || JobStatus.done => AppColors.success,
      JobStatus.failed => AppColors.error,
      JobStatus.rewriteRequired => AppColors.warning,
      JobStatus.scheduled || JobStatus.cancelled || JobStatus.unknown => AppColors.textSecondary,
    };

/// The job's robot, or "No robot chosen" while the technician has not picked one (migration 0032).
String jobRobotLabel(T t, TechJob j) => j.robotId == null ? t('tw.noRobot') : (j.robotCode.isEmpty ? '#${j.robotId}' : j.robotCode);

String jobStatusLabel(T t, JobStatus s) => s == JobStatus.unknown ? t('td.api.unavailable') : t('js.${s.code}');

/// What the job's pill says: a missed slot replaces "Scheduled", which the technician can no longer act on.
String jobStateLabel(T t, TechJob j) => j.isMissed ? t('dk.slot.MISSED') : jobStatusLabel(t, j.status);

class JobStatusPill extends ConsumerWidget {
  final TechJob job;
  final bool onInk;
  const JobStatusPill(this.job, {super.key, this.onInk = false});

  @override
  Widget build(BuildContext context, WidgetRef ref) => StatusPill(jobStateLabel(ref.watch(tProvider), job),
      onInk ? AppColors.onInk : (job.isMissed ? AppColors.error : jobStatusColor(job.status)));
}

Color robotHealthColor(RobotHealth s) => switch (s) {
      RobotHealth.danger => AppColors.alarm,
      RobotHealth.pausedSafe => AppColors.warning,
      RobotHealth.idle => AppColors.success,
      RobotHealth.preparing || RobotHealth.writing => AppColors.ink,
      RobotHealth.offline || RobotHealth.unknown => AppColors.textSecondary,
    };

/// Text for an API failure. Known codes are translated; any other refusal shows the backend's
/// own message, so a code nobody mapped yet still says something useful.
String techErrorText(T t, Object? e) {
  if (e is TechFlowError) return t(e.key);
  if (e is! NetworkException) return t('dk.err.unknown');
  if (e is NotFoundException) return t('td.api.notFound');
  final key = 'td.flow.error.${e.code}';
  if (techDictionaries[t.lang]!.containsKey(key)) return t(key);
  return switch (e) {
    TimeoutException() => t('dk.err.timeout'),
    NoInternetException() => t('dk.err.offline'),
    ServerException() => t('dk.err.server'),
    TooManyAttemptsException() => t('dk.err.rate'),
    CancelException() || UnknownException() => t('dk.err.unknown'),
    _ => e.message,
  };
}

/// Loading and retry feedback. A failed refresh never reads as an empty job queue.
class JobFeedback extends ConsumerWidget {
  final bool loading;
  final Object? error;
  final VoidCallback retry;
  const JobFeedback({super.key, required this.loading, required this.error, required this.retry});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    if (error != null) {
      return Padding(
        padding: const EdgeInsets.only(bottom: 16),
        child: TechCard(
          padding: const EdgeInsets.all(16),
          child: Wrap(
            spacing: 16,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Semantics(
                liveRegion: true,
                child: Text(techErrorText(t, error), style: const TextStyle(fontSize: 14, color: AppColors.error, height: 1.4)),
              ),
              TechButton(t('td.api.reload'), small: true, style: CustomButtonStyle.outline, onPressed: retry),
            ],
          ),
        ),
      );
    }
    if (!loading) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Row(
        children: [
          const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
          const SizedBox(width: 12),
          Text(t('co.loading'), style: const TextStyle(fontSize: 14, color: AppColors.textSecondary)),
        ],
      ),
    );
  }
}

/// One job as a row: code, status, then number, start and duration. The job being written is on ink, so it is found at once in a
/// long list (owner 2026-12-22).
class JobRow extends ConsumerWidget {
  final TechJob job;
  /// Keeps the job list's filter when a row opens the job from there.
  final String query;
  const JobRow({super.key, required this.job, this.query = ''});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final j = job;
    final code = j.orderCode.isEmpty ? '${j.orderId}' : j.orderCode;
    final writing = j.status == JobStatus.writing;
    final facts = [
      t('td.api.jobId', {'id': j.id}),
      if (j.isRewrite) t('wk.rewrite'),
      jobRobotLabel(t, j),
      jobStamp(t, j.slotStart),
      t('td.min', {'n': j.durationMin}),
      if (const ['LATE', 'OVERRUN'].contains(j.slotState)) t('dk.slot.${j.slotState}'),
    ].join(' · ');
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: MouseRegion(
        cursor: SystemMouseCursors.click,
        child: Pressable(
          onTap: () => context.go(j.status == JobStatus.written ? '/tech/qc/${j.id}' : '${jobPath(j.id)}$query'),
          semanticLabel: '$code, ${jobStateLabel(t, j)}',
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
            decoration: BoxDecoration(
              color: writing ? AppColors.ink : AppColors.background,
              borderRadius: BorderRadius.circular(TechRadius.inner),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(code,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: writing ? AppColors.onInk : AppColors.textPrimary)),
                    ),
                    const SizedBox(width: 8),
                    Flexible(child: Align(alignment: Alignment.centerRight, child: JobStatusPill(j, onInk: writing))),
                  ],
                ),
                const SizedBox(height: 4),
                Text(facts, style: TextStyle(fontSize: 12, color: writing ? AppColors.onInkMuted : AppColors.textSecondary, height: 1.4)),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
