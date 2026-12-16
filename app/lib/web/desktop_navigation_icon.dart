import 'package:flutter/material.dart';

enum DesktopGlyph { home, search, library, explore, playing }

/// The Home draft uses round strokes on a 24-unit grid.
class DesktopNavigationIcon extends StatelessWidget {
  const DesktopNavigationIcon(this.glyph, {super.key});
  final DesktopGlyph glyph;

  @override
  Widget build(BuildContext context) => CustomPaint(
    size: const Size.square(19),
    painter: _GlyphPainter(glyph, IconTheme.of(context).color!),
  );
}

class _GlyphPainter extends CustomPainter {
  _GlyphPainter(this.glyph, this.color);
  final DesktopGlyph glyph;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final stroke = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.8
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    const center = Offset(12, 12);
    canvas.save();
    canvas.scale(size.width / 24);
    switch (glyph) {
      case DesktopGlyph.home:
        canvas.drawPath(
          Path()
            ..moveTo(3, 10)
            ..lineTo(12, 3)
            ..lineTo(21, 10)
            ..lineTo(21, 21)
            ..lineTo(15, 21)
            ..lineTo(15, 14)
            ..lineTo(9, 14)
            ..lineTo(9, 21)
            ..lineTo(3, 21)
            ..close(),
          stroke,
        );
      case DesktopGlyph.search:
        canvas.drawCircle(const Offset(10, 10), 7, stroke);
        canvas.drawLine(const Offset(15, 15), const Offset(21, 21), stroke);
      case DesktopGlyph.library:
        canvas.drawLine(const Offset(4, 4), const Offset(4, 20), stroke);
        canvas.drawLine(const Offset(9, 4), const Offset(9, 20), stroke);
        canvas.drawLine(const Offset(14, 5), const Offset(20, 19), stroke);
      case DesktopGlyph.explore:
        canvas.drawCircle(center, 9, stroke);
        canvas.drawPath(
          Path()
            ..moveTo(8, 16)
            ..lineTo(11, 10)
            ..lineTo(17, 7)
            ..lineTo(14, 13)
            ..close(),
          stroke,
        );
      case DesktopGlyph.playing:
        for (final (x, y) in const [
          (3.0, 10.0),
          (8.0, 6.0),
          (13.0, 3.0),
          (18.0, 7.0),
          (22.0, 10.0),
        ]) {
          canvas.drawLine(Offset(x, y), Offset(x, 24 - y), stroke);
        }
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(_GlyphPainter old) =>
      old.glyph != glyph || old.color != color;
}
