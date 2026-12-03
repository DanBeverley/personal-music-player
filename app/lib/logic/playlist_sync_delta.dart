class PlaylistSyncEntry {
  const PlaylistSyncEntry({
    required this.id,
    required this.name,
    required this.coverColorValue,
    required this.coverImagePath,
    required this.tracks,
  });

  final String id;
  final String name;
  final int? coverColorValue;
  final String? coverImagePath;
  final List<Map<String, dynamic>> tracks;
}

class PlaylistSyncChange {
  const PlaylistSyncChange({
    required this.before,
    required this.after,
    required this.metadataChanged,
    required this.tracksChanged,
  });

  final PlaylistSyncEntry before;
  final PlaylistSyncEntry after;
  final bool metadataChanged;
  final bool tracksChanged;
}

class PlaylistSyncDelta {
  const PlaylistSyncDelta({
    required this.created,
    required this.deleted,
    required this.changed,
  });

  final List<PlaylistSyncEntry> created;
  final List<PlaylistSyncEntry> deleted;
  final List<PlaylistSyncChange> changed;
}

PlaylistSyncDelta playlistSyncDelta(
  Iterable<PlaylistSyncEntry> previous,
  Iterable<PlaylistSyncEntry> next,
) {
  final previousById = {for (final entry in previous) entry.id: entry};
  final nextById = {for (final entry in next) entry.id: entry};
  final created = <PlaylistSyncEntry>[];
  final deleted = <PlaylistSyncEntry>[];
  final changed = <PlaylistSyncChange>[];

  for (final entry in nextById.values) {
    final before = previousById[entry.id];
    if (before == null) {
      created.add(entry);
      continue;
    }
    final metadataChanged = !_sameMetadata(before, entry);
    final tracksChanged = !_sameTracks(before.tracks, entry.tracks);
    if (!metadataChanged && !tracksChanged) continue;
    changed.add(PlaylistSyncChange(
      before: before,
      after: entry,
      metadataChanged: metadataChanged,
      tracksChanged: tracksChanged,
    ));
  }
  for (final entry in previousById.values) {
    if (!nextById.containsKey(entry.id)) deleted.add(entry);
  }
  return PlaylistSyncDelta(created: created, deleted: deleted, changed: changed);
}

bool playlistSyncEntryEquals(PlaylistSyncEntry left, PlaylistSyncEntry right) =>
    _sameMetadata(left, right) && _sameTracks(left.tracks, right.tracks);

bool _sameMetadata(PlaylistSyncEntry left, PlaylistSyncEntry right) =>
    left.name == right.name &&
    left.coverColorValue == right.coverColorValue &&
    left.coverImagePath == right.coverImagePath;

bool _sameTracks(List<Map<String, dynamic>> left, List<Map<String, dynamic>> right) {
  if (left.length != right.length) return false;
  for (var index = 0; index < left.length; index++) {
    if (!_deepEquals(left[index], right[index])) return false;
  }
  return true;
}

bool _deepEquals(Object? left, Object? right) {
  if (identical(left, right) || left == right) return true;
  if (left is Map && right is Map) {
    if (left.length != right.length) return false;
    for (final key in left.keys) {
      if (!right.containsKey(key) || !_deepEquals(left[key], right[key])) {
        return false;
      }
    }
    return true;
  }
  if (left is List && right is List) {
    if (left.length != right.length) return false;
    for (var index = 0; index < left.length; index++) {
      if (!_deepEquals(left[index], right[index])) return false;
    }
    return true;
  }
  return false;
}
