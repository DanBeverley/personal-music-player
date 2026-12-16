import 'package:auralis_engine/web/design_system.dart';
import 'package:auralis_engine/web/home_widgets.dart';
import 'package:auralis_engine/web/music_api.dart';
import 'package:auralis_engine/web/listening_room.dart';
import 'package:auralis_engine/web/web_player.dart';
import 'web_player_test.dart' show FakeAudio, MemoryStore;
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets(
    'compact desktop transport keeps its controls and accent at 600px',
    (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(600, 800);
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetPhysicalSize);
      final api = MusicApi(Uri.parse('https://music.test'));
      addTearDown(api.client.close);
      final player = WebPlayer(api, FakeAudio(), MemoryStore());
      addTearDown(player.dispose);
      await tester.pumpWidget(
        MaterialApp(
          theme: NeatieDesign.theme,
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 210,
                child: PlaybackTransport(
                  player: player,
                  compact: true,
                  dockRepeat: const SizedBox(
                    width: 30,
                    child: Icon(Icons.repeat),
                  ),
                ),
              ),
            ),
          ),
        ),
      );
      expect(tester.takeException(), isNull);
      expect(
        tester.widget<NeatiePlayButton>(find.byType(NeatiePlayButton)).accent,
        isTrue,
      );
      expect(find.byIcon(Icons.shuffle_rounded), findsOneWidget);
      expect(find.byIcon(Icons.repeat), findsOneWidget);
      expect(find.byIcon(Icons.forward_10_rounded), findsNothing);
    },
  );

  testWidgets(
    'desktop home shelves fit resized windows and page without navigating away',
    (tester) async {
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetPhysicalSize);
      final api = MusicApi(Uri.parse('https://music.test'));
      addTearDown(api.client.close);
      final data = [
        for (int i = 0; i < 24; i++)
          <String, dynamic>{
            'id': 'recording:$i',
            'title': 'Title $i with long labels and credits',
            'artist': 'Artist $i',
            'duration': 120,
          },
      ];
      final rows = [
        for (final k in [
          'jump_back_in',
          'rediscover',
          'todays_pick',
          'recommended_artists',
          'recommended_albums',
          'because_you_played',
          'made_for_you',
        ])
          <String, dynamic>{'kind': k, 'items': data},
      ];
      final selected = <String>[];
      for (final size in [724.0, 600.0, 1024.0, 1191.0, 1366.0, 1920.0]) {
        tester.view.physicalSize = Size(size, 950);
        final sidebar = size <= 940
            ? 68.0
            : size <= 1190
            ? 174.0
            : 214.0;
        final padding = size <= 655
            ? 16.0
            : size <= 940
            ? 22.0
            : size * .025;
        await tester.pumpWidget(
          MaterialApp(
            theme: NeatieDesign.theme,
            home: Scaffold(
              body: SingleChildScrollView(
                padding: EdgeInsets.only(
                  left: sidebar + padding,
                  right: padding,
                ),
                child: DesktopHome(
                  api: api,
                  rows: rows,
                  featured: HomeAlbumHero(
                    api: api,
                    albums: data.take(4).toList(),
                    desktop: true,
                    active: true,
                    onOpen: (_) {},
                    onPlay: (_) {},
                  ),
                  quick: QuickPlayShelf(
                    api: api,
                    tracks: data,
                    desktop: true,
                    onPlay: (_) {},
                    onMenu: (_) {},
                  ),
                  likes: data,
                  community: data,
                  communityFallback: null,
                  onLike: (_) {},
                  onMenu: (_) {},
                  onPlay: (row, songs, i) {},
                  openShelf: (_) {},
                  isLiked: (_) => false,
                  open: (kind, item) {},
                  playLikes: (_) {},
                  openLikes: () {},
                  shuffleLikes: () {},
                  renderRow: (row) => ListeningMixShelf(
                    api: api,
                    desktop: true,
                    title: 'More Like Your Plays',
                    tracks: data,
                    onPlay: (t) => selected.add(t['id']),
                    onMenu: (_) {},
                    onLike: (_) {},
                    isLiked: (_) => false,
                    caption: (_) => 'Related to Muse',
                  ),
                ),
              ),
            ),
          ),
        );
        await tester.pump();
        expect(tester.takeException(), isNull, reason: 'width $size');
        expect(find.text('TEMPORARY PLACEHOLDERS'), findsNWidgets(2));
      }
      final shelf = find.byType(ListeningMixShelf);
      final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
      await mouse.addPointer(location: Offset.zero);
      await mouse.moveTo(tester.getCenter(shelf));
      await tester.pumpAndSettle();
      final arrow = find.byTooltip('Next recommendations');
      await tester.tap(arrow);
      await tester.pumpAndSettle();
      final title = find
          .descendant(of: shelf, matching: find.textContaining('Title '))
          .first;
      await tester.tap(title);
      expect(selected.single, isNot('recording:0'));
      await mouse.removePointer();
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
