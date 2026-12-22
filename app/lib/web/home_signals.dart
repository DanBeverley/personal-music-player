import '../logic/track_metadata.dart';
import 'guest_home_state.dart';

List<Map<String, dynamic>> recentRecordings(Iterable<Map<String, dynamic>> tracks) {
  final seen = <String>{};
  final sources = <String>{};
  return tracks.where((t) => extractTrackId(t) != null && t['playable'] != false &&
      sources.add(extractTrackId(t)!) &&
      seen.add(GuestHomeState.recordingIdentity(t))).take(30).toList();
}

List<Map<String, dynamic>> rediscoverTracks({
  required Iterable<Map<String, dynamic>> history,
  required Iterable<Map<String, dynamic>> likes,
  required DateTime now,
}) {
  final liked = likes.map(GuestHomeState.recordingIdentity).toSet();
  final newest = <String, Map<String, dynamic>>{};
  num lastPlayed(Map<String, dynamic> track) =>
      (track['last_played_at'] as num?) ?? 0;
  for (final track in history) {
    if (extractTrackId(track) == null || track['playable'] == false) continue;
    final id = GuestHomeState.recordingIdentity(track);
    final previous = newest[id];
    if (previous == null || lastPlayed(track) > lastPlayed(previous)) {
      newest[id] = track;
    }
  }
  final today = now.millisecondsSinceEpoch / 1000;
  final regular = <Map<String, dynamic>>[];
  final deeper = <Map<String, dynamic>>[];
  for (final track in newest.values) {
    final age = (today - lastPlayed(track)) / 86400;
    if (lastPlayed(track) <= 0 || age < 7) continue;
    final familiar = liked.contains(GuestHomeState.recordingIdentity(track)) ||
        (track['play_count'] as num? ?? 0) >= 2;
    if (familiar && age >= 14) {
      regular.add(track);
    } else if (familiar || age >= 14) {
      deeper.add(track);
    }
  }
  final day = now.toUtc().millisecondsSinceEpoch ~/ Duration.millisecondsPerDay;
  Iterable<Map<String, dynamic>> rotate(List<Map<String, dynamic>> pool) sync* {
    if (pool.isEmpty) return;
    pool.sort((a, b) => lastPlayed(b).compareTo(lastPlayed(a)));
    final stride = pool.length >= 12 ? 4 : pool.length >= 5 ? 3 : 1;
    final offset = day * stride % pool.length;
    yield* pool.skip(offset);
    yield* pool.take(offset);
  }
  final primary = rotate(regular).toList();
  final extra = rotate(deeper).toList();
  return [...primary.take(3), ...extra.take(1), ...primary.skip(3), ...extra.skip(1)];
}

/// Builds bounded Home evidence from the active account's library and the
/// current track only after playback has advanced beyond its start.
Map<String, dynamic> buildWebHomeSignals({
  required Iterable<Map<String, dynamic>> likedTracks,
  required Iterable<Map<String, dynamic>> playlists,
  required bool libraryKnown,
  bool allowColdStart = false,
  Map<String, dynamic>? currentTrack,
  double currentPosition = 0,
  Iterable<Map<String, dynamic>> playedSnapshots = const [],
  Iterable<Map<String, dynamic>>? frequentSnapshots,
}) {
  final boundedSnapshots =
      playedSnapshots.toList().reversed.take(32).toList(growable: false);
  final frequent = (frequentSnapshots ?? boundedSnapshots)
      .where((item) => (item['play_count'] as num? ?? 1) >= 2)
      .toList()
    ..sort(
        (a, b) => (b['play_count'] as num).compareTo(a['play_count'] as num));
  final libraryTrackIds = <String>{};
  final artistHints = <String>{};
  final playlistNames = <String>[];
  final likedSnapshots = <Map<String, dynamic>>[];

  void addLibraryTrack(Map<String, dynamic> track) {
    final id = extractTrackId(track);
    if (id != null) libraryTrackIds.add(id);
    artistHints.addAll(extractTrackArtists(track));
  }

  for (final track in likedTracks) {
    addLibraryTrack(track);
    if (likedSnapshots.length < 8 && extractTrackId(track) != null) {
      likedSnapshots.add({...normalizeTrack(track), 'is_favorite': true});
    }
  }
  for (final playlist in playlists) {
    final name = playlist['name']?.toString().trim() ?? '';
    if (name.isNotEmpty && playlistNames.length < 10) playlistNames.add(name);
    final rawTracks = playlist['tracks'];
    if (rawTracks is List) {
      for (final rawTrack in rawTracks.whereType<Map>()) {
        addLibraryTrack(Map<String, dynamic>.from(rawTrack));
      }
    }
  }

  Map<String, dynamic>? playedSnapshot;
  String? playedId;
  if (currentPosition > 0 && currentTrack != null) {
    playedId = extractTrackId(currentTrack);
    if (playedId != null) {
      final normalized = normalizeTrack(currentTrack);
      playedSnapshot = {
        'id': playedId,
        'track_key': playedId,
        'title': normalized['title'],
        'artist': normalized['artist'],
        'channel': normalized['channel'],
        'album': normalized['album'],
        'thumbnail': normalized['thumbnail'],
        'duration': trackDurationSeconds(normalized),
      };
    }
  }

  final hasSignals = libraryTrackIds.isNotEmpty ||
      artistHints.isNotEmpty ||
      playlistNames.isNotEmpty ||
      playedId != null ||
      boundedSnapshots.isNotEmpty;
  return {
    if (hasSignals)
      'client_signal_tier': 'personalized'
    else if (libraryKnown && allowColdStart) ...{
      'client_signal_tier': 'cold_start',
      'fresh_account_empty_home': true,
    },
    if (libraryTrackIds.isNotEmpty)
      'library_track_ids': libraryTrackIds.take(28).toList(growable: false),
    if (likedSnapshots.isNotEmpty) 'anchor_track_snapshots': likedSnapshots,
    if (artistHints.isNotEmpty)
      'artist_hints': artistHints.take(6).toList(growable: false),
    if (playlistNames.isNotEmpty) 'playlist_names': playlistNames,
    if (frequent.isNotEmpty) ...{
      'top_track_ids':
          frequent.map(extractTrackId).whereType<String>().take(16).toList(),
      'top_track_snapshots': frequent.take(16).toList(),
    },
    if (playedId != null || boundedSnapshots.isNotEmpty)
      'recent_track_ids': <String>[
        if (playedId != null) playedId,
        ...boundedSnapshots.map(extractTrackId).whereType<String>(),
      ].toSet().take(32).toList(growable: false),
    if (playedSnapshot != null || boundedSnapshots.isNotEmpty) ...{
      'recent_track_snapshots': <Map<String, dynamic>>[
        if (playedSnapshot != null) playedSnapshot,
        ...boundedSnapshots,
      ].take(32).toList(growable: false),
      'last_played_tracks': <Map<String, dynamic>>[
        if (playedSnapshot != null) playedSnapshot,
        ...boundedSnapshots,
      ].take(32).toList(growable: false),
    },
  };
}
