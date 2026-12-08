import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:ai_vhrs_mobile/features/tech/data/prefs.dart';
import 'package:ai_vhrs_mobile/features/tech/presentation/screens/agent_screen.dart';

void main() {
  testWidgets('the agent password can be shown with the eye button, and Enter starts the agent', (tester) async {
    SharedPreferences.setMockInitialValues({'aivhrs-lang': 'en'});
    final prefs = await SharedPreferences.getInstance();
    String? result;
    await tester.pumpWidget(ProviderScope(
      overrides: [prefsProvider.overrideWithValue(prefs)],
      child: MaterialApp(
        home: Builder(
          builder: (context) => TextButton(
            onPressed: () async => result = await showDialog<String>(
              context: context,
              builder: (_) => const AgentPasswordDialog(email: 'tech@example.com'),
            ),
            child: const Text('open'),
          ),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();

    EditableText field() => tester.widget<EditableText>(find.byType(EditableText));
    await tester.enterText(find.byType(TextFormField), 'secret 1');
    expect(field().obscureText, isTrue, reason: 'hidden by default');
    await tester.tap(find.byIcon(Icons.visibility_off_outlined));
    await tester.pump();
    expect(field().obscureText, isFalse);
    await tester.tap(find.byIcon(Icons.visibility_outlined));
    await tester.pump();
    expect(field().obscureText, isTrue);

    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    expect(result, 'secret 1');
  });
}
