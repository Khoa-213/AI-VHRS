import 'package:flutter/material.dart';

import '../../../../core/constants/app_colors.dart';
import 'tech_ui.dart';

/// How one condition stands now. [todo] can be done right away, [wait] needs another condition first, [idle] is not needed.
enum ReadyState { ok, todo, wait, bad, busy, idle }

/// One condition for writing: a state of the job or the robot now, not a step in an order. The conditions depend on each
/// other and any of them can be lost again, so the board never numbers them (owner 2026-12-22, in place of the stepper).
class ReadyItem {
  final String id;
  final String name;
  final ReadyState state;

  /// The state in a word or two, on the tile.
  final String word;
  final String? help;

  /// Conditions to meet before this one can be worked on.
  final List<String> missing;

  /// The result lines and buttons, shown while this tile is picked.
  final List<Widget> body;

  /// Optional tiles never hold up writing.
  final bool optional;
  const ReadyItem({
    required this.id,
    required this.name,
    required this.state,
    required this.word,
    this.help,
    this.missing = const [],
    this.body = const [],
    this.optional = false,
  });

  bool get ok => state == ReadyState.ok;
}

/// The conditions side by side under one verdict, with the picked one opened below.
class ReadyBoard extends StatelessWidget {
  final String headline;
  final String? subline;
  final bool ready;
  final List<ReadyItem> items;

  /// The open tile; null when there is nothing left to do.
  final String? selected;
  final ValueChanged<String> onSelect;
  final String optionalLabel;
  final String missingLabel;
  final List<Widget> footer;
  const ReadyBoard({
    super.key,
    required this.headline,
    this.subline,
    required this.ready,
    required this.items,
    required this.selected,
    required this.onSelect,
    required this.optionalLabel,
    required this.missingLabel,
    this.footer = const [],
  });

  @override
  Widget build(BuildContext context) {
    final open = items.where((i) => i.id == selected).firstOrNull;
    final optional = items.where((i) => i.optional).toList();
    return Container(
      clipBehavior: Clip.antiAlias,
      decoration: BoxDecoration(
        color: AppColors.surface,
        borderRadius: BorderRadius.circular(TechRadius.card),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Semantics(
            liveRegion: true,
            child: Container(
              color: ready ? AppColors.success : AppColors.ink,
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(headline, style: const TextStyle(fontSize: 18, height: 1.3, fontWeight: FontWeight.w600, color: AppColors.onInk)),
                  if (subline != null) ...[
                    const SizedBox(height: 4),
                    Text(subline!, style: const TextStyle(fontSize: 13, height: 1.4, color: AppColors.onInk)),
                  ],
                ],
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 16, 20, 20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                ..._rows(items.where((i) => !i.optional).toList()),
                if (optional.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  Label(optionalLabel),
                  const SizedBox(height: 6),
                  ..._rows(optional),
                ],
                if (open != null) ...[const SizedBox(height: 12), _detail(open)],
                if (footer.isNotEmpty) ...[const SizedBox(height: 16), ...footer],
              ],
            ),
          ),
        ],
      ),
    );
  }

  List<Widget> _rows(List<ReadyItem> list) => [
        for (var i = 0; i < list.length; i += 2) ...[
          if (i > 0) const SizedBox(height: 8),
          IntrinsicHeight(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(child: _tile(list[i])),
                const SizedBox(width: 8),
                Expanded(child: i + 1 < list.length ? _tile(list[i + 1]) : const SizedBox()),
              ],
            ),
          ),
        ],
      ];

  Widget _tile(ReadyItem i) {
    final (IconData icon, Color ink, Color? tint) = switch (i.state) {
      ReadyState.ok => (Icons.check_rounded, AppColors.success, null),
      ReadyState.todo => (Icons.radio_button_unchecked_rounded, AppColors.warning, AppColors.warning.withValues(alpha: 0.07)),
      ReadyState.wait => (Icons.lock_outline_rounded, AppColors.info, AppColors.surfaceVariant),
      ReadyState.bad => (Icons.close_rounded, AppColors.error, AppColors.error.withValues(alpha: 0.06)),
      ReadyState.busy => (Icons.more_horiz_rounded, AppColors.ink, null),
      ReadyState.idle => (Icons.remove_rounded, AppColors.info, null),
    };
    final picked = i.id == selected;
    return Semantics(
      button: true,
      selected: picked,
      child: Material(
        color: tint == null ? AppColors.surface : Color.alphaBlend(tint, AppColors.surface),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(TechRadius.inner),
          side: BorderSide(color: picked ? AppColors.ink : AppColors.border, width: picked ? 2 : 1),
        ),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          key: ValueKey('ready-${i.id}'),
          onTap: () => onSelect(i.id),
          child: Container(
            constraints: const BoxConstraints(minHeight: 68),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(i.name, style: const TextStyle(fontSize: 14, height: 1.3, fontWeight: FontWeight.w600)),
                const SizedBox(height: 6),
                Row(
                  children: [
                    Icon(icon, size: 16, color: ink),
                    const SizedBox(width: 6),
                    Expanded(child: Text(i.word, style: TextStyle(fontSize: 13, height: 1.3, fontWeight: FontWeight.w500, color: ink))),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _detail(ReadyItem i) {
    final missing = [for (final id in i.missing) ...items.where((x) => x.id == id)];
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(TechRadius.inner),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (i.help != null) Text(i.help!, style: const TextStyle(fontSize: 13, height: 1.4, color: AppColors.textSecondary)),
          if (missing.isNotEmpty) ...[
            if (i.help != null) const SizedBox(height: 10),
            Text(missingLabel, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, runSpacing: 8, children: [
              for (final m in missing) TechButton(m.name, small: true, onPressed: () => onSelect(m.id)),
            ]),
          ],
          ...i.body,
        ],
      ),
    );
  }
}
