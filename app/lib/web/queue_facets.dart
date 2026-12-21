// A facet is a view onto source indices. Never rebuild or reorder playback.
Map<String, List<int>> queueFacets(List<Map<String, dynamic>> tracks) {
  final groups = <String, Set<int>>{};
  const genres = [
    'Alternative Rock',
    'Grunge',
    'Rock',
    'Hard Rock',
    'Classic Rock',
    'Indie Rock',
    'Rock & Roll',
    'Metal',
    'Heavy Metal',
    'Thrash Metal',
    'Punk Rock',
    'Pop',
    'Hip Hop',
    'Electronic',
    'Jazz',
    'Drum and Bass',
    'R&B',
    'Soul',
    'Country',
    'Blues',
    'Reggae'
  ];
  final labels = {
    for (final name in genres) name.toLowerCase(): name,
    'rock n roll': 'Rock & Roll',
    'rock and roll': 'Rock & Roll',
    'dnb': 'Drum and Bass'
  };
  for (final (i, track) in tracks.indexed) {
    for (final field in ['genres', 'genre', 'discovery_genres', 'tags']) {
      final raw = track[field];
      for (final value in raw is List ? raw : [raw]) {
        final tag = value is Map ? value['name'] : value;
        if (tag is! String) continue;
        final label = labels[tag.trim().toLowerCase().replaceAll('-', ' ')];
        if (label != null) (groups[label] ??= {}).add(i);
      }
    }
    final date = track['release_year'] ??
        track['year'] ??
        track['release_date'] ??
        track['releaseDate'];
    final year = int.tryParse(
        RegExp(r'^([0-9]{4})(?:-|$)').firstMatch('$date')?.group(1) ?? '');
    if (year != null && year >= 1900 && year <= DateTime.now().year) {
      (groups['${year ~/ 10 * 10}s'] ??= {}).add(i);
    }
  }
  final result = <String, List<int>>{};
  final sorted = groups.entries.toList()
    ..sort((a, b) {
      final bySize = b.value.length.compareTo(a.value.length);
      return bySize != 0 ? bySize : a.key.compareTo(b.key);
    });
  for (final group in sorted) {
    final ids = group.value;
    if (ids.length < 3 || ids.length == tracks.length) continue;
    if (result.values.any((v) {
      final overlap = v.where(ids.contains).length;
      return overlap >= 0.85 * (v.length + ids.length - overlap);
    })) continue;
    result[group.key] = ids.toList();
    if (result.length == 6) break;
  }
  return result;
}
