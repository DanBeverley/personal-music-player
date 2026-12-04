import 'package:auralis_engine/logic/artist_identity.dart';
import 'package:auralis_engine/logic/details_provider.dart';
import 'package:auralis_engine/widgets/home/search_surface_widgets.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const artistId = 'UCAAAAAAAAAAAAAAAAAAAAAA';
  const otherId = 'UCBBBBBBBBBBBBBBBBBBBBBB';

  test('name-only saved artists require a unique catalog match', () {
    const original = <String, dynamic>{'name': 'Artist'};
    const artist = <String, dynamic>{'name': 'Artist', 'id': artistId};
    expect(
        findArtistReference(original, {
          'artists': [artist]
        })?['id'],
        artistId);
    expect(
      findArtistReference(original, {
        'artists': [
          artist,
          {'name': 'Artist', 'id': otherId}
        ],
      }),
      isNull,
    );
    expect(
      findArtistReference({
        'name': 'Artist',
        'id': otherId
      }, {
        'artists': [
          artist,
          {'name': 'Artist', 'id': otherId}
        ],
      })?['id'],
      otherId,
    );
  });

  testWidgets('artist Search uses catalog top songs and deduplicates them',
      (tester) async {
    const artist = <String, dynamic>{'name': 'Artist', 'id': artistId};
    const topSong = <String, dynamic>{
      'id': 'track:top',
      'title': 'Catalog song'
    };
    await tester.pumpWidget(ProviderScope(
      overrides: [
        artistOverviewProvider(artistId).overrideWith(
          (ref) async => {
            'top_songs': [topSong]
          },
        ),
      ],
      child: MaterialApp(
          home: Scaffold(
              body: SingleChildScrollView(
        child: NeatieSearchResultsSection(
          query: 'Artist',
          queryIntent: 'mixed',
          topResult: const {'entity_type': 'artist', 'item': artist},
          leadArtist: artist,
          containingAlbum: null,
          selectedTab: 'top',
          isLoading: false,
          loadingSurfaces: const {},
          appendedItemKeys: const {},
          tracks: const [topSong],
          artists: const [],
          albums: const [],
          recentlyPlayedTracks: const [],
          similarArtists: const [],
          similarTracks: const [],
          playlists: const [],
          errorMessage: null,
          onPlayTrack: (_) {},
          onPrimeTrack: (_) {},
          onOpenTrack: (_) {},
          onOpenArtist: (_) {},
          onOpenAlbum: (_) {},
          onOpenPlaylist: (_) {},
        ),
      ))),
    ));
    await tester.pumpAndSettle();
    expect(find.text('Top songs by Artist'), findsOneWidget);
    expect(find.text('Catalog song'), findsOneWidget);
    expect(find.text('More from Artist'), findsNothing);
    expect(find.text('Works by Artist'), findsNothing);
  });

  testWidgets('late tracks append below related artists without shifting them',
      (tester) async {
    final scroll = ScrollController();
    addTearDown(scroll.dispose);
    final initial = List.generate(
        12,
        (i) => <String, dynamic>{
              'id': 'track:$i',
              'title': 'Initial $i',
              'artist': 'Artist',
            });
    Widget page(List<Map<String, dynamic>> tracks,
            {bool artworkReady = false}) =>
        ProviderScope(
          child: MaterialApp(
              home: Scaffold(
                  body: SingleChildScrollView(
            controller: scroll,
            child: NeatieSearchResultsSection(
              query: 'Track',
              queryIntent: 'track',
              topResult: null,
              leadArtist: null,
              containingAlbum: null,
              selectedTab: 'top',
              isLoading: false,
              loadingSurfaces: const {},
              appendedItemKeys: const {},
              tracks: tracks,
              artists: const [],
              albums: [
                {
                  'id': 'album:late',
                  'title': 'Late album',
                  'artist': 'Artist',
                  if (artworkReady)
                    'thumbnail': 'https://example.test/album.jpg'
                },
              ],
              recentlyPlayedTracks: const [],
              similarArtists: const [
                {'id': 'artist:neighbor', 'name': 'Neighbor'}
              ],
              similarTracks: const [],
              playlists: const [],
              errorMessage: null,
              onPlayTrack: (_) {},
              onPrimeTrack: (_) {},
              onOpenTrack: (_) {},
              onOpenArtist: (_) {},
              onOpenAlbum: (_) {},
              onOpenPlaylist: (_) {},
            ),
          ))),
        );
    await tester.pumpWidget(page(initial));
    await tester.pumpAndSettle();
    scroll.jumpTo(scroll.position.maxScrollExtent);
    await tester.pumpAndSettle();
    final anchor = tester.getTopLeft(find.text('Related artists'));
    final offset = scroll.offset;
    final late = {'id': 'track:late', 'title': 'Late song', 'artist': 'Artist'};
    await tester.pumpWidget(page([...initial, late], artworkReady: true));
    await tester.pumpAndSettle();
    expect(scroll.offset, offset);
    expect(tester.getTopLeft(find.text('Related artists')), anchor);
    expect(
        tester.getTopLeft(find.text('Late song')).dy, greaterThan(anchor.dy));
    expect(
        tester.getTopLeft(find.text('Late album')).dy, greaterThan(anchor.dy));
    await tester.pumpWidget(page([...initial, late, late], artworkReady: true));
    await tester.pumpAndSettle();
    expect(find.text('Late song'), findsOneWidget);
  });
}
