import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'package:flutter/foundation.dart';
import '../logic/track_metadata.dart';
import 'music_api.dart';
import 'playback_port.dart';
import 'playback_metrics.dart';
import 'catalog_api.dart';

enum QueueMode { all, familiar, artist }

typedef QueueArtist = ({String id, String providerId, String name});
typedef _SuggestionPage = ({List<Map<String, dynamic>> tracks, bool hasMore});
typedef _QueueModeKey = ({QueueMode mode, String? artist});

String _artistIdentity(Object? value) => (value is String ? value.trim() : '')
    .replaceFirst(RegExp(r'^(ytmusic:artist:)?(MPLA)?'), '');

Iterable<Map> _artistCredits(Map<String, dynamic> track) sync* {
  for (final key in const ['artist_entities', 'artists']) {
    if (track[key] case final List credits) yield* credits.whereType<Map>();
  }
}

bool matchesQueueArtist(Map<String, dynamic> track, QueueArtist artist) {
  final ids = {_artistIdentity(artist.id), _artistIdentity(artist.providerId)}
    ..remove('');
  return [
    track['artist_id'], track['artist_browse_id'], track['provider_artist_id'],
    if (track['artist_ids'] case final List artistIds) ...artistIds,
    for (final credit in _artistCredits(track)) credit['id'] ?? credit['browseId'],
  ].any((id) => ids.contains(_artistIdentity(id)));
}

class WebPlayer extends ChangeNotifier {
  bool _firstHiddenTransition = false;
  bool _transitionWasFirst = false;
  bool _transitionWasReady = false;
  late final PlaybackMetrics? _metrics =
      const bool.fromEnvironment('NEATIE_PLAYBACK_METRICS')
          ? PlaybackMetrics((event) {
              if (event['kind'] == 'automatic' && event['event'] == 'attempt') {
                _transitionWasFirst = !_visible && _firstHiddenTransition;
                _firstHiddenTransition = false;
              }
              unawaited(api.post('/playback/metrics', {
                ...event,
                'android': audio.isAndroid,
                'hidden': !_visible,
                if (event['kind'] == 'automatic') ...{
                  'first_hidden_transition': _transitionWasFirst,
                  'staged_ready': _transitionWasReady,
                },
              })
                  .then<void>((_) {}, onError: (Object _, StackTrace __) {}));
            })
          : null;
  final progress = ValueNotifier<int>(0);
  String _checkpointStamp = '';
  int _checkpointRevision = 0;
  final MusicApi api;
  final PlaybackPort audio;
  SessionStore store;
  late final StreamSubscription<String> _subscription;
  List<Map<String, dynamic>> queue = [];
  int index = 0;
  String title = 'Your queue';
  String? error;
  String? relatedError;
  String? storageError;
  bool loading = false;
  Map<String, dynamic>? _pendingSelection;
  Map<String, dynamic>? get pendingSelection => _pendingSelection;
  String? selectionError;
  bool get preparingSelection => _pendingSelection != null;
  String? _pendingIncumbentEvent;
  bool loadingRelated = false;
  Future<void>? _relatedRequest;
  Timer? _relatedRetryTimer;
  String? _relatedRetryTrack;
  int _relatedFailures = 0;
  int _recommendationEpoch = 0;
  QueueMode _queueMode = QueueMode.all;
  QueueMode get queueMode => _queueMode;
  QueueArtist? _queueArtist;
  Map<String, dynamic>? _artistLookupTrack;
  QueueArtist? get queueArtist {
    final track = current;
    return track == null ? null : _artistForTrack(track, previous: _queueArtist);
  }

  QueueArtist? _artistForTrack(Map<String, dynamic> track, {QueueArtist? previous}) {
    final credits = _artistCredits(track).toList();
    final primary = credits.firstOrNull;
    final ids = track['artist_ids'];
    final id = [
      track['artist_id'], track['provider_artist_id'], track['artist_browse_id'],
      primary?['id'], primary?['browseId'],
      if (ids is List) ids.firstOrNull,
    ].whereType<String>().firstWhere((value) => _artistIdentity(value).isNotEmpty,
        orElse: () => '').trim();
    if (id.isEmpty) {
      return previous != null && matchesQueueArtist(track, previous) ? previous : null;
    }
    final key = _artistIdentity(id);
    if (previous != null &&
        (key == _artistIdentity(previous.id) || key == _artistIdentity(previous.providerId))) {
      return previous;
    }
    final credit = credits.firstWhere(
      (credit) => key == _artistIdentity(credit['id'] ?? credit['browseId']),
      orElse: () => const {},
    );
    return (id: id, providerId: '', name: '${credit['name'] ?? track['artist'] ?? track['channel'] ?? 'Artist'}');
  }

  Future<void> resolveCurrentArtist(CatalogApi catalog) async {
    final track = current;
    final id = extractTrackId(track);
    if (track == null || id == null || busy || preparingSelection ||
        queueArtist != null || identical(track, _artistLookupTrack)) return;
    final title = '${track['title'] ?? ''}'.trim();
    if (title.isEmpty || title.toLowerCase() == 'unknown track') return;
    _artistLookupTrack = track;
    final session = _session;
    final artistName = CatalogApi.recommendationArtist(track);
    final scope = api.userScopeId;
    final canonical = id.startsWith('recording:') || id.startsWith('musicbrainz:recording:');
    final source = extractPlaybackSourceId(track) ?? id;
    try {
      final result = await catalog.search(
          '$title $artistName', preview: true, autoCorrect: false);
      if (_disposed || _session != session || api.userScopeId != scope ||
          !identical(current, track) || queueArtist != null) return;
      final top = result['top_result'];
      final matches = [
        if (top is Map && top['entity_type'] == 'track' && top['item'] is Map)
          Map<String, dynamic>.from(top['item'] as Map),
        ...MusicApi.tracks(result['tracks']),
        ...MusicApi.tracks(result['results']),
        ...MusicApi.tracks(result['artist_tracks']),
      ];
      for (final match in matches) {
        final sameSource = !canonical &&
            extractPlaybackProvider(match) == extractPlaybackProvider(track) &&
            extractPlaybackSourceId(match) == source;
        if (extractTrackId(match) != id && !sameSource) continue;
        final artist = _artistForTrack(match);
        if (artist == null) continue;
        track['artist_id'] = artist.id;
        track['artist_entities'] = [
          {'id': artist.id, 'name': artist.name},
          if (track['artist_entities'] case final List credits) ...credits,
        ];
        if (_syncPlayingArtist()) unawaited(replenish());
        save();
        _notify();
        return;
      }
    } catch (_) {
      // Missing catalog metadata does not interrupt playback.
    }
  }
  Future<List<Map<String, dynamic>>> Function()? _loadQueueArtist;
  List<Map<String, dynamic>> _artistQueueTracks = const [];
  bool _artistCatalogLoaded = false;
  bool _queueCanRecommend = true;
  bool get canChooseQueueMode => queue.isNotEmpty && _queueCanRecommend;
  ({Uri uri, String mimeType})? Function(String id)? offlineSource;
  static const _recommendationPage = 24;
  static const _browseQueueLimit = 2 * _recommendationPage;
  final _generatedTracks = Set<Map<String, dynamic>>.identity();
  final _modeTracks = Set<Map<String, dynamic>>.identity();
  final _modeSuggestions = <_QueueModeKey, _SuggestionPage>{};
  final _modeRequests = <_QueueModeKey, Future<void>>{};
  final _warmAttempted = <QueueMode, _QueueModeKey>{};
  int? _warmingSession;
  final _collectionTracks = Set<Map<String, dynamic>>.identity();
  final List<Map<String, dynamic>> _parkedCollection = [];
  bool startupInterrupted = false;
  bool _hiddenDuringStartup = false;
  bool _awaitingFirstPlayback = false;
  bool _wantsPlayback = false, _visible = true, _resuming = false;
  int _resumeRecoveries = 0;
  bool hasMore = true;
  int _session = 0;
  int _operation = 0;
  int _listeningEpoch = 0;
  int get listeningEpoch => _listeningEpoch;
  bool _disposed = false;
  final Map<String, Uri> _ready = {};
  final Map<String, DateTime> _readyUntil = {};
  DateTime? _loadedUntil;
  Uri? _loadedCachedUri;
  IndexedAudioWindow? _readyWindow, _activeWindow;
  Completer<void>? _windowPreparation;
  DateTime? _windowRetryAt;
  String _windowRequestKey = '';
  int _windowSegment = 0;
  ({int operation, Uri uri, String? mimeType})? _lockedRelay;
  int? _automaticStartOperation;
  ({int operation, String id})? _waitingForConnection;
  int _automaticSkips = 0;
  bool _failedResource = false;
  int? _lastStartupMs, _lastNextGapMs;
  int? _lastResumeMs;
  Stopwatch? _resumeWatch;
  bool _resumeAutomatic = false;
  bool _resumeSourceRetained = false;
  bool _usedPreparation = false;
  final Map<String, Future<Uri>> _pending = {};
  List<Map<String, dynamic>> _searchPreparation = [];
  bool _preparingSearch = false;
  int _queuePreparations = 0;
  int _preparationScope = 0;
  final String _queueCacheToken =
      'queue-${DateTime.now().microsecondsSinceEpoch}';
  int _queueCacheRevision = 0;
  String _queueCacheSignature = '';
  bool _queueCacheTerminal = false;
  String _primedHorizon = '';
  String? _nextBufferedId;
  ({
    Uri uri,
    Uri canonical,
    String? mimeType,
    DateTime? until,
    bool relayRetry,
    double? duration,
    IndexedAudioWindow? window
  })? _nextBufferedSource;
  Future<void>? _nextBuffer;
  bool _nextBufferReady = false;
  DateTime? _nextBufferRetryAt;
  DateTime? _nextBufferStartedAt;
  int _nextBufferRevision = 0;
  DateTime? _queueCacheRetryAfter;
  DateTime? _queueCacheCheckedAt;
  Timer? _queueCachePoll;
  bool _queueCacheInFlight = false;
  final Map<String, ({DateTime after, int busyCount})> _prepareRetries = {};
  Timer? _prepareRetryTimer;
  Stopwatch? _startupWatch, _transitionWatch;
  DateTime? _transitionWallStart;
  int? _startupPriority;
  String _discoverySession = '';
  final List<String> _recentPlayed = [];
  int _queueRevision = 0;
  int get queueRevision => _queueRevision;
  final Set<String> _queueRemovedIds = {};
  final Map<String, ({DateTime until, Map<String, dynamic> data})> _lyrics = {};
  final Map<String, Future<Map<String, dynamic>>> _lyricsPending = {};
  String _lyricsWarmKey = '';
  int _lyricsEpoch = 0;

  String _lyricsKey(Map<String, dynamic> track) => jsonEncode([
        api.userScopeId,
        extractTrackId(track),
        track['title'],
        track['artist'] ?? track['channel'],
        track['album'],
        trackDurationSeconds(track).round(),
        track['playback'] is Map
            ? track['playback']['source_id']
            : track['videoId'] ?? track['source_id'],
      ]);

  Map<String, dynamic>? cachedLyrics(Map<String, dynamic> track) {
    final key = _lyricsKey(track), cached = _lyrics[key];
    if (cached == null) return null;
    if (cached.until.isBefore(DateTime.now())) {
      _lyrics.remove(key);
      return null;
    }
    return cached.data;
  }

  Future<Map<String, dynamic>> lyricsFor(Map<String, dynamic> track,
      {bool refresh = false}) {
    final key = _lyricsKey(track);
    final cached = refresh ? null : cachedLyrics(track);
    if (cached != null) return Future.value(cached);
    if (_lyricsPending[key] case final pending?) return pending;
    final epoch = _lyricsEpoch;
    late final Future<Map<String, dynamic>> work;
    work = CatalogApi(api)
        .lyrics(Map<String, dynamic>.from(track), refresh: refresh)
        .timeout(const Duration(seconds: 12))
        .then((data) {
      if (!_disposed && epoch == _lyricsEpoch) {
        final status = data['lyrics_status'];
        final ttl = status == 'provider_error'
            ? const Duration(seconds: 30)
            : status == 'not_found'
                ? const Duration(minutes: 15)
                : const Duration(hours: 6);
        _lyrics.remove(key);
        _lyrics[key] = (until: DateTime.now().add(ttl), data: data);
        while (_lyrics.length > 24) {
          _lyrics.remove(_lyrics.keys.first);
        }
      }
      return data;
    }).whenComplete(() {
      if (identical(_lyricsPending[key], work)) _lyricsPending.remove(key);
    });
    _lyricsPending[key] = work;
    return work;
  }

  void _warmLyrics() {
    final track = current;
    if (track == null || _lyricsWarmKey == _lyricsKey(track)) return;
    _lyricsWarmKey = _lyricsKey(track);
    // Audio has started; lyric providers must never gate the play gesture.
    if (_lyricsPending.length >= 2) return;
    final next = index + 1 < queue.length ? queue[index + 1] : null;
    final epoch = _lyricsEpoch;
    unawaited(() async {
      try {
        await lyricsFor(track);
      } catch (_) {/* Manual Retry remains available. */}
      if (!_disposed &&
          epoch == _lyricsEpoch &&
          next != null &&
          _lyricsPending.length < 2 &&
          identical(current, track)) {
        try {
          await lyricsFor(next);
        } catch (_) {/* Speculative lookup only. */}
      }
    }());
  }

  void preloadSearch(List<Map<String, dynamic>> tracks) {
    api.preloadCachedMedia(tracks);
    if (demandDriven) return;
    if (api.preparationPolicy() != PreparationPolicy.balanced ||
        (current != null && !_wantsPlayback)) {
      _searchPreparation = [];
      return;
    }
    final seen = <String>{};
    _searchPreparation = tracks
        .where((track) {
          final id = extractTrackId(track);
          return id != null && seen.add(id);
        })
        .take(5)
        .toList();
    unawaited(_drainSearchPreparation());
  }

  Future<void> _drainSearchPreparation() async {
    if (_preparingSearch || _disposed) return;
    _preparingSearch = true;
    final scope = _preparationScope;
    try {
      while (!_disposed &&
          scope == _preparationScope &&
          api.preparationPolicy() == PreparationPolicy.balanced &&
          !busy &&
          _queuePreparations == 0 &&
          _searchPreparation.isNotEmpty) {
        final track = _searchPreparation.removeAt(0);
        try {
          await _prepare(track);
        } catch (_) {
          // A speculative failure must not prevent explicit playback.
        }
      }
    } finally {
      _preparingSearch = false;
      _primeNext();
    }
  }

  double _restoredPosition = 0;
  double _knownDuration = 0;
  bool _metadataReady = false;
  int _lastSavedSecond = -1;
  String? _loadedId;

  final bool demandDriven;

  WebPlayer(this.api, this.audio, this.store,
      {this.demandDriven = const bool.fromEnvironment('NEATIE_DEMAND_DRIVEN')}) {
    _restore();
    api.preloadCachedMedia(queue.skip(index < 0 ? 0 : index));
    _subscription = audio.events.listen(_onEvent);
  }

  void _restore() {
    try {
      final raw = store.read();
      if (raw != null) {
        final saved = jsonDecode(raw) as Map;
        if (saved['version'] == 1) {
          if (saved['preparedMedia'] is List)
            api.restorePreparedMedia(saved['preparedMedia']);
          queue = MusicApi.tracks(saved['queue']);
          final storedIndex = saved['currentIndex'];
          final savedIndex = storedIndex is int &&
                  storedIndex >= 0 &&
                  storedIndex < queue.length &&
                  extractTrackId(queue[storedIndex]) == saved['current']
              ? storedIndex
              : queue.indexWhere((t) => extractTrackId(t) == saved['current']);
          if (savedIndex >= 0) {
            index = savedIndex;
            title = saved['title']?.toString() ?? title;
            _restoredPosition = (saved['position'] as num? ?? 0).toDouble();
            _knownDuration =
                (saved['duration'] as num? ?? trackDurationSeconds(current!))
                    .toDouble();
            _checkpointStamp = '${saved['checkpointStamp'] ?? ''}';
            try {
              final rawCheckpoint = store is CheckpointSessionStore
                  ? (store as CheckpointSessionStore).readCheckpoint()
                  : null;
              final checkpoint =
                  rawCheckpoint == null ? null : jsonDecode(rawCheckpoint);
              if (_checkpointStamp.isNotEmpty &&
                  checkpoint is Map &&
                  checkpoint['stamp'] == _checkpointStamp &&
                  checkpoint['current'] == extractTrackId(current) &&
                  checkpoint['index'] == index) {
                final value = checkpoint['position'];
                final length = checkpoint['duration'];
                if (value is num && value.isFinite && value >= 0)
                  _restoredPosition = value.toDouble();
                if (length is num && length.isFinite && length > 0)
                  _knownDuration = length.toDouble();
              }
            } catch (_) {
              /* A bad checkpoint cannot invalidate a usable queue. */
            }
            hasMore = saved['hasMore'] != false;
            _queueCanRecommend = (saved['canRecommend'] as bool?) ??
                (hasMore || title.startsWith('Inspired by '));
            if (saved['queueArtist'] case final Map artist) {
              if (artist['id'] case final String id when id.isNotEmpty) {
                _queueArtist = (
                  id: id,
                  providerId: '${artist['providerId'] ?? ''}',
                  name: '${artist['name'] ?? ''}',
                );
              }
            }
            _queueMode = switch (saved['queueMode']) {
              'familiar' => QueueMode.familiar,
              'artist' => QueueMode.artist,
              _ => QueueMode.all,
            };
            for (final at in (saved['generatedPositions'] as List? ?? const []).whereType<int>()) {
              if (at > index && at < queue.length) {
                _generatedTracks.add(queue[at]);
                _modeTracks.add(queue[at]);
              }
            }
            for (final at in (saved['collectionPositions'] as List? ?? const []).whereType<int>()) {
              if (at > index && at < queue.length) _collectionTracks.add(queue[at]);
            }
            _parkedCollection.addAll(MusicApi.tracks(saved['parkedCollection']));
            _queueRemovedIds.addAll((saved['removedIds'] as List? ?? const [])
                .whereType<String>()
                .take(256));
            _discoverySession = saved['discoverySession']?.toString() ?? '';
            final savedRecent = saved['recentPlayed'] is List
                ? (saved['recentPlayed'] as List).whereType<String>()
                : const <String>[];
            _recentPlayed
              ..clear()
              ..addAll(
                  savedRecent.toList().reversed.take(40).toList().reversed);
            _syncPlayingArtist();
          } else {
            queue = [];
          }
        }
      }
    } catch (_) {
      storageError = 'The saved queue could not be restored.';
    }
  }

  void changeAccount(SessionStore nextStore) {
    _clearNextBuffer();
    _cancelSelection();
    selectionError = null;
    _cancelQueueCache();
    _cancelWindowPreparation();
    save();
    audio.pause();
    _operation++;
    _session++;
    _queueRevision++;
    _queueRemovedIds.clear();
    _generatedTracks.clear();
    _modeTracks.clear();
    _modeSuggestions.clear();
    _modeRequests.clear();
    _warmAttempted.clear();
    _collectionTracks.clear();
    _parkedCollection.clear();
    _resetRefillRetry();
    _automaticStartOperation = null;
    _automaticSkips = 0;
    _queueMode = QueueMode.all;
    _queueArtist = null;
    _artistLookupTrack = null;
    _loadQueueArtist = null;
    _artistQueueTracks = const [];
    _artistCatalogLoaded = false;
    _queueCanRecommend = true;
    queue = [];
    index = 0;
    title = 'Your queue';
    _loadedId = null;
    _metadataReady = false;
    _restoredPosition = 0;
    _knownDuration = 0;
    _lastSavedSecond = -1;
    loading = loadingRelated = false;
    error = relatedError = storageError = null;
    startupInterrupted = false;
    _hiddenDuringStartup = false;
    _awaitingFirstPlayback = false;
    _wantsPlayback = _resuming = false;
    _resumeRecoveries = 0;
    _searchPreparation = [];
    _preparationScope++;
    _lyricsEpoch++;
    _lyrics.clear();
    _lyricsPending.clear();
    _lyricsWarmKey = '';
    _pending.clear();
    _prepareRetries.clear();
    _prepareRetryTimer?.cancel();
    _startupWatch = _transitionWatch = null;
    _transitionWallStart = null;
    _ready.clear();
    _readyUntil.clear();
    _loadedUntil = null;
    _loadedCachedUri = null;
    _readyWindow = _activeWindow = null;
    _windowSegment = 0;
    _windowRequestKey = '';
    _windowRetryAt = null;
    _failedResource = false;
    _lastStartupMs = _lastNextGapMs = null;
    _lastResumeMs = null;
    _resumeWatch = null;
    _discoverySession = '';
    _recentPlayed.clear();
    hasMore = true;
    store = nextStore;
    _restore();
    api.preloadCachedMedia(queue.skip(index < 0 ? 0 : index));
    _notify();
  }

  Future<void> startQueue(
      List<Map<String, dynamic>> tracks, int selected, String label,
      {bool allowRelated = true}) {
    if (selected < 0 || selected >= tracks.length) return Future.value();
    final ordered = selected == 0 ? tracks : [
      tracks[selected], ...tracks.take(selected), ...tracks.skip(selected + 1),
    ];
    return _startQueue(ordered, 0, label,
        collection: true, allowRelated: allowRelated);
  }

  Future<void> startArtistQueue(
    Map<String, dynamic> track,
    List<Map<String, dynamic>> preview,
    String artist, {
    Future<List<Map<String, dynamic>>> Function()? loadSongs,
    QueueArtist? artistContext,
  }) {
    String? source(Map<String, dynamic> item) =>
        extractPlaybackSourceId(item) ?? extractTrackId(item);
    final selected = source(track);
    if (selected == null || track['playable'] == false) return Future.value();
    List<Map<String, dynamic>> ordered(List<Map<String, dynamic>> songs) {
      final seen = {selected};
      return songs.where((item) {
        final id = source(item);
        return id != null && item['playable'] != false &&
            (artistContext == null || matchesQueueArtist(item, artistContext)) &&
            seen.add(id);
      }).toList();
    }

    Future<void> expand() async {
      final session = _session, revision = _queueRevision;
      try {
        final songs = await loadSongs!();
        if (_disposed || session != _session || revision != _queueRevision ||
            songs.isEmpty) return;
        final retained = queue.take(index + 1).toList();
        final existing = {for (final item in queue) source(item): item};
        final seen = retained.map(source).toSet();
        queue = [
          ...retained,
          for (final item in ordered(songs))
            if (seen.add(source(item))) existing[source(item)] ?? item,
        ];
        _queueEdited();
        if (audio.phase == PlaybackPhase.ended) unawaited(_advanceAfterEnd());
      } catch (_) {
        // The selected song and available artist tracks remain playable.
      }
    }

    if (artistContext != null) {
      if (!matchesQueueArtist(track, artistContext)) {
        return _startQueue([track], 0, artist, allowRelated: false);
      }
      return _startQueue([track], 0, artist,
          mode: QueueMode.artist, artist: artistContext,
          artistTracks: ordered(preview), loadArtist: loadSongs);
    }
    return _startQueue([track, ...ordered(preview)], 0, artist,
        allowRelated: false,
        onCommitted: loadSongs == null ? null : () => unawaited(expand()));
  }

  Future<void> _startQueue(
      List<Map<String, dynamic>> tracks, int selected, String label,
      {bool relatedAfterPlay = false,
      bool allowRelated = true,
      bool collection = false,
      QueueMode mode = QueueMode.all,
      QueueArtist? artist,
      List<Map<String, dynamic>> artistTracks = const [],
      Future<List<Map<String, dynamic>>> Function()? loadArtist,
      VoidCallback? onCommitted}) async {
    if (selected < 0 || selected >= tracks.length) return;
    final nextQueue = tracks.map((t) => Map<String, dynamic>.from(t)).toList();
    void replace() {
      _replaceQueue(nextQueue, selected, label, allowRelated);
      if (collection) _collectionTracks.addAll(queue.skip(index + 1));
      _queueMode = mode;
      _queueArtist = artist;
      _artistQueueTracks = artistTracks;
      _loadQueueArtist = loadArtist;
      _artistCatalogLoaded = artist != null && loadArtist == null;
      if (mode == QueueMode.artist) {
        final upcoming = artistTracks.take(24).map(Map<String, dynamic>.of).toList();
        queue = [...queue, ...upcoming];
        _generatedTracks.addAll(upcoming);
        _modeTracks.addAll(upcoming);
        hasMore = loadArtist != null || artistTracks.length > upcoming.length;
      }
    }
    final retainPending = preparingSelection &&
        _loadedId == extractTrackId(nextQueue[selected]) &&
        audio.loadedTrackId == _loadedId &&
        audio.sourceMatches;
    if (retainPending) _cancelSelection(restoreIncumbent: true);
    if (_shouldStage(nextQueue[selected])) {
      final committed = await _stageSelection(nextQueue[selected],
          select: replace);
      if (committed) {
        onCommitted?.call();
        if (hasMore && queue.length - index <= 5) unawaited(replenish());
        unawaited(api
            .recordExplicitSearchSelection(nextQueue[selected])
            .catchError((_) {}));
      }
      return;
    }
    _cancelSelection();
    selectionError = null;
    final retain = retainPending || _canRetain(tracks[selected]);
    // Selecting the failed search result again is a manual retry, just like
    // pressing Play. Check identity before replacing the current queue.
    final selectedId = extractTrackId(nextQueue[selected]);
    final retrySelection = selectedId != null &&
        selectedId == extractTrackId(current) &&
        phase == PlaybackPhase.failed;
    replace();
    if (retain) {
      audio.record('queue-context-replaced', {'sourceRetained': true});
      _queueEdited();
      onCommitted?.call();
      if (hasMore && queue.length - index <= 5) unawaited(replenish());
      return;
    }
    final playback = playIndex(selected, explicitRetry: retrySelection);
    final session = _session;
    onCommitted?.call();
    // Start native playback in the gesture before requesting recommendations.
    // Keep album/playlist order; related songs only extend the tail.
    if (hasMore && !relatedAfterPlay && queue.length - index <= 5)
      unawaited(replenish());
    unawaited(
        api.recordExplicitSearchSelection(tracks[selected]).catchError((_) {}));
    await playback;
    if (!_disposed && session == _session && relatedAfterPlay && hasMore) {
      unawaited(replenish());
    }
  }

  void _replaceQueue(
      List<Map<String, dynamic>> tracks, int selected, String label,
      bool allowRelated) {
    _clearNextBuffer();
    _cancelQueueCache();
    _cancelWindowPreparation();
    _readyWindow = null;
    _session++;
    _queueRevision++;
    _queueRemovedIds.clear();
    _generatedTracks.clear();
    _modeTracks.clear();
    _modeSuggestions.clear();
    _modeRequests.clear();
    _warmAttempted.clear();
    _collectionTracks.clear();
    _parkedCollection.clear();
    _resetRefillRetry();
    _automaticStartOperation = null;
    _automaticSkips = 0;
    _queueCanRecommend = allowRelated;
    _transitionWatch = null;
    _transitionWallStart = null;
    queue = tracks;
    index = selected;
    title = label;
    _discoverySession =
        '${DateTime.now().microsecondsSinceEpoch}-${_session.toRadixString(36)}';
    loadingRelated = false;
    relatedError = null;
    hasMore = allowRelated;
  }

  Map<String, dynamic>? get current => queue.isEmpty ? null : queue[index];

  bool _canRetain(Map<String, dynamic> track) =>
      playing &&
      !audio.paused &&
      !audio.needsNewSource &&
      audio.sourceMatches &&
      _loadedId != null &&
      _loadedId == audio.loadedTrackId &&
      _loadedId == extractTrackId(track);

  bool _canEditQueue(int at, int? revision) =>
      !_disposed &&
      at >= 0 &&
      at < queue.length &&
      (revision == null || revision == _queueRevision);

  void _queueEdited({bool refill = true}) {
    _queueRevision++;
    final active = _activeWindow;
    if (active != null && !_windowFits(active, index, start: _windowSegment)) {
      // User edits take precedence over a future segment in immutable media.
      if (_wantsPlayback) {
        unawaited(playIndex(index, resume: true, allowStaging: false));
      } else {
        _rememberPosition();
        _loadedId = null;
        _metadataReady = false;
        _activeWindow = null;
      }
    }
    // Keep the current source, listening epoch and pending Play promise intact.
    // The existing cache-plan revision supersedes speculative work in old order.
    _primeNext();
    if (refill && _wantsPlayback && !preparingSelection) _maybeRefill();
    save();
    _notify();
  }

  bool removeQueueItem(int at, {int? revision}) {
    if (!_canEditQueue(at, revision) || at == index) return false;
    if (identical(queue[at], _pendingSelection) ||
        preparingSelection &&
            extractTrackId(queue[at]) == extractTrackId(_pendingSelection)) {
      _cancelSelection(restoreIncumbent: true);
    }
    final id = extractTrackId(queue[at]);
    _generatedTracks.remove(queue[at]);
    _collectionTracks.remove(queue[at]);
    if (id != null) {
      _queueRemovedIds.add(id);
      while (_queueRemovedIds.length > 256) {
        _queueRemovedIds.remove(_queueRemovedIds.first);
      }
    }
    queue = List.of(queue)..removeAt(at);
    if (at < index) index--;
    _queueEdited();
    return true;
  }

  /// Destination is the final queue index, not ReorderableList's drop offset.
  bool get canShuffleUpcoming =>
      _canEditQueue(index, null) && !preparingSelection && index + 2 < queue.length;

  void shuffleUpcoming() {
    if (!canShuffleUpcoming) return;
    final upcoming = queue.sublist(index + 1)..shuffle();
    // Make even a two-track shuffle observable. Preserve the played prefix.
    if (identical(upcoming.first, queue[index + 1])) {
      upcoming.add(upcoming.removeAt(0));
    }
    queue = [...queue.take(index + 1), ...upcoming];
    _queueEdited(refill: false);
  }

  bool moveQueueItem(int from, int to, {int? revision}) {
    if (!_canEditQueue(from, revision) ||
        from == index ||
        to < 0 ||
        to >= queue.length ||
        from == to) return false;
    final moved = queue[from];
    _generatedTracks.remove(moved);
    _collectionTracks.remove(moved);
    queue = List.of(queue)
      ..removeAt(from)
      ..insert(to, moved);
    if (from < index && to >= index) {
      index--;
    } else if (from > index && to <= index) {
      index++;
    }
    _queueEdited();
    return true;
  }

  bool playNext(Map<String, dynamic> track, {int? fromIndex, int? revision}) {
    if (_disposed ||
        (revision != null && revision != _queueRevision) ||
        extractTrackId(track) == null ||
        track['playable'] == false) return false;
    if (fromIndex != null) {
      if (!_canEditQueue(fromIndex, revision) || fromIndex == index)
        return false;
      final destination = fromIndex < index ? index : index + 1;
      if (fromIndex == destination) {
        final generated = _generatedTracks.remove(queue[fromIndex]);
        final collection = _collectionTracks.remove(queue[fromIndex]);
        if (generated || collection) _queueEdited();
        return true;
      }
      return moveQueueItem(fromIndex, destination, revision: revision);
    }
    final copy = Map<String, dynamic>.from(track);
    _queueRemovedIds.remove(extractTrackId(copy));
    if (queue.isEmpty) {
      queue = [copy];
      index = 0;
      title = 'Your queue';
      hasMore = true;
    } else {
      queue = List.of(queue)..insert(index + 1, copy);
    }
    _queueEdited();
    return true;
  }

  bool addToQueue(Map<String, dynamic> track, {int? revision}) {
    final id = extractTrackId(track);
    if (_disposed ||
        id == null ||
        track['playable'] == false ||
        (revision != null && revision != _queueRevision) ||
        queue.any((item) => extractTrackId(item) == id)) return false;
    _queueRemovedIds.remove(id);
    queue = [...queue, Map<String, dynamic>.from(track)];
    if (queue.length == 1) {
      index = 0;
      title = 'Your queue';
      hasMore = true;
    }
    _queueEdited();
    return true;
  }

  /// Apply a chat placement together so the existing queue warms only once.
  bool placeUpcoming(List<Map<String, dynamic>> tracks, {
    required int revision,
    String? after,
    bool atEnd = false,
    bool anchorNext = false,
  }) {
    if (!_canEditQueue(index, revision) || tracks.isEmpty) return false;
    final currentId = extractTrackId(current);
    final moving = <String, Map<String, dynamic>>{};
    for (final track in tracks) {
      final id = extractTrackId(track);
      if (id == null || id == currentId || id == after || track['playable'] == false) {
        return false;
      }
      moving[id] = track;
    }
    final upcoming = queue.skip(index + 1).toList();
    final anchor = upcoming.where((track) => extractTrackId(track) == after).toList();
    if (after != null && anchor.length != 1) return false;
    for (final track in upcoming) {
      final id = extractTrackId(track);
      if (moving.containsKey(id)) moving[id!] = track;
    }
    upcoming.removeWhere((track) => moving.containsKey(extractTrackId(track)));
    if (anchorNext) {
      if (anchor.isEmpty) return false;
      upcoming.remove(anchor.single);
      upcoming.insert(0, anchor.single);
    }
    final offset = after != null
        ? upcoming.indexOf(anchor.single) + 1
        : atEnd ? upcoming.length : 0;
    upcoming.insertAll(offset, moving.values.map(Map<String, dynamic>.of));
    queue = [...queue.take(index + 1), ...upcoming];
    _generatedTracks.removeWhere((track) => moving.containsKey(extractTrackId(track)));
    _collectionTracks.removeWhere((track) => moving.containsKey(extractTrackId(track)));
    _queueRemovedIds.removeAll(moving.keys);
    _queueEdited();
    return true;
  }

  double get _windowOffset => _activeWindow?.boundaries[_windowSegment] ?? 0;
  double get _windowLength => _activeWindow == null ? audio.duration :
      _activeWindow!.boundaries[_windowSegment + 1] - _windowOffset;
  double get _mediaPosition => (audio.position - _windowOffset)
      .clamp(0, _activeWindow == null ? double.infinity : _windowLength);
  double get position => !_metadataReady ? _restoredPosition : _mediaPosition;
  void _rememberPosition() {
    if (_loadedId != extractTrackId(current) ||
        audio.loadedTrackId != _loadedId ||
        !audio.sourceMatches) return;
    if (_mediaPosition.isFinite && _mediaPosition > 0)
      _restoredPosition = _mediaPosition;
    if (_windowLength > 0) _knownDuration = _windowLength;
  }

  double get duration =>
      _metadataReady && _windowLength > 0 ? _windowLength : _knownDuration;
  PlaybackPhase get phase => current == null
      ? PlaybackPhase.idle
      : startupInterrupted
          ? PlaybackPhase.interrupted
          : error != null
              ? PlaybackPhase.failed
              : audio.phase;
  bool get playing => phase == PlaybackPhase.playing;
  bool get busy =>
      loading &&
          (!preparingSelection || audio.phase != PlaybackPhase.playing) ||
      phase == PlaybackPhase.starting ||
      phase == PlaybackPhase.buffering;
  bool get canPause => playing || busy;

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  Map<String, dynamic> get diagnostics => {
        'startupMs': _lastStartupMs,
        'nextGapMs': _lastNextGapMs,
        'resumeMs': _lastResumeMs,
        'selectedTrack': extractTrackId(current),
        'loadedTrack': _loadedId,
        'queueIndex': index,
        'operation': _operation,
        'loading': loading,
        'preparingSelection': preparingSelection,
        'configuredMediaRoute': api.mediaBase.origin == api.base.origin
            ? 'shared_api'
            : 'separate_origin',
        'error': error,
        'startupInterrupted': startupInterrupted,
        'awaitingFirstPlayback': _awaitingFirstPlayback,
        'hiddenDuringStartup': _hiddenDuringStartup,
        'playRequested': _wantsPlayback,
        'phase': phase.name,
        'recoveryAttempts': _resumeRecoveries,
      };

  void reconcile() {
    if (_disposed || current == null) return;
    if (_loadedId != null &&
        (_loadedId != audio.loadedTrackId ||
            _loadedId != extractTrackId(current) ||
            !audio.sourceAssigned)) {
      _operation++;
      _loadedId = null;
      _metadataReady = false;
      loading = false;
      audio.pause();
      error = 'Playback state changed. Tap Play to resume this track.';
    }
    audio.syncMetadata(current!);
    save();
    _notify();
  }

  Future<Uri> _prepare(Map<String, dynamic> track) {
    final id = extractTrackId(track)!;
    final existing = _pending[id];
    if (existing != null) return existing;
    final scope = _preparationScope;
    late final Future<Uri> pending;
    // Lookahead must remain speculative. A listener joining a failed
    // preparation can then take ownership of a fresh foreground lookup.
    pending = api.prepare(track, activeQueue: false).then((uri) {
      if (!_disposed && scope == _preparationScope) {
        final until = api.preparedUntil(id) ?? api.preparedMedia(id)?.deliveryUntil ??
            (api.preparedMedia(id)?.uri.queryParameters.containsKey('cache_version') == true
                ? api.clock()
                : api.clock().add(const Duration(minutes: 5)));
        if (until.isAfter(api.clock().add(const Duration(seconds: 60)))) {
          _ready[id] = uri;
          _readyUntil[id] = until;
          if (api.preparedMedia(id) != null) save();
        } else {
          _retryPreparation(id, const Duration(seconds: 30));
        }
      }
      return uri;
    }).whenComplete(() {
      if (identical(_pending[id], pending)) _pending.remove(id);
    });
    _pending[id] = pending;
    return pending;
  }

  void _primeNext() {
    if (_disposed || !_wantsPlayback || preparingSelection || busy) return;
    if (current?['offline_local'] == true) return;
    final policy = api.preparationPolicy();
    if (policy == PreparationPolicy.dataSaver) {
      if (_nextBufferedId != null) _clearNextBuffer();
      if (_primedHorizon.isNotEmpty) {
        _primedHorizon = '';
        api.withdrawQueueMediaHints();
      }
      if (_queueCacheSignature.isNotEmpty) unawaited(_cancelQueueCache());
      return;
    }
    if (demandDriven) {
      _primeSuccessor();
      return;
    }
    final balanced = policy == PreparationPolicy.balanced;
    final start = balanced ? index + 1 : _successorIndex;
    final upcoming = queue.skip(start).take(balanced ? 5 : 1).toList();
    final horizon = '$_preparationScope:${extractTrackId(current)}:'
        '${upcoming.map(extractTrackId).join('|')}';
    final changed = horizon != _primedHorizon;
    if (changed) {
      _primedHorizon = horizon;
      api.preloadCachedMedia(upcoming, priority: true);
    }
    if (!balanced && !audio.isAndroid && !_nearTrackEnd(30)) {
      // A lock-screen seek can jump past the ordinary preparation window.
      // Discover the cached successor early and defer media requests as before.
      if (_nextBufferedId != null) _clearNextBuffer();
      if (_queueCacheSignature.isNotEmpty) unawaited(_cancelQueueCache());
      return;
    }
    _primeIndexedWindow();
    // Native playback events can refresh this window while hidden. No hidden
    // timer is required or relied on; the backend owns full-cache continuation.
    final wanted = [if (balanced || audio.isAndroid) ...upcoming,
      if (_visible && balanced) ...queue.take(index).toList().reversed.take(2).where(
          (track) => api.preparedMedia(extractTrackId(track)!) != null)];
    for (final track in wanted) {
      final id = extractTrackId(track)!;
      if (api.preparedMedia(id) != null && !api.startupPrepared(id)) {
        _ready.remove(id);
        _readyUntil.remove(id);
      }
      if (!(_readyUntil[id]
              ?.isAfter(api.clock().add(const Duration(seconds: 60))) ??
          false)) {
        _ready.remove(id);
        _readyUntil.remove(id);
      }
      if (_ready.containsKey(id) ||
          _queuePreparingIds[id] == _preparationScope ||
          (_prepareRetries[id]?.after.isAfter(api.clock()) ?? false)) continue;
      if (_queuePreparations >= 2) break;
      _queuePreparingIds[id] = _preparationScope;
      _queuePreparations++;
      unawaited(_prepareQueueTrack(track));
    }
    // The backend continues full batches while this browser is suspended.
    // Each track is independent; a failed prefix cannot gate healthy neighbours.
    _syncQueueCache(nativeEvent: !changed && _queueCacheSignature.isNotEmpty);
    _primeNextBuffer();
    if (_queuePreparations == 0 && _searchPreparation.isNotEmpty) {
      unawaited(_drainSearchPreparation());
    }
  }

  final Map<String, int> _queuePreparingIds = {};

  // Cache hints cost no fresh extraction. The staged player owns the only
  // speculative stream and transfers its session to automatic advance.
  void _primeSuccessor() {
    final target = _successorIndex;
    if (target >= queue.length || audio.repeatOne || !playing || audio.paused ||
        queue[target]['offline_local'] == true) {
      if (_nextBufferedId != null) _clearNextBuffer();
      return;
    }
    final next = queue[target];
    final id = extractTrackId(next);
    if (_nextBufferedId != null && id != _nextBufferedId) _clearNextBuffer();
    if (id == null) return;
    final horizon = '$_preparationScope:${extractTrackId(current)}:$id';
    final device = _deviceCopy(id);
    if (device == null && _primedHorizon != horizon) {
      _primedHorizon = horizon;
      api.preloadCachedMedia([next], priority: true);
    }
    // Require listening progress even for short tracks and rapid skips.
    final runway = duration >= 1200 ? 30 : 15;
    // Time updates can stop at lock. Only move an existing cache hit
    // forward, never open a provider session early or fetch a second song.
    final early = audio.isAndroid && (!_visible || _nextBufferedId == id) &&
        (device != null ||
            (api.preparedMedia(id)?.uri.queryParameters['cache_version'] ?? '').isNotEmpty);
    if ((!early && !_nearTrackEnd(runway)) || position < 3) {
      if (_nextBufferedId != null) _clearNextBuffer();
      return;
    }
    _primeNextBuffer();
  }

  bool _nearTrackEnd(int seconds) =>
      duration > 0 && position > 0 && duration - position <= seconds;

  int get _successorIndex => index + (_activeWindow == null
      ? 1 : _activeWindow!.tracks.length - _windowSegment);

  bool _windowFits(IndexedAudioWindow window, int target, {int start = 0}) {
    final remaining = window.tracks.length - start;
    if (target < 0 || target + remaining > queue.length) return false;
    for (var i = 0; i < remaining; i++) {
      if (window.tracks[start + i] != extractTrackId(queue[target + i])) return false;
    }
    return true;
  }

  IndexedAudioWindow? _windowFor(int target) {
    final ready = _readyWindow;
    if (ready == null || audio.repeatOne || !_windowFits(ready, target) ||
        api.preparationPolicy() == PreparationPolicy.dataSaver ||
        !ready.expires.isAfter(api.clock().add(const Duration(minutes: 1)))) return null;
    return ready;
  }

  void _cancelWindowPreparation() {
    _windowPreparation?.complete();
    _windowPreparation = null;
  }

  void _primeIndexedWindow() {
    if (!const bool.fromEnvironment('NEATIE_INDEXED_AUDIO_WINDOW') ||
        !audio.isAndroid || audio.repeatOne || !playing || _windowPreparation != null) return;
    final target = _successorIndex;
    final keys = queue.skip(target).take(4).map(extractTrackId).whereType<String>().toList();
    if (keys.length < 2 || _windowFor(target) != null) return;
    final key = keys.join('|');
    if (key == _windowRequestKey && _windowRetryAt?.isAfter(api.clock()) == true) return;
    _windowRequestKey = key;
    _windowRetryAt = api.clock().add(const Duration(seconds: 30));
    final cancel = _windowPreparation = Completer<void>();
    final session = _session;
    unawaited(api.prepareIndexedAudioWindow(keys, cancel: cancel.future)
        .then((window) {
      if (_disposed || session != _session || cancel != _windowPreparation ||
          !_wantsPlayback || window == null ||
          !_windowFits(window, _successorIndex)) return;
      _readyWindow = window;
      audio.record('indexed-window-ready', {'trackCount': window.tracks.length});
      _primeNextBuffer();
    }, onError: (Object _, StackTrace __) {}).whenComplete(() {
      if (_windowPreparation == cancel) _windowPreparation = null;
    }));
  }

  void _setActiveWindow(IndexedAudioWindow? window) {
    _activeWindow = window;
    _windowSegment = 0;
    if (window != null) {
      _readyWindow = null;
      _knownDuration = _windowLength;
      audio.syncWindowTrack(current!, 0, _windowLength);
      audio.record('indexed-window-start', {'trackCount': window.tracks.length});
    }
  }

  void _advanceWindowPosition() {
    final window = _activeWindow;
    if (window == null || !audio.sourceMatches ||
        _loadedId != extractTrackId(current)) return;
    final from = _windowSegment;
    while (_windowSegment + 1 < window.tracks.length &&
        audio.position >= window.boundaries[_windowSegment + 1]) {
      _windowSegment++;
    }
    if (from == _windowSegment) return;
    if (_wantsPlayback && !audio.paused) {
      // The browser already crossed the boundary inside the loaded window.
      _transitionWasReady = true;
      _metrics?.begin('automatic');
    }
    index += _windowSegment - from;
    _listeningEpoch++;
    _knownDuration = _windowLength;
    _restoredPosition = _mediaPosition;
    _loadedId = extractTrackId(current);
    _markPlayed(_loadedId);
    audio.syncWindowTrack(current!, _windowOffset, _windowLength);
    audio.record('indexed-window-boundary', {'segment': _windowSegment, 'visible': _visible});
    if (_syncPlayingArtist()) {
      unawaited(replenish());
    } else {
      _maybeRefill();
    }
    _primeNext();
    save();
    _notify();
  }

  void toggleRepeatOne() {
    audio.repeatOne = !audio.repeatOne;
    if (!audio.repeatOne) return;
    _cancelWindowPreparation();
    _clearNextBuffer();
    _cancelSelection(restoreIncumbent: true);
    if (_activeWindow == null) return;
    if (_wantsPlayback) {
      unawaited(playIndex(index, resume: true, allowStaging: false));
    } else {
      _rememberPosition();
      _loadedId = null;
      _metadataReady = false;
      _setActiveWindow(null);
    }
  }
  void _retryPreparation(String id, Duration delay, {int busyCount = 0}) {
    if (!_wantsPlayback) return;
    final now = api.clock();
    _prepareRetries[id] = (after: now.add(delay), busyCount: busyCount);
    final next = _prepareRetries.values
        .map((retry) => retry.after)
        .where((until) => until.isAfter(now))
        .reduce((a, b) => a.isBefore(b) ? a : b);
    _prepareRetryTimer?.cancel();
    _prepareRetryTimer = Timer(next.difference(now), _primeNext);
  }

  Future<void> _prepareQueueTrack(Map<String, dynamic> track) async {
    final id = extractTrackId(track)!;
    final scope = _preparationScope;
    try {
      await _prepare(track);
      if (scope == _preparationScope && _ready.containsKey(id)) {
        _prepareRetries.remove(id);
      }
    } catch (error) {
      if (scope == _preparationScope && !_disposed) {
        final busyCount = error is PlaybackPreparationException &&
                error.code == 'preparation_busy'
            ? (_prepareRetries[id]?.busyCount ?? 0) + 1
            : 0;
        // Allow a quick recovery once. Consecutive busy replies mean the
        // shared resolver needs time before another speculative attempt.
        _retryPreparation(
            id,
            Duration(seconds: switch (busyCount) {1 => 2, 2 => 15, _ => 30}),
            busyCount: busyCount);
      }
    } finally {
      if (_queuePreparingIds[id] == scope) _queuePreparingIds.remove(id);
      _queuePreparations--;
      if (scope == _preparationScope) _primeNext();
    }
  }

  Iterable<Map<String, dynamic>> _queueCacheWindow() {
    final policy = api.preparationPolicy();
    final start = policy == PreparationPolicy.mobile ? _successorIndex : index + 1;
    return queue.skip(start).take(switch (policy) {
      PreparationPolicy.balanced => 10,
      PreparationPolicy.mobile => audio.isAndroid || _nearTrackEnd(30) ? 1 : 0,
      PreparationPolicy.dataSaver => 0,
    });
  }

  void _syncQueueCache({bool nativeEvent = false}) {
    if (!nativeEvent) _queueCachePoll?.cancel();
    if (_disposed || current == null || !_wantsPlayback) return;
    final upcoming = _queueCacheWindow().toList();
    if (upcoming.isEmpty) {
      unawaited(_cancelQueueCache());
      return;
    }
    final signature = upcoming.map(extractTrackId).join('|');
    final unchanged = signature == _queueCacheSignature;
    if (unchanged && _queueCacheTerminal) return;
    // Only unfinished plans have a foreground status check.
    if (_visible && !nativeEvent)
      _queueCachePoll = Timer(const Duration(seconds: 15), _syncQueueCache);
    if (busy || _queueCacheInFlight) return;
    if (_queueCacheRetryAfter?.isAfter(api.clock()) ?? false) return;
    if (unchanged &&
        (_queueCacheCheckedAt
                ?.add(const Duration(seconds: 15))
                .isAfter(api.clock()) ??
            false)) return;
    if (unchanged && !_visible && !nativeEvent) return;
    if (!unchanged) {
      _queueCacheSignature = signature;
      _queueCacheRevision++;
      _queueCacheTerminal = false;
    }
    _queueCacheCheckedAt = api.clock();
    _queueCacheInFlight = true;
    final revision = _queueCacheRevision;
    final scope = _preparationScope;
    unawaited((unchanged
            ? api.queueCacheStatus(_queueCacheToken, revision)
            : api.cacheQueue(_queueCacheToken, revision, upcoming))
        .then((result) {
      if (_disposed ||
          scope != _preparationScope ||
          revision != _queueCacheRevision) return;
      final status = (result['queue_cache'] as Map?)?['status'];
      _primeNextBuffer();
      if (const {'complete', 'partial', 'budget_reached'}.contains(status)) {
        _queueCacheTerminal = true;
        _queueCachePoll?.cancel();
        final ready = (result['queue_cache'] as Map?)?['preferred_cached'];
        if (api.preferredCachedVariant.isNotEmpty &&
            (ready is! num || ready < upcoming.take(5).length)) {
          // Format conversion/descriptor refresh uses cached-only hints, not a
          // new full-file queue plan.
          api.preloadCachedMedia(upcoming.take(5), priority: true);
        }
      } else if (status == 'missing') {
        _queueCacheSignature = '';
      } else if (status == 'capacity' ||
          status == 'failed' ||
          status == 'expired') {
        _queueCacheSignature = '';
        _queueCacheRetryAfter = api.clock().add(const Duration(seconds: 30));
      }
    }).catchError((Object _) {
      if (!_disposed &&
          scope == _preparationScope &&
          revision == _queueCacheRevision) {
        _queueCacheSignature = '';
        _queueCacheRetryAfter = api.clock().add(const Duration(seconds: 30));
      }
    }).whenComplete(() {
      _queueCacheInFlight = false;
      if (!_disposed &&
          _queueCacheWindow().map(extractTrackId).join('|') !=
              _queueCacheSignature) _syncQueueCache();
    }));
  }

  Future<void> _cancelQueueCache() async {
    _queueCachePoll?.cancel();
    _queueCacheCheckedAt = null;
    _queueCacheTerminal = false;
    if (_queueCacheSignature.isEmpty) return;
    _queueCacheSignature = '';
    _queueCacheRetryAfter = null;
    try {
      await api.cacheQueue(_queueCacheToken, ++_queueCacheRevision, const [],
          cancel: true);
    } catch (_) {
      /* The bounded backend lease also expires abandoned work. */
    }
  }

  Future<void> start(Map<String, dynamic> track) =>
      _startQueue([track], 0, 'Inspired by ${track['title']}',
          relatedAfterPlay: true);

  Future<void> startFamiliar(Map<String, dynamic> track) =>
      _startQueue([track], 0, 'Inspired by ${track['title']}',
          relatedAfterPlay: true, mode: QueueMode.familiar);

  bool _shouldStage(Map<String, dynamic> track) =>
      track['offline_local'] != true &&
      audio.supportsStagedHandoff &&
      current != null &&
      _canRetain(current!) &&
      extractTrackId(track) != extractTrackId(current);

  void _clearNextBuffer({bool cancel = true}) {
    final owned = _nextBufferedId != null;
    _nextBufferRevision++;
    _nextBufferedId = null;
    _nextBufferedSource = null;
    _nextBuffer = null;
    _nextBufferReady = false;
    _nextBufferRetryAt = null;
    _nextBufferStartedAt = null;
    if (owned && cancel) audio.cancelStaged();
  }

  bool _matchesNextBuffer(String? id, Uri? canonical, String? mimeType,
      Uri selectedUri) {
    final staged = _nextBufferedSource;
    return staged != null &&
        _nextBufferedId == id &&
        staged.canonical == canonical &&
        staged.mimeType == mimeType &&
        (staged.uri == selectedUri || staged.relayRetry ||
            _nextBufferReady &&
                (staged.until?.isAfter(api.clock()) ?? true));
  }

  bool _hasReadySuccessor(int target) {
    final staged = _nextBufferedSource;
    if (!_nextBufferReady || _nextBuffer == null || staged == null ||
        target >= queue.length || _nextBufferedId != extractTrackId(queue[target]) ||
        staged.until?.isAfter(api.clock()) == false) return false;
    final local = _deviceCopy(_nextBufferedId!);
    if (local != null || staged.uri.scheme == 'blob') {
      return local?.uri == staged.uri;
    }
    final window = staged.window;
    return window == null || _windowFits(window, target);
  }

  // WebDownloads creates offline:<recording> only for a file explicitly
  // attached to that recording. Never match by title or artist.
  ({Uri uri, String mimeType})? _deviceCopy(String id) {
    final key = id.startsWith('offline:') ? id : 'offline:$id';
    final local = offlineSource?.call(key);
    return local?.uri.scheme == 'blob' ? local : null;
  }

  void _primeNextBuffer() {
    if (_disposed || preparingSelection || busy || !audio.supportsStagedHandoff)
      return;
    final target = _successorIndex;
    if (target >= queue.length || !_wantsPlayback) {
      _clearNextBuffer();
      return;
    }
    final policy = api.preparationPolicy();
    if (policy == PreparationPolicy.dataSaver ||
        (!demandDriven && policy == PreparationPolicy.mobile && !audio.isAndroid && !_nearTrackEnd(15))) {
      if (_nextBufferedId != null) _clearNextBuffer();
      return;
    }
    // An indexed window descriptor can arrive before its bytes do. Retain
    // the sole ready audio element while it still matches the successor.
    if (audio.isAndroid && _hasReadySuccessor(target)) return;
    final track = queue[target], id = extractTrackId(queue[target])!;
    final local = _deviceCopy(id);
    final window = local == null ? _windowFor(target) : null;
    final media = local == null ? api.preparedMedia(id) : null;
    final cold = local == null && window == null &&
        (media == null || !media.uri.queryParameters.containsKey('cache_version'));
    if (!playing || audio.paused || !audio.sourceAssigned) return;
    // A cache miss on mobile still gets one muted successor in the last 15s.
    // Its session must survive adoption so later ranges use the verified file.
    if (!demandDriven && cold && (policy != PreparationPolicy.mobile || audio.isAndroid ||
        audio.repeatOne || track['offline_local'] == true || !_nearTrackEnd(15))) {
      if (_nextBufferedId != id) _clearNextBuffer();
      return;
    }
    final retryCold = cold && _nextBufferedId == id &&
        _nextBufferedSource?.canonical.queryParameters['stage_next'] == '1';
    if (retryCold && (_nextBuffer != null ||
        (_nextBufferRetryAt?.isAfter(api.clock()) ?? false) || _nearTrackEnd(5))) {
      return;
    }
    final source = cold ? api.streamUri(track) : local?.uri ?? window?.uri ?? media!.uri;
    final canonical = cold ? source.replace(queryParameters: {
      ...source.queryParameters,
      'background': '1',
      'stage_next': '1',
      'playback_session': 'next-${DateTime.now().microsecondsSinceEpoch}-$_operation',
    }) : source;
    final mimeType = local?.mimeType ??
        (cold ? null : window == null ? media!.mimeType : 'audio/mp4');
    final selectedUri = local?.uri ?? window?.uri ?? api.playbackUri(canonical);
    final previous = _nextBufferedSource;
    final sameCandidate = _nextBufferedId == id &&
        previous?.canonical == canonical &&
        previous?.mimeType == mimeType;
    var relayRetry = false;
    final retryAt = _nextBufferRetryAt;
    final canTryRelay = audio.isAndroid && sameCandidate && window == null &&
        previous != null && !previous.relayRetry &&
        (api.isStorageDelivery(previous.uri) ||
            previous.uri.queryParameters['direct_cached'] == '1');
    final now = api.clock();
    if (_nextBuffer != null &&
        _matchesNextBuffer(id, canonical, mimeType, selectedUri)) {
      // A direct preload can reach canplay and stop fetching below the
      // buffer needed for a hidden handoff. Change route while A can play.
      final started = _nextBufferStartedAt;
      final sourceEnding = _activeWindow == null ? _nearTrackEnd(35)
          : audio.duration > 0 && audio.duration - audio.position <= 35;
      if (!canTryRelay || _nextBufferReady || !sourceEnding ||
          started == null || now.difference(started).inSeconds < 6) return;
      relayRetry = true;
    } else if (sameCandidate && retryAt != null) {
      if (retryAt.isAfter(now) || audio.isAndroid && !canTryRelay) return;
      relayRetry = canTryRelay;
    }
    final uri = relayRetry
        ? api.playbackUri(canonical, relayOnly: true)
        : selectedUri;
    if (_nextBufferedId != null) {
      audio.record('next-buffer-replaced', {
        'requestedTrack': id,
        'reason': relayRetry ? 'relay' : 'source-or-queue-change',
        'oldReady': _nextBufferReady,
      });
    }
    _clearNextBuffer();
    final revision = _nextBufferRevision;
    _nextBufferedId = id;
    _nextBufferedSource = (
      uri: uri,
      canonical: canonical,
      mimeType: mimeType,
      until: cold ? now.add(const Duration(minutes: 19)) :
          window?.expires ?? (uri == media?.deliveryUri ? media?.deliveryUntil : null),
      relayRetry: relayRetry,
      duration: window?.boundaries[1] ?? media?.duration,
      window: window,
    );
    _nextBufferStartedAt = now;
    if (relayRetry) audio.record('next-buffer-relay-retry', {
      'requestedTrack': id, 'reason': retryAt == null ? 'insufficient-buffer' : 'stage-failed',
    });
    final pending = audio.stage(uri, track, mimeType: mimeType, requireRunway: audio.isAndroid);
    _nextBuffer = pending;
    unawaited(pending.then((_) {
      if (!_disposed && revision == _nextBufferRevision) {
        _nextBufferReady = true;
        audio.record('next-buffer-ready', {'requestedTrack': id});
      }
    }, onError: (Object _, StackTrace __) {
      if (!_disposed && revision == _nextBufferRevision) {
        _nextBuffer = null;
        // A speculative slot can be occupied by another preparation. Allow a
        // single short retry while there is still time for verification.
        final retrySoon = cold ? !retryCold : !_visible && audio.isAndroid;
        _nextBufferRetryAt = api.clock().add(Duration(seconds: retrySoon ? 2 : 30));
        audio.record('next-buffer-failed', {'requestedTrack': id});
      }
    }));
  }

  void _cancelSelection({bool restoreIncumbent = false}) {
    if (!preparingSelection) return;
    _metrics?.end();
    _operation++;
    _pendingSelection = null;
    loading = false;
    audio.cancelStaged();
    api.endPlaybackStartup(_startupPriority);
    _startupPriority = null;
    if (restoreIncumbent)
      _restoreIncumbent();
    else
      _pendingIncumbentEvent = null;
  }

  void _restoreIncumbent() {
    final event = _pendingIncumbentEvent;
    _pendingIncumbentEvent = null;
    if (_disposed ||
        current == null ||
        audio.phase == PlaybackPhase.playing && !audio.paused) return;
    if (event == 'ended' || audio.phase == PlaybackPhase.ended) {
      _wantsPlayback = false;
      selectionError =
          'The selected song could not load, and the previous song has ended.';
    } else if (event != null && event != 'interrupted') {
      _onEvent(event);
    } else if (_wantsPlayback && audio.paused) {
      unawaited(play(automatic: true));
    }
  }

  ({
    Uri uri,
    String? mimeType,
    DateTime? until,
    Uri? cachedUri,
    bool prepared,
    double? duration
  }) _selectSource(Map<String, dynamic> track, int operation,
      {bool explicitRetry = false, bool renewSource = false}) {
    final id = extractTrackId(track)!;
    final local = _deviceCopy(id);
    if (local != null) {
      return (uri: local.uri, cachedUri: local.uri, mimeType: local.mimeType,
          until: null, prepared: true, duration: null);
    }
    var previous = api.preparedMedia(id);
    if (trackDurationDisagrees(trackDurationSeconds(track), previous?.duration ?? 0)) {
      _ready.remove(id);
      _readyUntil.remove(id);
      api.forgetPreparedMedia(id);
      previous = null;
    }
    final renewing = explicitRetry || renewSource;
    if (renewing) {
      _ready.remove(id);
      _readyUntil.remove(id);
      api.forgetPreparedMedia(id);
    }
    final media = renewing
        ? (previous?.uri.queryParameters.containsKey('cache_version') == true
            ? previous
            : null)
        : previous;
    final prepared = !renewing &&
        (_readyUntil[id]
                ?.isAfter(api.clock().add(const Duration(seconds: 60))) ??
            false);
    final source = media?.uri ??
        (prepared ? _ready[id] ?? api.streamUri(track) : api.streamUri(track));
    final sessionUntil = api.clock().add(const Duration(minutes: 20));
    final directUntil = media?.deliveryUri != null &&
            media!.deliveryUntil!.isAfter(api.clock().add(const Duration(seconds: 60)))
        ? media.deliveryUntil
        : null;
    final until = directUntil ?? (source.queryParameters.containsKey('cache_variant')
        ? null
        : prepared && _readyUntil[id]!.isBefore(sessionUntil)
            ? _readyUntil[id]
            : sessionUntil);
    final uri = media != null && !renewing
        ? source
        : source.replace(queryParameters: {
            ...source.queryParameters,
            if (explicitRetry && media == null) 'retry_source': '1',
            'playback_session':
                '${DateTime.now().microsecondsSinceEpoch}-$operation',
          });
    return (
      uri: api.playbackUri(uri),
      mimeType: media?.mimeType,
      until: until,
      cachedUri: media?.uri,
      prepared: media != null || prepared && _ready.containsKey(id),
      duration: media?.duration
    );
  }

  Future<bool> _stageSelection(Map<String, dynamic> track,
      {required void Function() select,
      bool Function()? valid,
      bool automaticAdvance = false,
      IndexedAudioWindow? window}) async {
    _cancelSelection();
    _metrics?.begin(automaticAdvance ? 'automatic' : 'selection');
    final operation = ++_operation;
    final watch = Stopwatch()..start();
    final staged = automaticAdvance && (audio.isAndroid ||
            _nextBufferedSource?.canonical.queryParameters['stage_next'] == '1') &&
            _hasReadySuccessor(index + 1) &&
            _nextBufferedId == extractTrackId(track)
        ? _nextBufferedSource
        : null;
    final selectedWindow = staged == null ? window : staged.window;
    final ({Uri uri, Uri? cachedUri, String? mimeType, DateTime? until,
        bool prepared, double? duration}) source;
    if (staged != null) {
      source = (uri: staged.uri, cachedUri: staged.canonical,
          mimeType: staged.mimeType, until: staged.until,
          prepared: true, duration: staged.duration);
    } else if (selectedWindow != null) {
      source = (uri: selectedWindow.uri, cachedUri: selectedWindow.uri,
          mimeType: 'audio/mp4', until: selectedWindow.expires,
          prepared: true, duration: selectedWindow.boundaries[1]);
    } else {
      source = _selectSource(track, operation);
    }
    final matches = (automaticAdvance || _nextBufferReady || !audio.isAndroid) &&
        _matchesNextBuffer(extractTrackId(track), source.cachedUri,
            source.mimeType, source.uri);
    final buffered = staged != null || matches ? _nextBuffer : null;
    final stagedUntil = _nextBufferedSource?.until;
    _clearNextBuffer(cancel: buffered == null);
    if (automaticAdvance && buffered == null && audio.phase == PlaybackPhase.ended) {
      select();
      await playIndex(index, allowStaging: false, automaticAdvance: true,
          continueMetrics: true);
      return true;
    }
    final priority = _startupPriority = api.beginPlaybackStartup();
    _pendingSelection = Map.of(track);
    selectionError = null;
    _searchPreparation = [];
    unawaited(_cancelQueueCache());
    loading = true;
    try {
      // Only this selected replacement buffers; the active song/session remains
      // authoritative until native playback of the candidate can start.
      final pending = buffered ??
          audio.stage(source.uri, track, mimeType: source.mimeType);
      _notify();
      await pending;
      if (_disposed || operation != _operation) return false;
      if (valid?.call() == false) {
        _cancelSelection();
        return false;
      }
      await audio.commitStaged();
      if (_disposed || operation != _operation) return false;
      final previousIndex = index;
      select();
      _pendingSelection = null;
      _pendingIncumbentEvent = null;
      _listeningEpoch++;
      _restoredPosition = 0;
      _knownDuration =
          source.duration ?? trackDurationSeconds(track).toDouble();
      _loadedId = extractTrackId(track);
      _loadedCachedUri = source.cachedUri;
      _loadedUntil = buffered == null ? source.until : stagedUntil;
      _metadataReady = true;
      _setActiveWindow(selectedWindow);
      _failedResource = false;
      _wantsPlayback = true;
      _resuming = startupInterrupted = _hiddenDuringStartup = false;
      _resumeRecoveries = 0;
      _resumeWatch = null;
      _lastResumeMs = null;
      _usedPreparation = source.prepared;
      _awaitingFirstPlayback = true;
      _startupWatch = watch;
      _lastStartupMs = _lastNextGapMs = null;
      error = null;
      audio.record('handoff-complete', {
        'elapsedMs': watch.elapsedMilliseconds,
        'usedPreload': buffered != null,
        'indexedWindow': selectedWindow != null,
      });
      _markPlayed(_loadedId);
      if (_syncPlayingArtist(skippedFrom: previousIndex + 1)) {
        unawaited(replenish());
      } else {
        _maybeRefill();
      }
      return true;
    } catch (failure) {
      if (_disposed || operation != _operation) return false;
      audio.cancelStaged();
      if (selectedWindow != null && _readyWindow == selectedWindow) {
        _readyWindow = null;
      }
      _pendingSelection = null;
      selectionError = failure is PlaybackStartException &&
              failure.cause == 'permission'
          ? 'The browser could not switch songs. Tap the song again.'
          : 'The selected song could not load. Your current song is retained.';
      audio.record('handoff-failed', {
        'elapsedMs': watch.elapsedMilliseconds,
        'cause': failure is PlaybackStartException ? failure.cause : 'unknown'
      });
      if (_wantsPlayback && valid?.call() != false &&
          (audio.phase == PlaybackPhase.ended || _pendingIncumbentEvent == 'ended')) {
        _pendingIncumbentEvent = null;
        // A has finished: there is no audio left to retain. Reuse its authorized
        // native element rather than waiting on B's suspended preload element.
        select();
        audio.record('handoff-direct-after-end', {'requestedTrack': extractTrackId(track)});
        await playIndex(index,
            allowStaging: false, automaticAdvance: automaticAdvance,
            continueMetrics: true);
        return true;
      }
      _metrics?.fail();
      _restoreIncumbent();
      return false;
    } finally {
      api.endPlaybackStartup(priority);
      if (_startupPriority == priority) _startupPriority = null;
      if (!_disposed && operation == _operation) {
        loading = false;
        _primeNext();
        save();
        _notify();
      }
    }
  }

  Future<void> playIndex(int target,
      {bool resume = false,
      bool recovery = false,
      bool explicitRetry = false,
      bool renewSource = false,
      bool allowStaging = true,
      bool automaticAdvance = false,
      bool continueMetrics = false,
      ({Uri uri, String? mimeType})? relayRetry}) async {
    if (target < 0 || target >= queue.length) return;
    if (!resume && target == index && preparingSelection) {
      _cancelSelection(restoreIncumbent: true);
      selectionError = null;
      _notify();
      return;
    }
    if (!resume && target == index && _canRetain(queue[target])) {
      _cancelSelection();
      selectionError = null;
      _notify();
      return;
    }
    final successorBuffered = audio.isAndroid
        ? _hasReadySuccessor(target)
        : _nextBufferReady && _nextBufferedId == extractTrackId(queue[target]);
    if (automaticAdvance && !recovery && !continueMetrics) {
      _transitionWasReady = successorBuffered;
    }
    final endedWithoutBuffer = automaticAdvance &&
        audio.phase == PlaybackPhase.ended &&
        !successorBuffered;
    if (endedWithoutBuffer) {
      audio.record('next-buffer-bypassed', {'requestedTrack': extractTrackId(queue[target])});
    }
    final local = _deviceCopy(extractTrackId(queue[target])!);
    if (queue[target]['offline_local'] == true && local == null) {
      selectionError = 'This file is unavailable on this device. Open Downloads to refresh.';
      _notify();
      return;
    }
    final window = automaticAdvance && !resume && local == null
        ? _windowFor(target) : null;
    if (!resume && allowStaging && !endedWithoutBuffer && (_shouldStage(queue[target]) ||
        _nextBufferedId == extractTrackId(queue[target]) && _nextBuffer != null)) {
      final selected = queue[target];
      await _stageSelection(selected,
          valid: () => queue.contains(selected),
          select: () => index = queue.indexOf(selected),
          automaticAdvance: automaticAdvance, window: window);
      return;
    }
    _cancelSelection();
    _clearNextBuffer();
    selectionError = null;
    _metrics?.begin(
      automaticAdvance ? 'automatic' : resume ? 'resume' : 'selection',
      continuing: continueMetrics || recovery,
    );
    if (!resume) {
      _resumeWatch = null;
      _lastResumeMs = null;
    }
    if (resume && _resumeWatch == null) _beginResume(automatic: recovery);
    // Stop speculative requests; the selected song and queue now take priority.
    _searchPreparation = [];
    if (!recovery) _resumeRecoveries = 0;
    _wantsPlayback = true;
    _resuming = false;
    final operation = ++_operation;
    _waitingForConnection = null;
    _automaticStartOperation = automaticAdvance ? operation : null;
    if (!automaticAdvance) _automaticSkips = 0;
    _lockedRelay = null;
    if (resume && index == target && _metadataReady) {
      _rememberPosition();
    }
    _setActiveWindow(null);
    audio.pause();
    if (relayRetry == null || _startupWatch == null) {
      _startupWatch = Stopwatch()..start();
    }
    _lastStartupMs = _lastNextGapMs = null;
    final track = queue[target];
    final id = extractTrackId(track)!;
    final previousIndex = index;
    if (!resume || index != target) {
      _listeningEpoch++;
      _restoredPosition = 0;
      _knownDuration = trackDurationSeconds(track).toDouble();
    }
    _metadataReady = false;
    index = target;
    loading = true;
    error = null;
    startupInterrupted = false;
    _hiddenDuringStartup = false;
    _awaitingFirstPlayback = true;
    _loadedId = null;
    final priority = _startupPriority = api.beginPlaybackStartup();
    _notify();
    try {
      // Call play within the tap. The stream endpoint resolves/prepares audio;
      // awaiting an HTTP request here loses iPhone's first-play permission.
      final source = window != null ? (
          uri: window.uri, cachedUri: window.uri, mimeType: 'audio/mp4',
          until: window.expires, prepared: true, duration: window.boundaries[1])
          : relayRetry == null
          ? _selectSource(track, operation,
              explicitRetry: explicitRetry, renewSource: renewSource)
          : (
              uri: api.playbackUri(relayRetry.uri, relayOnly: true),
              mimeType: relayRetry.mimeType,
              until: null,
              cachedUri: relayRetry.uri,
              prepared: true,
              duration: null,
            );
      if (source.duration != null) _knownDuration = source.duration!;
      _usedPreparation = source.prepared;
      _loadedUntil = source.until;
      if (_disposed || operation != _operation) return;
      _loadedId = id;
      _loadedCachedUri = source.cachedUri;
      _failedResource = false;
      final cached = source.cachedUri;
      if (automaticAdvance &&
          audio.isAndroid &&
          source.uri.scheme != 'blob' &&
          api.isStorageDelivery(source.uri) &&
          !source.uri.path.startsWith('/playback/stream/') &&
          (cached?.queryParameters['cache_version'] ?? '').isNotEmpty) {
        _lockedRelay =
            (operation: operation, uri: cached!, mimeType: source.mimeType);
      }
      audio.load(source.uri, track, mimeType: source.mimeType);
      _setActiveWindow(window);
      if (resume && _restoredPosition > 0) audio.seek(_restoredPosition);
      final pending = audio.play();
      final changedArtist = _syncPlayingArtist(skippedFrom: previousIndex + 1);
      if (changedArtist) _notify();
      audio.record('playback-selection', {
        'preparedAtStart': _usedPreparation,
        'startupBytesReady': api.startupPrepared(id),
      });
      if (resume) _recordResumeRequest();
      await pending;
      if (_disposed || operation != _operation) return;
      if (_loadedId != id || startupInterrupted) return;
      startupInterrupted = false;
      _markPlayed(id);
      if (playing) _primeNext();
      if (hasMore && changedArtist) {
        unawaited(replenish());
      } else {
        _maybeRefill();
      }
    } catch (e) {
      if (operation != _operation || _disposed) return;
      // A media error event may have already invalidated this loaded source.
      if (_loadedId != id) return;
      if (window != null && _activeWindow == window && _wantsPlayback) {
        await playIndex(index, resume: true, allowStaging: false,
            automaticAdvance: automaticAdvance, continueMetrics: true);
        return;
      }
      if (e is PlaybackStartException &&
          e.kind == PlaybackStartFailure.failed &&
          _retryLockedRelay('play-rejected')) return;
      if (e is PlaybackStartException &&
          e.kind == PlaybackStartFailure.failed &&
          e.cause != 'permission' &&
          _handleFailedAutomaticStart('play-rejected')) return;
      _metrics?.fail();
      _resumeFailed(e is PlaybackStartException ? e.cause : 'start-failed');
      if (e is PlaybackStartException &&
          e.kind == PlaybackStartFailure.interrupted &&
          (e.cause == 'permission' || e.cause == 'abort')) {
        startupInterrupted = true;
        if (e.cause == 'permission') _wantsPlayback = false;
        error = e.cause == 'permission'
            ? 'Browser playback permission was interrupted. Tap Play to resume this track.'
            : 'Playback was interrupted while starting. Tap Play to resume this track.';
      } else {
        _ready.remove(id);
        api.forgetPreparedMedia(id);
        _wantsPlayback = false;
        _loadedId = null;
        _metadataReady = false;
        audio.pause();
        startupInterrupted = false;
        debugPrint('Browser playback start failed: ${e.runtimeType}');
        error = 'Playback could not start. Tap Play to retry.';
      }
    } finally {
      api.endPlaybackStartup(priority);
      if (_startupPriority == priority) _startupPriority = null;
      if (!_disposed && operation == _operation) {
        loading = false;
        if (playing) _primeNext();
        save();
        _notify();
      }
    }
  }

  void _beginResume({required bool automatic}) {
    _resumeWatch = Stopwatch()..start();
    _lastResumeMs = null;
    _resumeAutomatic = automatic;
    _resumeSourceRetained = _loadedId != null &&
        _loadedId == audio.loadedTrackId &&
        audio.sourceMatches &&
        !audio.needsNewSource &&
        (audio.fullyBuffered ||
            _loadedUntil == null ||
            _loadedUntil!
                .isAfter(api.clock().add(const Duration(seconds: 30))));
  }

  void _recordResumeRequest() {
    audio.record('resume-request', {
      'kind': _resumeAutomatic ? 'automatic' : 'explicit',
      'fullyBuffered': audio.fullyBuffered,
      'sourceRetained': _resumeSourceRetained,
    });
  }

  void _resumeFailed(String reason) {
    if (_resumeWatch == null) return;
    audio.record('resume-failed', {
      'reason': reason,
      'resumeMs': _resumeWatch!.elapsedMilliseconds,
      'failed': true,
    });
    _resumeWatch = null;
  }

  Future<void> play({bool automatic = false}) async {
    if (current == null) return;
    if (preparingSelection) return;
    if (automatic && audio.phase == PlaybackPhase.ended) return;
    if (!automatic) selectionError = null;
    final retrySource = !automatic && phase == PlaybackPhase.failed;
    // Only identity validation belongs before native play. Reconciliation
    // also writes storage and metadata, which delays remote iOS commands.
    if (_loadedId != null &&
        (_loadedId != audio.loadedTrackId || !audio.sourceAssigned)) {
      _operation++;
      _loadedId = null;
      _metadataReady = false;
      audio.pause();
    }
    if (!automatic) _resumeRecoveries = 0;
    _wantsPlayback = true;
    if (playing && !audio.paused) return;
    if (_resumeWatch == null) _beginResume(automatic: automatic);
    if (automatic && _failedResource) {
      if (_resumeRecoveries >= 2) {
        _metrics?.fail();
        _wantsPlayback = false;
        _resumeFailed('recovery-budget-exhausted');
        audio.record('resume-recovery-failed', {'reason': 'budget-exhausted'});
        save();
        _notify();
        return;
      }
      _resumeRecoveries++;
    }
    final id = extractTrackId(current);
    final media = id == null ? null : api.preparedMedia(id);
    if (_failedResource &&
        media != null &&
        media.uri.queryParameters.containsKey('cache_version') &&
        media.uri != _loadedCachedUri) {
      audio.record('resume-recovery-selection', {
        'reason': 'failed-resource',
        'choice': 'cached-replacement',
        'sourceVerified': true,
      });
      await playIndex(index, resume: true, recovery: automatic);
      return;
    }
    if (audio.needsNewSource ||
        (!audio.fullyBuffered &&
            _loadedUntil != null &&
            !_loadedUntil!
                .isAfter(api.clock().add(const Duration(seconds: 30))))) {
      audio.record('resume-new-session', {
        'reason': audio.needsNewSource ? 'source-invalidated' : 'lease-expired'
      });
      await playIndex(index,
          resume: true, recovery: automatic, explicitRetry: retrySource);
      return;
    }
    if (_loadedId == extractTrackId(current)) {
      _metrics?.begin('resume', continuing: automatic);
      _rememberPosition();
      final operation = ++_operation;
      final session = _session;
      final id = extractTrackId(current);
      error = null;
      startupInterrupted = false;
      _hiddenDuringStartup = false;
      _awaitingFirstPlayback = true;
      loading = true;
      _resuming = true;
      try {
        final pending = audio.play();
        _recordResumeRequest();
        _notify();
        await pending;
      } catch (e) {
        if (_disposed ||
            operation != _operation ||
            session != _session ||
            id != extractTrackId(current) ||
            _loadedId != id) return;
        _metrics?.fail();
        _resumeFailed(e is PlaybackStartException ? e.cause : 'start-failed');
        if (e is PlaybackStartException &&
            e.kind == PlaybackStartFailure.interrupted &&
            (e.cause == 'permission' || e.cause == 'abort')) {
          startupInterrupted = true;
          if (e.cause == 'permission') _wantsPlayback = false;
          error = e.cause == 'permission'
              ? 'Browser playback permission was interrupted. Tap Play to resume this track.'
              : 'Playback was interrupted while starting. Tap Play to resume this track.';
        } else {
          startupInterrupted = false;
          _wantsPlayback = false;
          _loadedId = null;
          _metadataReady = false;
          audio.pause();
          error = 'Playback could not start. Tap Play to retry.';
        }
      }
      if (!_disposed && operation == _operation) {
        loading = audio.phase == PlaybackPhase.starting ||
            audio.phase == PlaybackPhase.buffering;
        save();
        _notify();
      }
    } else {
      await playIndex(index,
          resume: true, recovery: automatic, explicitRetry: retrySource);
    }
  }

  void pause() {
    _waitingForConnection = null;
    _metrics?.end();
    _wantsPlayback = _resuming = false;
    _preparationScope++;
    _searchPreparation = [];
    _primedHorizon = '';
    _prepareRetries.clear();
    _prepareRetryTimer?.cancel();
    api.withdrawQueueMediaHints();
    _cancelWindowPreparation();
    unawaited(_cancelQueueCache());
    _clearNextBuffer();
    _cancelSelection();
    api.endPlaybackStartup(_startupPriority);
    _startupPriority = null;
    _operation++;
    _startupWatch = _transitionWatch = null;
    _transitionWallStart = null;
    if (_resumeWatch != null) {
      audio.record(
          'resume-cancelled', {'resumeMs': _resumeWatch!.elapsedMilliseconds});
      _resumeWatch = null;
    }
    _awaitingFirstPlayback = false;
    loading = false;
    audio.record('pause-request');
    audio.pause();
    save();
    _notify();
  }

  /// Records browser lifecycle evidence without changing the selected track.
  void lifecycle(String kind, {required bool visible}) {
    final locking = _visible && !visible;
    if (locking) _firstHiddenTransition = true;
    _visible = visible;
    if (locking && demandDriven && audio.isAndroid && position >= 3) {
      _primeNext();
    }
    _queueCachePoll?.cancel();
    if (visible && _resumeWaitingTrack()) return;
    if (visible) {
      _queueCacheCheckedAt = null;
      _primedHorizon = '';
    }
    if (visible) {
      if (!preparingSelection) _advanceWindowPosition();
      _rememberPosition();
      progress.value++;
      _primeNext();
    }
    if (!visible && (loading || _awaitingFirstPlayback))
      _hiddenDuringStartup = true;
    if (visible && startupInterrupted && !loading) {
      error =
          'Playback was interrupted while starting. Tap Play to resume this track.';
      _notify();
    }
    if (!visible || !_wantsPlayback || loading || _loadedId == null) return;
    if (audio.phase == PlaybackPhase.ended) {
      unawaited(_advanceAfterEnd());
    } else if (audio.phase == PlaybackPhase.interrupted || audio.paused) {
      audio.record('foreground-resume', {'kind': kind});
      unawaited(play(automatic: true));
    }
  }

  void _recoverResume(String reason) {
    if (!_wantsPlayback) return;
    final id = extractTrackId(current);
    final media = id == null ? null : api.preparedMedia(id);
    final verified =
        media?.uri.queryParameters.containsKey('cache_version') == true;
    final failedResource = const {
      'media-network-error',
      'media-source-error',
      'playback-source-expired',
      'resume-stalled',
      'playback-stalled-timeout',
      'recovery-seek-stalled',
    }.contains(reason);
    final cachedReplacement =
        verified && media!.uri != _loadedCachedUri && failedResource;
    final frozenResume = reason == 'resume-stalled' && audio.fullyBuffered;
    final stuckSeek = reason == 'recovery-seek-stalled';
    final maxRecoveries = frozenResume ? 1 : 2;
    final attemptReplacement = cachedReplacement &&
        _wantsPlayback &&
        _resumeRecoveries < maxRecoveries &&
        (_visible || _resumeRecoveries == 0);
    _failedResource = failedResource;
    audio.record('resume-recovery', {
      'reason': reason,
      'resumeMs': _resumeWatch?.elapsedMilliseconds,
      'fullyBuffered': audio.fullyBuffered,
      'sourceVerified': verified,
      'choice': attemptReplacement ? 'cached-replacement' : 'existing-source',
    });
    _rememberPosition();
    _metadataReady = false;
    _operation++; // Fence any older Promise before renewing the media resource.
    loading = false;
    startupInterrupted = true;
    audio.pause();
    error = 'Audio did not resume. Tap Play to retry from this position.';
    if (_wantsPlayback &&
        _resumeRecoveries < maxRecoveries &&
        (_visible || stuckSeek || _resumeRecoveries == 0 &&
            (frozenResume || cachedReplacement || reason == 'media-network-error' ||
                reason == 'media-source-error' || reason == 'playback-source-expired'))) {
      _resumeRecoveries++;
      final validLease = _loadedUntil == null ||
          _loadedUntil!.isAfter(api.clock().add(const Duration(seconds: 30)));
      if (cachedReplacement) {
        unawaited(playIndex(index, resume: true, recovery: true));
      } else if (!stuckSeek && reason != 'playback-source-expired' && _resumeRecoveries == 1 &&
          !audio.needsNewSource &&
          validLease) {
        _metadataReady = false;
        audio.record('resume-same-session', {'reason': reason});
        audio.reloadSource();
        _failedResource = false; // This retry was counted before reloading.
        unawaited(play(automatic: true));
      } else {
        _metadataReady = false;
        audio.record('resume-source-renewal',
            {'reason': reason, 'recoveryAttempts': _resumeRecoveries});
        unawaited(
            playIndex(index, resume: true, recovery: true, renewSource: true));
      }
    } else if (!_visible &&
        _wantsPlayback &&
        (reason == 'media-network-error' || reason == 'media-source-error' || stuckSeek) &&
        !audio.needsNewSource) {
      // Preserve intent and the selected resource while the browser is hidden.
      // Foreground/native activation can retry; background timers cannot.
      audio.record('resume-recovery-deferred', {'reason': reason});
      save();
      _notify();
    } else {
      _loadedId = null;
      _wantsPlayback = false;
      audio.record('resume-recovery-failed', {'reason': reason});
      _resumeWatch = null;
      save();
      _notify();
    }
  }

  bool _retryLockedRelay(String reason) {
    final retry = _lockedRelay;
    if (retry == null ||
        retry.operation != _operation ||
        _visible ||
        !_wantsPlayback ||
        !_awaitingFirstPlayback ||
        _loadedId != extractTrackId(current) ||
        !audio.sourceAssigned ||
        audio.hasPlayableBuffer) return false;
    _lockedRelay = null;
    _resumeRecoveries++;
    audio.record('locked-relay-retry', {'reason': reason});
    unawaited(playIndex(index,
        resume: true,
        recovery: true,
        automaticAdvance: _automaticStartOperation == _operation,
        relayRetry: (uri: retry.uri, mimeType: retry.mimeType)));
    return true;
  }

  void networkRestored() {
    _resumeWaitingTrack();
  }

  bool _resumeWaitingTrack() {
    final pending = _waitingForConnection;
    if (pending == null) return false;
    _waitingForConnection = null;
    if (_disposed || pending.operation != _operation || !_wantsPlayback ||
        preparingSelection || pending.id != extractTrackId(current)) return false;
    audio.record('locked-successor-resume');
    // Consume the intent before loading. Duplicate online/pageshow events
    // cannot start another retry, and this retry cannot skip a song.
    unawaited(playIndex(index, resume: true, recovery: true, allowStaging: false));
    return true;
  }

  bool _handleFailedAutomaticStart(String reason) {
    if (!audio.isAndroid || _automaticStartOperation != _operation ||
        !_wantsPlayback || !_awaitingFirstPlayback || audio.hasPlayableBuffer ||
        audio.repeatOne) return false;
    final id = extractTrackId(current);
    if (!_visible && id != null && _loadedId == id &&
        audio.sourceFailureCode == null) {
      _waitingForConnection = (operation: ++_operation, id: id);
      _loadedId = null;
      _automaticStartOperation = null;
      _lockedRelay = null;
      loading = _awaitingFirstPlayback = false;
      startupInterrupted = true;
      error = 'Waiting for audio. Tap Play to retry.';
      api.endPlaybackStartup(_startupPriority);
      _startupPriority = null;
      audio.record('locked-successor-wait', {'reason': reason});
      audio.pause();
      save();
      _notify();
      return true;
    }
    if (_automaticSkips >= 2 || index + 1 >= queue.length) return false;
    _automaticSkips++;
    audio.record('automatic-start-skipped', {'reason': reason});
    _metrics?.fail();
    unawaited(playIndex(index + 1, automaticAdvance: true));
    return true;
  }

  void seek(double seconds) {
    if (!seconds.isFinite || seconds < 0) return;
    _restoredPosition = duration > 0 ? seconds.clamp(0, duration) : seconds;
    if (_loadedId != null &&
        _loadedId == extractTrackId(current) &&
        audio.loadedTrackId == _loadedId &&
        audio.sourceMatches) audio.seek(_windowOffset + _restoredPosition);
    // One explicit seek establishes the authoritative saved position. Normal
    // playback ticks retain the lightweight checkpoint path.
    save();
    _notify();
  }

  int get _selectionIndex => _pendingSelection == null
      ? index
      : queue.indexWhere(
          (t) => extractTrackId(t) == extractTrackId(_pendingSelection));
  Future<void> next() =>
      playIndex((_selectionIndex < 0 ? index : _selectionIndex) + 1);
  Future<void> previous() =>
      playIndex((_selectionIndex < 0 ? index : _selectionIndex) - 1);

  Future<void> _advanceAfterEnd() async {
    if (!_wantsPlayback || preparingSelection || _loadedId == null ||
        audio.phase != PlaybackPhase.ended) return;
    final endedAt = api.clock();
    final session = _session, operation = _operation, endedIndex = index;
    if (index + 1 >= queue.length && hasMore &&
        _relatedRetryTimer == null && _relatedFailures < 2) {
      await replenish();
    }
    if (_disposed || !_wantsPlayback || session != _session ||
        operation != _operation || index != endedIndex ||
        audio.phase != PlaybackPhase.ended || index + 1 >= queue.length) return;
    _transitionWatch = Stopwatch()..start();
    _transitionWallStart = endedAt;
    await playIndex(index + 1, automaticAdvance: true);
  }

  Future<void> selectQueueMode(QueueMode mode) async {
    final artist = mode == QueueMode.artist ? queueArtist : null;
    if (!canChooseQueueMode || preparingSelection || mode == _queueMode ||
        (mode == QueueMode.artist && artist == null)) return;
    final outgoing = _queueMode;
    final outgoingKey = _modeKey(outgoing, _queueArtist);
    final upcoming = queue.skip(index + 1)
        .where((track) =>
            _modeTracks.contains(track) && _generatedTracks.contains(track))
        .take(_browseQueueLimit).toList();
    final saved = _modeSuggestions[outgoingKey];
    if (upcoming.isNotEmpty || saved != null || (!hasMore && !loadingRelated)) {
      _modeSuggestions[outgoingKey] = (
        tracks: [...upcoming, ...?saved?.tracks],
        hasMore: saved?.hasMore ?? hasMore,
      );
    }
    if (mode == QueueMode.artist) _adoptQueueArtist(artist);
    _queueMode = mode;
    _resetSuggestions(hasSupply: true);
    if (mode == QueueMode.all && _parkedCollection.isNotEmpty) {
      final seen = queue.map(extractTrackId).toSet();
      final restored = _parkedCollection.where((track) {
        final id = extractTrackId(track);
        return id != null && !_queueRemovedIds.contains(id) && seen.add(id);
      }).toList();
      queue = [...queue, ...restored];
      _collectionTracks.addAll(restored);
      _parkedCollection.clear();
    }
    final restoredMode =
        _appendSavedSuggestions(_modeKey(mode, artist), _browseQueueLimit);
    final epoch = _recommendationEpoch, session = _session;
    _queueEdited(refill: false);
    if (!restoredMode || hasMore && index + 1 >= queue.length) {
      await replenish();
    }
    if (!_disposed && epoch == _recommendationEpoch && session == _session &&
        index + 1 < queue.length &&
        audio.phase == PlaybackPhase.ended) {
      await _advanceAfterEnd();
    }
  }

  _QueueModeKey _modeKey(QueueMode mode, QueueArtist? artist) =>
      (mode: mode, artist: mode == QueueMode.artist ? artist?.id : null);

  bool get _canWarmQueueModes => !_disposed && _visible && !busy &&
      !loadingRelated && !preparingSelection && canChooseQueueMode &&
      api.preparationPolicy() != PreparationPolicy.dataSaver;

  Future<void> warmQueueModes() async {
    final session = _session;
    if (_warmingSession == session || !_canWarmQueueModes) return;
    _warmingSession = session;
    try {
      // A queue visit can start at most two alternate pages. Fetch them
      // serially so speculative work does not compete with playback.
      for (final mode in [QueueMode.familiar, QueueMode.artist, QueueMode.all]) {
        if (_session != session || !_canWarmQueueModes) break;
        if (mode == _queueMode) continue;
        final artist = mode == QueueMode.artist ? queueArtist : null;
        if (mode == QueueMode.artist && artist == null) continue;
        final key = _modeKey(mode, artist);
        if (_modeSuggestions.containsKey(key) || _modeRequests.containsKey(key) ||
            _warmAttempted[mode] == key) continue;
        _warmAttempted[mode] = key;
        if (mode == QueueMode.artist) {
          _modeSuggestions.removeWhere(
              (saved, _) => saved.mode == mode && saved != key);
        }
        try {
          await _requestModePage(key, artist, _recommendationPage, browsing: true);
        } catch (_) {
          // An explicit tab selection can still retry a failed warm request.
        }
      }
    } finally {
      if (_warmingSession == session) _warmingSession = null;
    }
  }

  Future<void> _requestModePage(
      _QueueModeKey key, QueueArtist? artist, int limit,
      {required bool browsing}) {
    final pending = _modeRequests[key];
    if (pending != null) return pending;
    final session = _session;
    final seed = current!;
    final mode = key.mode;
    final avoid = mode == _queueMode ? List.of(queue) : [
      for (var i = 0; i < queue.length; i++)
        if (i <= index || (!_generatedTracks.contains(queue[i]) &&
            (mode == QueueMode.all || !_collectionTracks.contains(queue[i]))))
          queue[i],
    ];
    final recent = List<String>.unmodifiable(_recentPlayed);
    late final Future<void> request;
    request = _fetchModePage(mode, artist, seed, avoid, recent, limit,
        browsing: browsing).then((page) {
      if (_disposed || session != _session ||
          (mode == QueueMode.artist && queueArtist?.id != key.artist)) return;
      final saved = _modeSuggestions[key];
      _modeSuggestions[key] = (
        tracks: [...?saved?.tracks, ...page.tracks],
        hasMore: page.hasMore,
      );
    }).whenComplete(() {
      if (identical(_modeRequests[key], request)) _modeRequests.remove(key);
    });
    return _modeRequests[key] = request;
  }

  Future<_SuggestionPage> _fetchModePage(QueueMode mode, QueueArtist? artist,
      Map<String, dynamic> seed, List<Map<String, dynamic>> avoid,
      List<String> recent, int limit, {required bool browsing}) async {
    return switch (mode) {
      QueueMode.familiar => api.familiar(
          known: api.knownTracks, seed: seed, limit: limit,
          avoid: [...avoid, for (final id in _queueRemovedIds) {'id': id}],
        ).then((page) => (tracks: page.tracks, hasMore: page.hasMore)),
      QueueMode.artist => _artistPage(artist!, _session, _recommendationEpoch),
      QueueMode.all when browsing => api.browseRelated(
        seed, avoid, limit: limit, discoverySession: _discoverySession,
        recentIds: recent),
      QueueMode.all => api.related(seed, avoid,
        discoverySession: _discoverySession, recentIds: recent),
    };
  }

  bool _appendSavedSuggestions(_QueueModeKey key, int upcomingLimit) {
    final page = _modeSuggestions[key];
    if (page == null) return false;
    final openSlots = math.max(0, upcomingLimit - (queue.length - index - 1));
    final tracks = _unseenSuggestions(page.tracks);
    final added = tracks.take(openSlots).map(Map<String, dynamic>.of).toList();
    final remaining = tracks.skip(added.length).toList();
    queue = [...queue, ...added];
    _generatedTracks.addAll(added);
    final upcoming = Set<Map<String, dynamic>>.identity()
      ..addAll(queue.skip(index + 1));
    _modeTracks
      ..removeWhere((track) => !_generatedTracks.contains(track) ||
          !upcoming.contains(track))
      ..addAll(added);
    hasMore = remaining.isNotEmpty || page.hasMore;
    _modeSuggestions[key] = (tracks: remaining, hasMore: hasMore);
    return true;
  }

  List<Map<String, dynamic>> _unseenSuggestions(
      Iterable<Map<String, dynamic>> candidates) {
    final ids = queue.map(extractTrackId).toSet();
    String? source(Map<String, dynamic> track) {
      final id = extractPlaybackSourceId(track);
      return id == null ? null : '${extractPlaybackProvider(track)}:$id';
    }
    final sources = queue.map(source).whereType<String>().toSet();
    return candidates.where((track) {
      final id = extractTrackId(track);
      final media = source(track);
      return id != null &&
          track['playable'] != false &&
          !_queueRemovedIds.contains(id) &&
          ids.add(id) &&
          (media == null || sources.add(media));
    }).toList();
  }

  bool _adoptQueueArtist(QueueArtist? artist) {
    if (_queueArtist == artist) return false;
    _queueArtist = artist;
    _loadQueueArtist = null;
    _artistQueueTracks = const [];
    _artistCatalogLoaded = false;
    _modeSuggestions.removeWhere(
        (key, _) => key.mode == QueueMode.artist && key.artist != artist?.id);
    return true;
  }

  // Called only after the current track changes, with its native window in
  // place. Replacing suggestions must never restart that window.
  bool _syncPlayingArtist({int? skippedFrom}) {
    if (_queueMode != QueueMode.artist) return false;
    final artist = queueArtist;
    if (!_adoptQueueArtist(artist)) return false;
    _resetSuggestions(hasSupply: artist != null, skippedFrom: skippedFrom);
    _queueRevision++;
    return true;
  }

  void _resetSuggestions({required bool hasSupply, int? skippedFrom}) {
    final window = _activeWindow;
    final currentIndex = index;
    final retainedEnd = window != null
        ? index + window.tracks.length - _windowSegment
        : index + 1;
    _recommendationEpoch++;
    _modeTracks.clear();
    _resetRefillRetry();
    loadingRelated = false;
    relatedError = null;
    hasMore = hasSupply;
    final retained = <Map<String, dynamic>>[];
    final parked = <Map<String, dynamic>>[];
    for (var at = 0; at < queue.length; at++) {
      if (at == currentIndex) index = retained.length;
      final track = queue[at];
      if (at >= retainedEnd && _queueMode != QueueMode.all && _collectionTracks.remove(track)) {
        parked.add(track);
        continue;
      }
      final skipped = skippedFrom != null && at >= skippedFrom && at < currentIndex;
      if ((!skipped && at < retainedEnd) || !_generatedTracks.remove(track)) {
        retained.add(track);
      }
    }
    _parkedCollection.insertAll(0, parked);
    queue = retained;
  }

  Future<({List<Map<String, dynamic>> tracks, bool hasMore})>
      _artistPage(QueueArtist artist, int session, int epoch) async {
    if (_queueArtist != artist) {
      final songs = await CatalogApi(api).artistWorks(artist.id, 'songs');
      return (
        tracks: songs.where((track) => matchesQueueArtist(track, artist)).toList(),
        hasMore: false,
      );
    }
    var tracks = _artistQueueTracks;
    if (!_artistCatalogLoaded) {
      final songs = await (_loadQueueArtist?.call() ??
          CatalogApi(api).artistWorks(artist.id, 'songs'));
      tracks = [
        ...songs.where((track) => matchesQueueArtist(track, artist)),
        ...tracks,
      ];
      if (!_disposed && session == _session && epoch == _recommendationEpoch) {
        _artistQueueTracks = tracks;
        _artistCatalogLoaded = true;
      }
    }
    return (tracks: tracks, hasMore: false);
  }

  Future<void> replenish({bool browsing = false}) {
    if (loadingRelated && _relatedRequest != null) return _relatedRequest!;
    return _relatedRequest = _replenish(browsing: browsing);
  }

  Future<void> retrySuggestions() {
    _resetRefillRetry();
    return replenish(browsing: true);
  }

  void browseQueueTail() {
    if (!hasMore || loadingRelated || preparingSelection ||
        _relatedRetryTimer != null || relatedError != null) {
      return;
    }
    unawaited(replenish(browsing: true));
  }

  void _resetRefillRetry() {
    _relatedRetryTimer?.cancel();
    _relatedRetryTimer = null;
    _relatedRetryTrack = null;
    _relatedFailures = 0;
  }

  void _maybeRefill() {
    if (!hasMore || loadingRelated || !_queueCanRecommend ||
        queue.length - index - 1 > 4 || current == null) return;
    if (_relatedRetryTrack != extractTrackId(current)) _resetRefillRetry();
    if (_relatedFailures >= 2 || _relatedRetryTimer != null) return;
    unawaited(replenish());
  }

  Future<void> _replenish({required bool browsing}) async {
    final upcomingLimit = browsing ? _browseQueueLimit : _recommendationPage;
    if (loadingRelated || current == null || !_queueCanRecommend ||
        queue.length - index - 1 >= upcomingLimit) return;
    if (_discoverySession.isEmpty) {
      _discoverySession =
          '${DateTime.now().microsecondsSinceEpoch}-${_session.toRadixString(36)}';
    }
    final session = _session, epoch = _recommendationEpoch;
    final seedId = extractTrackId(current);
    final mode = _queueMode;
    final artist = _queueArtist;
    final key = _modeKey(mode, artist);
    final limit = math.min(
        _recommendationPage, upcomingLimit - (queue.length - index - 1));
    if (mode == QueueMode.artist && artist == null) return;
    final before = queue.length;
    loadingRelated = true;
    relatedError = null;
    _notify();
    try {
      if (_modeSuggestions[key]?.tracks.isNotEmpty != true) {
        await _requestModePage(key, artist, limit, browsing: browsing);
      }
      if (_disposed || session != _session || epoch != _recommendationEpoch) return;
      if (!_appendSavedSuggestions(key, upcomingLimit)) return;
      if (queue.length == before && hasMore) {
        throw StateError('Suggestions page contained no new playable tracks');
      }
      _queueRevision++;
      _resetRefillRetry();
      _primeNext();
      save();
      // A retry can finish after the last track ended and its original
      // advance handler has already returned.
      if (_wantsPlayback && audio.phase == PlaybackPhase.ended &&
          index + 1 < queue.length) unawaited(_advanceAfterEnd());
    } catch (_) {
      if (!_disposed && session == _session && epoch == _recommendationEpoch &&
          seedId == extractTrackId(current)) {
        _relatedRetryTrack = seedId;
        _relatedFailures++;
        if (_relatedFailures == 1) {
          _relatedRetryTimer = Timer(const Duration(seconds: 3), () {
            _relatedRetryTimer = null;
            if (!_disposed && session == _session && epoch == _recommendationEpoch &&
                seedId == extractTrackId(current)) {
              unawaited(replenish(browsing: browsing));
            }
          });
        } else {
          relatedError = 'Suggestions could not load. Try again.';
        }
      }
    } finally {
      if (!_disposed && session == _session && epoch == _recommendationEpoch) {
        loadingRelated = false;
        _notify();
        if (seedId != extractTrackId(current) && _wantsPlayback) _maybeRefill();
      }
    }
  }

  void _markPlayed(String? id) {
    if (id == null || id.isEmpty) return;
    _recentPlayed.remove(id);
    _recentPlayed.add(id);
    if (_recentPlayed.length > 40) {
      _recentPlayed.removeRange(0, _recentPlayed.length - 40);
    }
  }

  bool _rejectWrongDuration() {
    final track = current;
    final id = _loadedId;
    if (_activeWindow != null || track == null || id == null) return false;
    final catalogue = trackDurationSeconds(track);
    final expected = catalogue > 0 ? catalogue : api.preparedMedia(id)?.duration ?? 0;
    if (!trackDurationDisagrees(expected, audio.duration)) return false;
    audio.record('source-duration-rejected', {
      'expectedDuration': expected, 'sourceDuration': audio.duration,
    });
    _metrics?.fail();
    _operation++;
    _loadedId = null;
    _metadataReady = false;
    _awaitingFirstPlayback = loading = _wantsPlayback = false;
    _knownDuration = expected.toDouble();
    _ready.remove(id);
    _readyUntil.remove(id);
    api.forgetPreparedMedia(id);
    audio.pause();
    error = 'The audio length does not match this recording. Tap Play to retry.';
    save();
    _notify();
    return true;
  }

  void _onEvent(String event) {
    if (preparingSelection) {
      // Incumbent progress still belongs to A. It must not complete B's startup,
      // publish B's history, or auto-next over the user's pending selection.
      if (_metadataReady) _rememberPosition();
      if (const {
        'ended',
        'error',
        'media-network-error',
        'media-source-error',
        'media-aborted',
        'interrupted',
        'source-failure',
        'resume-stalled',
        'playback-stalled-timeout'
      }.contains(event)) _pendingIncumbentEvent = event;
      // Wake the pending selection immediately. Its owner applies the selected
      // queue only after checking operation/account ownership in the catch path.
      if (event == 'ended') audio.cancelStaged();
      if (event == 'timeupdate' || event == 'progress') {
        if (event == 'timeupdate' && position.toInt() != _lastSavedSecond)
          save(positionOnly: true);
        progress.value++;
      } else {
        _notify();
      }
      return;
    }
    if (event == 'source-reloaded') {
      audio.seek(_windowOffset + _restoredPosition);
      return;
    }
    if (event == 'source-reloading') {
      _rememberPosition();
      _metadataReady = false;
      return;
    }
    if (event == 'timeupdate' || event == 'ended') _advanceWindowPosition();
    if (_metadataReady) _rememberPosition();
    if (event == 'source-failure' && _wantsPlayback &&
        audio.sourceFailureCode == 'playback_source_expired' &&
        _loadedId != null && _loadedId == audio.loadedTrackId && audio.sourceMatches) {
      _recoverResume('playback-source-expired');
      return;
    }
    final providerDenied = const {
      'provider_verification',
      'provider_rate_limited',
      'provider_restricted',
      'source_blocked',
      'video_unavailable',
      'format_unavailable'
    }.contains(audio.sourceFailureCode);
    if (const {
          'source-failure',
          'media-source-error',
          'media-network-error',
          'error',
          'media-aborted'
        }.contains(event) &&
        audio.sourceFailureCode != null &&
        (error != null || providerDenied && (loading || _wantsPlayback)) &&
        audio.loadedTrackId == extractTrackId(current) &&
        audio.sourceMatches) {
      _metrics?.fail();
      if (audio.sourceFailureCode == 'playback_source_expired') {
        final id = extractTrackId(current);
        if (id != null) {
          api.forgetPreparedMedia(id);
          _ready.remove(id);
          _readyUntil.remove(id);
        }
      }
      startupInterrupted = false;
      loading = false;
      _wantsPlayback = false;
      _awaitingFirstPlayback = false;
      // A correlated server failure may precede the native Play rejection.
      // Invalidate that pending operation/recovery before it can overwrite the
      // reason or retry a recording the provider already rejected.
      _operation++;
      api.endPlaybackStartup(_startupPriority);
      _startupPriority = null;
      error = switch (audio.sourceFailureCode) {
        'provider_verification' =>
          'YouTube requested verification for this play. You can still play saved audio.',
        'provider_rate_limited' =>
          'YouTube is limiting new plays. Saved songs are still available.',
        'provider_restricted' =>
          'YouTube restricted access to this recording.',
        'source_blocked' =>
          'The music provider is blocking this track. Try again later.',
        'video_unavailable' => 'This recording is unavailable.',
        'format_unavailable' =>
          'No supported audio is available for this recording.',
        'preparation_busy' => 'Audio preparation is busy. Tap Play to retry.',
        'preparation_timeout' =>
          'Audio preparation timed out. Tap Play to retry.',
        'playback_duration_mismatch' =>
          'The audio length does not match this recording. Tap Play to retry.',
        _ => 'This audio source could not be loaded. Tap Play to retry.',
      };
      audio.pause();
      save();
      _notify();
      return;
    }
    if (_loadedId == null && event != 'pause') return;
    if (event != 'pause' &&
        (_loadedId != audio.loadedTrackId ||
            _loadedId != extractTrackId(current) ||
            !audio.sourceMatches)) return;
    final bufferEvent = event == 'waiting' || event == 'stalled';
    _metrics?.observe(event, _mediaPosition,
        readyState: bufferEvent ? audio.mediaReadyState : null,
        bufferedAhead: bufferEvent ? audio.bufferedAheadSeconds : null,
        playing: audio.phase == PlaybackPhase.playing,
        paused: audio.paused, wantsPlayback: _wantsPlayback);
    if (const {
          'stalled',
          'media-source-error',
          'media-network-error',
          'error',
          'startup-stalled',
          'hidden-startup-no-buffer',
        }.contains(event) &&
        _retryLockedRelay(event)) return;
    if (const {'media-source-error', 'media-network-error', 'error',
      'startup-stalled', 'hidden-startup-no-buffer'}.contains(event) &&
        _handleFailedAutomaticStart(event)) return;
    if ((event == 'session-active' || event == 'canplay') &&
        _wantsPlayback &&
        startupInterrupted &&
        !loading &&
        !_nativeResumeAttempted &&
        !audio.needsNewSource) {
      _nativeResumeAttempted = true;
      audio.record('native-interruption-resume', {'kind': event});
      unawaited(play(automatic: true));
      return;
    }
    if (event == 'resume-stalled' ||
        event == 'recovery-seek-stalled' ||
        event == 'playback-stalled-timeout' ||
        event == 'media-network-error' && _wantsPlayback ||
        event == 'media-source-error' && _wantsPlayback ||
        event == 'error' &&
            _resuming &&
            _wantsPlayback &&
            !audio.needsNewSource) {
      _recoverResume(event);
      return;
    }
    if (event == 'startup-stalled') {
      _metrics?.fail();
      _resumeFailed('startup-stalled');
      _operation++;
      _ready.remove(_loadedId);
      _loadedId = null;
      _wantsPlayback = false;
      loading = false;
      startupInterrupted = true;
      audio.pause();
      error = 'This track has not started. Tap Play to retry.';
      save();
      _notify();
      return;
    }
    if (event == 'pause' &&
        audio.paused &&
        audio.phase == PlaybackPhase.paused &&
        !startupInterrupted) {
      _wantsPlayback = false;
    }
    if (audio.phase == PlaybackPhase.playing) {
      _failedResource = false;
      if (_resumeWatch != null) {
        _lastResumeMs = _resumeWatch!.elapsedMilliseconds;
        audio.record('resume-progress', {
          'resumeMs': _lastResumeMs,
          'fullyBuffered': audio.fullyBuffered,
        });
        _resumeWatch = null;
      }
      if (_startupWatch != null) {
        _lastStartupMs = _startupWatch!.elapsedMilliseconds;
        _lastNextGapMs = _transitionWatch?.elapsedMilliseconds;
        audio.record('playback-startup', {
          'startupMs': _lastStartupMs,
          if (_transitionWatch != null) 'nextGapMs': _lastNextGapMs,
          if (_transitionWallStart != null)
            'nextGapWallMs': api.clock().difference(_transitionWallStart!).inMilliseconds,
          'prepared': _usedPreparation,
        });
        _startupWatch = _transitionWatch = null;
        _transitionWallStart = null;
        // Learn a completed cached resource without putting HTTP before Play.
        // The existing preparation owner coalesces and scopes this lookup.
        if (audio.position > .02 &&
            current != null &&
            ((!demandDriven && !_usedPreparation) ||
                api.needsRepresentationRefresh(extractTrackId(current)!))) {
          final operation = _operation;
          unawaited(_prepare(current!).then<void>((_) {
            if (!_disposed && operation == _operation) _rejectWrongDuration();
          }, onError: (Object _, StackTrace __) {}));
        }
      }
      _awaitingFirstPlayback = false;
      _lockedRelay = null;
      _automaticStartOperation = null;
      _automaticSkips = 0;
      _hiddenDuringStartup = false;
      _resuming = false;
      _nativeResumeAttempted = false;
      startupInterrupted = false;
      error = null;
      loading = false;
      _primeNext();
      _warmLyrics();
    }
    if (event == 'interrupted') {
      startupInterrupted = true;
      loading = false;
      error = 'Audio was interrupted. Tap Play to resume.';
      audio.record('playback-interrupted');
    }
    if (event == 'ended') {
      unawaited(_advanceAfterEnd());
    }
    if ((event == 'loadedmetadata' || event == 'durationchange') &&
        _loadedId != null) {
      if (_rejectWrongDuration()) return;
      if (event == 'loadedmetadata') _metadataReady = true;
      if (_windowLength > 0) {
        _knownDuration = _windowLength;
        if (event == 'loadedmetadata')
          audio.record('source-duration', {
            'catalogueDuration': trackDurationSeconds(current!).toDouble(),
            'sourceDuration': _windowLength,
            'durationDeltaSeconds':
                _windowLength - trackDurationSeconds(current!),
          });
      }
      if (event == 'loadedmetadata' &&
          _restoredPosition > 0 &&
          (_mediaPosition - _restoredPosition).abs() > .05)
        audio.seek(_windowOffset + _restoredPosition);
    }
    if (event == 'media-aborted') {
      if (_metadataReady && _mediaPosition > 0)
        _restoredPosition = _mediaPosition;
      _metadataReady = false;
      startupInterrupted = true;
      error =
          'Playback was interrupted while starting. Tap Play to resume this track.';
      loading = false;
      audio.pause();
      if (current != null) audio.syncMetadata(current!);
      save();
    } else if (event == 'error') {
      _metrics?.fail();
      _resumeFailed('media-error');
      if (_metadataReady && _mediaPosition > 0)
        _restoredPosition = _mediaPosition;
      _metadataReady = false;
      _ready.remove(_loadedId);
      _loadedId = null;
      startupInterrupted = false;
      _wantsPlayback = false;
      error = 'The audio stream failed. Tap Play to retry.';
      loading = false;
      audio.pause();
      if (current != null) audio.syncMetadata(current!);
      save();
    }
    if (event == 'timeupdate' && position.toInt() != _lastSavedSecond) {
      if (_wantsPlayback && playing) _maybeRefill();
      _primeNext();
    }
    if (event == 'pause' ||
        event == 'ended' ||
        (event == 'timeupdate' && position.toInt() != _lastSavedSecond))
      save(positionOnly: event == 'timeupdate');
    if (event == 'timeupdate' || event == 'progress') {
      progress.value++;
    } else {
      _notify();
    }
  }

  bool _nativeResumeAttempted = false;

  void save({bool positionOnly = false}) {
    if (queue.isEmpty) return;
    try {
      if (positionOnly &&
          _checkpointStamp.isNotEmpty &&
          store is CheckpointSessionStore &&
          (store as CheckpointSessionStore).writeCheckpoint(jsonEncode({
            'stamp': _checkpointStamp,
            'current': extractTrackId(current),
            'index': index,
            'position': position,
            'duration': duration,
          }))) {
        _restoredPosition = position;
        _knownDuration = duration;
        _lastSavedSecond = position.toInt();
        return;
      }
      final stamp =
          '${DateTime.now().microsecondsSinceEpoch}:${++_checkpointRevision}';
      store.write(jsonEncode({
        'checkpointStamp': stamp,
        'preparedMedia': api.savedPreparedMedia(),
        'version': 1,
        'queue': queue,
        'current': extractTrackId(current),
        'currentIndex': index,
        'removedIds': _queueRemovedIds.toList(),
        'title': title,
        'position': position,
        'duration': duration,
        'hasMore': hasMore,
        'canRecommend': _queueCanRecommend,
        'queueMode': _queueMode.name,
        if (_queueArtist case final artist?)
          'queueArtist': {
            'id': artist.id, 'providerId': artist.providerId, 'name': artist.name,
          },
        'generatedPositions': [
          for (var at = index + 1; at < queue.length; at++)
            if (_generatedTracks.contains(queue[at])) at,
        ],
        'collectionPositions': [
          for (var at = index + 1; at < queue.length; at++)
            if (_collectionTracks.contains(queue[at])) at,
        ],
        if (_parkedCollection.isNotEmpty) 'parkedCollection': _parkedCollection,
        'discoverySession': _discoverySession,
        'recentPlayed': _recentPlayed,
      }));
      _checkpointStamp = stamp;
      _restoredPosition = position;
      _knownDuration = duration;
      _lastSavedSecond = position.toInt();
    } catch (_) {
      storageError =
          'Browser storage is unavailable; this queue cannot survive a reload.';
    }
  }

  @override
  void dispose() {
    _metrics?.end();
    _clearNextBuffer();
    _cancelSelection();
    api.endPlaybackStartup(_startupPriority, resume: false);
    _startupPriority = null;
    final cancelled = _cancelQueueCache();
    _cancelWindowPreparation();
    save();
    _disposed = true;
    _relatedRetryTimer?.cancel();
    _prepareRetryTimer?.cancel();
    _queueCachePoll?.cancel();
    _operation++;
    _session++;
    _subscription.cancel();
    progress.dispose();
    audio.dispose();
    unawaited(cancelled.whenComplete(api.client.close));
    super.dispose();
  }
}
