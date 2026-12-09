import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart' hide TextDirection;

import '../../../../core/constants/app_colors.dart';
import '../../data/providers.dart';
import '../../domain/charts.dart';
import '../../i18n/tech_strings.dart';
import 'job_widgets.dart';
import 'tech_ui.dart';

/// The robot log as charts (`GET /technician/robot-charts`, FE_API_GUIDE 7f.1). One chart form per job (owner
/// 2026-12-07, reference sheet "line, bar, donut, sparklines, heatmap"):
/// - sparkline cards: the period totals, each with its day-by-day trend;
/// - line: strokes written per day;
/// - donut: how the runs ended;
/// - grouped bars: runs per day, finished next to not finished;
/// - ring gauges: how much finished (commands, strokes of real runs, alerts dealt with);
/// - horizontal bars: commands by kind (done / failed) and the five most frequent alerts;
/// - stacked bars: alerts per day by level;
/// - heatmap: today's strokes by hour and ten minutes.
/// Drawn here, no chart package; the line, bars and heatmap show their numbers on hover.
const chartDays = [7, 14, 30];

class RobotChartsView extends ConsumerStatefulWidget {
  const RobotChartsView({super.key});

  @override
  ConsumerState<RobotChartsView> createState() => _RobotChartsViewState();
}

class _RobotChartsViewState extends ConsumerState<RobotChartsView> {
  int _days = 7;
  int? _robotId;
  RobotCharts? _data;
  bool _loading = false;
  Object? _error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  Future<void> _load() async {
    if (_loading) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final r = await ref.read(robotApiProvider).charts(days: _days, robotId: _robotId);
      if (mounted) setState(() => _data = r);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  void _set({int? days, int? robot, bool robotChanged = false}) {
    setState(() {
      if (days != null) _days = days;
      if (robotChanged) _robotId = robot;
    });
    _load();
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final robots = ref.watch(myRobotsProvider).valueOrNull?.robots ?? const [];
    final d = _data;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            _PillGroup(
              children: [
                for (final n in chartDays)
                  _PillTab(
                    label: t('dk.hist.days', {'n': n}),
                    selected: _days == n,
                    onTap: () => _set(days: n),
                  ),
              ],
            ),
            _PillGroup(
              children: [
                DropdownButtonHideUnderline(
                  child: DropdownButton<int?>(
                    value: robots.any((r) => r.robotId == _robotId) ? _robotId : null,
                    borderRadius: BorderRadius.circular(14),
                    padding: const EdgeInsets.symmetric(horizontal: 12),
                    style: const TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                      color: AppColors.textPrimary,
                      fontFamily: 'BeVietnamPro',
                    ),
                    items: [
                      DropdownMenuItem<int?>(value: null, child: Text(t('dk.ch.allRobots'))),
                      for (final r in robots) DropdownMenuItem<int?>(value: r.robotId, child: Text(r.robotCode)),
                    ],
                    onChanged: (v) => _set(robot: v, robotChanged: true),
                  ),
                ),
              ],
            ),
            _PillGroup(
              children: [
                _PillTab(label: t('td.api.reload'), icon: Icons.refresh_rounded, selected: false, onTap: _loading ? null : _load),
              ],
            ),
          ],
        ),
        const SizedBox(height: 10),
        Text(t('dk.ch.scope'), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
        const SizedBox(height: 20),
        JobFeedback(loading: _loading && d == null, error: _error, retry: _load),
        if (d != null) ..._charts(t, d),
      ],
    );
  }

  List<Widget> _charts(T t, RobotCharts d) {
    String pct(int a, int b) => b == 0 ? '–' : '${(a * 100 / b).round()}%';
    final today = d.daily.isEmpty ? null : d.daily.last;
    // today's commands, added up slot by slot, as the commands card's trend
    var sum = 0;
    final cmdsToday = [
      for (var i = 0; i <= math.min(d.nowSlot, d.slotCommandsDone.length - 1); i++) sum += d.slotCommandsDone[i],
    ];
    return [
      _Grid(
        min: 230,
        children: [
          _SparkCard(
            label: t('dk.ch.k.runs'),
            value: '${d.runsTotal}',
            chip: t('dk.ch.k.runsHint', {'p': pct(d.runsDone, d.runsTotal)}),
            chipColor: AppColors.success,
            trend: [for (final x in d.daily) x.runCount],
          ),
          _SparkCard(
            label: t('dk.hist.k.strokes'),
            value: NumberFormat.decimalPattern(t.locale).format(d.strokesWritten),
            chip: t('dk.ch.hero.today', {'n': today?.strokes ?? 0}),
            trend: [for (final x in d.daily) x.strokes],
          ),
          _SparkCard(
            label: t('dk.ch.k.cmds'),
            value: '${d.commandsTotal}',
            chip: t('dk.ch.k.cmdsHint', {'n': d.commandsFailed}),
            chipColor: d.commandsFailed > 0 ? AppColors.error : null,
            trend: cmdsToday,
          ),
          _SparkCard(
            label: t('dk.ch.k.alerts'),
            value: '${d.alertsTotal}',
            chip: t('dk.ch.k.alertsHint', {'n': d.alertsOpen}),
            chipColor: d.alertsOpen > 0 ? AppColors.warning : null,
            trend: [for (final x in d.daily) x.alertCount],
          ),
        ],
      ),
      const SizedBox(height: _gap),
      _Split(
        flex: const [3, 2],
        height: 360,
        children: [
          _StrokesLine(data: d),
          _ResultDonut(data: d),
        ],
      ),
      const SizedBox(height: _gap),
      _Split(
        flex: const [3, 2],
        height: 360,
        children: [
          _RunsBars(days: d.daily),
          _AlertsPanel(data: d),
        ],
      ),
      const SizedBox(height: _gap),
      _Split(
        flex: const [2, 3],
        height: 320,
        children: [
          _Gauges(data: d),
          _CommandsByKind(data: d),
        ],
      ),
      const SizedBox(height: _gap),
      _Split(
        flex: const [3, 2],
        height: 340,
        children: [
          _AlertsDayBars(days: d.daily),
          _TopAlerts(data: d),
        ],
      ),
      const SizedBox(height: _gap),
      _TodayHeatmap(data: d),
      const SizedBox(height: 14),
      Text('${t('dk.ch.force')}: ${t('dk.ch.forceEmpty')}', style: const TextStyle(fontSize: 12, color: AppColors.textTertiary)),
    ];
  }
}

// ─── Layout pieces ──────────────────────────────────────────────────

const _gap = 20.0;

/// A white panel: big corners, a hairline and a faint shadow.
class _Panel extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  const _Panel({required this.child, this.padding = const EdgeInsets.all(24)});

  @override
  Widget build(BuildContext context) => Container(
    padding: padding,
    decoration: BoxDecoration(
      color: AppColors.surface,
      borderRadius: BorderRadius.circular(20),
      border: Border.all(color: AppColors.border.withValues(alpha: 0.7)),
      boxShadow: const [BoxShadow(color: Color(0x0A18181B), blurRadius: 20, offset: Offset(0, 4))],
    ),
    child: child,
  );
}

/// Equal columns that wrap to fewer on a narrow window.
class _Grid extends StatelessWidget {
  final double min;
  final List<Widget> children;
  const _Grid({required this.min, required this.children});

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) {
      final cols = math.max(1, math.min(children.length, (c.maxWidth + _gap) ~/ (min + _gap)));
      final w = (c.maxWidth - (cols - 1) * _gap) / cols;
      return Wrap(
        spacing: _gap,
        runSpacing: _gap,
        children: [for (final k in children) SizedBox(width: w, child: k)],
      );
    },
  );
}

/// Side by side with the given widths and the same [height] from 900 px up, stacked (own heights) below that.
class _Split extends StatelessWidget {
  final List<int> flex;
  final double height;
  final List<Widget> children;
  const _Split({required this.flex, required this.height, required this.children});

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) {
      if (c.maxWidth < 900) {
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (var i = 0; i < children.length; i++) ...[
              if (i > 0) const SizedBox(height: _gap),
              SizedBox(height: height, child: children[i]),
            ],
          ],
        );
      }
      return SizedBox(
        height: height,
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (var i = 0; i < children.length; i++) ...[
              if (i > 0) const SizedBox(width: _gap),
              Expanded(flex: flex[i], child: children[i]),
            ],
          ],
        ),
      );
    },
  );
}

/// Rounded group of pill buttons (the period switch, the robot, reload).
class _PillGroup extends StatelessWidget {
  final List<Widget> children;
  const _PillGroup({required this.children});

  @override
  Widget build(BuildContext context) => Container(
    height: 40,
    padding: const EdgeInsets.all(4),
    decoration: BoxDecoration(
      color: AppColors.surface,
      borderRadius: BorderRadius.circular(20),
      border: Border.all(color: AppColors.border),
    ),
    child: Row(mainAxisSize: MainAxisSize.min, children: children),
  );
}

class _PillTab extends StatelessWidget {
  final String label;
  final IconData? icon;
  final bool selected;
  final VoidCallback? onTap;
  const _PillTab({required this.label, required this.selected, this.onTap, this.icon});

  @override
  Widget build(BuildContext context) {
    final fg = selected ? AppColors.onInk : (onTap == null ? AppColors.textTertiary : AppColors.textPrimary);
    return Material(
      color: selected ? AppColors.ink : Colors.transparent,
      borderRadius: BorderRadius.circular(16),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14),
          child: Center(
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (icon != null) ...[Icon(icon, size: 16, color: fg), const SizedBox(width: 6)],
                Text(
                  label,
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: fg),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// A small rounded chip with text.
class _Chip extends StatelessWidget {
  final String text;
  final Color? color;
  const _Chip(this.text, {this.color});

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
    decoration: BoxDecoration(
      color: color?.withValues(alpha: 0.10) ?? AppColors.surfaceVariant,
      borderRadius: BorderRadius.circular(999),
    ),
    child: Text(
      text,
      style: TextStyle(
        fontSize: 12,
        fontWeight: FontWeight.w600,
        color: color ?? AppColors.textSecondary,
        fontFeatures: const [FontFeature.tabularFigures()],
      ),
    ),
  );
}

/// Card head: title (and a line under it) on the left, a chip on the right.
class _Head extends StatelessWidget {
  final String title;
  final String? sub;
  final String? tag;
  const _Head(this.title, {this.sub, this.tag});

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 16),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600, letterSpacing: -0.2)),
              if (sub != null) ...[
                const SizedBox(height: 2),
                Text(sub!, style: const TextStyle(fontSize: 12, color: AppColors.textSecondary)),
              ],
            ],
          ),
        ),
        if (tag != null) _Chip(tag!),
      ],
    ),
  );
}

class _Legend extends StatelessWidget {
  final List<(Color, String)> items;
  const _Legend(this.items);

  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 16,
    runSpacing: 6,
    children: [
      for (final (c, l) in items)
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 10,
              height: 10,
              decoration: BoxDecoration(color: c, borderRadius: BorderRadius.circular(5)),
            ),
            const SizedBox(width: 6),
            Text(l, style: const TextStyle(fontSize: 12, color: AppColors.textSecondary)),
          ],
        ),
    ],
  );
}

// ─── Colours and names ──────────────────────────────────────────────

/// Run results in three groups, to keep the charts calm: done (green), running (ink), and anything that did not finish
/// (stopped, unknown, fault or refused, amber).
enum RunGroup {
  done(AppColors.success, 'dk.ch.s.done', ['DONE', 'DRY_RUN_DONE']),
  open(AppColors.ink, 'dk.ch.s.open', ['OPEN']),
  problem(AppColors.warning, 'dk.ch.s.problem', ['STOPPED', 'UNKNOWN', 'FAULT', 'REFUSED']);

  final Color color;
  final String key;
  final List<String> results;
  const RunGroup(this.color, this.key, this.results);

  int count(Map<String, int> runs) => results.fold(0, (a, r) => a + (runs[r] ?? 0));
}

Color alertLevelColor(int level) => switch (level) {
  >= 4 => AppColors.error,
  3 => AppColors.warning,
  2 => AppColors.info,
  _ => AppColors.textTertiary,
};

String _dayLabel(T t, String date, {String pattern = 'dd/MM'}) {
  final d = DateTime.tryParse(date);
  return d == null ? date : DateFormat(pattern, t.locale).format(d);
}

// ─── Hover frame ────────────────────────────────────────────────────

const _left = 36.0, _bottom = 24.0, _top = 10.0;

/// A plot with [n] columns: tracks which column the pointer is over and shows [tip] for it in a small dark card.
class _HoverPlot extends StatefulWidget {
  final int n;
  final double height;
  final CustomPainter Function(int? hover) painter;
  final Widget Function(int i) tip;
  final String semantics;
  const _HoverPlot({required this.n, required this.painter, required this.tip, required this.semantics, this.height = 220});

  @override
  State<_HoverPlot> createState() => _HoverPlotState();
}

class _HoverPlotState extends State<_HoverPlot> {
  int? _hover;
  double _x = 0;

  void _track(Offset p, double width) {
    final plotW = width - _left;
    if (widget.n == 0 || p.dx < _left) return setState(() => _hover = null);
    final i = ((p.dx - _left) / plotW * widget.n).floor().clamp(0, widget.n - 1);
    setState(() {
      _hover = i;
      _x = p.dx;
    });
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) {
      final h = _hover;
      return Semantics(
        label: widget.semantics,
        child: MouseRegion(
          onHover: (e) => _track(e.localPosition, c.maxWidth),
          onExit: (_) => setState(() => _hover = null),
          child: GestureDetector(
            onTapDown: (e) => _track(e.localPosition, c.maxWidth),
            child: SizedBox(
              height: widget.height,
              width: c.maxWidth,
              child: Stack(
                clipBehavior: Clip.none,
                children: [
                  Positioned.fill(child: CustomPaint(painter: widget.painter(h))),
                  if (h != null)
                    Positioned(
                      top: 0,
                      left: _x > c.maxWidth / 2 ? null : _x + 14,
                      right: _x > c.maxWidth / 2 ? c.maxWidth - _x + 14 : null,
                      child: IgnorePointer(
                        child: Container(
                          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                          decoration: BoxDecoration(
                            color: AppColors.ink,
                            borderRadius: BorderRadius.circular(12),
                            boxShadow: const [BoxShadow(color: Color(0x2918181B), blurRadius: 18, offset: Offset(0, 6))],
                          ),
                          child: DefaultTextStyle(
                            style: const TextStyle(fontSize: 12, color: AppColors.onInk, fontFamily: 'BeVietnamPro'),
                            child: widget.tip(h),
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
      );
    },
  );
}

/// A line in a (dark) tooltip: colour key, name, number.
class _TipRow extends StatelessWidget {
  final Color? color;
  final String label;
  final String value;
  const _TipRow(this.label, this.value, {this.color});

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 4),
    child: Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (color != null) ...[
          Container(
            width: 8,
            height: 8,
            decoration: BoxDecoration(
              color: color == AppColors.ink ? AppColors.onInk : color,
              borderRadius: BorderRadius.circular(4),
            ),
          ),
          const SizedBox(width: 6),
        ],
        Text(label, style: const TextStyle(color: AppColors.onInkMuted)),
        const SizedBox(width: 14),
        Text(
          value,
          style: const TextStyle(fontWeight: FontWeight.w600, fontFeatures: [FontFeature.tabularFigures()]),
        ),
      ],
    ),
  );
}

Widget _tipHead(String s) => Text(s, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13));

Widget _tipColumn(List<Widget> rows) =>
    Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: rows);

// ─── Drawing helpers ────────────────────────────────────────────────

/// A round top for the axis that leaves little empty space: 1–5 as is, up to 10 the next even number, then
/// 1, 2, 2.5, 4, 5 × 10ⁿ.
double niceMax(num v) {
  if (v <= 0) return 1;
  if (v <= 5) return v.ceilToDouble();
  if (v <= 10) return (v / 2).ceil() * 2.0;
  final p = math.pow(10, (math.log(v) / math.ln10).floor()).toDouble();
  for (final m in [1, 2, 2.5, 4, 5, 10]) {
    if (v <= m * p) return m * p;
  }
  return 10 * p;
}

/// Grid lines: every unit up to 5, otherwise the bottom, the middle and the top.
List<double> _ticks(double max) => max <= 5 ? [for (var v = 0; v <= max; v++) v.toDouble()] : [0, max / 2, max];

const _axisText = TextStyle(fontSize: 11, color: AppColors.textTertiary, fontFamily: 'BeVietnamPro');

void _text(Canvas c, String s, Offset at, {TextAlign align = TextAlign.left, TextStyle style = _axisText}) {
  final tp = TextPainter(
    text: TextSpan(text: s, style: style),
    textDirection: TextDirection.ltr,
  )..layout();
  final dx = switch (align) {
    TextAlign.right => at.dx - tp.width,
    TextAlign.center => at.dx - tp.width / 2,
    _ => at.dx,
  };
  tp.paint(c, Offset(dx, at.dy - tp.height / 2));
}

/// Dashed grid and y labels; returns the plot rectangle.
Rect _frame(Canvas c, Size s, double max) {
  final plot = Rect.fromLTRB(_left, _top, s.width, s.height - _bottom);
  final grid = Paint()
    ..color = AppColors.border
    ..strokeWidth = 1;
  for (final v in _ticks(max)) {
    final y = plot.bottom - v / max * plot.height;
    if (v == 0) {
      c.drawLine(Offset(plot.left, y), Offset(plot.right, y), grid);
    } else {
      for (var x = plot.left; x < plot.right; x += 7) {
        c.drawLine(Offset(x, y), Offset(math.min(x + 3, plot.right), y), grid);
      }
    }
    _text(c, NumberFormat.compact().format(v), Offset(plot.left - 8, y), align: TextAlign.right);
  }
  return plot;
}

void _xLabels(Canvas c, Rect plot, int n, String Function(int) label, {int? bold}) {
  final w = plot.width / n;
  final every = (n / 8).ceil();
  for (var i = 0; i < n; i++) {
    if (i % every != 0 && i != bold) continue;
    _text(
      c,
      label(i),
      Offset(plot.left + w * (i + 0.5), plot.bottom + _bottom / 2 + 3),
      align: TextAlign.center,
      style: i == bold ? _axisText.copyWith(color: AppColors.textPrimary, fontWeight: FontWeight.w600) : _axisText,
    );
  }
}

/// A smooth path through every point of [pts] (monotone cubic, Fritsch–Carlson): it passes exactly through each value
/// and never swings above or below its neighbours, so a day with 0 touches the baseline.
Path _smooth(List<Offset> pts) {
  final path = Path();
  final n = pts.length;
  if (n == 0) return path;
  path.moveTo(pts.first.dx, pts.first.dy);
  if (n == 1) return path;
  if (n == 2) return path..lineTo(pts.last.dx, pts.last.dy);
  final dx = [for (var i = 0; i < n - 1; i++) pts[i + 1].dx - pts[i].dx];
  final slope = [for (var i = 0; i < n - 1; i++) (pts[i + 1].dy - pts[i].dy) / dx[i]];
  final m = List<double>.filled(n, 0);
  m[0] = slope[0];
  m[n - 1] = slope[n - 2];
  for (var i = 1; i < n - 1; i++) {
    m[i] = slope[i - 1] * slope[i] <= 0 ? 0 : (slope[i - 1] + slope[i]) / 2;
  }
  for (var i = 0; i < n - 1; i++) {
    if (slope[i] == 0) {
      m[i] = 0;
      m[i + 1] = 0;
      continue;
    }
    final a = m[i] / slope[i], b = m[i + 1] / slope[i], h = a * a + b * b;
    if (h > 9) {
      final k = 3 / math.sqrt(h);
      m[i] = k * a * slope[i];
      m[i + 1] = k * b * slope[i];
    }
  }
  for (var i = 0; i < n - 1; i++) {
    final h = dx[i] / 3;
    path.cubicTo(
      pts[i].dx + h,
      pts[i].dy + m[i] * h,
      pts[i + 1].dx - h,
      pts[i + 1].dy - m[i + 1] * h,
      pts[i + 1].dx,
      pts[i + 1].dy,
    );
  }
  return path;
}

/// The area under a line: the line's colour fading to nothing at the bottom.
void _area(Canvas c, Path line, List<Offset> pts, double bottom, Color color, {double alpha = 0.16}) {
  if (pts.length < 2) return;
  final fill = Path.from(line)
    ..lineTo(pts.last.dx, bottom)
    ..lineTo(pts.first.dx, bottom)
    ..close();
  final top = pts.map((p) => p.dy).reduce(math.min);
  c.drawPath(
    fill,
    Paint()
      ..shader = LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: [
          color.withValues(alpha: alpha),
          color.withValues(alpha: 0),
        ],
      ).createShader(Rect.fromLTRB(0, top, 1, bottom)),
  );
}

Paint _stroke(Color color, [double width = 2]) => Paint()
  ..color = color
  ..style = PaintingStyle.stroke
  ..strokeWidth = width
  ..strokeCap = StrokeCap.round
  ..strokeJoin = StrokeJoin.round;

// ─── Sparkline cards ────────────────────────────────────────────────

class _SparkPainter extends CustomPainter {
  final List<int> values;
  final Color color;
  _SparkPainter(this.values, this.color);

  @override
  void paint(Canvas c, Size s) {
    if (values.isEmpty) return;
    final top = math.max(1, values.reduce(math.max));
    final pts = [
      for (var i = 0; i < values.length; i++)
        Offset(values.length == 1 ? s.width : s.width * i / (values.length - 1), 3 + (s.height - 6) * (1 - values[i] / top)),
    ];
    final line = _smooth(pts);
    _area(c, line, pts, s.height, color, alpha: 0.14);
    c.drawPath(line, _stroke(color));
    c.drawCircle(pts.last, 4, Paint()..color = AppColors.surface);
    c.drawCircle(pts.last, 3, Paint()..color = color);
  }

  @override
  bool shouldRepaint(_SparkPainter o) => o.values != values || o.color != color;
}

/// A period total with a chip and its trend underneath (the "Overview" sparklines of the reference).
class _SparkCard extends StatelessWidget {
  final String label;
  final String value;
  final String chip;
  final Color? chipColor;
  final List<int> trend;
  const _SparkCard({required this.label, required this.value, required this.chip, required this.trend, this.chipColor});

  @override
  Widget build(BuildContext context) => _Panel(
    padding: const EdgeInsets.fromLTRB(20, 18, 20, 16),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                label,
                style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: AppColors.textSecondary),
              ),
            ),
            _Chip(chip, color: chipColor),
          ],
        ),
        const SizedBox(height: 8),
        MonoText(value, size: 30, weight: FontWeight.w700),
        const SizedBox(height: 10),
        SizedBox(height: 44, child: CustomPaint(painter: _SparkPainter(trend, AppColors.ink))),
      ],
    ),
  );
}

// ─── Line: strokes per day ──────────────────────────────────────────

class _LinePainter extends CustomPainter {
  final List<int> values;
  final String Function(int) label;
  final int? hover;
  _LinePainter(this.values, this.label, this.hover);

  @override
  void paint(Canvas c, Size s) {
    final n = values.length;
    final max = niceMax(values.fold<int>(0, math.max));
    final plot = _frame(c, s, max);
    if (n == 0) return;
    final step = plot.width / n;
    final pts = [for (var i = 0; i < n; i++) Offset(plot.left + step * (i + 0.5), plot.bottom - values[i] / max * plot.height)];
    final line = _smooth(pts);
    _area(c, line, pts, plot.bottom, AppColors.ink);
    c.drawPath(line, _stroke(AppColors.ink, 2.2));
    final h = hover;
    if (h != null) {
      final p = pts[h];
      final dash = Paint()
        ..color = AppColors.textTertiary
        ..strokeWidth = 1;
      for (var y = plot.top; y < plot.bottom; y += 6) {
        c.drawLine(Offset(p.dx, y), Offset(p.dx, math.min(y + 3, plot.bottom)), dash);
      }
      c.drawCircle(p, 6, Paint()..color = AppColors.surface);
      c.drawCircle(p, 4.5, Paint()..color = AppColors.ink);
    } else {
      c.drawCircle(pts.last, 5, Paint()..color = AppColors.surface);
      c.drawCircle(pts.last, 3.5, Paint()..color = AppColors.ink);
    }
    _xLabels(c, plot, n, label, bold: hover ?? n - 1);
  }

  @override
  bool shouldRepaint(_LinePainter o) => o.hover != hover || o.values != values;
}

class _StrokesLine extends ConsumerWidget {
  final RobotCharts data;
  const _StrokesLine({required this.data});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final days = data.daily;
    final total = days.fold<int>(0, (a, d) => a + d.strokes);
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Head(t('dk.ch.strokesDay'), sub: t('dk.ch.period', {'n': data.days}), tag: t('dk.ch.total', {'n': total})),
          Expanded(
            child: _HoverPlot(
              n: days.length,
              semantics: t('dk.ch.strokesDay'),
              painter: (h) => _LinePainter([for (final d in days) d.strokes], (i) => _dayLabel(t, days[i].date), h),
              tip: (i) => _tipColumn([
                _tipHead(_dayLabel(t, days[i].date, pattern: 'EEE dd/MM')),
                _TipRow(t('dk.ch.s.strokes'), '${days[i].strokes}', color: AppColors.ink),
              ]),
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Donut: how the runs ended ──────────────────────────────────────

class _DonutPainter extends CustomPainter {
  final List<(int, Color)> parts;
  _DonutPainter(this.parts);

  @override
  void paint(Canvas c, Size s) {
    const stroke = 18.0;
    final r = math.min(s.width, s.height) / 2 - stroke / 2;
    final rect = Rect.fromCircle(center: s.center(Offset.zero), radius: r);
    c.drawCircle(rect.center, r, _stroke(AppColors.surfaceVariant, stroke)..strokeCap = StrokeCap.butt);
    final total = parts.fold<int>(0, (a, p) => a + p.$1);
    if (total == 0) return;
    const gap = 0.035; // a small surface gap between the arcs
    final live = parts.where((p) => p.$1 > 0).toList();
    var a = -math.pi / 2;
    for (final (v, color) in live) {
      final sweep = 2 * math.pi * v / total;
      c.drawArc(
        rect,
        a + (live.length > 1 ? gap / 2 : 0),
        sweep - (live.length > 1 ? gap : 0),
        false,
        _stroke(color, stroke)..strokeCap = StrokeCap.butt,
      );
      a += sweep;
    }
  }

  @override
  bool shouldRepaint(_DonutPainter o) => o.parts != parts;
}

class _ResultDonut extends ConsumerWidget {
  final RobotCharts data;
  const _ResultDonut({required this.data});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final groups = [for (final g in RunGroup.values) (g, g.count(data.runsByResult))];
    final total = groups.fold<int>(0, (a, g) => a + g.$2);
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Head(t('dk.ch.result'), sub: t('dk.ch.period', {'n': data.days})),
          Expanded(
            child: LayoutBuilder(
              // the ring stays under ~42% of the width so the legend keeps room for its labels
              builder: (context, c) => Row(
              children: [
                SizedBox.square(
                  dimension: math.min(c.maxHeight, c.maxWidth * 0.42),
                  child: Stack(
                    alignment: Alignment.center,
                    children: [
                      Positioned.fill(child: CustomPaint(painter: _DonutPainter([for (final (g, v) in groups) (v, g.color)]))),
                      Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          MonoText('$total', size: 26, weight: FontWeight.w700),
                          Text(
                            t('dk.ch.k.runs').toLowerCase(),
                            style: const TextStyle(fontSize: 12, color: AppColors.textSecondary),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 24),
                Expanded(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      for (final (g, v) in groups)
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 8),
                          child: Row(
                            children: [
                              Container(
                                width: 10,
                                height: 10,
                                decoration: BoxDecoration(color: g.color, borderRadius: BorderRadius.circular(5)),
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Text(
                                  t(g.key),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(fontSize: 13),
                                ),
                              ),
                              const SizedBox(width: 8),
                              MonoText('$v', size: 13, weight: FontWeight.w500, color: AppColors.textSecondary),
                              const SizedBox(width: 12),
                              SizedBox(
                                width: 42,
                                child: Text(
                                  total == 0 ? '–' : '${(v * 100 / total).round()}%',
                                  textAlign: TextAlign.right,
                                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                                ),
                              ),
                            ],
                          ),
                        ),
                    ],
                  ),
                ),
              ],
            ),
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Grouped bars: runs per day ─────────────────────────────────────

/// Two bars per day side by side (finished, not finished), rounded tops, the finished count written above when the
/// days are few enough to read it.
class _GroupedBarPainter extends CustomPainter {
  final List<(int, int)> values;
  final String Function(int) label;
  final int? hover;
  _GroupedBarPainter(this.values, this.label, this.hover);

  static const colors = [AppColors.success, AppColors.warning];

  @override
  void paint(Canvas c, Size s) {
    final n = values.length;
    var top = 0;
    for (final (a, b) in values) {
      top = math.max(top, math.max(a, b));
    }
    final max = niceMax(top);
    final plot = _frame(c, s, max);
    if (n == 0) return;
    final slot = plot.width / n;
    final bw = math.min(18.0, slot * 0.28);
    const between = 4.0;
    if (hover != null) {
      c.drawRRect(
        RRect.fromRectAndRadius(Rect.fromLTWH(plot.left + slot * hover!, plot.top, slot, plot.height), const Radius.circular(8)),
        Paint()..color = AppColors.paper,
      );
    }
    for (var i = 0; i < n; i++) {
      final cx = plot.left + slot * (i + 0.5);
      final pair = [values[i].$1, values[i].$2];
      for (var k = 0; k < 2; k++) {
        final v = pair[k];
        final x = k == 0 ? cx - between / 2 - bw : cx + between / 2;
        if (v <= 0) continue;
        final h = math.max(3.0, v / max * plot.height);
        final r = Rect.fromLTWH(x, plot.bottom - h, bw, h);
        final dim = hover != null && hover != i;
        c.drawRRect(
          RRect.fromRectAndCorners(r, topLeft: Radius.circular(bw / 2.5), topRight: Radius.circular(bw / 2.5)),
          Paint()..color = dim ? colors[k].withValues(alpha: 0.35) : colors[k],
        );
        if (k == 0 && n <= 14) {
          _text(
            c,
            '$v',
            Offset(x + bw / 2, plot.bottom - h - 9),
            align: TextAlign.center,
            style: _axisText.copyWith(color: AppColors.textPrimary, fontWeight: FontWeight.w600),
          );
        }
      }
    }
    _xLabels(c, plot, n, label, bold: hover);
  }

  @override
  bool shouldRepaint(_GroupedBarPainter o) => o.hover != hover || o.values != values;
}

class _RunsBars extends ConsumerWidget {
  final List<ChartDay> days;
  const _RunsBars({required this.days});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final pairs = [for (final d in days) (RunGroup.done.count(d.runs), RunGroup.problem.count(d.runs))];
    final total = days.fold<int>(0, (a, d) => a + d.runCount);
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Head(t('dk.ch.runsDay'), tag: t('dk.ch.total', {'n': total})),
          _Legend([(AppColors.success, t('dk.ch.s.done')), (AppColors.warning, t('dk.ch.s.problem'))]),
          const SizedBox(height: 12),
          Expanded(
            child: _HoverPlot(
              n: days.length,
              semantics: t('dk.ch.runsDay'),
              painter: (h) => _GroupedBarPainter(pairs, (i) => _dayLabel(t, days[i].date), h),
              tip: (i) => _tipColumn([
                _tipHead(_dayLabel(t, days[i].date, pattern: 'EEE dd/MM')),
                _TipRow(t('dk.ch.s.done'), '${pairs[i].$1}', color: AppColors.success),
                _TipRow(t('dk.ch.s.problem'), '${pairs[i].$2}', color: AppColors.warning),
                if (RunGroup.open.count(days[i].runs) > 0)
                  _TipRow(t('dk.ch.s.open'), '${RunGroup.open.count(days[i].runs)}', color: AppColors.ink),
              ]),
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Latest alerts ──────────────────────────────────────────────────

/// Alerts kept short: how many are still open, then the latest few, one line each.
class _AlertsPanel extends ConsumerWidget {
  final RobotCharts data;
  const _AlertsPanel({required this.data});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final d = data;
    final shown = d.alerts.take(10).toList();
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  t('dk.ch.recent'),
                  style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600, letterSpacing: -0.2),
                ),
              ),
              _Chip(t('dk.ch.k.alertsHint', {'n': d.alertsOpen}), color: d.alertsOpen > 0 ? AppColors.error : null),
            ],
          ),
          const SizedBox(height: 12),
          if (shown.isEmpty) Text(t('dk.ch.none'), style: const TextStyle(fontSize: 14, color: AppColors.textSecondary)),
          // the panel has a fixed height: the list scrolls inside it instead of overflowing
          if (shown.isNotEmpty)
            Expanded(
              child: ListView(
                padding: EdgeInsets.zero,
                children: [
                  for (final a in shown)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 7),
                      child: Row(
                        children: [
                          // filled: dealt with; hollow ring: still open
                          Container(
                            width: 10,
                            height: 10,
                            decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              color: a.resolved ? alertLevelColor(a.level) : null,
                              border: Border.all(color: alertLevelColor(a.level), width: 2),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  a.titleVi.isEmpty ? a.code : a.titleVi,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w500),
                                ),
                                const SizedBox(height: 2),
                                Text(
                                  '${jobStamp(t, a.raisedAt)} · ${a.robotCode}',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(fontSize: 12, color: AppColors.textTertiary),
                                ),
                              ],
                            ),
                          ),
                          const SizedBox(width: 8),
                          Text(
                            a.resolved ? t('dk.ch.resolved') : t('dk.ch.open'),
                            style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w600,
                              color: a.resolved ? AppColors.success : alertLevelColor(a.level),
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

// ─── Ring gauges: how much finished ─────────────────────────────────

class _RingPainter extends CustomPainter {
  final double frac;
  final Color color;
  _RingPainter(this.frac, this.color);

  @override
  void paint(Canvas c, Size s) {
    const stroke = 12.0;
    final r = math.min(s.width, s.height) / 2 - stroke / 2;
    final rect = Rect.fromCircle(center: s.center(Offset.zero), radius: r);
    c.drawCircle(rect.center, r, _stroke(AppColors.surfaceVariant, stroke));
    if (frac <= 0) return;
    c.drawArc(rect, -math.pi / 2, 2 * math.pi * frac.clamp(0, 1), false, _stroke(color, stroke));
  }

  @override
  bool shouldRepaint(_RingPainter o) => o.frac != frac || o.color != color;
}

class _Gauge extends StatelessWidget {
  final String label;
  final String of;
  final int a;
  final int b;
  final Color color;
  const _Gauge({required this.label, required this.of, required this.a, required this.b, required this.color});

  @override
  Widget build(BuildContext context) => Column(
    children: [
      Expanded(
        child: Center(
          child: AspectRatio(
            aspectRatio: 1,
            child: Stack(
              alignment: Alignment.center,
              children: [
                Positioned.fill(child: CustomPaint(painter: _RingPainter(b == 0 ? 0 : a / b, color))),
                MonoText(b == 0 ? '–' : '${(a * 100 / b).round()}%', size: 20, weight: FontWeight.w700),
              ],
            ),
          ),
        ),
      ),
      const SizedBox(height: 10),
      // two lines kept for every label, so a label that wraps does not make its ring smaller than the others
      SizedBox(
        height: 34,
        child: Text(
          label,
          textAlign: TextAlign.center,
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w500, height: 1.35),
        ),
      ),
      const SizedBox(height: 2),
      Text(of, style: const TextStyle(fontSize: 12, color: AppColors.textTertiary)),
    ],
  );
}

/// Three ratios of the period (FE_API_GUIDE 7f.1 "Đồng hồ tròn"): commands done / all, strokes finished in real runs
/// / planned, alerts dealt with / raised.
class _Gauges extends ConsumerWidget {
  final RobotCharts data;
  const _Gauges({required this.data});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final d = data;
    Widget g(String key, int a, int b, Color color) => Expanded(
      child: _Gauge(label: t(key), of: t('dk.ch.g.of', {'a': a, 'b': b}), a: a, b: b, color: color),
    );
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Head(t('dk.ch.g.title'), sub: t('dk.ch.period', {'n': d.days})),
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                g('dk.ch.g.cmds', d.commandsDone, d.commandsTotal, AppColors.success),
                const SizedBox(width: 16),
                g('dk.ch.g.strokes', d.strokesCompleted, d.strokesPlanned, AppColors.ink),
                const SizedBox(width: 16),
                g('dk.ch.g.alerts', d.alertsResolved, d.alertsTotal, AppColors.info),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Horizontal bars: commands by kind, top alerts ──────────────────

/// One rounded bar on a light track: [parts] laid end to end, the whole scaled against [max].
class _HBarPainter extends CustomPainter {
  final List<(int, Color)> parts;
  final int max;
  _HBarPainter(this.parts, this.max);

  @override
  void paint(Canvas c, Size s) {
    final track = RRect.fromRectAndRadius(Offset.zero & s, Radius.circular(s.height / 2));
    c.drawRRect(track, Paint()..color = AppColors.surfaceVariant);
    if (max <= 0) return;
    c.save();
    c.clipRRect(track);
    var x = 0.0;
    for (final (v, color) in parts) {
      if (v <= 0) continue;
      final w = s.width * v / max;
      c.drawRect(Rect.fromLTWH(x, 0, w, s.height), Paint()..color = color);
      x += w;
    }
    c.restore();
  }

  @override
  bool shouldRepaint(_HBarPainter o) => o.max != max || o.parts != parts;
}

/// The command's name in the reader's language (`rb.kind.*`), the raw kind when there is none.
String commandKindLabel(T t, String kind) {
  final key = 'rb.kind.$kind';
  final s = t(key);
  return s == key ? kind : s;
}

/// Commands by kind, most failures first (the backend's order): done in green, failed in red, still waiting in grey.
class _CommandsByKind extends ConsumerWidget {
  final RobotCharts data;
  const _CommandsByKind({required this.data});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final d = data;
    final kinds = d.commandsByKind;
    final top = kinds.fold<int>(0, (a, k) => math.max(a, k.total));
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Head(
            t('dk.ch.byKind'),
            sub: t('dk.ch.period', {'n': d.days}),
            tag: t('dk.ch.doneFailed', {'a': d.commandsDone, 'b': d.commandsFailed}),
          ),
          _Legend([(AppColors.success, t('dk.ch.s.cmdDone')), (AppColors.error, t('dk.ch.s.cmdFailed'))]),
          const SizedBox(height: 8),
          if (kinds.isEmpty) Text(t('dk.ch.none'), style: const TextStyle(fontSize: 14, color: AppColors.textSecondary)),
          if (kinds.isNotEmpty)
            Expanded(
              child: ListView(
                padding: EdgeInsets.zero,
                children: [
                  for (final k in kinds)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 6),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  commandKindLabel(t, k.kind),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                                ),
                              ),
                              Text(
                                t('dk.ch.doneFailed', {'a': k.done, 'b': k.failed}),
                                style: TextStyle(
                                  fontSize: 12,
                                  color: k.failed > 0 ? AppColors.error : AppColors.textSecondary,
                                  fontFeatures: const [FontFeature.tabularFigures()],
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 6),
                          SizedBox(
                            height: 8,
                            child: CustomPaint(
                              painter: _HBarPainter([
                                (k.done, AppColors.success),
                                (k.failed, AppColors.error),
                                (k.total - k.done - k.failed, AppColors.border),
                              ], top),
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

/// The five alerts seen most often (backend order: most first, same count higher level first), coloured by level.
class _TopAlerts extends ConsumerWidget {
  final RobotCharts data;
  const _TopAlerts({required this.data});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final shown = data.topAlerts.take(5).toList();
    final top = shown.fold<int>(0, (a, x) => math.max(a, x.count));
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Head(t('dk.ch.topAlerts'), sub: t('dk.ch.period', {'n': data.days})),
          if (shown.isEmpty) Text(t('dk.ch.none'), style: const TextStyle(fontSize: 14, color: AppColors.textSecondary)),
          if (shown.isNotEmpty)
            Expanded(
              child: ListView(
                padding: EdgeInsets.zero,
                children: [
                  for (final a in shown)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 7),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Row(
                            children: [
                              Container(
                                width: 10,
                                height: 10,
                                decoration: BoxDecoration(color: alertLevelColor(a.level), shape: BoxShape.circle),
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Text(
                                  a.titleVi.isEmpty ? a.code : a.titleVi,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                                ),
                              ),
                              const SizedBox(width: 8),
                              MonoText('${a.count}', size: 13, weight: FontWeight.w600),
                            ],
                          ),
                          const SizedBox(height: 6),
                          SizedBox(
                            height: 6,
                            child: CustomPaint(painter: _HBarPainter([(a.count, alertLevelColor(a.level))], top)),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

// ─── Stacked bars: alerts per day by level ──────────────────────────

/// One bar per day, its parts stacked bottom up in [colors] order; the day's total written above when the days are
/// few enough to read it.
class _StackedBarPainter extends CustomPainter {
  final List<List<int>> values;
  final List<Color> colors;
  final String Function(int) label;
  final int? hover;
  _StackedBarPainter(this.values, this.colors, this.label, this.hover);

  @override
  void paint(Canvas c, Size s) {
    final n = values.length;
    final sums = [for (final v in values) v.fold<int>(0, (a, b) => a + b)];
    final max = niceMax(sums.fold<int>(0, math.max));
    final plot = _frame(c, s, max);
    if (n == 0) return;
    final slot = plot.width / n;
    final bw = math.min(22.0, slot * 0.5);
    if (hover != null) {
      c.drawRRect(
        RRect.fromRectAndRadius(Rect.fromLTWH(plot.left + slot * hover!, plot.top, slot, plot.height), const Radius.circular(8)),
        Paint()..color = AppColors.paper,
      );
    }
    for (var i = 0; i < n; i++) {
      if (sums[i] <= 0) continue;
      final x = plot.left + slot * (i + 0.5) - bw / 2;
      final dim = hover != null && hover != i;
      final last = values[i].lastIndexWhere((v) => v > 0);
      var y = plot.bottom;
      for (var k = 0; k < values[i].length; k++) {
        final v = values[i][k];
        if (v <= 0) continue;
        final h = v / max * plot.height;
        final r = Rect.fromLTWH(x, y - h, bw, h);
        final round = Radius.circular(k == last ? bw / 2.5 : 0);
        c.drawRRect(
          RRect.fromRectAndCorners(r, topLeft: round, topRight: round),
          Paint()..color = dim ? colors[k].withValues(alpha: 0.35) : colors[k],
        );
        y -= h;
      }
      if (n <= 14) {
        _text(
          c,
          '${sums[i]}',
          Offset(x + bw / 2, y - 9),
          align: TextAlign.center,
          style: _axisText.copyWith(color: AppColors.textPrimary, fontWeight: FontWeight.w600),
        );
      }
    }
    _xLabels(c, plot, n, label, bold: hover);
  }

  @override
  bool shouldRepaint(_StackedBarPainter o) => o.hover != hover || o.values != values;
}

class _AlertsDayBars extends ConsumerWidget {
  final List<ChartDay> days;
  const _AlertsDayBars({required this.days});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    // the levels that occur in the period, low to high (level 1 is only a notice, it is shown when it happens)
    final seen = {for (final d in days) ...d.alerts.keys.map(int.tryParse).whereType<int>()};
    final levels = seen.isEmpty ? const [2, 3, 4] : (seen.toList()..sort());
    final colors = [for (final l in levels) alertLevelColor(l)];
    final values = [
      for (final d in days) [for (final l in levels) d.alerts['$l'] ?? 0],
    ];
    final total = days.fold<int>(0, (a, d) => a + d.alertCount);
    String level(int l) => '${t('dk.ch.col.level')} $l';
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Head(t('dk.ch.alertsDay'), tag: t('dk.ch.total', {'n': total})),
          _Legend([for (var k = 0; k < levels.length; k++) (colors[k], level(levels[k]))]),
          const SizedBox(height: 12),
          Expanded(
            child: _HoverPlot(
              n: days.length,
              semantics: t('dk.ch.alertsDay'),
              painter: (h) => _StackedBarPainter(values, colors, (i) => _dayLabel(t, days[i].date), h),
              tip: (i) => _tipColumn([
                _tipHead(_dayLabel(t, days[i].date, pattern: 'EEE dd/MM')),
                for (var k = levels.length - 1; k >= 0; k--) _TipRow(level(levels[k]), '${values[i][k]}', color: colors[k]),
              ]),
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Heatmap: today by hour ─────────────────────────────────────────

/// Today's 144 slots as a grid: one column per hour, one row per ten minutes. One hue (ink), darker = more strokes;
/// a slot with a failed command gets a red ring; the future is left as empty outlines.
class _HeatmapPainter extends CustomPainter {
  final List<int> strokes;
  final List<int> failed;
  final int now;
  final int? hover;
  _HeatmapPainter(this.strokes, this.failed, this.now, this.hover);

  static const rows = 6, cols = 24;

  @override
  void paint(Canvas c, Size s) {
    final plot = Rect.fromLTRB(_left, 2, s.width, s.height - _bottom);
    final cw = plot.width / cols, ch = plot.height / rows;
    const gap = 3.0;
    final top = math.max(1, strokes.fold<int>(0, math.max));
    for (var r = 0; r < rows; r++) {
      _text(
        c,
        ':${(r * 10).toString().padLeft(2, '0')}',
        Offset(plot.left - 8, plot.top + ch * (r + 0.5)),
        align: TextAlign.right,
      );
    }
    for (var h = 0; h < cols; h++) {
      for (var r = 0; r < rows; r++) {
        final i = h * rows + r;
        final rect = Rect.fromLTWH(plot.left + cw * h + gap / 2, plot.top + ch * r + gap / 2, cw - gap, ch - gap);
        final rr = RRect.fromRectAndRadius(rect, const Radius.circular(4));
        if (i > now) {
          c.drawRRect(rr, _stroke(AppColors.divider, 1));
          continue;
        }
        final v = i < strokes.length ? strokes[i] : 0;
        final color = v == 0 ? AppColors.surfaceVariant : AppColors.ink.withValues(alpha: 0.18 + 0.82 * v / top);
        c.drawRRect(rr, Paint()..color = color);
        if (i < failed.length && failed[i] > 0) c.drawRRect(rr.deflate(1), _stroke(AppColors.error, 2));
      }
      if (h == hover) {
        c.drawRRect(
          RRect.fromRectAndRadius(Rect.fromLTWH(plot.left + cw * h, plot.top, cw, plot.height), const Radius.circular(6)),
          _stroke(AppColors.textSecondary, 1.2),
        );
      }
      if (h % 3 == 0) {
        _text(
          c,
          '${h.toString().padLeft(2, '0')}:00',
          Offset(plot.left + cw * (h + 0.5), plot.bottom + _bottom / 2 + 3),
          align: TextAlign.center,
          style: h == hover ? _axisText.copyWith(color: AppColors.textPrimary, fontWeight: FontWeight.w600) : _axisText,
        );
      }
    }
  }

  @override
  bool shouldRepaint(_HeatmapPainter o) => o.hover != hover || o.strokes != strokes || o.now != now;
}

class _TodayHeatmap extends ConsumerWidget {
  final RobotCharts data;
  const _TodayHeatmap({required this.data});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(tProvider);
    final d = data;
    int sumHour(List<int> v, int h) {
      var s = 0;
      for (var i = h * 6; i < math.min(h * 6 + 6, v.length); i++) {
        if (i <= d.nowSlot) s += v[i];
      }
      return s;
    }

    Widget scale() => Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(t('dk.ch.less'), style: const TextStyle(fontSize: 11, color: AppColors.textTertiary)),
        const SizedBox(width: 6),
        for (final a in [0.0, 0.25, 0.5, 0.75, 1.0])
          Container(
            width: 14,
            height: 14,
            margin: const EdgeInsets.only(right: 3),
            decoration: BoxDecoration(
              color: a == 0 ? AppColors.surfaceVariant : AppColors.ink.withValues(alpha: 0.18 + 0.82 * a),
              borderRadius: BorderRadius.circular(3),
            ),
          ),
        const SizedBox(width: 3),
        Text(t('dk.ch.more'), style: const TextStyle(fontSize: 11, color: AppColors.textTertiary)),
        const SizedBox(width: 16),
        Container(
          width: 14,
          height: 14,
          decoration: BoxDecoration(
            border: Border.all(color: AppColors.error, width: 2),
            borderRadius: BorderRadius.circular(3),
          ),
        ),
        const SizedBox(width: 6),
        Text(t('dk.ch.s.cmdFailed'), style: const TextStyle(fontSize: 11, color: AppColors.textTertiary)),
      ],
    );

    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Head(
            t('dk.ch.today'),
            sub: t('dk.ch.heatSub'),
            tag: _dayLabel(t, d.today, pattern: 'EEE dd/MM'),
          ),
          _HoverPlot(
            n: 24,
            height: 200,
            semantics: t('dk.ch.today'),
            painter: (h) => _HeatmapPainter(d.slotStrokes, d.slotCommandsFailed, d.nowSlot, h),
            tip: (h) => _tipColumn([
              _tipHead('${h.toString().padLeft(2, '0')}:00–${(h + 1).toString().padLeft(2, '0')}:00'),
              if (h * 6 > d.nowSlot)
                _TipRow(t('dk.ch.later'), '')
              else ...[
                _TipRow(t('dk.ch.s.strokes'), '${sumHour(d.slotStrokes, h)}', color: AppColors.ink),
                _TipRow(t('dk.ch.s.cmdDone'), '${sumHour(d.slotCommandsDone, h)}', color: AppColors.success),
                _TipRow(t('dk.ch.s.cmdFailed'), '${sumHour(d.slotCommandsFailed, h)}', color: AppColors.error),
              ],
            ]),
          ),
          const SizedBox(height: 12),
          Align(alignment: Alignment.centerRight, child: scale()),
        ],
      ),
    );
  }
}
