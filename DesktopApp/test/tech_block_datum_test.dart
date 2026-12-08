import 'dart:math' as math;

import 'package:flutter_test/flutter_test.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/block_datum.dart';

/// The block placed on the robot table: turned [deg] about z, tilted a little, moved to [t].
V3 Function(V3) placement(double deg, V3 t, {double tiltDeg = 0.3}) {
  final a = deg * math.pi / 180, b = tiltDeg * math.pi / 180;
  return (p) {
    // tilt about x, then turn about z
    final y1 = p.y * math.cos(b) - p.z * math.sin(b), z1 = p.y * math.sin(b) + p.z * math.cos(b);
    return (x: p.x * math.cos(a) - y1 * math.sin(a) + t.x, y: p.x * math.sin(a) + y1 * math.cos(a) + t.y, z: z1 + t.z);
  };
}

void main() {
  const t0 = (x: -350.0, y: 120.0, z: 85.0);

  test('the block is found where it was put, and the corners of an A4 sheet follow it', () {
    final place = placement(-31, t0);
    final model = blockModel(80, 80, 113.137);
    final f = BlockFrame.fit([for (final s in model) place(s)], 80, 80, 113.137);
    expect(f.ok, isTrue);
    expect(f.maxErrorMm, lessThan(0.01));
    for (final r in f.residualsMm) {
      expect(r, lessThan(1e-6));
    }
    final want = PaperStop.ownerLayout.corners(210, 297, 2.5).map(place).toList();
    final got = sheetCorners(f, PaperStop.ownerLayout, 210, 297, 2.5);
    for (var i = 0; i < 4; i++) {
      expect(dist3(got[i], want[i]), lessThan(1e-6));
    }
    // P0 is the stop corner, P1 is 210 mm along the reader's right, P2 is 297 mm down
    expect(dist3(got[0], got[1]), closeTo(210, 1e-6));
    expect(dist3(got[0], got[2]), closeTo(297, 1e-6));
  });

  test('the sheet is not mirrored: P0 -> P1 x P0 -> P2 points down into the table', () {
    final c = PaperStop.ownerLayout.corners(148, 210, 0);
    final u = (x: c[1].x - c[0].x, y: c[1].y - c[0].y), v = (x: c[2].x - c[0].x, y: c[2].y - c[0].y);
    expect(u.x * v.y - u.y * v.x, lessThan(0));
  });

  test('a touch on the paper gives its height and how far it is from the stop corner', () {
    final place = placement(12, t0, tiltDeg: 0);
    final f = BlockFrame.fit([for (final s in blockModel(80, 80, 113.137)) place(s)], 80, 80, 113.137);
    final touch = place((x: 0.8, y: 140.6, z: 3.2));
    final r = cornerTouch(f, PaperStop.ownerLayout, touch);
    expect(r.z, closeTo(3.2, 1e-6));
    expect(r.offMm, closeTo(1.0, 1e-6));
  });

  test('caliper distances that differ from the nominal ones are used, and a wrong robot distance is caught', () {
    final model = blockModel(80.04, 79.97, 113.10);
    final place = placement(5, t0);
    final f = BlockFrame.fit([for (final s in model) place(s)], 80.04, 79.97, 113.10);
    expect(f.ok, isTrue);
    expect(f.measuredMm['S0-S1'], closeTo(80.04, 1e-6));

    final bad = [for (final s in model) place(s)];
    bad[1] = (x: bad[1].x + 0.9, y: bad[1].y, z: bad[1].z);
    final g = BlockFrame.fit(bad, 80.04, 79.97, 113.10);
    expect(g.maxErrorMm, greaterThan(blockDistLimitMm));
    expect(g.ok, isFalse);
  });

  test('sockets read in the wrong order turn the block upside down and are refused', () {
    final place = placement(0, t0);
    final m = [for (final s in blockModel(80, 80, 113.137)) place(s)];
    final f = BlockFrame.fit([m[0], m[2], m[1]], 80, 113.137, 80);   // S1 and S2 swapped, distances follow the reading
    expect(f.normalZ, lessThan(0));
    expect(f.ok, isFalse);
  });

  test('bad input is refused', () {
    expect(() => blockModel(80, 80, 200), throwsA(isA<BlockError>()));
    expect(() => blockModel(0, 80, 80), throwsA(isA<BlockError>()));
    const p = (x: 1.0, y: 2.0, z: 3.0);
    expect(() => BlockFrame.fit([p, p, p], 80, 80, 113.137), throwsA(isA<BlockError>()));
    expect(() => PaperStop.fromJson({'corner': [0, 140], 'right': [0, 1], 'down': [-1, 0]}), throwsA(isA<BlockError>()));
  });

  test('block_datum.json: caliper and layout come back; a missing or broken file gives the nominal values', () {
    final none = readBlockFile(null);
    expect(none.caliper['S0-S1'], 80);
    expect(none.stop.corner, PaperStop.ownerLayout.corner);
    final broken = readBlockFile('{not json');
    expect(broken.caliper['S1-S2'], blockNominal.d12);
    final saved = readBlockFile(
        '{"block":{"caliper_mm":{"S0-S1":80.02,"S0-S2":79.99,"S1-S2":113.15}},"paper_stop":{"corner":[0,0],"right":[0,1],"down":[1,0]}}');
    expect(saved.caliper['S0-S2'], 79.99);
    expect(saved.stop.corner, (x: 0.0, y: 0.0));
  });
}
