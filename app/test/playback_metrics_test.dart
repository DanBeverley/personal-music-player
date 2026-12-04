import 'package:auralis_engine/web/playback_metrics.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('recovery stays in the same attempt and a seek is not a success', () {
    final events = <Map<String, Object>>[];
    final metrics = PlaybackMetrics(events.add);
    void media(String event, double position, {bool playing = true}) {
      metrics.observe(event, position,
          playing: playing, paused: false, wantsPlayback: true);
    }

    metrics.begin('selection');
    media('playing', 0);
    media('seeking', 90, playing: false);
    media('seeked', 90);
    media('timeupdate', 90);
    expect(events.map((event) => event['event']), ['attempt', 'start']);
    media('waiting', 90, playing: false);
    media('stalled', 90, playing: false);
    metrics.begin('resume', continuing: true);
    media('playing', 90);
    media('timeupdate', 93.1);
    metrics.end();

    expect(events.map((event) => event['event']),
        ['attempt', 'start', 'stall', 'stall_end', 'success']);
    expect(events.map((event) => event['attempt_id']).toSet(), hasLength(1));
  });

  test('intentional pause and terminal failure have different outcomes', () {
    final events = <Map<String, Object>>[];
    final metrics = PlaybackMetrics(events.add);
    metrics.begin('selection');
    metrics.end();
    metrics.begin('resume');
    metrics.fail();
    expect(events.map((event) => event['event']),
        ['attempt', 'cancelled', 'attempt', 'failure']);
  });
}
