import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/network/network_exceptions.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/providers.dart';
import '../../data/tech_api.dart';
import '../../domain/job.dart';
import '../../domain/robot.dart';
import '../../i18n/tech_strings.dart';
import 'job_widgets.dart';
import 'tech_ui.dart';

/// Runs one write action. Answers true when the backend accepted it.
typedef TechRun = Future<bool> Function(Future<void> Function() action, {String? confirm});

Future<bool> confirmAction(BuildContext context, T t, String body) => showConfirm(
      context,
      title: t('dk.confirm.title'),
      body: body,
      confirm: t('dk.confirm.ok'),
      cancel: t('dk.confirm.cancel'),
    );

/// Asks the backend again for everything shown about a job.
Future<void> refreshJob(WidgetRef ref, int id) async {
  ref.invalidate(techJobsProvider);
  ref.invalidate(jobEventsProvider(id));
  ref.invalidate(jobPhotosProvider(id));
  ref.invalidate(jobCommandsProvider(id));
  ref.invalidate(jobWritingTimeProvider(id));
  try {
    // ignore: unused_result
    await ref.refresh(techJobProvider(id).future);
  } catch (_) {
    // The job's own provider now holds the error, and the page shows it.
  }
}

/// Downloads the job package and keeps it when its hash is right.
Future<void> downloadPackage(WidgetRef ref, int id) async {
  final holder = ref.read(verifiedPackageProvider(id).notifier);
  holder.state = null;
  holder.state = await ref.read(techApiProvider).downloadPackage(id);
}

/// Moves a SCHEDULED job to PREPARING, only when the technician asks for it (owner 2026-12-23). Attaches the
/// technician's only robot in service first when the job has none ([soleRobot]). Does nothing when the job is not ready.
/// A job off its schedule needs a reason: the backend says so, [askReason] asks for it, and no answer leaves the job as it was.
Future<void> prepareJob(WidgetRef ref, TechJob job, {RobotStatus? soleRobot, Future<String?> Function()? askReason}) async {
  if (job.status != JobStatus.scheduled) return;
  if (job.robotId == null && soleRobot == null) return;
  final api = ref.read(techApiProvider);
  if (job.robotId == null) await api.chooseRobot(job.id, soleRobot!.robotId);
  try {
    await api.prepare(job.id);
  } on ConflictException catch (e) {
    if (e.code != 'START_REASON_REQUIRED' || askReason == null) rethrow;
    final reason = await askReason();
    if (reason != null) await api.prepare(job.id, reason: reason);
  }
}

/// Why the job starts off its schedule; null when the technician changed their mind. The Manager is told the reason.
Future<String?> askStartReason(BuildContext context, T t, TechJob job) async {
  final early = job.slotState == 'WAITING';
  var text = '';
  return showDialog<String>(
    context: context,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, setInner) => Dialog(
        backgroundColor: AppColors.surface,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 440),
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(28),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(t(early ? 'dk.slot.earlyTitle' : 'dk.slot.orderTitle'), style: Theme.of(ctx).textTheme.headlineSmall),
                const SizedBox(height: 8),
                Text(t(early ? 'dk.slot.earlyBody' : 'dk.slot.orderBody', {'at': jobStamp(t, job.slotStart)}),
                    style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
                const SizedBox(height: 16),
                CustomTextField(
                    label: t('td.flow.reason'), maxLines: 2, maxLength: 500, autofocus: true, onChanged: (v) => setInner(() => text = v)),
                const SizedBox(height: 16),
                Wrap(
                  spacing: 12,
                  runSpacing: 8,
                  children: [
                    TechButton(t('td.flow.prepare'),
                        small: true, onPressed: text.trim().length < 5 ? null : () => Navigator.of(ctx).pop(text.trim())),
                    TechButton(t('dk.confirm.cancel'),
                        small: true, style: CustomButtonStyle.text, onPressed: () => Navigator.of(ctx).pop()),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    ),
  );
}

/// One write action at a time on a job (FE `JobWorkflow.run`): asks first when told to, reports
/// the outcome, and always loads the job again, since a network failure may come after the
/// server committed the change.
mixin JobRunner<W extends ConsumerStatefulWidget> on ConsumerState<W> {
  int get runnerJobId;

  bool flowBusy = false;
  String? flowError;

  Future<bool> run(Future<void> Function() action, {String? confirm}) async {
    if (flowBusy) return false;
    final t = ref.read(tProvider);
    if (confirm != null && !await confirmAction(context, t, confirm)) return false;
    if (!mounted) return false;
    setState(() {
      flowBusy = true;
      flowError = null;
    });
    var ok = false;
    String? error;
    try {
      await action();
      ok = true;
    } catch (e) {
      if (e is NetworkException && e.code == 'JOB_HASH_MISMATCH') {
        ref.read(verifiedPackageProvider(runnerJobId).notifier).state = null;
      }
      error = e is TechFlowError || e is NetworkException ? techErrorText(t, e) : t('dk.err.unknown');
    }
    if (!mounted) return ok;
    await refreshJob(ref, runnerJobId);
    if (!mounted) return ok;
    setState(() {
      flowBusy = false;
      flowError = error;
    });
    return ok;
  }
}

/// The action going on, or why the last one failed. A success says nothing (owner 2026-12-22): the page shows its result.
class FlowMessages extends ConsumerWidget {
  final bool busy;
  final String? error;
  const FlowMessages({super.key, required this.busy, this.error});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final text = error ?? (busy ? t('td.flow.working') : null);
    if (text == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Semantics(
        liveRegion: true,
        child: Text(
          text,
          style: TextStyle(fontSize: 14, height: 1.4, color: error != null ? AppColors.error : AppColors.textSecondary),
        ),
      ),
    );
  }
}

/// A dropdown with a label, in the app's field style.
class FlowSelect<V> extends StatelessWidget {
  final String label;
  final V value;
  final Map<V, String> options;
  final ValueChanged<V>? onChanged;
  const FlowSelect({super.key, required this.label, required this.value, required this.options, this.onChanged});

  @override
  Widget build(BuildContext context) => DropdownButtonFormField<V>(
        key: ValueKey(value),
        initialValue: value,
        isExpanded: true,
        decoration: InputDecoration(labelText: label),
        items: [
          for (final e in options.entries)
            DropdownMenuItem(value: e.key, child: Text(e.value, overflow: TextOverflow.ellipsis)),
        ],
        onChanged: onChanged == null ? null : (v) => onChanged!(v as V),
      );
}
