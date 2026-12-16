import 'package:auralis_engine/web/playback_diagnostics.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('playback exports preserve refusal and retry facts without secrets', () {
    final archive = <Map<String, dynamic>>[];
    final diagnostics = PlaybackDiagnostics({}, onArchive: archive.add);
    const trace = '1234567890abcdef1234567890abcdef';
    diagnostics.attachDelivery(trace, {
      'traceId': trace,
      'requests': [
        {
          'requestId': 'incident',
          'providerMedia': [
            {
              'status': 403,
              'providerOffset': 65536,
              'leaseFingerprint': 'first-lease',
              'url': 'https://example.test/?signature=secret',
              'cookie': 'private',
            },
            {
              'status': 206,
              'providerOffset': 0,
              'leaseFingerprint': 'second-lease',
            },
          ],
        },
      ],
    });
    final exported = (archive.single['requests'] as List).single as Map;
    expect(exported['requestId'], 'incident');
    final media = (exported['providerMedia'] as List).cast<Map>();
    expect(media.map((row) => row['status']), [403, 206]);
    expect(media.map((row) => row['leaseFingerprint']),
        ['first-lease', 'second-lease']);
    expect(media.first['providerOffset'], 65536);
    expect(exported.toString(), isNot(contains('signature')));
    expect(exported.toString(), isNot(contains('private')));
  });
}
