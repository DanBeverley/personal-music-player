import 'dart:convert';

import 'package:auralis_engine/web/listening_room.dart';
import 'package:auralis_engine/web/lyrics_panel.dart';
import 'package:auralis_engine/web/song_discussion.dart';
import 'package:auralis_engine/web/music_api.dart';
import 'package:auralis_engine/web/web_player.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'web_player_test.dart' show FakeAudio, MemoryStore;

class _TimedPlayer extends WebPlayer {
  _TimedPlayer(super.api, super.audio, super.store);
  double lyricPosition = 10;

  @override
  double get position => lyricPosition;
}

void main() {
  for (final size in [
    const Size(1440, 900),
    const Size(930, 700),
    const Size(390, 844),
    const Size(320, 600)
  ]) {
    testWidgets('Room queue scrolls and filters in place at $size',
        (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = size;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final client = MockClient((_) async => http.Response('{}', 200));
      addTearDown(client.close);
      final queue = List.generate(
          25,
          (i) => {
                'id': 'recording:track$i',
                'title': 'Song $i',
                'artist': 'Test band',
                'duration': 180
              });
      final player = _TimedPlayer(
          MusicApi(Uri.parse('https://music.test'), client: client),
          FakeAudio(),
          MemoryStore()
            ..value = jsonEncode({
              'version': 1,
              'queue': queue,
              'current': 'recording:track0',
              'currentIndex': 0,
              'canRecommend': true,
            }));
      addTearDown(player.dispose);
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: ListeningRoom(
                  player: player,
                  destination: (pane: null, revision: 0),
                  onPaneChanged: (_) {},
                  onLike: (_) async {},
                  isLiked: (_) => false,
                  onExit: () {},
                  initials: 'DB'))));
      await tester.pumpAndSettle();
      final sleeve = find.byTooltip('Play Song 1');
      final initialPosition = tester.getCenter(sleeve);
      await tester.tap(find.text('List').first);
      await tester.pumpAndSettle();
      if (size.width > 740) expect(tester.getCenter(sleeve), initialPosition);
      expect(find.text('25 songs · 75 min'), findsOneWidget);
      final outer = tester
          .widget<CustomScrollView>(
              find.byKey(const PageStorageKey('now-playing-scroll')))
          .controller!;
      final originalOffset = outer.offset;
      await tester.drag(find.text('Song 2').first, const Offset(0, -1500));
      await tester.pumpAndSettle();
      expect(find.text('Song 24'), findsOneWidget);
      expect(outer.offset, originalOffset);
      await tester.enterText(find.byType(TextField).first, 'Song 13');
      await tester.pumpAndSettle();
      expect(find.text('Song 24'), findsNothing);
      expect(find.byTooltip('Queue options for Song 13'), findsOneWidget);
      expect(player.queue.length, 25);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets(
    'Lyrics centers the pane and follows without moving Now Playing',
    (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(390, 680);
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final client = MockClient((request) async {
        final path = request.url.path;
        final body = path.startsWith('/lyrics/')
            ? {
                'has_lyrics': true,
                'has_timestamps': true,
                'lines': [
                  for (var i = 0; i < 45; i++)
                    {
                      'text': 'Fixture line $i',
                      'start_time_ms': i * 1000,
                      'end_time_ms': (i + 1) * 1000,
                    },
                ],
              }
            : {
                'name': 'Fixture artist',
                'description': 'Fixture artist description.',
              };
        return http.Response(jsonEncode(body), 200);
      });
      addTearDown(client.close);
      final player = _TimedPlayer(
        MusicApi(Uri.parse('https://music.test'), client: client),
        FakeAudio(),
        MemoryStore()
          ..value = jsonEncode({
            'version': 1,
            'queue': [
              {
                'id': 'recording:fixture',
                'title': 'Fixture song',
                'artist': 'Fixture artist',
                'artist_id': 'UCfixtureArtist',
                'duration': 120,
              },
            ],
            'currentIndex': 0,
            'current': 'recording:fixture',
          }),
      );
      addTearDown(player.dispose);
      Widget room(ListeningRoomPane? pane, int revision) => MaterialApp(
            home: Scaffold(
              body: ListeningRoom(
                player: player,
                destination: (pane: pane, revision: revision),
                onPaneChanged: (_) {},
                onLike: (_) async {},
                onAddToPlaylist: (_) async {},
                isLiked: (_) => false,
              ),
            ),
          );

      await tester.pumpWidget(room(null, 0));
      final actions = [
        'Like current song',
        'Open queue',
        'Open lyrics',
        'Add current song to playlist',
      ]
          .map(
            (tooltip) => find.descendant(
              of: find.byTooltip(tooltip),
              matching: find.byType(TextButton),
            ),
          )
          .toList();
      for (final button in actions) {
        expect(tester.getSize(button).height, greaterThanOrEqualTo(44));
        expect(
          tester.getSize(button).width,
          tester.getSize(actions.first).width,
        );
        expect(tester.getCenter(button).dy, tester.getCenter(actions.first).dy);
      }
      expect(find.byType(PlaybackProgressBar), findsOneWidget);
      expect(find.byType(PlaybackTransport), findsOneWidget);
      await tester.tap(find.byTooltip('Open lyrics'));
      await tester.pumpAndSettle();
      final roomView = find.byKey(const PageStorageKey('now-playing-scroll'));
      final outer = tester.widget<CustomScrollView>(roomView).controller!;
      final lyrics = find.byType(LyricsPanel);
      expect(
        tester.getCenter(lyrics).dy,
        closeTo(tester.getCenter(roomView).dy, 2),
      );

      await tester.tap(find.text('Behind the Line'));
      await tester.pumpAndSettle();
      expect(find.text('Ask Neatie'), findsOneWidget);
      final chat = tester.widget<SongDiscussion>(find.byType(SongDiscussion));
      expect(chat.lyricAnchor?.trackId, 'recording:fixture');
      expect(chat.lyricAnchor?.text, 'Fixture line 10');
      await tester.tap(find.byTooltip('Close song conversation'));
      await tester.pumpAndSettle();
      final scroll = find.descendant(
        of: lyrics,
        matching: find.byType(SingleChildScrollView),
      );
      final inner = tester.widget<SingleChildScrollView>(scroll).controller!;
      final originalOffset = inner.offset;
      final artist = find.text('About Fixture artist', skipOffstage: false);
      await tester.scrollUntilVisible(
        artist,
        180,
        scrollable: find
            .descendant(of: roomView, matching: find.byType(Scrollable))
            .first,
      );
      await tester.pumpAndSettle();
      final artistOffset = outer.offset;

      player.lyricPosition = 22;
      player.progress.value++;
      await tester.pumpAndSettle();
      expect(outer.offset, artistOffset);
      expect(inner.offset, greaterThan(originalOffset));

      await tester.pumpWidget(room(ListeningRoomPane.lyrics, 1));
      await tester.pumpAndSettle();
      expect(
        tester.getCenter(lyrics).dy,
        closeTo(tester.getCenter(roomView).dy, 2),
      );
      expect(
        tester.getCenter(find.text('Fixture line 22')).dy,
        closeTo(tester.getCenter(scroll).dy, 2),
      );
      expect(tester.takeException(), isNull);
    },
  );
}
