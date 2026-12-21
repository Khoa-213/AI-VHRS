import 'dart:convert';
import 'dart:math' as math;

import 'paper_position.dart';

/// Paper corners from the 3-socket CNC block (drawing MUKCA-3S-01 Rev A), owner request 2026-12-08.
///
/// The pen (Tool 2, the writing TCP) is set into each socket: it slides down the 90° cone onto the edge of the Ø3 relief
/// hole and so sits on the socket's axis. The three readings give the block's frame in the robot base. The sheet is pushed
/// into a corner made by the block's machined edges ([PaperStop]), so the four corners of any sheet are computed from its
/// size; one touch of the pen on the sheet's reference corner gives the paper height and checks the layout.
///
/// Block frame (drawing): origin at datum B (x = 0) x datum C (y = 0), +x along S2 -> S0, +y along S0 -> S1, +z up.
/// z = 0 is the level the pen tip rests at in the sockets (the pen's own depth in the cone is not known, and need not be:
/// the paper height comes from the touch on the paper).
///
/// The limits below are CHOSEN, not measured on the robot; they are reset once real readings exist.
const blockNominal = (d01: 80.0, d02: 80.0, d12: 113.137);
const blockS0 = (x: 110.0, y: 30.0);
const blockSockets = ['S0', 'S1', 'S2'];

/// Robot-measured socket distance vs the caliper distance (chosen; the pen centring in the cone is the weak link).
const blockDistLimitMm = 0.5;
/// The block's +z against the robot's +z: a smaller value means S0, S1, S2 were read in the wrong order (or the block tilts).
const blockMinNormalZ = 0.9;
/// The pen set on the sheet's reference corner by eye vs the computed corner (same limit as a saved corner, 0038).
const blockTouchLimitMm = 3.0;

typedef V3 = ({double x, double y, double z});

V3 _v(double x, double y, double z) => (x: x, y: y, z: z);
V3 _sub(V3 a, V3 b) => _v(a.x - b.x, a.y - b.y, a.z - b.z);
V3 _add(V3 a, V3 b) => _v(a.x + b.x, a.y + b.y, a.z + b.z);
V3 _mul(V3 a, double k) => _v(a.x * k, a.y * k, a.z * k);
double _dot(V3 a, V3 b) => a.x * b.x + a.y * b.y + a.z * b.z;
V3 _cross(V3 a, V3 b) => _v(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
double _len(V3 a) => math.sqrt(_dot(a, a));
V3 _unit(V3 a) => _mul(a, 1 / _len(a));
double dist3(V3 a, V3 b) => _len(_sub(a, b));

class BlockError implements Exception {
  final String code;
  const BlockError(this.code);
  @override
  String toString() => 'BlockError($code)';
}

/// The socket centres S0, S1, S2 in the block frame, built from the three CALIPER distances (drawing note 7: measured
/// values, not nominal ones). S0 stays at its nominal place, S2 on the line through S0 along -x, S1 by the real angle at S0.
List<V3> blockModel(double d01, double d02, double d12) {
  if (![d01, d02, d12].every((d) => d.isFinite && d > 0)) throw const BlockError('BAD_DISTANCE');
  final cosG = (d01 * d01 + d02 * d02 - d12 * d12) / (2 * d01 * d02);
  if (!(cosG > -1 && cosG < 1)) throw const BlockError('BAD_TRIANGLE');
  final phi = math.pi - math.acos(cosG);
  final s0 = _v(blockS0.x, blockS0.y, 0);
  return [s0, _add(s0, _v(d01 * math.cos(phi), d01 * math.sin(phi), 0)), _add(s0, _v(-d02, 0, 0))];
}

/// Orthonormal frame of a triangle S0, S1, S2: e1 along S2 -> S0, e3 normal to the triangle, e2 = e3 x e1.
List<V3> _triad(List<V3> s) {
  final d = _sub(s[0], s[2]);
  if (_len(d) < 1e-6) throw const BlockError('COLLINEAR');
  final e1 = _unit(d);
  final n = _cross(e1, _sub(s[1], s[0]));
  if (_len(n) < 1e-6) throw const BlockError('COLLINEAR');
  final e3 = _unit(n);
  return [e1, _cross(e3, e1), e3];
}

/// The block's place in the robot base: base = R * block + t.
class BlockFrame {
  /// Rows of R (base <- block).
  final List<List<double>> r;
  final V3 t;
  final List<V3> sockets;              // as read, base frame
  final ({double d01, double d02, double d12}) caliper;
  final Map<String, double> measuredMm;
  final Map<String, double> errorMm;   // robot - caliper
  final List<double> residualsMm;      // per socket, after the fit
  const BlockFrame._(this.r, this.t, this.sockets, this.caliper, this.measuredMm, this.errorMm, this.residualsMm);

  factory BlockFrame.fit(List<V3> measured, double d01, double d02, double d12) {
    if (measured.length != 3) throw const BlockError('NEED_THREE');
    final model = blockModel(d01, d02, d12);
    final fm = _triad(model), fb = _triad(measured);
    // R = Fb * Fm^T with the frames' axes as columns
    final r = List.generate(3, (i) => List.generate(3, (j) {
          double c(V3 v, int k) => k == 0 ? v.x : (k == 1 ? v.y : v.z);
          return c(fb[0], i) * c(fm[0], j) + c(fb[1], i) * c(fm[1], j) + c(fb[2], i) * c(fm[2], j);
        }));
    V3 rot(V3 p) => _v(r[0][0] * p.x + r[0][1] * p.y + r[0][2] * p.z, r[1][0] * p.x + r[1][1] * p.y + r[1][2] * p.z,
        r[2][0] * p.x + r[2][1] * p.y + r[2][2] * p.z);
    V3 mean(List<V3> s) => _mul(_add(_add(s[0], s[1]), s[2]), 1 / 3);
    final t = _sub(mean(measured), rot(mean(model)));
    final m = {'S0-S1': dist3(measured[0], measured[1]), 'S0-S2': dist3(measured[0], measured[2]), 'S1-S2': dist3(measured[1], measured[2])};
    final cal = {'S0-S1': d01, 'S0-S2': d02, 'S1-S2': d12};
    return BlockFrame._(r, t, List.unmodifiable(measured), (d01: d01, d02: d02, d12: d12), m,
        {for (final k in m.keys) k: m[k]! - cal[k]!}, [for (var i = 0; i < 3; i++) dist3(_add(rot(model[i]), t), measured[i])]);
  }

  double get maxErrorMm => errorMm.values.map((e) => e.abs()).reduce(math.max);
  /// The block's +z in the base frame, z component (1 = level, negative = read in the wrong order).
  double get normalZ => r[2][2];
  bool get ok => maxErrorMm <= blockDistLimitMm && normalZ >= blockMinNormalZ;

  V3 toBase(V3 p) => _add(
      _v(r[0][0] * p.x + r[0][1] * p.y + r[0][2] * p.z, r[1][0] * p.x + r[1][1] * p.y + r[1][2] * p.z,
          r[2][0] * p.x + r[2][1] * p.y + r[2][2] * p.z),
      t);

  V3 toBlock(V3 p) {
    final d = _sub(p, t);
    return _v(r[0][0] * d.x + r[1][0] * d.y + r[2][0] * d.z, r[0][1] * d.x + r[1][1] * d.y + r[2][1] * d.z,
        r[0][2] * d.x + r[1][2] * d.y + r[2][2] * d.z);
  }

  Map<String, dynamic> toJson() => {
        'caliper_mm': {'S0-S1': caliper.d01, 'S0-S2': caliper.d02, 'S1-S2': caliper.d12},
        'sockets_base_mm': {for (var i = 0; i < 3; i++) blockSockets[i]: [sockets[i].x, sockets[i].y, sockets[i].z]},
        'robot_distances_mm': measuredMm,
        'distance_errors_mm': errorMm,
        'rotation': r,
        'translation_mm': [t.x, t.y, t.z],
      };
}

/// Where the sheet sits against the block, in the block frame (x, y of the drawing): [corner] is the sheet's reference
/// corner P0 (top-left as the reader sees it), [right] the reader's right (P0 -> P1), [down] the reader's down (P0 -> P2).
class PaperStop {
  final ({double x, double y}) corner;
  final ({double x, double y}) right;
  final ({double x, double y}) down;
  const PaperStop({required this.corner, required this.right, required this.down});

  /// Owner's layout 2026-12-08 (photo of the clamp board): the sheet's top edge pushed against datum B (x = 0) and its left
  /// edge in line with the block's side y = 140; the sheet lies outside the block (-x), reading to -y.
  static const ownerLayout = PaperStop(corner: (x: 0, y: 140), right: (x: 0, y: -1), down: (x: -1, y: 0));

  factory PaperStop.fromJson(Map<String, dynamic> j) {
    ({double x, double y}) p(String k) {
      final l = (j[k] as List).map((e) => (e as num).toDouble()).toList();
      return (x: l[0], y: l[1]);
    }

    final s = PaperStop(corner: p('corner'), right: p('right'), down: p('down'));
    // axis-aligned unit vectors, at right angles, and not mirrored (right x down must point into the paper: -z)
    bool unitAxis(({double x, double y}) v) => (v.x.abs() == 1 && v.y == 0) || (v.y.abs() == 1 && v.x == 0);
    if (!unitAxis(s.right) || !unitAxis(s.down) || s.right.x * s.down.x + s.right.y * s.down.y != 0) {
      throw const BlockError('BAD_STOP');
    }
    if (s.right.x * s.down.y - s.right.y * s.down.x > 0) throw const BlockError('STOP_MIRRORED');
    return s;
  }

  Map<String, dynamic> toJson() => {
        'corner': [corner.x, corner.y],
        'right': [right.x, right.y],
        'down': [down.x, down.y],
      };

  /// The four corners P0..P3 of a [widthMm] x [heightMm] sheet, block frame, at paper height [z].
  List<V3> corners(double widthMm, double heightMm, double z) {
    V3 at(double a, double b) =>
        _v(corner.x + a * right.x + b * down.x, corner.y + a * right.y + b * down.y, z);
    return [at(0, 0), at(widthMm, 0), at(0, heightMm), at(widthMm, heightMm)];
  }
}

/// The touch of the pen on the sheet's reference corner: its height in the block frame and how far it is (across the
/// sheet) from the computed corner.
({double z, double offMm}) cornerTouch(BlockFrame f, PaperStop stop, V3 touchBase) {
  final p = f.toBlock(touchBase);
  return (z: p.z, offMm: math.sqrt(math.pow(p.x - stop.corner.x, 2) + math.pow(p.y - stop.corner.y, 2)).toDouble());
}

/// The base-frame corners of a sheet, ready for the paper-position API.
List<Mm3> sheetCorners(BlockFrame f, PaperStop stop, double widthMm, double heightMm, double paperZ) =>
    [for (final c in stop.corners(widthMm, heightMm, paperZ)) f.toBase(c)];

/// `block_datum.json` in the agent folder: the last block measurement and the paper layout (kept between sessions).
({Map<String, double> caliper, PaperStop stop}) readBlockFile(String? text) {
  var caliper = {'S0-S1': blockNominal.d01, 'S0-S2': blockNominal.d02, 'S1-S2': blockNominal.d12};
  var stop = PaperStop.ownerLayout;
  if (text == null) return (caliper: caliper, stop: stop);
  try {
    final j = jsonDecode(text) as Map<String, dynamic>;
    final c = (j['block'] as Map<String, dynamic>?)?['caliper_mm'] as Map<String, dynamic>?;
    if (c != null) caliper = {for (final k in caliper.keys) k: (c[k] as num?)?.toDouble() ?? caliper[k]!};
    if (j['paper_stop'] case final Map<String, dynamic> s) stop = PaperStop.fromJson(s);
  } on Object {
    // an unreadable file: start from the nominal values and the owner's layout
  }
  return (caliper: caliper, stop: stop);
}
