import 'dart:convert';

import 'package:auralis_engine/web/listening_room.dart';
import 'package:auralis_engine/web/lyrics_panel.dart';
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
  testWidgets('Lyrics centers the pane and follows without moving Now Playing',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(390, 680));
    addTearDown(() => tester.binding.setSurfaceSize(null));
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
          }));
    addTearDown(player.dispose);
    Widget room(ListeningRoomPane? pane, int revision) =>
        MaterialApp(home: Scaffold(body: ListeningRoom(
          player: player,
          destination: (pane: pane, revision: revision),
          onPaneChanged: (_) {},
          onLike: (_) async {},
          isLiked: (_) => false,
        )));

    await tester.pumpWidget(room(null, 0));
    await tester.tap(find.byTooltip('Open lyrics'));
    await tester.pumpAndSettle();
    final roomView = find.byKey(const PageStorageKey('now-playing-scroll'));
    final outer = tester.widget<CustomScrollView>(roomView).controller!;
    final lyrics = find.byType(LyricsPanel);
    expect(tester.getCenter(lyrics).dy,
        closeTo(tester.getCenter(roomView).dy, 2));

    final scroll = find.descendant(
        of: lyrics, matching: find.byType(SingleChildScrollView));
    final inner = tester.widget<SingleChildScrollView>(scroll).controller!;
    final originalOffset = inner.offset;
    final artist = find.text('About Fixture artist', skipOffstage: false);
    await tester.scrollUntilVisible(artist, 180,
        scrollable: find.descendant(
          of: roomView, matching: find.byType(Scrollable),
        ).first);
    await tester.pumpAndSettle();
    final artistOffset = outer.offset;

    player.lyricPosition = 22;
    player.progress.value++;
    await tester.pumpAndSettle();
    expect(outer.offset, artistOffset);
    expect(inner.offset, greaterThan(originalOffset));

    await tester.pumpWidget(room(ListeningRoomPane.lyrics, 1));
    await tester.pumpAndSettle();
    expect(tester.getCenter(lyrics).dy,
        closeTo(tester.getCenter(roomView).dy, 2));
    expect(tester.getCenter(find.text('Fixture line 22')).dy,
        closeTo(tester.getCenter(scroll).dy, 2));
    expect(tester.takeException(), isNull);
  });
}
