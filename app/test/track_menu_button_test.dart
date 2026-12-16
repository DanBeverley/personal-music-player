import 'package:auralis_engine/widgets/home/track_menu_button.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('TrackMenuButton opens the track menu and dispatches actions',
      (tester) async {
    Map<String, dynamic>? addedTrack;
    await tester.pumpWidget(
      ProviderScope(
        child: MaterialApp(
          home: Scaffold(
            body: TrackMenuButton(
              track: const {
                'id': 'track-1',
                'videoId': 'track-1',
                'title': 'Dreams',
                'author': 'Fleetwood Mac',
              },
              onOpenDetails: () {},
              onAddToPlaylist: (track) async {
                addedTrack = track;
              },
              onStartStation: (_) async {},
            ),
          ),
        ),
      ),
    );

    await tester.tap(find.byTooltip('Track options'));
    await tester.pumpAndSettle();

    expect(find.text('Add to playlist'), findsOneWidget);
    expect(find.text('Start radio'), findsOneWidget);
    expect(find.text('Download'), findsOneWidget);
    expect(find.text('View details'), findsOneWidget);

    await tester.tap(find.text('Add to playlist'));
    await tester.pumpAndSettle();
    expect(addedTrack?['id'], 'track-1');
  });
}
