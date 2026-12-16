import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:auralis_engine/web/browse_widgets.dart';
import 'package:auralis_engine/web/design_system.dart';
import 'package:auralis_engine/web/home_widgets.dart';
import 'package:auralis_engine/web/music_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('artist tabs reuse related tracks, deduplicate and play the selected result',
      (tester) async {
    final response = Completer<http.Response>();
    final calls = <String>[];
    final api = MusicApi(Uri.parse('https://neatie.example'), client: MockClient((request) {
      expect(request.url.path, '/related_tracks');
      calls.add(jsonDecode(request.body)['track_key']);
      return response.future;
    }));
    addTearDown(api.client.close);
    final selections = <String>[];
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: ListeningMixShelf(
      api: api, title: 'Mix',
      anchors: const [{'id':'recording:seed', 'artist':'Muse', 'title':'Uprising'}],
      tracks: const [
        {'id':'recording:one', 'title':'No Surprises', 'artist':'Radiohead'},
        {'id':'recording:two', 'title':'Another', 'artist':'Other'},
      ],
      onPlay: (t) => selections.add(t['id']), onMenu: (_) {}, onLike: (_) {},
      isLiked: (_) => false,
      caption: (t) => t['id'] == 'recording:one' ? 'Related to Muse' : 'Related to Absent',
    ))));
    expect(find.byType(ChoiceChip), findsNWidgets(2));
    await tester.tap(find.text('Muse'));
    await tester.pump();
    expect(find.text('No Surprises'), findsOneWidget);
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    await tester.tap(find.text('All'));
    response.complete(http.Response(jsonEncode({'tracks': [
      {'id':'recording:one','title':'Duplicate'},
      {'id':'recording:new','title':'New song','artist':'New artist'},
      {'id':'recording:copy','title':'New song','artist':'New artist'},
    ]}), 200));
    await tester.pumpAndSettle();
    expect(find.text('New song'), findsNothing);
    await tester.tap(find.text('Muse'));
    await tester.pumpAndSettle();
    expect(find.text('New song'), findsOneWidget);
    expect(find.text('Duplicate'), findsNothing);
    await tester.tap(find.text('New song'));
    expect(selections, ['recording:new']);
    expect(calls, ['recording:seed']);
    await tester.pumpWidget(const SizedBox());
  });

  for (final width in [320.0, 390.0, 1100.0]) {
    testWidgets('listening recommendations at ${width.toInt()}px', (tester) async {
      tester.view.physicalSize = Size(width, 1500);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final api = MusicApi(Uri.parse('https://neatie.example'));
      addTearDown(api.client.close);
      final selections = <int>[];
      final likes = <dynamic>[];
      final tracks = List.generate(48, (i) => <String, dynamic>{
        'id': 'recording:$i', 'title': 'Song $i', 'artist': 'Fixture artist',
        'duration': 245, 'playable': i != 3,
      });
      await tester.pumpWidget(MaterialApp(
        theme: NeatieDesign.theme,
        home: Scaffold(body: SingleChildScrollView(child: ListeningMixShelf(
          api: api, title: 'More Like Your Plays', tracks: tracks,
          onPlay: (track) => selections.add(tracks.indexOf(track)), onMenu: (_) {}, isLiked: (_) => false,
          onLike: (track) => likes.add(track['id']),
          caption: (track) => tracks.indexOf(track).isOdd ? 'Similar to Seed' : null,
        ))),
      ));
      await tester.pumpAndSettle();
      expect(find.byType(HomeArtwork), findsNWidgets(width >= 1000 ? 10 : 4));
      expect(find.byType(TextField), findsNothing);
      expect(find.textContaining('of 48'), findsNothing);
      expect(find.byIcon(Icons.play_arrow), findsNothing);
      await tester.tap(find.byType(HomeArtwork).first);
      expect(selections, [0]);
      await tester.tap(find.byTooltip('Like Song 0'));
      expect(likes, ['recording:0']);
      expect(selections, [0]);
      await tester.tap(find.byTooltip('Show more recommendations'));
      await tester.pumpAndSettle();
      expect(find.text('Song 7'), findsOneWidget);
      await tester.tap(find.text('Seed'));
      await tester.pumpAndSettle();
      expect(find.text('Song 0'), findsNothing);
      await tester.tap(find.byType(HomeArtwork).first);
      await tester.tap(find.byType(HomeArtwork).at(1));
      expect(selections, [0, 1]);
      await tester.tap(find.byTooltip('Compact list'));
      await tester.pumpAndSettle();
      expect(find.byTooltip('Options for Song 1'), findsOneWidget);
      await tester.tap(width < 660 ? find.byTooltip('Surprise me') : find.text('Surprise me'));
      expect(selections.last.isOdd, isTrue);
      expect(selections.last, isNot(3));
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
