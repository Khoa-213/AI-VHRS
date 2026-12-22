import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/providers.dart';
import '../../domain/activity.dart';
import '../../domain/job.dart';
import '../../domain/robot.dart';
import '../../i18n/tech_strings.dart';
import 'alert_bell.dart';
import 'job_widgets.dart';
import 'tech_ui.dart';

/// Connection chip colour: the link to the Robot Agent, kept apart from what the robot is doing.
Color robotLinkColor(String connection) => switch (connection) {
      'ONLINE' => AppColors.success,
      'OFFLINE' => AppColors.textSecondary,
      _ => AppColors.textTertiary,
    };

String robotLinkLabel(T t, String connection) => t('tw.link.${const ['ONLINE', 'OFFLINE'].contains(connection) ? connection : 'UNKNOWN'}');

Color alertLevelColor(int level) => level >= 4
    ? AppColors.alarm
    : level == 3
        ? AppColors.error
        : level == 2
            ? AppColors.warning
            : AppColors.textSecondary;

/// "My robots": the robots the Manager gave me (`GET /technician/robots`, migration 0032), with the line "Connected online / total
/// · Working active" above the cards. A card filters my jobs by that robot ([onPick]); [picked] is the robot filtered now.
class MyRobotsStrip extends ConsumerWidget {
  final int? picked;
  final ValueChanged<int?>? onPick;
  const MyRobotsStrip({super.key, this.picked, this.onPick});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final q = ref.watch(myRobotsProvider);
    final m = q.valueOrNull;

    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          // The summary goes under the title, not beside it: in Vietnamese it does not fit next to it on a phone.
          Text(t('tw.robots.title'), style: Theme.of(context).textTheme.headlineSmall),
          // One robot: its card says it all.
          if (m != null && m.total > 1) ...[
            const SizedBox(height: 4),
            MonoText(t('tw.robots.summary', {'online': m.online, 'total': m.total, 'active': m.active}), size: 13, color: AppColors.textSecondary),
          ],
          const SizedBox(height: 16),
          if (m == null && q.hasError) Text(techErrorText(t, q.error), style: const TextStyle(fontSize: 14, color: AppColors.error, height: 1.4)),
          if (m == null && !q.hasError) const LinearProgressIndicator(minHeight: 2),
          if (m != null && m.robots.isEmpty)
            Text(t('tw.robots.none'), style: const TextStyle(fontSize: 14, color: AppColors.textSecondary, height: 1.5)),
          if (m != null && m.robots.isNotEmpty)
            LayoutBuilder(builder: (context, c) {
              final cols = math.min(m.robots.length, c.maxWidth >= 1000 ? 3 : (c.maxWidth >= 600 ? 2 : 1));
              final width = (c.maxWidth - (cols - 1) * 12) / cols;
              return Wrap(
                spacing: 12,
                runSpacing: 12,
                children: [
                  for (final r in m.robots)
                    SizedBox(
                      width: width,
                      child: RobotCard(
                        robot: r,
                        selected: picked == r.robotId,
                        framed: m.robots.length > 1,
                        onTap: onPick == null ? null : () => onPick!(picked == r.robotId ? null : r.robotId),
                      ),
                    ),
                ],
              );
            }),
        ],
      ),
    );
  }
}

/// One of my robots: code, station and connection, then the job on it, which is what the technician came for: on ink while it is
/// being written, with how far it is and the way to Robot control. Its open alerts are one line that opens them (owner 2026-12-22:
/// no state chips, no agent modes). The backend's sentence shows only when it asks for a hand on the E-Stop.
class RobotCard extends ConsumerWidget {
  final RobotStatus robot;
  final bool selected;
  final VoidCallback? onTap;

  /// Off for the only robot: the card around it is frame enough.
  final bool framed;
  const RobotCard({super.key, required this.robot, this.selected = false, this.onTap, this.framed = true});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final r = robot;
    final danger = r.state == RobotHealth.danger;
    final urgent = danger || (r.active && !r.online);

    final identity = Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              MonoText(r.robotCode.isEmpty ? '#${r.robotId}' : r.robotCode, size: 18),
              if ((r.station ?? '').isNotEmpty) Text(r.station!, style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
            ],
          ),
        ),
        const SizedBox(width: 8),
        Flexible(
          child: Align(alignment: Alignment.topRight, child: StatusPill(robotLinkLabel(t, r.connection), robotLinkColor(r.connection))),
        ),
      ],
    );
    final notes = [
      if (danger || r.outOfService)
        Wrap(spacing: 6, runSpacing: 6, children: [
          if (danger) StatusPill(t('rb.state.DANGER'), AppColors.alarm),
          if (r.outOfService) StatusPill(t('tw.out.${r.robotStatus}'), r.robotStatus == 'BROKEN' ? AppColors.error : AppColors.warning),
        ]),
      // Written by the backend in Vietnamese only; shown as data.
      if (urgent && r.headline.isNotEmpty)
        Text(r.headline,
            style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: danger ? AppColors.alarm : AppColors.error, height: 1.4)),
      if (!r.online && r.lastSeenAt != null)
        Text('${t('rb.lastSeen')}: ${jobStamp(t, r.lastSeenAt!)}', style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
      if (r.alerts.isNotEmpty) _AlertsLine(count: r.alerts.length, level: r.level),
    ];
    final about = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [identity, for (final n in notes) ...[const SizedBox(height: 10), n]],
    );
    final work = r.jobId == null
        ? Text(t('dk.mr.noJob'), style: const TextStyle(fontSize: 14, color: AppColors.textSecondary))
        : _RobotJob(robot: r, jobId: r.jobId!);

    final box = framed || selected;
    final body = Container(
      padding: box ? const EdgeInsets.all(16) : EdgeInsets.zero,
      decoration: !box ? null : BoxDecoration(
        color: selected ? AppColors.surfaceVariant : AppColors.surface,
        borderRadius: BorderRadius.circular(TechRadius.card),
        border: Border.all(color: selected ? AppColors.ink : AppColors.border, width: selected ? 1.5 : 1),
      ),
      // One robot has the whole width: who it is on the left, its job beside it.
      child: LayoutBuilder(
        builder: (context, c) => c.maxWidth >= 680
            ? Row(children: [SizedBox(width: 280, child: about), const SizedBox(width: 24), Expanded(child: work)])
            : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [about, const SizedBox(height: 14), work]),
      ),
    );

    if (onTap == null) return body;
    return Semantics(
      button: true,
      selected: selected,
      child: MouseRegion(cursor: SystemMouseCursors.click, child: Pressable(onTap: onTap, semanticLabel: r.robotCode, child: body)),
    );
  }
}

/// "16 alerts, level 3": opens the same list as the bell.
class _AlertsLine extends ConsumerWidget {
  final int count, level;
  const _AlertsLine({required this.count, required this.level});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final color = alertLevelColor(level);
    final label = ref.watch(tProvider)('tw.alerts', {'n': count, 'level': level});
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      child: Pressable(
        onTap: () => showAlertList(context),
        semanticLabel: label,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 40),
          child: Row(
            children: [
              Icon(Icons.warning_amber_rounded, size: 18, color: color),
              const SizedBox(width: 8),
              Flexible(child: Text(label, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: color))),
              Icon(Icons.chevron_right_rounded, size: 18, color: color),
            ],
          ),
        ),
      ),
    );
  }
}

/// The job on a robot. Being written or paused: on ink, with its strokes and a button to Robot control.
class _RobotJob extends ConsumerWidget {
  static const _moving = {'WRITING', 'PAUSED', 'DANGER'};
  final RobotStatus robot;
  final int jobId;
  const _RobotJob({required this.robot, required this.jobId});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final j = (ref.watch(techJobsProvider).valueOrNull ?? const <TechJob>[]).where((j) => j.id == jobId).firstOrNull;
    final status = robot.jobStatus == null ? j?.status : JobStatus.parse(robot.jobStatus);
    final working = robot.active;
    final rehearsing = robot.openRun?.dryRun ?? false;

    int? stroke, total;
    var stopped = false;
    var paused = false;
    if (working && !rehearsing) {
      // The backend learns the strokes of a run when it is over; until then only the agent's live frames have them.
      final f = robot.online ? ref.watch(robotGlanceProvider(robot.robotId)).valueOrNull?.frame : null;
      final runs = ref.watch(jobWritingTimeProvider(jobId)).valueOrNull?.runs ?? const <WritingRun>[];
      if (f != null && f.jobId == jobId && f.totalStrokes > 0 && _moving.contains(f.state)) {
        (stroke, total) = (f.stroke, f.totalStrokes);
        paused = f.state == 'PAUSED';
      } else if (robot.openRun == null) {
        final last = runs.where((r) => r.counts).lastOrNull;
        if (last != null && last.result != 'OPEN' && last.totalStrokes > 0) {
          (stroke, total) = (last.completedStrokes, last.totalStrokes);
          stopped = last.completedStrokes < last.totalStrokes;
        }
      }
    }
    final fg = working ? AppColors.onInk : AppColors.textPrimary;
    final muted = working ? AppColors.onInkMuted : AppColors.textSecondary;
    final state = rehearsing
        ? t('dk.wt.rehearsing')
        : paused
            ? t('dk.wt.paused')
            : status == null
                ? null
                : jobStatusLabel(t, status);
    final code = j == null ? '' : (j.orderCode.isEmpty ? '${j.orderId}' : j.orderCode);
    final number = t('td.api.jobId', {'id': jobId});

    final facts = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(child: Text(code.isEmpty ? number : code, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600, color: fg))),
            if (state != null) ...[
              const SizedBox(width: 8),
              Flexible(
                child: Align(
                  alignment: Alignment.centerRight,
                  child: StatusPill(state, working ? AppColors.onInk : jobStatusColor(status ?? JobStatus.unknown)),
                ),
              ),
            ],
          ],
        ),
        if (j != null) ...[
          const SizedBox(height: 4),
          Text([number, jobStamp(t, j.slotStart), t('td.min', {'n': j.durationMin})].join(' · '), style: TextStyle(fontSize: 13, color: muted, height: 1.4)),
        ],
        if (stroke != null && total != null) ...[
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: Text(
                  stopped ? t('dk.mr.stoppedAt', {'n': stroke, 'm': total}) : '${t('rb.stroke')} $stroke / $total',
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: fg, fontFeatures: const [FontFeature.tabularFigures()]),
                ),
              ),
              const SizedBox(width: 8),
              MonoText('${(stroke / total * 100).floor()}%', size: 13, color: fg),
            ],
          ),
          const SizedBox(height: 6),
          Meter(stroke / total, color: AppColors.onInk, track: AppColors.primaryLight, height: 8, semanticLabel: t('rb.progress')),
        ],
      ],
    );
    final button = TechButton(
      t('dk.ws.openControl'),
      small: true,
      style: CustomButtonStyle.inverted,
      onPressed: () => context.go('${jobPath(jobId)}/control'),
    );

    return MouseRegion(
      cursor: SystemMouseCursors.click,
      child: Pressable(
        onTap: () => context.go(jobPath(jobId)),
        semanticLabel: '$number, ${state ?? ''}',
        child: Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(color: working ? AppColors.ink : AppColors.background, borderRadius: BorderRadius.circular(TechRadius.inner)),
          child: !working
              ? facts
              : LayoutBuilder(
                  builder: (context, c) => c.maxWidth >= 520
                      ? Row(children: [Expanded(child: facts), const SizedBox(width: 24), button])
                      : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [facts, const SizedBox(height: 14), button]),
                ),
        ),
      ),
    );
  }
}
