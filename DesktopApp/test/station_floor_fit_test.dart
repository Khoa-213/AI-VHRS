import 'package:flutter_test/flutter_test.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/widgets/station_limits_card.dart';

void main() {
  test('the floor is checked against the lowest corner minus the press, not the corner alone', () {
    // 2026-12-07: corner 5.33, press 0.32 -> a plan reaches 5.01; a floor of 5.1 sits under the corner but is refused.
    final plan = lowestPlanZ(5.33, 0.32);
    expect(plan, closeTo(5.01, 1e-9));
    expect(floorFit(5.1, plan), FloorFit.high);
    expect(floorFit(4.8, plan), FloorFit.tight);
    expect(floorFit(4.0, plan), FloorFit.ok);
    expect(floorFit(plan, plan), FloorFit.tight);
  });

  test('without a valid press the corner itself is the limit', () {
    expect(lowestPlanZ(5.33, null), 5.33);
    expect(lowestPlanZ(5.33, 0), 5.33);
    expect(lowestPlanZ(5.33, -1), 5.33);
  });
}
