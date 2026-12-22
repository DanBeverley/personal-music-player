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
    'drum & bass': 'Drum and Bass',
    'hiphop': 'Hip Hop',
    'alternative metal': 'Metal',
    'dnb': 'Drum and Bass'
  };
  for (final (i, track) in tracks.indexed) {
    for (final field in ['genres', 'genre', 'subgenre', 'discovery_genres', 'tags',
      'recording_tags', 'queue_artist_styles']) {
      final raw = track[field];
      for (final value in raw is List ? raw : [raw]) {
        if (value is Map && value['weight'] is num && value['weight'] < 20) continue;
        final tag = value is Map ? value['name'] : value;
        if (tag is! String) continue;
        final label = labels[tag.trim().toLowerCase().replaceAll('-', ' ')];
        if (label == null) continue;
        (groups[label] ??= {}).add(i);
        if (const {'Grunge', 'Alternative Rock', 'Hard Rock', 'Classic Rock',
          'Indie Rock', 'Rock & Roll', 'Punk Rock'}.contains(label)) {
          (groups['Rock'] ??= {}).add(i);
        }
        if (label == 'Grunge') (groups['Alternative Rock'] ??= {}).add(i);
      }
    }
    for (final field in ['release_year', 'year', 'release_date', 'releaseDate', 'date']) {
      final date = track[field];
      final year = int.tryParse(
          RegExp(r'^([0-9]{4})(?:-|$)').firstMatch('$date')?.group(1) ?? '');
      if (year == null || year < 1900 || year > DateTime.now().year) continue;
      (groups['${year ~/ 10 * 10}s'] ??= {}).add(i);
      break;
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
