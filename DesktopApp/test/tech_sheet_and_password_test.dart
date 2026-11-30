import 'package:flutter_test/flutter_test.dart';
import 'package:ai_vhrs_mobile/features/auth/domain/models/user.dart';
import 'package:ai_vhrs_mobile/features/tech/domain/job.dart';

/// Backend 0041 / 0042 (2026-11-30): the sheet a job writes on, its printed lines on the robot, and an account whose
/// password the Admin chose.
const _job = {
  'id': 1, 'order_id': 2, 'technician_id': 3, 'status': 'PREPARING', 'is_rewrite': false,
  'slot_start': '2026-11-30T08:00:00Z', 'slot_end': '2026-11-30T09:00:00Z', 'estimated_duration_min': 30,
};

void main() {
  test('an account the Admin made must change its password first', () {
    final base = {'id': 7, 'email': 'a@x.vn', 'full_name': 'A', 'role': 'TECHNICAL_STAFF', 'created_at': '2026-11-30T00:00:00Z'};
    expect(User.fromJson(base).mustChangePassword, isFalse);                      // older backends: no field
    final forced = User.fromJson({...base, 'must_change_password': true});
    expect(forced.mustChangePassword, isTrue);
    expect(forced.copyWith(mustChangePassword: false).mustChangePassword, isFalse);
    expect(User.fromJson(forced.toJson()).mustChangePassword, isTrue);            // kept through storage
  });

  test('a job detail reads its sheet and the printed lines on the robot', () {
    final d = TechJobDetail.fromJson({
      ..._job, 'order_type': 'OT3_TEMPLATE',
      'quantity': 1, 'can_start': false, 'incidents': [],
      'sheet': {'sheet': '75x51', 'size': 'A8', 'orientation': 'LANDSCAPE', 'width_mm': 75.0, 'height_mm': 51.0, 'measured': true},
      'ruled_lines': [
        {'no': 1, 'y_mm': 14.0, 'x_from_mm': 5.0, 'x_to_mm': 70.0,
         'start': {'x': 5.0, 'y': 37.0, 'z': 10.0}, 'end': {'x': 70.0, 'y': 37.0, 'z': 10.1}},
      ],
    });
    expect(d.sheet!.sheet, '75x51');
    expect(d.sheet!.widthMm, 75.0);
    expect(d.sheet!.measured, isTrue);
    expect(d.ruledLines.single.no, 1);
    expect(d.ruledLines.single.end.x, 70.0);
  });

  test('an older backend sends neither: nothing breaks', () {
    final d = TechJobDetail.fromJson({
      ..._job, 'order_type': 'OT3_TEMPLATE',
      'quantity': 1, 'can_start': false, 'incidents': [],
    });
    expect(d.sheet, isNull);
    expect(d.ruledLines, isEmpty);
  });
}
