// Headless integration target. Uses the real BrowserAudio port on a local test API.
import 'dart:async';
import 'dart:convert';
import 'package:web/web.dart' as web;
import '../lib/web/browser_audio.dart';

Future<void> main() async {
  final a = BrowserAudio();
  final out = <String, Object?>{};
  final watch = Stopwatch()..start();
  final params = Uri.base.queryParameters;
  Uri url(String id, String session) => Uri.parse(
      '/playback/stream/$id?resolve=1&preferred_cached_variant=aac-v1&direct_cached=1&playback_session=$session');
  try {
    final id = params['first']!;
    final next = params['next']!;
    a.load(url(id,'smoke'), {'videoId': id, 'title': 'First'});
    await a.play().timeout(const Duration(seconds: 25));
    out['play'] = watch.elapsedMilliseconds;
    out['matches'] = a.sourceMatches;
    final moved = a.element.onSeeked.first;
    a.seek(a.duration - 12);
    await moved.timeout(const Duration(seconds: 10));
    final ended = a.element.onEnded.first.then((_) => watch.elapsedMilliseconds);
    final start = watch.elapsedMilliseconds;
    await a.stage(url(next,'next-1234-1&stage_next=1&background=1'),
        {'videoId': next, 'title': 'Next'}, requireRunway: true)
        .timeout(const Duration(seconds: 22));
    out['ready'] = watch.elapsedMilliseconds - start;
    final end = await ended.timeout(const Duration(seconds: 18));
    await a.commitStaged();
    out['gap'] = watch.elapsedMilliseconds - end;
    await Future<void>.delayed(const Duration(milliseconds: 350));
    out['position'] = a.position;
    out['adopted'] = a.sourceMatches && a.position > 0;
  } catch (error) {
    out['error'] = error.runtimeType.toString();
  } finally {
    a.dispose();
    web.document.title = jsonEncode(out);
  }
}
