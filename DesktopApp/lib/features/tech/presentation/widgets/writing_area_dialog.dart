import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/constants/app_colors.dart';
import '../../../../core/widgets/widgets.dart';
import '../../data/providers.dart';
import '../../domain/paper_position.dart';
import '../../i18n/tech_strings.dart';
import 'job_widgets.dart';
import 'tech_ui.dart';

/// The name the backend gives a sheet of this size (`trajectory.sheet_key`): A4 / A5 / A6, else `WxH` in half millimetres.
String sheetKeyOf(double widthMm, double heightMm) {
  double half(double v) => (v * 2).round() / 2;
  final w = half(widthMm), h = half(heightMm);
  for (final e in paperSizesMm.entries) {
    if (e.value.$1 == w && e.value.$2 == h) return e.key;
  }
  String g(double v) => v == v.roundToDouble() ? v.toInt().toString() : v.toString();
  return '${g(w)}x${g(h)}';
}

/// 0040 (owner 2026-11-30): the technician measures a paper with a ruler and enters its real sheet (when it is not a whole
/// A4 / A5 / A6), the margins that keep the pen off its printed decoration and its printed ruling. Pops with the sheet name
/// the paper has after saving (A5, `112x165`), or null when nothing was saved.
class WritingAreaDialog extends ConsumerStatefulWidget {
  final PaperOnRobot paper;
  const WritingAreaDialog({super.key, required this.paper});

  @override
  ConsumerState<WritingAreaDialog> createState() => WritingAreaDialogState();
}

class WritingAreaDialogState extends ConsumerState<WritingAreaDialog> {
  late final WritingArea _a = widget.paper.area;
  late final _w = _field(_a.sheetWidthMm);
  late final _h = _field(_a.sheetHeightMm);
  late final _top = _field(_a.marginTopMm);
  late final _bottom = _field(_a.marginBottomMm);
  late final _left = _field(_a.marginLeftMm);
  late final _right = _field(_a.marginRightMm);
  late final _first = _field(_a.firstLineMm);
  late final _pitch = _field(_a.linePitchMm);
  late bool _custom = _a.sheetWidthMm != null;
  late bool _ruled = _a.ruled;
  bool _saving = false;
  String? _error;

  static TextEditingController _field(double? v) => TextEditingController(text: v == null ? '' : mmString(v));

  static String mmString(double v) => v == v.roundToDouble() ? v.toInt().toString() : v.toString();

  /// The class's size lying the way the Manager chose (0041); an older server sends no orientation: upright A4 / A5 / A6.
  (double, double) get _standard => widget.paper.orientation != null
      ? nominalMm(widget.paper.standardSize, widget.paper.orientation!)
      : paperSizesMm[widget.paper.standardSize] ?? paperSizesMm['A4']!;

  String _orientText(T t) => t(widget.paper.orientation == 'LANDSCAPE' ? 'dk.pp.a.landscape' : 'dk.pp.a.portrait');

  @override
  void dispose() {
    for (final c in [_w, _h, _top, _bottom, _left, _right, _first, _pitch]) {
      c.dispose();
    }
    super.dispose();
  }

  /// null: empty; NaN: not a number.
  static double? _read(TextEditingController c) {
    final s = c.text.trim().replaceAll(',', '.');
    if (s.isEmpty) return null;
    return double.tryParse(s) ?? double.nan;
  }

  /// The form as it stands, or null when a box holds something that is not a number.
  WritingArea? get _form {
    final all = [
      if (_custom) ...[_w, _h],
      _top, _bottom, _left, _right,
      if (_ruled) ...[_first, _pitch],
    ];
    if (all.any((c) => _read(c)?.isNaN ?? false)) return null;
    return WritingArea(
      sheetWidthMm: _custom ? _read(_w) : null,
      sheetHeightMm: _custom ? _read(_h) : null,
      marginTopMm: _read(_top),
      marginBottomMm: _read(_bottom),
      marginLeftMm: _read(_left),
      marginRightMm: _read(_right),
      firstLineMm: _ruled ? _read(_first) : null,
      linePitchMm: _ruled ? _read(_pitch) : null,
    );
  }

  String? _problemText(T t, WritingArea? a) {
    if (a == null) return t('dk.pp.a.err.number');
    final p = a.problem(standardWidthMm: _standard.$1, standardHeightMm: _standard.$2, orientation: widget.paper.orientation);
    return switch (p) {
      null => null,
      WritingAreaProblem.sheetIncomplete => t('dk.pp.a.err.sheetIncomplete'),
      WritingAreaProblem.sheetTooLarge => t('dk.pp.a.err.sheetTooLarge', {'size': widget.paper.standardSize}),
      WritingAreaProblem.orientation => t('dk.pp.a.err.orientation', {'orient': _orientText(t)}),
      WritingAreaProblem.overClass => t('dk.pp.a.err.overClass', {
          'size': widget.paper.standardSize,
          'w': mmString(_standard.$1),
          'h': mmString(_standard.$2),
          'tol': mmString(classToleranceMm),
        }),
      WritingAreaProblem.rulingIncomplete => t('dk.pp.a.err.rulingIncomplete'),
      WritingAreaProblem.areaTooSmall => t('dk.pp.a.err.areaTooSmall'),
      WritingAreaProblem.rulingOutside => t('dk.pp.a.err.rulingOutside'),
    };
  }

  Future<void> _save(WritingArea a) async {
    final t = ref.read(tProvider);
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await ref.read(techApiProvider).setWritingArea(widget.paper.id, a);
      final sheet = a.sheetWidthMm != null
          ? sheetKeyOf(a.sheetWidthMm!, a.sheetHeightMm!)
          : widget.paper.orientation != null
              ? sheetKeyOf(_standard.$1, _standard.$2)        // the backend names the class's sheet the same way
              : widget.paper.standardSize;
      if (mounted) Navigator.of(context).pop(sheet);
    } catch (e) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = techErrorText(t, e);
        });
      }
    }
  }

  Widget _box(String label, TextEditingController c, {Key? key}) => CustomTextField(
        key: key,
        label: label,
        controller: c,
        enabled: !_saving,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
        onChanged: (_) => setState(() {}),
      );

  Widget _pair(Widget a, Widget b) => Row(children: [Expanded(child: a), const SizedBox(width: 12), Expanded(child: b)]);

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(tProvider);
    final form = _form;
    final problem = _problemText(t, form);
    final w = (_custom ? form?.sheetWidthMm : null) ?? _standard.$1;
    final h = (_custom ? form?.sheetHeightMm : null) ?? _standard.$2;
    final lines = form?.lineCount(h) ?? 0;
    const head = TextStyle(fontSize: 13, fontWeight: FontWeight.w600);

    return Dialog(
      insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
      backgroundColor: AppColors.surface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(TechRadius.card)),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 720),
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(28),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(t('dk.pp.a.title', {'paper': t.tn(widget.paper.name)}), style: Theme.of(context).textTheme.headlineMedium),
              const SizedBox(height: 8),
              Text(t('dk.pp.a.body'), style: const TextStyle(fontSize: 14, height: 1.5, color: AppColors.textSecondary)),
              if (widget.paper.orientation != null) ...[
                const SizedBox(height: 8),
                Text(
                  t('dk.pp.a.class', {
                    'size': widget.paper.standardSize,
                    'orient': _orientText(t),
                    'w': mmString(_standard.$1),
                    'h': mmString(_standard.$2),
                  }),
                  key: const ValueKey('wa-class'),
                  style: const TextStyle(fontSize: 14, height: 1.5),
                ),
              ],
              const SizedBox(height: 16),
              LayoutBuilder(builder: (context, c) {
                final fields = Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  CheckboxListTile(
                    key: const ValueKey('wa-custom'),
                    contentPadding: EdgeInsets.zero,
                    controlAffinity: ListTileControlAffinity.leading,
                    value: _custom,
                    onChanged: _saving ? null : (v) => setState(() => _custom = v ?? false),
                    title: Text(t('dk.pp.a.custom', {'size': widget.paper.standardSize}), style: const TextStyle(fontSize: 14)),
                  ),
                  if (_custom) ...[
                    _pair(_box(t('dk.pp.a.width'), _w, key: const ValueKey('wa-w')),
                        _box(t('dk.pp.a.height'), _h, key: const ValueKey('wa-h'))),
                    const SizedBox(height: 12),
                  ],
                  const SizedBox(height: 4),
                  Text(t('dk.pp.a.marginsHead'), style: head),
                  const SizedBox(height: 8),
                  _pair(_box(t('dk.pp.a.top'), _top, key: const ValueKey('wa-top')),
                      _box(t('dk.pp.a.bottom'), _bottom, key: const ValueKey('wa-bottom'))),
                  const SizedBox(height: 12),
                  _pair(_box(t('dk.pp.a.left'), _left, key: const ValueKey('wa-left')),
                      _box(t('dk.pp.a.right'), _right, key: const ValueKey('wa-right'))),
                  const SizedBox(height: 8),
                  CheckboxListTile(
                    key: const ValueKey('wa-ruled'),
                    contentPadding: EdgeInsets.zero,
                    controlAffinity: ListTileControlAffinity.leading,
                    value: _ruled,
                    onChanged: _saving ? null : (v) => setState(() => _ruled = v ?? false),
                    title: Text(t('dk.pp.a.ruled'), style: const TextStyle(fontSize: 14)),
                  ),
                  if (_ruled) ...[
                    _pair(_box(t('dk.pp.a.first'), _first, key: const ValueKey('wa-first')),
                        _box(t('dk.pp.a.pitch'), _pitch, key: const ValueKey('wa-pitch'))),
                    if (lines > 0) ...[
                      const SizedBox(height: 6),
                      Text(t('dk.pp.a.count', {'n': lines}), style: const TextStyle(fontSize: 13, color: AppColors.textSecondary)),
                    ],
                  ],
                ]);
                final sketch = Semantics(
                  label: t('dk.pp.a.preview'),
                  child: SheetSketch(widthMm: w, heightMm: h, area: form ?? const WritingArea()),
                );
                return c.maxWidth < 560
                    ? Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                        fields,
                        const SizedBox(height: 16),
                        Center(child: SizedBox(height: 220, child: sketch)),
                      ])
                    : Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Expanded(child: fields),
                        const SizedBox(width: 24),
                        SizedBox(width: 200, height: 280, child: sketch),
                      ]);
              }),
              if (problem != null || _error != null) ...[
                const SizedBox(height: 12),
                Semantics(
                  liveRegion: true,
                  child: Text(_error ?? problem!, style: const TextStyle(fontSize: 13, color: AppColors.error)),
                ),
              ],
              const SizedBox(height: 20),
              Wrap(spacing: 12, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
                TechButton(t('dk.pp.a.save'),
                    key: const ValueKey('wa-save'), onPressed: problem == null && !_saving ? () => _save(form!) : null),
                TechButton(t('dk.confirm.cancel'),
                    style: CustomButtonStyle.text, small: true, onPressed: _saving ? null : () => Navigator.of(context).pop()),
              ]),
            ],
          ),
        ),
      ),
    );
  }
}

/// The sheet drawn to scale: the margins shaded (the printed decoration the pen keeps off), the writing area left white,
/// and the printed lines inside it.
class SheetSketch extends StatelessWidget {
  final double widthMm;
  final double heightMm;
  final WritingArea area;
  const SheetSketch({super.key, required this.widthMm, required this.heightMm, required this.area});

  @override
  Widget build(BuildContext context) => LayoutBuilder(builder: (context, c) {
        final scale = [c.maxWidth / widthMm, c.maxHeight / heightMm].reduce((a, b) => a < b ? a : b);
        if (!scale.isFinite || scale <= 0) return const SizedBox.shrink();
        return Center(
          child: CustomPaint(
            size: Size(widthMm * scale, heightMm * scale),
            painter: _SheetPainter(widthMm, heightMm, area),
          ),
        );
      });
}

class _SheetPainter extends CustomPainter {
  final double w, h;
  final WritingArea a;
  _SheetPainter(this.w, this.h, this.a);

  @override
  void paint(Canvas canvas, Size size) {
    final k = size.width / w;
    final sheet = Offset.zero & size;
    canvas.drawRect(sheet, Paint()..color = AppColors.surfaceVariant);
    final top = (a.marginTopMm ?? 0).clamp(0, h), bottom = (a.marginBottomMm ?? 0).clamp(0, h);
    final left = (a.marginLeftMm ?? 0).clamp(0, w), right = (a.marginRightMm ?? 0).clamp(0, w);
    final inner = Rect.fromLTRB(left * k, top * k, (w - right) * k, (h - bottom) * k);
    if (inner.width > 0 && inner.height > 0) {
      canvas.drawRect(inner, Paint()..color = AppColors.surface);
      if (a.ruled && a.linePitchMm! > 0) {
        final pen = Paint()
          ..color = AppColors.textSecondary
          ..strokeWidth = 1;
        for (var y = a.firstLineMm!; y <= h - bottom + 1e-6; y += a.linePitchMm!) {
          if (y < top) continue;
          canvas.drawLine(Offset(inner.left, y * k), Offset(inner.right, y * k), pen);
        }
      }
    }
    canvas.drawRect(
        sheet,
        Paint()
          ..style = PaintingStyle.stroke
          ..color = AppColors.border
          ..strokeWidth = 1);
  }

  @override
  bool shouldRepaint(_SheetPainter old) =>
      old.w != w || old.h != h || old.a.toJson().toString() != a.toJson().toString();
}
