import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../data/providers.dart';
import '../../domain/activity.dart';
import '../../domain/robot.dart';
import '../../i18n/tech_strings.dart';
import 'job_widgets.dart';
import 'tech_ui.dart';

/// `05:46`, or `1:05:46` from one hour on.
String runClock(double? seconds) {
  if (seconds == null) return '–';
  final s = seconds.floor();
  String two(int v) => v.toString().padLeft(2, '0');
  return s >= 3600 ? '${s ~/ 3600}:${two(s % 3600 ~/ 60)}:${two(s % 60)}' : '${two(s ~/ 60)}:${two(s % 60)}';
}

/// How far the robot is with this job and how long the run has taken (owner 2026-12-22: one box with the progress bar and a
/// running clock, no tiles). The clock is the whole run as the agent measures it, pauses included, and goes on by itself
/// between two frames; it stands still while the robot cannot be reached. With no run going on it shows the last one.
/// Beside it, how long the run should take ([expectedSeconds]): a fixed number, set by the LOAD (owner 2026-12-22).
class WritingTimeCard extends ConsumerStatefulWidget {
  final int jobId;

  /// Live frames of the job's robot; null when the job has no robot.
  final ProviderListenable<AsyncValue<LiveView>>? live;

  /// The job's robot commands, newest first: the LOAD says how long the job takes, a RUN at which stroke it goes on.
  final List<RobotCommand> commands;

  /// A button on the right of the clock ("Writing done").
  final Widget? action;
  const WritingTimeCard({super.key, required this.jobId, this.live, this.commands = const [], this.action});

  @override
  ConsumerState<WritingTimeCard> createState() => _WritingTimeCardState();
}

class _WritingTimeCardState extends ConsumerState<WritingTimeCard> {
  static const _running = {'WRITING', 'DRY_RUN', 'PAUSED', 'DANGER'};

  Timer? _timer;
  String? _run;
  double? _measured;
  double? _shown;

  /// The rehearsal seen last: once paused and resumed, the agent reports it as WRITING.
  String? _dryRun;

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  void _stopClock() {
    _timer?.cancel();
    _timer = null;
  }

  /// The seconds to show for the run going on, from what the agent measured so far.
  double? _clock(String run, double? measured, {required bool ticking}) {
    if (run != _run) {
      _stopClock();
      _run = run;
      _measured = _shown = null;
    }
    if (measured != null && measured != _measured) {
      _measured = measured;
      _shown = _shown == null || measured > _shown! ? measured : _shown; // never back
      _stopClock(); // counts one second from this number
    }
    if (!ticking || _shown == null) {
      _stopClock();
    } else {
      _timer ??= Timer.periodic(const Duration(seconds: 1), (_) => setState(() => _shown = _shown! + 1));
    }
    return _shown;
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final w = ref.watch(jobWritingTimeProvider(widget.jobId)).valueOrNull;
    final view = widget.live == null ? null : ref.watch(widget.live!).valueOrNull;
    final counted = [for (final r in w?.runs ?? const <WritingRun>[]) if (r.counts) r];

    final last = counted.lastOrNull;
    final open = w?.openRun;
    var frame = view?.frame;
    if (frame != null && (frame.jobId != widget.jobId || frame.totalStrokes <= 0)) frame = null;
    if (frame?.state == 'DRY_RUN') _dryRun = frame!.runId ?? '';
    final dry = frame != null && (frame.state.startsWith('DRY_RUN') || (_dryRun != null && _dryRun == (frame.runId ?? '')));
    final going = frame != null && _running.contains(frame.state);
    // A frame of a run that is over says nothing the closed run does not say better.
    final closed = frame?.runId != null && counted.any((r) => r.runId == frame!.runId && r.result != 'OPEN');
    if (closed || (frame != null && !going && dry && last != null)) frame = null;

    final online = view?.live.online ?? false;
    final String status;
    final double? seconds;
    final int? stroke, total;
    if (frame != null) {
      final parts = [frame.writingS, frame.penUpS, frame.waitS];
      final measured = parts.contains(null) ? null : parts.fold<double>(0, (a, b) => a + b!);
      seconds = _clock(frame.runId ?? open?.runId ?? 'live', measured, ticking: going && online);
      stroke = frame.stroke;
      total = frame.totalStrokes;
      status = going && !online
          ? t('dk.wt.offline')
          : frame.state == 'PAUSED'
              ? t('dk.wt.paused')
              : going
                  ? t(dry ? 'dk.wt.rehearsing' : 'dk.wt.writing')
                  : dry
                      ? t('dk.wt.rehearsed')
                      : t('dk.hist.result.${frame.state}');
    } else {
      _stopClock();
      seconds = last?.result == 'OPEN' ? null : last?.durationS;
      stroke = last == null || last.result == 'OPEN' ? null : last.completedStrokes;
      total = last?.totalStrokes;
      status = last == null
          ? t('dk.wt.none')
          : last.result == 'OPEN' && !online
              ? t('dk.wt.offline')
              : t('dk.hist.result.${last.result}');
    }
    // A rehearsal has its own speed. A run that goes on from a stroke takes its share of the whole; unknown share, no number.
    final whole = dry && frame != null ? null : expectedSeconds(widget.commands, strokes: total);
    final shown = frame == null ? last : open;
    final from = shown == null ? (last == null ? 0 : null) : w!.startStroke(shown, widget.commands);
    final expected = whole == null || from == null ? null : (total == null || total == 0 ? whole : whole * (total - from) / total);
    final value = stroke == null || total == null || total == 0 ? 0.0 : (stroke / total).clamp(0.0, 1.0);

    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: TechCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            CardHead(t('dk.wt.title'), tag: status),
            // The button goes under the clock where it does not fit beside it.
            Wrap(
              spacing: 24,
              runSpacing: 8,
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Wrap(
                  spacing: 14,
                  crossAxisAlignment: WrapCrossAlignment.end,
                  children: [
                    Text.rich(
                      TextSpan(children: [
                        TextSpan(text: runClock(seconds)),
                        if (expected != null)
                          TextSpan(text: ' / ~${runClock(expected)}', style: const TextStyle(color: AppColors.textSecondary, fontSize: 32)),
                      ]),
                      style: const TextStyle(
                        fontSize: 48,
                        fontWeight: FontWeight.w600,
                        color: AppColors.textPrimary,
                        fontFeatures: [FontFeature.tabularFigures()],
                      ),
                    ),
                    Padding(
                      padding: const EdgeInsets.only(bottom: 12),
                      child: Text(t(expected == null ? 'dk.wt.elapsed' : 'dk.wt.ofExpected'),
                          style: const TextStyle(fontSize: 14, color: AppColors.textSecondary)),
                    ),
                  ],
                ),
                ?widget.action,
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                // Floor: 100% only when every stroke is written.
                MonoText('${(value * 100).floor()}%', size: 16),
                const Spacer(),
                Text(
                  '${t('rb.stroke')} ${stroke ?? '–'} / ${total ?? '–'}',
                  style: const TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w600,
                    color: AppColors.textSecondary,
                    fontFeatures: [FontFeature.tabularFigures()],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Meter(value, height: 10, color: AppColors.success, semanticLabel: t('rb.progress')),
          ],
        ),
      ),
    );
  }
}
