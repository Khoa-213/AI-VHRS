import 'package:flutter/material.dart';

import '../../../../core/constants/app_colors.dart';
import 'tech_ui.dart';

/// Opens [child] full size over the page, with pan and zoom.
Future<void> showZoom(BuildContext context, {required String close, required Widget child}) => showDialog<void>(
      context: context,
      builder: (ctx) => Dialog(
        insetPadding: const EdgeInsets.all(32),
        child: Stack(
          children: [
            Positioned.fill(child: InteractiveViewer(maxScale: 6, child: Center(child: child))),
            Positioned(
              top: 8,
              right: 8,
              child: IconButton.filledTonal(
                tooltip: close,
                onPressed: () => Navigator.of(ctx).pop(),
                icon: const Icon(Icons.close_rounded),
              ),
            ),
          ],
        ),
      ),
    );

/// A picture that opens full size (pan and zoom) in a dialog.
class Zoomable extends StatelessWidget {
  final String label, close;
  final Widget Function(BoxFit fit) child;
  final double height;

  /// How the small picture fills its frame; the dialog always shows the whole picture.
  final BoxFit thumbFit;
  final Color color;
  final bool border;
  const Zoomable({
    super.key,
    required this.label,
    required this.close,
    required this.child,
    this.height = 280,
    this.thumbFit = BoxFit.contain,
    this.color = AppColors.surface,
    this.border = true,
  });

  @override
  Widget build(BuildContext context) => Tooltip(
        message: label,
        child: InkWell(
          borderRadius: BorderRadius.circular(TechRadius.inner),
          onTap: () => showZoom(context, close: close, child: child(BoxFit.contain)),
          child: Container(
            height: height,
            decoration: BoxDecoration(
              color: color,
              border: border ? Border.all(color: AppColors.border) : null,
              borderRadius: BorderRadius.circular(TechRadius.inner),
            ),
            clipBehavior: Clip.antiAlias,
            child: Stack(
              children: [
                Positioned.fill(child: child(thumbFit)),
                const Positioned(
                  right: 8,
                  bottom: 8,
                  child: Icon(Icons.zoom_in_rounded, size: 20, color: AppColors.secondaryLight),
                ),
              ],
            ),
          ),
        ),
      );
}
