import 'package:flutter_test/flutter_test.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/force_monitor_card.dart';

void main() {
  ForcePoint p(int seq, double t, {double? f = 1.0, double? s = 0.5}) => ForcePoint(t, seq, s, f);

  test('an uncalibrated sensor has a signal and no force, never 0 N', () {
    final v = GripperView.fromJson({
      'configured': true, 'state': 'CALIBRATION_REQUIRED', 'calibration': 'CALIBRATION_REQUIRED', 'signal': 0.5012,
      'force_n': null, 'age_s': 0.004, 'stats': {'dropped': 3, 'reconnects': 1},
      'series': [[100.0, 7, 0.5012, null, 8]],
    });
    expect(v.calibrated, false);
    expect(v.forceN, isNull);
    expect(v.signal, 0.5012);
    expect(v.series.single.forceN, isNull);
    expect(v.dropped, 3);
    expect(GripperView.fromJson({'configured': false, 'state': 'NO_SENSOR'}).configured, false);
  });

  test('the chart line breaks at a time gap, a sequence restart and an unknown force', () {
    final pts = [p(1, 0.00), p(2, 0.01), p(3, 0.50), p(4, 0.51), p(5, 0.52, f: null), p(6, 0.53), p(0, 0.54)];
    final segs = ForceChartPainter.segments(pts, useForce: true);
    expect([for (final s in segs) [for (final q in s) q.seq]], [[1, 2], [3, 4], [6], [0]]);
    // the raw signal is still known where the force is not
    expect(ForceChartPainter.segments(pts.sublist(2, 6), useForce: false).single.length, 4);
  });

  test('merging keeps 30 seconds, drops overlaps and starts again after a device restart', () {
    final old = [p(1, 0.0), p(2, 10.0), p(3, 20.0)];
    final merged = mergeSeries(old, [p(3, 20.0), p(4, 35.0)]);
    expect([for (final q in merged) q.seq], [2, 3, 4]);
    expect(mergeSeries(old, const []), old);
    expect([for (final q in mergeSeries([p(90000, 1.0)], [p(0, 2.0), p(1, 2.01)])) q.seq], [0, 1]);
  });

  test('only a measured, fine state is green', () {
    expect(forceStateColor('NORMAL'), isNot(forceStateColor('SENSOR_LOST')));
    expect(forceStateColor('CRITICAL_FORCE'), forceStateColor('SENSOR_STALE'));
    expect(forceStateColor('CALIBRATION_REQUIRED'), isNot(forceStateColor('NORMAL')));
  });
}
