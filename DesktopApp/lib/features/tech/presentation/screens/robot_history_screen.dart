import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/providers.dart';
import '../../domain/activity.dart';
import '../../i18n/tech_strings.dart';
import '../widgets/job_widgets.dart';
import '../widgets/robot_charts.dart';
import '../widgets/tech_shell.dart';
import '../widgets/tech_ui.dart';

/// What my robots really did (owner 2026-11-30: "không biết được robot đã làm được những gì"): every run (writing, pen-up
/// rehearsal, refused), every pen move to the start or down to a sheet corner, and every run command the agent refused, newest
/// first, with what the REAL arm did per workshop day. Read from the backend (`GET /technician/robot-activity`).
class RobotHistoryScreen extends ConsumerStatefulWidget {
  /// Open on the charts (`/tech/history?view=charts`) instead of the list.
  final bool charts;
  const RobotHistoryScreen({super.key, this.charts = false});

  @override
  ConsumerState<RobotHistoryScreen> createState() => _RobotHistoryScreenState();
}

const historyDays = [7, 30, 90];

class _RobotHistoryScreenState extends ConsumerState<RobotHistoryScreen> {
  int _days = 30;
  bool _realOnly = true;
  late bool _charts = widget.charts;
  ActivityPage? _first;
  final List<ActivityItem> _items = [];
  int _page = 1;
  bool _loading = false;
  Object? _error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_charts) _load(reset: true);
    });
  }

  /// List or charts; the list is asked for the first time it is shown.
  void _setView(bool charts) {
    setState(() => _charts = charts);
    if (!charts && _first == null) _load(reset: true);
  }

  Future<void> _load({required bool reset}) async {
    if (_loading) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    final page = reset ? 1 : _page + 1;
    final today = workshopTime(DateTime.now());
    try {
      final r = await ref.read(robotApiProvider).activity(
            realOnly: _realOnly,
            since: today.subtract(Duration(days: _days - 1)),
            until: today,
            page: page,
          );
      if (!mounted) return;
      setState(() {
        if (reset) {
          _items.clear();
          _first = r;
        }
        _items.addAll(r.items);
        _page = page;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  void _setDays(int d) {
    if (d == _days) return;
    setState(() => _days = d);
    _load(reset: true);
  }

  void _setReal(bool v) {
    setState(() => _realOnly = v);
    _load(reset: true);
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final first = _first;
    final more = first != null && _items.length < first.total;
    return TechPage(
      title: t('dk.hist.title'),
      subtitle: t('dk.hist.subtitle'),
      actions: [
        SegmentedButton<bool>(
          segments: [
            ButtonSegment(value: false, icon: const Icon(Icons.list_rounded, size: 18), label: Text(t('dk.hist.view.list'))),
            ButtonSegment(value: true, icon: const Icon(Icons.bar_chart_rounded, size: 18), label: Text(t('dk.hist.view.charts'))),
          ],
          selected: {_charts},
          showSelectedIcon: false,
          onSelectionChanged: (v) => _setView(v.first),
        ),
        if (!_charts)
          TechButton(t('td.api.reload'), small: true, style: CustomButtonStyle.outline, onPressed: _loading ? null : () => _load(reset: true)),
      ],
      body: _charts ? const RobotChartsView() : Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          JobFeedback(loading: _loading && first == null, error: _error, retry: () => _load(reset: true)),
          TechCard(
            padding: const EdgeInsets.all(16),
            child: Wrap(
              spacing: 8,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                for (final d in historyDays)
                  ChoiceChip(label: Text(t('dk.hist.days', {'n': d})), selected: _days == d, onSelected: (_) => _setDays(d)),
                const SizedBox(width: 12),
                FilterChip(label: Text(t('dk.hist.realOnly')), selected: _realOnly, onSelected: _setReal),
              ],
            ),
          ),
          if (first != null) ...[
            const SizedBox(height: 16),
            _Totals(totals: first.real),
            if (first.byDay.isNotEmpty) ...[
              const SizedBox(height: 16),
              _Days(days: first.byDay),
            ],
            const SizedBox(height: 16),
            TechCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  CardHead(t('dk.hist.list'), tag: '${first.total}'),
                  const SizedBox(height: 8),
                  if (_items.isEmpty)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Text(t('dk.hist.empty'), style: const TextStyle(fontSize: 14, color: AppColors.textSecondary)),
                    ),
                  for (final it in _items) _Row(item: it),
                  if (more)
                    Padding(
                      padding: const EdgeInsets.only(top: 12),
                      child: Align(
                        alignment: Alignment.centerLeft,
                        child: TechButton(t('dk.hist.more'), small: true, style: CustomButtonStyle.outline,
                            onPressed: _loading ? null : () => _load(reset: false)),
                      ),
                    ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

String historyDuration(T t, double? s) {
  if (s == null) return '–';
  final total = s.round();
  final h = total ~/ 3600, m = (total % 3600) ~/ 60, sec = total % 60;
  if (h > 0) return t('dk.hist.hm', {'h': h, 'm': m});
  if (m > 0) return t('dk.hist.ms', {'m': m, 's': sec});
  return t('dk.hist.s', {'s': sec});
}

class _Totals extends ConsumerWidget {
  final ActivityTotals totals;
  const _Totals({required this.totals});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final tiles = [
      KpiTile(label: t('dk.hist.k.strokes'), value: '${totals.strokesWritten}', hint: t('dk.hist.k.strokesHint'), accent: true),
      KpiTile(label: t('dk.hist.k.writes'), value: '${totals.writeRuns}', hint: historyDuration(t, totals.writeSeconds)),
      KpiTile(label: t('dk.hist.k.dry'), value: '${totals.dryRuns}', hint: t('dk.hist.k.dryHint')),
      KpiTile(label: t('dk.hist.k.pen'), value: '${totals.penMoves}', hint: t('dk.hist.k.penHint')),
      KpiTile(label: t('dk.hist.k.problems'), value: '${totals.refused + totals.faults}', hint: t('dk.hist.k.problemsHint')),
    ];
    return LayoutBuilder(builder: (context, c) {
      final cols = c.maxWidth >= 1000 ? 5 : (c.maxWidth >= 620 ? 3 : 2);
      final w = (c.maxWidth - (cols - 1) * 12) / cols;
      return Wrap(spacing: 12, runSpacing: 12, children: [for (final k in tiles) SizedBox(width: w, child: k)]);
    });
  }
}

class _Days extends ConsumerWidget {
  final List<ActivityTotals> days;
  const _Days({required this.days});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    const head = TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: AppColors.textSecondary);
    return TechCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          CardHead(t('dk.hist.byDay')),
          const SizedBox(height: 8),
          Table(
            columnWidths: const {0: FlexColumnWidth(1.4)},
            defaultVerticalAlignment: TableCellVerticalAlignment.middle,
            children: [
              TableRow(children: [
                Text(t('dk.hist.d.date'), style: head),
                Text(t('dk.hist.k.writes'), style: head),
                Text(t('dk.hist.k.strokes'), style: head),
                Text(t('dk.hist.d.time'), style: head),
                Text(t('dk.hist.k.dry'), style: head),
                Text(t('dk.hist.k.pen'), style: head),
              ]),
              for (final d in days)
                TableRow(children: [
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    child: Text(DateFormat('EEE dd/MM', t.locale).format(DateTime.parse(d.date!)),
                        style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
                  ),
                  MonoText('${d.writeRuns}'),
                  MonoText('${d.strokesWritten}'),
                  MonoText(historyDuration(t, d.writeSeconds), weight: FontWeight.w500),
                  MonoText('${d.dryRuns}', weight: FontWeight.w500),
                  MonoText('${d.penMoves}', weight: FontWeight.w500),
                ]),
            ],
          ),
        ],
      ),
    );
  }
}

/// One thing the robot did.
class _Row extends ConsumerWidget {
  final ActivityItem item;
  const _Row({required this.item});

  (IconData, String) _what(T t) => switch (item.kind) {
        ActivityKind.write => (Icons.edit_note_rounded, t('dk.hist.kind.write')),
        ActivityKind.dryRun => (Icons.flight_rounded, t('dk.hist.kind.dry')),
        ActivityKind.refused => (Icons.block_rounded, t('dk.hist.kind.refused')),
        ActivityKind.penToStart => (Icons.my_location_rounded, t('dk.hist.kind.start')),
        ActivityKind.penToCorner => (Icons.crop_free_rounded, t('dk.hist.kind.corner', {'c': item.corner ?? ''})),
        ActivityKind.commandRefused => (Icons.do_not_disturb_on_outlined, t('dk.hist.kind.cmdRefused')),
        ActivityKind.unknown => (Icons.help_outline_rounded, item.kind.code),
      };

  Color _tone() => switch (item.result) {
        'DONE' || 'DRY_RUN_DONE' => AppColors.success,
        'STOPPED' || 'NOT_MOVED' || 'OPEN' || 'PENDING' || 'DELIVERED' => AppColors.warning,
        _ => AppColors.error,
      };

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final (icon, label) = _what(t);
    final facts = <String>[
      DateFormat('HH:mm dd/MM', t.locale).format(workshopTime(item.at)),
      item.robotCode,
      if (item.orderCode != null) item.orderCode!,
      if (item.totalStrokes != null && item.totalStrokes! > 0) t('dk.hist.strokes', {'a': item.completedStrokes ?? 0, 'b': item.totalStrokes}),
      if (item.durationS != null) historyDuration(t, item.durationS),
      if (item.writingS != null) t('dk.wt.pen', {'d': historyDuration(t, item.writingS)}),
      if (item.distanceMm != null) '${item.distanceMm!.toStringAsFixed(1)} mm',
      if (item.by != null) item.by!,
    ];
    return InkWell(
      onTap: item.jobId == null ? null : () => context.go('/tech/jobs/${item.jobId}'),
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 10),
        decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: AppColors.divider))),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, size: 22, color: item.real ? AppColors.textPrimary : AppColors.textTertiary),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Wrap(
                    spacing: 8,
                    runSpacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Text(label, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
                      StatusPill(t('dk.hist.result.${item.result}') == 'dk.hist.result.${item.result}'
                          ? item.result
                          : t('dk.hist.result.${item.result}'), _tone()),
                      if (item.mode != null && !item.real) TagText(item.mode!),
                      if (item.backfilled) TagText(t('dk.hist.backfilled')),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Text(facts.join(' · '), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
                  if (item.reason != null && item.reason!.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 2),
                      child: Text(item.reason!, style: const TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4)),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
