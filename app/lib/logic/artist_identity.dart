/// Returns a catalog artist ID from a provider identity, including saved aliases.
String? catalogArtistId(Map<String, dynamic> artist) {
  for (final field in ['provider_artist_id', 'browseId', 'artist_id', 'id']) {
    final id = (artist[field]?.toString() ?? '').trim();
    final value = id.startsWith('provider:artist:')
        ? id.substring('provider:artist:'.length)
        : id;
    if (value.startsWith('UC') && value.length == 24) return value;
  }
  return null;
}

String artistOverviewPath(String id) =>
    '/artist/${Uri.encodeComponent(id)}?view=overview';

String _artistName(Map<String, dynamic> row) =>
    (row['name'] ?? row['artist'] ?? row['channel'] ?? '')
        .toString()
        .trim()
        .toLowerCase()
        .replaceAll(RegExp(r'\s+'), ' ');

/// Accept a matching provider ID, or one unambiguous exact artist name.
Map<String, dynamic>? findArtistReference(
  Map<String, dynamic> original,
  Map<String, dynamic> results,
) {
  final expected = _artistName(original);
  if (expected.isEmpty) return null;
  final originalId = catalogArtistId(original);
  final top = results['top_result'];
  final candidates = <dynamic>[
    if (top is Map && top['entity_type'] == 'artist') top['item'],
    results['lead_artist'],
    if (results['artists'] case final List artists) ...artists,
  ];
  final exact = <String, Map<String, dynamic>>{};
  for (final row in candidates.whereType<Map>()) {
    final artist = Map<String, dynamic>.from(row);
    final id = catalogArtistId(artist);
    if (id == null) continue;
    if (id == originalId) return {...original, ...artist, 'id': id};
    if (_artistName(artist) == expected) {
      exact.putIfAbsent(id, () => artist);
    }
  }
  if (exact.length != 1) return null;
  final match = exact.entries.single;
  return {...original, ...match.value, 'id': match.key};
}
