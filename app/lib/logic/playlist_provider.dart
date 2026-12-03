import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'auth_provider.dart';
import 'interaction_events.dart';
import 'playlist_sync_delta.dart';

class Playlist {
  final String id;
  final String name;
  final List<dynamic> tracks;
  final int? coverColorValue;
  final String? coverImagePath;

  Playlist({
    required this.id,
    required this.name,
    required this.tracks,
    this.coverColorValue,
    this.coverImagePath,
  });

  Playlist copyWith({
    String? name,
    List<dynamic>? tracks,
    int? coverColorValue,
    String? coverImagePath,
    bool clearCoverImage = false,
  }) {
    return Playlist(
      id: id,
      name: name ?? this.name,
      tracks: tracks ?? this.tracks,
      coverColorValue: coverColorValue ?? this.coverColorValue,
      coverImagePath:
          clearCoverImage ? null : coverImagePath ?? this.coverImagePath,
    );
  }

  Map<String, dynamic> toJson() => {
        'id': id,
        'name': name,
        'tracks': tracks,
        'cover_color_value': coverColorValue,
        'cover_image_path': coverImagePath,
      };

  factory Playlist.fromJson(Map<String, dynamic> json) {
    return Playlist(
      id: json['id'],
      name: json['name'],
      tracks: json['tracks'] ?? const [],
      coverColorValue: json['cover_color_value'],
      coverImagePath: json['cover_image_path'],
    );
  }
}

const List<int> _playlistCoverDefaults = <int>[
  0xFF4C5363,
  0xFF3F4A5A,
  0xFF5B4F4B,
  0xFF37424A,
  0xFF514959,
  0xFF5A5A5A,
];

int _defaultPlaylistCoverForName(String seed) {
  final index = seed.hashCode.abs() % _playlistCoverDefaults.length;
  return _playlistCoverDefaults[index];
}

Map<String, dynamic> _normalizePlaylistTrack(dynamic rawTrack) {
  final track = Map<String, dynamic>.from(rawTrack as Map);
  final id = (track['id'] ?? track['videoId'])?.toString();
  return {
    ...track,
    if (id != null) 'id': id,
    if (id != null && track['videoId'] == null) 'videoId': id,
    if (track['channel'] == null && track['author'] != null)
      'channel': track['author'],
    if (track['author'] == null && track['channel'] != null)
      'author': track['channel'],
    'isHidden': track['isHidden'] == true,
  };
}

class PlaylistNotifier extends StateNotifier<List<Playlist>> {
  final Ref ref;
  String _scopeId = 'guest';
  Future<void> _persistQueue = Future<void>.value();

  PlaylistNotifier(this.ref) : super(const []) {
    unawaited(reloadForCurrentScope());
  }

  Future<List<Playlist>> _loadLocalPlaylists(String scopeId) async {
    try {
      final file = await getScopedDataFile('playlists.json', scopeId);
      if (!file.existsSync()) return const [];
      final raw = jsonDecode(await file.readAsString()) as List<dynamic>;
      return raw
          .map((entry) => Playlist.fromJson(
              Map<String, dynamic>.from(entry as Map<dynamic, dynamic>)))
          .toList(growable: false);
    } catch (error) {
      debugPrint('Playlist local load failed: $error');
      return const [];
    }
  }

  Future<void> _saveLocalPlaylists(
    List<Playlist> playlists, [
    String? scopeId,
  ]) async {
    try {
      final file = await getScopedDataFile('playlists.json', scopeId ?? _scopeId);
      await file.writeAsString(
        jsonEncode(playlists.map((playlist) => playlist.toJson()).toList()),
      );
    } catch (error) {
      debugPrint('Playlist local save failed: $error');
    }
  }

  Future<List<PlaylistSyncEntry>?> _loadSyncBase(String scopeId) async {
    try {
      final file = await getScopedDataFile('playlist_sync_base.json', scopeId);
      if (!file.existsSync()) return null;
      final raw = jsonDecode(await file.readAsString()) as List<dynamic>;
      return raw
          .map((entry) =>
              _syncEntryFromJson(Map<String, dynamic>.from(entry as Map)))
          .toList(growable: false);
    } catch (error) {
      debugPrint('Playlist sync base load failed: $error');
      return null;
    }
  }

  Future<void> _saveSyncBase(
    List<PlaylistSyncEntry> playlists,
    String scopeId,
  ) async {
    try {
      final file = await getScopedDataFile('playlist_sync_base.json', scopeId);
      await file.writeAsString(jsonEncode(
        playlists.map(_syncEntryToJson).toList(growable: false),
      ));
    } catch (error) {
      debugPrint('Playlist sync base save failed: $error');
    }
  }

  PlaylistSyncEntry _syncEntry(Playlist playlist) => PlaylistSyncEntry(
        id: playlist.id,
        name: playlist.name,
        coverColorValue: playlist.coverColorValue,
        coverImagePath: _cloudSafeCoverPath(playlist.coverImagePath),
        tracks: playlist.tracks
            .map((track) => _normalizePlaylistTrack(track))
            .toList(growable: false),
      );

  PlaylistSyncEntry _syncEntryFromJson(Map<String, dynamic> json) =>
      PlaylistSyncEntry(
        id: json['id']?.toString() ?? '',
        name: json['name']?.toString() ?? 'Untitled Playlist',
        coverColorValue: json['cover_color_value'] as int?,
        coverImagePath: json['cover_image_path']?.toString(),
        tracks: (json['tracks'] as List<dynamic>? ?? const [])
            .map((track) => Map<String, dynamic>.from(track as Map))
            .toList(growable: false),
      );

  Map<String, dynamic> _syncEntryToJson(PlaylistSyncEntry playlist) => {
        'id': playlist.id,
        'name': playlist.name,
        'cover_color_value': playlist.coverColorValue,
        'cover_image_path': playlist.coverImagePath,
        'tracks': playlist.tracks,
      };

  List<PlaylistSyncEntry> _syncEntries(Iterable<Playlist> playlists) =>
      playlists.map(_syncEntry).toList(growable: false);

  Future<List<Playlist>> _loadCloudPlaylists(String userId) async {
    final client = supabaseClientOrNull;
    if (client == null) return const [];

    final playlistRows = await client
        .from('playlists')
        .select('id,name,cover_color_value,cover_image_path')
        .eq('user_id', userId)
        .order('created_at');

    final trackRows = await client
        .from('playlist_tracks')
        .select('playlist_id,position,track_data')
        .eq('user_id', userId)
        .order('position');

    final tracksByPlaylist = <String, List<dynamic>>{};
    for (final rawTrack in trackRows as List<dynamic>) {
      final row = Map<String, dynamic>.from(rawTrack as Map);
      final playlistId = row['playlist_id']?.toString();
      if (playlistId == null || playlistId.isEmpty) continue;
      tracksByPlaylist.putIfAbsent(playlistId, () => <dynamic>[]);
      tracksByPlaylist[playlistId]!.add(
        Map<String, dynamic>.from(row['track_data'] as Map),
      );
    }

    return (playlistRows as List<dynamic>).map((rawPlaylist) {
      final row = Map<String, dynamic>.from(rawPlaylist as Map);
      final playlistId = row['id'].toString();
      return Playlist(
        id: playlistId,
        name: row['name']?.toString() ?? 'Untitled Playlist',
        tracks: tracksByPlaylist[playlistId] ?? const [],
        coverColorValue: row['cover_color_value'],
        coverImagePath: row['cover_image_path']?.toString(),
      );
    }).toList(growable: false);
  }

  bool _isCurrentCloudScope(String scopeId, String userId) {
    final authState = ref.read(authProvider);
    return authState.isAuthenticated &&
        authState.storageScopeId == scopeId &&
        authState.user?.id == userId;
  }

  Future<void> _insertCloudPlaylist(
    String userId,
    PlaylistSyncEntry playlist,
  ) async {
    final client = supabaseClientOrNull;
    if (client == null) throw StateError('Playlist cloud client is unavailable');
    await client.from('playlists').insert({
      'id': playlist.id,
      'user_id': userId,
      'name': playlist.name,
      'cover_color_value': playlist.coverColorValue,
      'cover_image_path': playlist.coverImagePath,
    });
    await _replaceCloudPlaylistTracks(userId, playlist);
  }

  Future<void> _replaceCloudPlaylistTracks(
    String userId,
    PlaylistSyncEntry playlist,
  ) async {
    final client = supabaseClientOrNull;
    if (client == null) throw StateError('Playlist cloud client is unavailable');
    await client
        .from('playlist_tracks')
        .delete()
        .eq('user_id', userId)
        .eq('playlist_id', playlist.id);
    if (playlist.tracks.isEmpty) return;
    await client.from('playlist_tracks').insert([
      for (var index = 0; index < playlist.tracks.length; index++)
        {
          'user_id': userId,
          'playlist_id': playlist.id,
          'position': index,
          'track_id': (playlist.tracks[index]['id'] ??
                  playlist.tracks[index]['videoId'])
              ?.toString(),
          'track_data': playlist.tracks[index],
        },
    ]);
  }

  Future<void> _syncPlaylistDeltaToCloud(
    String userId,
    String scopeId,
    List<PlaylistSyncEntry> previous,
    List<PlaylistSyncEntry> next,
  ) async {
    final client = supabaseClientOrNull;
    if (client == null) return;
    if (!_isCurrentCloudScope(scopeId, userId)) {
      throw StateError('Playlist sync aborted because the active account changed');
    }
    final remote = _syncEntries(await _loadCloudPlaylists(userId));
    final remoteById = {for (final playlist in remote) playlist.id: playlist};
    final delta = playlistSyncDelta(previous, next);

    // Validate the entire requested delta before writing any row. Supabase has
    // no playlist revision or transaction RPC in this schema. This detects
    // conflicts that already exist before writes begin; an edit that races a
    // later write is still non-atomic. On failure the sync base is not advanced,
    // so a retry reads and validates the cloud state again.
    for (final playlist in delta.created) {
      final current = remoteById[playlist.id];
      if (current != null && !playlistSyncEntryEquals(current, playlist)) {
        throw StateError('Playlist sync conflict: ${playlist.id} already exists remotely');
      }
    }
    for (final playlist in delta.deleted) {
      final current = remoteById[playlist.id];
      if (current != null && !playlistSyncEntryEquals(current, playlist)) {
        throw StateError('Playlist sync conflict: ${playlist.id} changed remotely');
      }
    }
    for (final change in delta.changed) {
      final current = remoteById[change.before.id];
      if (current == null) {
        throw StateError('Playlist sync conflict: ${change.before.id} was deleted remotely');
      }
      if (!playlistSyncEntryEquals(current, change.after) &&
          !playlistSyncEntryEquals(current, change.before)) {
        throw StateError(
          'Playlist sync conflict: ${change.before.id} changed remotely; local ordering was not overwritten',
        );
      }
    }

    for (final playlist in delta.created) {
      if (!_isCurrentCloudScope(scopeId, userId)) {
        throw StateError('Playlist sync aborted because the active account changed');
      }
      final current = remoteById[playlist.id];
      if (current != null) {
        if (!playlistSyncEntryEquals(current, playlist)) {
          throw StateError('Playlist sync conflict: ${playlist.id} already exists remotely');
        }
        continue;
      }
      await _insertCloudPlaylist(userId, playlist);
    }

    for (final playlist in delta.deleted) {
      if (!_isCurrentCloudScope(scopeId, userId)) {
        throw StateError('Playlist sync aborted because the active account changed');
      }
      final current = remoteById[playlist.id];
      if (current == null) continue;
      if (!playlistSyncEntryEquals(current, playlist)) {
        throw StateError('Playlist sync conflict: ${playlist.id} changed remotely');
      }
      await client
          .from('playlist_tracks')
          .delete()
          .eq('user_id', userId)
          .eq('playlist_id', playlist.id);
      await client
          .from('playlists')
          .delete()
          .eq('user_id', userId)
          .eq('id', playlist.id);
    }

    for (final change in delta.changed) {
      if (!_isCurrentCloudScope(scopeId, userId)) {
        throw StateError('Playlist sync aborted because the active account changed');
      }
      final current = remoteById[change.before.id];
      if (current == null) {
        throw StateError('Playlist sync conflict: ${change.before.id} was deleted remotely');
      }
      if (playlistSyncEntryEquals(current, change.after)) continue;
      if (!playlistSyncEntryEquals(current, change.before)) {
        throw StateError(
          'Playlist sync conflict: ${change.before.id} changed remotely; local ordering was not overwritten',
        );
      }
      if (change.metadataChanged) {
        await client
            .from('playlists')
            .update({
              'name': change.after.name,
              'cover_color_value': change.after.coverColorValue,
              'cover_image_path': change.after.coverImagePath,
            })
            .eq('user_id', userId)
            .eq('id', change.after.id);
      }
      if (change.tracksChanged) {
        await _replaceCloudPlaylistTracks(userId, change.after);
      }
    }
  }

  String? _cloudSafeCoverPath(String? coverImagePath) {
    if (coverImagePath == null || coverImagePath.isEmpty) return null;
    if (coverImagePath.startsWith('http://') ||
        coverImagePath.startsWith('https://')) {
      return coverImagePath;
    }
    return null;
  }

  Future<void> reloadForCurrentScope() async {
    final authState = ref.read(authProvider);
    final nextScopeId = authState.storageScopeId;
    _scopeId = nextScopeId;

    final localPlaylists = await _loadLocalPlaylists(nextScopeId);
    final syncBase = await _loadSyncBase(nextScopeId);
    if (ref.read(authProvider).storageScopeId != nextScopeId) return;
    if (!authState.isAuthenticated || !isSupabaseConfigured) {
      state = localPlaylists;
      return;
    }

    try {
      final userId = authState.user!.id;
      final remotePlaylists = await _loadCloudPlaylists(userId);
      if (!_isCurrentCloudScope(nextScopeId, userId)) return;
      if (syncBase == null) {
        // This device predates the sync base. Only insert local IDs that are
        // missing remotely; a cloud playlist with the same ID stays authoritative.
        final remoteIds = remotePlaylists.map((playlist) => playlist.id).toSet();
        final missingLocal = localPlaylists
            .where((playlist) => !remoteIds.contains(playlist.id))
            .toList(growable: false);
        if (missingLocal.isNotEmpty) {
          await _syncPlaylistDeltaToCloud(
            userId,
            nextScopeId,
            const [],
            _syncEntries(missingLocal),
          );
        }
      } else if (_hasPlaylistDelta(syncBase, _syncEntries(localPlaylists))) {
        await _syncPlaylistDeltaToCloud(
          userId,
          nextScopeId,
          syncBase,
          _syncEntries(localPlaylists),
        );
      }
      if (!_isCurrentCloudScope(nextScopeId, userId)) return;
      final resolvedRemote = await _loadCloudPlaylists(userId);
      if (!_isCurrentCloudScope(nextScopeId, userId)) return;
      state = resolvedRemote;
      await _saveLocalPlaylists(resolvedRemote, nextScopeId);
      await _saveSyncBase(_syncEntries(resolvedRemote), nextScopeId);
    } catch (error) {
      debugPrint('Playlist cloud reload failed: $error');
      if (ref.read(authProvider).storageScopeId == nextScopeId) {
        // Retain unsynced local changes for a later retry rather than replacing
        // them with a conflicting remote snapshot.
        state = localPlaylists;
      }
    }
  }

  bool _hasPlaylistDelta(
    List<PlaylistSyncEntry> previous,
    List<PlaylistSyncEntry> next,
  ) {
    final delta = playlistSyncDelta(previous, next);
    return delta.created.isNotEmpty ||
        delta.deleted.isNotEmpty ||
        delta.changed.isNotEmpty;
  }

  void _persistState() {
    final snapshot = [...state];
    final scopeId = _scopeId;
    final authState = ref.read(authProvider);
    final userId = authState.user?.id;
    _persistQueue = _persistQueue.catchError((_) {}).then((_) async {
      await _saveLocalPlaylists(snapshot, scopeId);
      if (userId == null || !_isCurrentCloudScope(scopeId, userId)) return;
      final syncBase = await _loadSyncBase(scopeId);
      if (!_isCurrentCloudScope(scopeId, userId)) return;
      // The first authenticated save migrates only local IDs missing in cloud.
      // It never infers remote deletion from an old local file.
      final before = syncBase ?? const <PlaylistSyncEntry>[];
      final next = _syncEntries(snapshot);
      if (!_hasPlaylistDelta(before, next)) return;
      try {
        await _syncPlaylistDeltaToCloud(userId, scopeId, before, next);
        if (!_isCurrentCloudScope(scopeId, userId)) return;
        // A cloud refresh may include collections created on another device
        // after this snapshot was loaded. They were not part of this local
        // write, so they must not become deletion candidates on the next edit.
        await _saveSyncBase(next, scopeId);
      } catch (error) {
        // Keep the prior base after an incomplete write. Retrying will re-read
        // cloud state and either acknowledge it or report a conflict.
        debugPrint('Playlist cloud sync failed: $error');
      }
    });
    unawaited(_persistQueue);
  }

  Playlist createPlaylist(String name) {
    final newPlaylist = Playlist(
      id: DateTime.now().millisecondsSinceEpoch.toString(),
      name: name,
      tracks: const [],
      coverColorValue: _defaultPlaylistCoverForName(name),
    );
    state = [...state, newPlaylist];
    _persistState();
    return newPlaylist;
  }

  void renamePlaylist(String id, String newName) {
    state = state.map((playlist) {
      if (playlist.id != id) return playlist;
      return playlist.copyWith(
        name: newName,
        coverColorValue:
            playlist.coverColorValue ?? _defaultPlaylistCoverForName(newName),
      );
    }).toList(growable: false);
    _persistState();
  }

  void deletePlaylist(String id) {
    state = state.where((playlist) => playlist.id != id).toList(growable: false);
    _persistState();
  }

  void addTrackToPlaylist(String playlistId, dynamic track) {
    final normalizedTrack = _normalizePlaylistTrack(track);
    final targetPlaylist = state.where((playlist) => playlist.id == playlistId);
    final playlistName =
        targetPlaylist.isEmpty ? '' : targetPlaylist.first.name.trim();
    final trackId =
        (normalizedTrack['id'] ?? normalizedTrack['videoId'])?.toString();
    final isNewAddition = targetPlaylist.isNotEmpty &&
        !targetPlaylist.first.tracks.any(
          (entry) =>
              (entry['id'] ?? entry['videoId']) ==
              (normalizedTrack['id'] ?? normalizedTrack['videoId']),
        );
    state = state.map((playlist) {
      if (playlist.id != playlistId) return playlist;
      final exists = playlist.tracks.any(
        (entry) => entry['id'] == (normalizedTrack['id'] ?? normalizedTrack['videoId']),
      );
      if (exists) return playlist;
      return playlist.copyWith(tracks: [...playlist.tracks, normalizedTrack]);
    }).toList(growable: false);
    _persistState();
    if (isNewAddition && trackId != null && trackId.isNotEmpty) {
      unawaited(
        recordProxyInteractionEvent(
          'playlist_add',
          trackId: trackId,
          rawTrack: normalizedTrack,
          metadata: {
            'playlist_id': playlistId,
            if (playlistName.isNotEmpty) 'playlist_name': playlistName,
          },
        ),
      );
    }
  }

  void removeTrackFromPlaylist(String playlistId, String trackId) {
    state = state.map((playlist) {
      if (playlist.id != playlistId) return playlist;
      return playlist.copyWith(
        tracks: playlist.tracks
            .where((track) => (track['id'] ?? track['videoId']) != trackId)
            .toList(growable: false),
      );
    }).toList(growable: false);
    _persistState();
  }

  void setTrackHidden(String playlistId, String trackId, bool isHidden) {
    state = state.map((playlist) {
      if (playlist.id != playlistId) return playlist;
      final nextTracks = playlist.tracks.map((rawTrack) {
        final track = Map<String, dynamic>.from(rawTrack as Map);
        final id = (track['id'] ?? track['videoId'])?.toString();
        if (id != trackId) return track;
        return {
          ...track,
          'isHidden': isHidden,
        };
      }).toList(growable: false);
      return playlist.copyWith(tracks: nextTracks);
    }).toList(growable: false);
    _persistState();
  }

  void replaceTracks(String playlistId, List<dynamic> tracks) {
    final normalizedTracks =
        tracks.map(_normalizePlaylistTrack).toList(growable: false);
    state = state.map((playlist) {
      if (playlist.id != playlistId) return playlist;
      return playlist.copyWith(tracks: normalizedTracks);
    }).toList(growable: false);
    _persistState();
  }

  void updatePlaylistArtwork(
    String playlistId, {
    int? coverColorValue,
    String? coverImagePath,
    bool clearCoverImage = false,
  }) {
    state = state.map((playlist) {
      if (playlist.id != playlistId) return playlist;
      return playlist.copyWith(
        coverColorValue: coverColorValue,
        coverImagePath: coverImagePath,
        clearCoverImage: clearCoverImage,
      );
    }).toList(growable: false);
    _persistState();
  }
}

final playlistProvider =
    StateNotifierProvider<PlaylistNotifier, List<Playlist>>((ref) {
  final notifier = PlaylistNotifier(ref);
  ref.listen<String>(
    authProvider.select((state) => state.storageScopeId),
    (_, __) {
      unawaited(notifier.reloadForCurrentScope());
    },
  );
  ref.listen<int>(
    storageRefreshTickProvider,
    (_, __) {
      unawaited(notifier.reloadForCurrentScope());
    },
  );
  return notifier;
});
