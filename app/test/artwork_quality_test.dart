import 'package:auralis_engine/web/artwork_image.dart';
import 'package:auralis_engine/web/music_api.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Home upgrades yt3 album thumbnails and respects data saver', () {
    const url = 'https://yt3.googleusercontent.com/album=w120-h120-l90-rj';
    expect(ArtworkImage.sources([url], 328, 1),
        [url.replaceAll('120', '384'), url]);
    expect(ArtworkImage.sources([url], 328, 3).first,
        url.replaceAll('120', '1024'));
    expect(ArtworkImage.sources([url], 328, 3, dataSaver: true),
        [url.replaceAll('120', '384')]);
    expect(ArtworkImage.sources(['$url?sig=s'], 328, 3), ['$url?sig=s']);
  });

  test('large covers try matching HD video art and preserve the fallback', () {
    const url = 'https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg';
    expect(ArtworkImage.sources([url], 320, 2),
        [url.replaceFirst('hqdefault', 'maxresdefault'), url]);
    expect(ArtworkImage.sources([url], 320, 2, dataSaver: true), [url]);
    expect(ArtworkImage.sources([url], 48, 3), [url]);
  });

  test('cover pixels follow device density and traffic limits', () {
    expect(ArtworkImage.pixelSize(44, 3), 160);
    expect(ArtworkImage.pixelSize(72, 3), 256);
    expect(ArtworkImage.pixelSize(174, 3), 640);
    expect(ArtworkImage.pixelSize(350, 3), 1536);
    expect(ArtworkImage.pixelSize(900, 3), 2048);
    expect(ArtworkImage.pixelSize(350, 3, dataSaver: true), 384);
  });

  test('upgrade supported sources and retain originals without rewriting signatures', () {
    const url = 'https://neatie.example/entity_artwork/0123456789abcdef0123456789abcdef?size=160';
    const apple = 'https://is1-ssl.mzstatic.com/image/thumb/album/100x100bb.jpg';
    const google = 'https://lh3.googleusercontent.com/cover=w120-h120-l90-rj';
    const signed = '$google?signature=abc';
    final sources = ArtworkImage.sources([url, apple, google, signed], 350, 3);
    expect(sources.first, endsWith('?size=1536'));
    expect(sources, contains(apple.replaceFirst('100x100', '1536x1536')));
    expect(sources, contains(google.replaceFirst('w120-h120', 'w1536-h1536')));
    expect(sources.where((s) => s.contains('signature')), [signed]);
    expect(ArtworkImage.sources([url], 350, 3, dataSaver: true).single, endsWith('size=384'));
  });

  test('prefer square release art, keep video identity and exclude artist portraits', () {
    final api = MusicApi(Uri.parse('https://neatie.example'));
    addTearDown(api.client.close);
    final urls = api.artworkUrls({
      'id': 'abcdefghijk', 'source_provider': 'youtube',
      'thumbnail': 'https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg',
      'artist_thumbnail': 'https://example.com/portrait.jpg',
      'images': [
        {'width': 1200, 'height': 1200, 'url': 'https://example.com/album.jpg'},
        {'width': 80, 'height': 80, 'url': 'https://example.com/small.jpg'},
      ],
      'artwork_source_urls': ['https://example.com/portrait.jpg',
        'https://i.ytimg.com/vi/XXXXXXXXXXX/hqdefault.jpg'],
    }, 'track');
    expect(urls.first, endsWith('/album.jpg'));
    expect(urls.join(), isNot(contains('portrait')));
    expect(urls.join(), isNot(contains('XXXXXXXXXXX')));
  });
}
