import 'package:auralis_engine/web/browse_widgets.dart';
import 'package:auralis_engine/web/design_system.dart';
import 'package:auralis_engine/web/home_widgets.dart';
import 'package:auralis_engine/web/music_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final width in [320.0, 1100.0]) {
    testWidgets('listening mix pages use two columns at ${width.toInt()}px',
        (tester) async {
      tester.view.physicalSize = Size(width, 850);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final api = MusicApi(Uri.parse('https://neatie.example'));
      addTearDown(api.client.close);
      final selections = <int>[];
      final tracks = List.generate(
          21,
          (index) => <String, dynamic>{
                'id': 'recording:$index',
                'title': 'Song $index',
                'artist': 'Fixture artist',
                'duration': 245,
              });
      await tester.pumpWidget(MaterialApp(
        theme: NeatieDesign.theme,
        home: Scaffold(
            body: ListeningMixShelf(
          api: api,
          title: 'More Like Your Plays',
          tracks: tracks,
          onPlay: selections.add,
          onMenu: (_) {},
          caption: (track) =>
              track['title'] == 'Song 0' ? 'Similar to Seed' : null,
        )),
      ));
      await tester.pumpAndSettle();
      expect(find.bySemanticsLabel('Page 1 of 3'), findsOneWidget);
      expect(find.byTooltip('Play mix'), findsNothing);
      expect(find.textContaining('Open mix'), findsNothing);
      expect(find.byType(ListTile), findsNWidgets(8));
      for (var i = 0; i < 8; i += 2) {
        final left =
            tester.getTopLeft(find.widgetWithText(ListTile, 'Song $i'));
        final right =
            tester.getTopLeft(find.widgetWithText(ListTile, 'Song ${i + 1}'));
        expect(right.dx, greaterThan(left.dx));
        expect(right.dy, left.dy);
        if (i > 0) {
          expect(
              left.dy,
              greaterThan(tester
                  .getTopLeft(find.widgetWithText(ListTile, 'Song ${i - 2}'))
                  .dy));
        }
      }
      expect(find.text('Song 8'), findsNothing);
      await tester.tap(find.byTooltip('Next songs page'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      final fades =
          tester.widgetList<FadeTransition>(find.byType(FadeTransition));
      expect(
          fades.any((fade) => fade.opacity.value > 0 && fade.opacity.value < 1),
          isTrue);
      await tester.pumpAndSettle();
      expect(find.bySemanticsLabel('Page 2 of 3'), findsOneWidget);
      await tester.tap(find.text('Song 8'));
      expect(selections, [8]);
      await tester.tap(find.byTooltip('Next songs page'));
      await tester.pumpAndSettle();
      expect(find.bySemanticsLabel('Page 3 of 3'), findsOneWidget);
      expect(find.byType(ListTile), findsNWidgets(5));
      await tester.tap(find.byTooltip('Previous songs page'));
      await tester.pumpAndSettle();
      expect(find.text('Song 8'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('browse stack animates detail opening and return',
      (tester) async {
    final scroll = ScrollController();
    addTearDown(scroll.dispose);
    var detailOpen = false;
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: StatefulBuilder(builder: (context, setState) {
        return BrowsePageStack(children: [
          ListView(
            controller: scroll,
            children: [
              const SizedBox(height: 400),
              TextButton(
                onPressed: () => setState(() => detailOpen = true),
                child: const Text('Open album'),
              ),
              const SizedBox(height: 800),
            ],
          ),
          if (detailOpen)
            Center(
                child: TextButton(
              onPressed: () => setState(() => detailOpen = false),
              child: const Text('Back to catalog'),
            )),
        ]);
      })),
    ));
    await tester.pumpAndSettle();
    scroll.jumpTo(300);
    await tester.pump();

    Future<void> checkTransition(String trigger) async {
      await tester.tap(find.text(trigger));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 80));
      final entrance = find.descendant(
        of: find.byType(PageEntrance),
        matching: find.byType(FadeTransition),
      );
      final opacity = tester.widget<FadeTransition>(entrance).opacity.value;
      expect(opacity, allOf(greaterThan(0), lessThan(1)));
      await tester.pumpAndSettle();
    }

    await checkTransition('Open album');
    await checkTransition('Back to catalog');
    expect(scroll.offset, 300);
  });
}
