import 'package:auralis_engine/web/home_widgets.dart';
import 'package:auralis_engine/web/mix_cover.dart';
import 'package:auralis_engine/web/music_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('public charts retain their chart type and actual country', () {
    final trending = MixCoverDesign.fromItem({
      'id': 'home-chart:youtube:US',
      'title': 'Trending in the United States',
    })!;
    expect((trending.asset, trending.heading, trending.caption),
        ('trending', 'Trending', 'United States'));
    final top = MixCoverDesign.fromItem({
      'id': 'home-chart:apple:VN',
      'title': 'Top 100 · Vietnam',
    })!;
    expect((top.asset, top.number, top.caption), ('top-100', '100', 'Vietnam'));
    expect(MixCoverDesign.fromItem({
      'id': 'home-chart:youtube_daily:GLOBAL',
      'title': 'Daily Top Music Videos - Global',
    })?.asset, 'global-videos');
    expect(MixCoverDesign.fromItem({
      'id': 'home-chart:listenbrainz_week:GLOBAL',
      'title': 'Global Weekly Top Songs',
    })?.asset, 'weekly-global');
    expect(MixCoverDesign.fromItem({
      'id': 'community-cover',
      'title': 'Rock',
      'mix_theme_tag': 'rock',
    }), isNull);
  });

  testWidgets('published genre covers override older cover art at card size',
      (tester) async {
    final api = MusicApi(Uri.parse('https://neatie.example'));
    addTearDown(api.client.close);
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: HomeArtwork(
          api: api,
          kind: 'mix',
          size: 112,
          item: const {
            'title': '1990s Alternative Rock',
            'mix_concept_id': 'alt-rock-1990s',
            'mix_theme_tag': 'alternative rock',
            'mix_theme_era': 1990,
            'mix_cover_url': '/entity_artwork/previous-cover',
          },
        ),
      ),
    ));
    await tester.pumpAndSettle();
    expect(find.byType(Image), findsOneWidget);
    final provider = tester.widget<Image>(find.byType(Image)).image;
    expect(provider, isA<AssetImage>());
    expect((provider as AssetImage).assetName,
        'assets/mix_covers/alternative-rock.webp');
    expect(find.text('Alternative Rock'), findsOneWidget);
    expect(find.text('1990S'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
