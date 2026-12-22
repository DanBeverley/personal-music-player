import 'dart:async';
import 'dart:convert';
import 'package:archive/archive.dart' show GZipEncoder, GZipDecoder;
import 'package:flutter/foundation.dart' show listEquals;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show ScrollCacheExtent, ScrollDirection;
import '../logic/track_metadata.dart';
import 'catalog_api.dart';
import 'catalog_detail.dart';
import 'artwork_image.dart';
import 'home_widgets.dart';
import 'home_signals.dart';
import 'guest_home_state.dart';
import 'design_system.dart';
import 'music_api.dart';
import 'web_player.dart';
import 'playback_port.dart';
import 'search_history.dart';
import 'browse_widgets.dart';

typedef CatalogShortcut = ({
  String kind,
  Map<String, dynamic> item,
  int revision,
  VoidCallback? onBack,
});

typedef _Destination = ({String kind, String id, String title});
typedef _DetailEntry = ({
  _Destination destination,
  Map<String, dynamic>? seed,
  Rect? origin,
  VoidCallback? onBack,
});

class CatalogScreen extends StatefulWidget {
  final MusicApi api;
  final WebPlayer player;
  final bool home, active;
  final bool homeSignalsReady, likesReady;
  final int homeSignalRevision;
  final int foregroundRevision;
  final int recommendationRevision;
  final bool foreground;
  final bool motionActive;
  final FocusNode? searchFocus;
  final int searchFocusRevision;
  final List<Map<String, dynamic>> likedTracks;
  final Future<void> Function(Map<String, dynamic>) onLike;
  final Future<void> Function(Map<String, dynamic>)? onAddToPlaylist;
  final Future<void> Function(Map<String, dynamic>)? onDownload;
  final void Function(Map<String, dynamic>, bool)? onExcludeRecommendation;
  final Map<String, dynamic> Function()? homeSignals;
  final Iterable<Map<String, dynamic>> Function()? listeningHistory;
  final VoidCallback? onHomePainted;
  final ValueChanged<Map<String, dynamic>>? onHomeHypotheses;
  final SessionStore? historyStore;
  final SessionStore? homeStore;
  final Future<List<Map<String, dynamic>>> Function()? recentQueries;
  final CatalogShortcut? shortcut;
  final List<Map<String, dynamic>> followedArtists;
  final ValueChanged<Map<String, dynamic>>? onFollowArtist;
  final List<Map<String, dynamic>> savedAlbums;
  final ValueChanged<Map<String, dynamic>>? onSaveAlbum;
  final CatalogApi? catalogApi;
  const CatalogScreen(
      {super.key,
      required this.api,
      required this.player,
      required this.home,
      required this.active,
      required this.onLike,
      this.onAddToPlaylist,
      this.onDownload,
      this.onExcludeRecommendation,
      this.recommendationRevision = 0,
      this.homeSignals,
      this.listeningHistory,
      this.historyStore,
      this.homeStore,
      this.recentQueries,
      this.onHomePainted,
      this.onHomeHypotheses,
      this.homeSignalsReady = true,
      this.likesReady = true,
      this.homeSignalRevision = 0,
      this.foregroundRevision = 0,
      this.foreground = true,
      this.motionActive = true,
      this.searchFocus,
      this.searchFocusRevision = 0,
      this.shortcut,
      this.followedArtists = const [],
      this.onFollowArtist,
      this.savedAlbums = const [],
      this.onSaveAlbum,
      this.catalogApi,
      this.likedTracks = const []});
  @override
  State<CatalogScreen> createState() => _CatalogScreenState();
}

class _CatalogScreenState extends State<CatalogScreen> {
  late final catalog = widget.catalogApi ?? CatalogApi(widget.api);
  ({String id, Future<Map<String, dynamic>> details})? _spotlightArtist;
  final _relatedReleaseLookups = <String, Future<Map<String, dynamic>>>{};
  late final history =
      SearchHistory(widget.api.userScopeId, store: widget.historyStore);
  final query = TextEditingController();
  final _inputFocus = FocusNode(debugLabel: 'Catalog search');
  final _catalogScroll = ScrollController();
  // Never let nested rails read the vertical list's saved pixel offset.
  final _shelfStorage = PageStorageBucket();
  FocusNode get _activeInputFocus => widget.searchFocus ?? _inputFocus;
  Map<String, dynamic> data = {}, pagination = {};
  final List<({String type, Map<String, dynamic> item})> extras = [];
  final Set<String> seen = {};
  final Map<String, List<Map<String, dynamic>>> pagedItems = {};
  final Map<String, Map<String, dynamic>> pagedCursors = {};
  int pollAttempts = 0;
  bool enrichmentStopped = false;
  bool busy = false, submitted = false, automatic = true;
  String? error;
  String submittedQuery = '', filter = 'all';
  String displayedQuery = '';
  int generation = 0;
  int _seenRecommendationRevision = 0;
  int revision = 0;
  Timer? poll, homePoll, homeRetry;
  int homeFailures = 0;
  DateTime? homeWaitStartedAt;
  Timer? homePrepare;
  Timer? searchDebounce;
  Completer<void>? searchCancel, suggestionCancel;
  Stopwatch? searchWatch;
  int suggestionVersion = 0;
  bool historyLoading = false;
  DateTime? historyLoadedAt;
  List<Map<String, dynamic>> suggestions = [];
  final String launchToken = 'web:${DateTime.now().microsecondsSinceEpoch}';
  String? _selectedTrackId;
  String lastPreparedSignals = '';
  DateTime? lastPreparedAt;
  bool prepareInFlight = false, prepareAgain = false, launchedHome = false;
  bool homeStatusInFlight = false, homeAwaitingPreparation = false;
  bool homePaintReported = false;
  DateTime? _homeSavedAt;
  bool _snapshotScheduled = false;
  List<VoidCallback>? _openingUpdates;
  List<Map<String, dynamic>> _savedLikes = const [];
  List<Map<String, dynamic>> get _homeLikes =>
      widget.home && (_openingUpdates != null || (!widget.likesReady && widget.likedTracks.isEmpty))
          ? _savedLikes
          : widget.likedTracks;
  List<Map<String, dynamic>> _publicCollections = const [];
  bool _publicCollectionsPending = false;
  Timer? _publicCollectionsPoll;
  List<Map<String, dynamic>> _quickPlay = const [];
  int _quickPlayPage = 0;
  bool _showingQuickPreview = false;
  Set<String> _eligibleKnown = const {};
  Set<String> _checkedOlderPlays = const {};
  DateTime? _familiarRequestedAt;
  Timer? _familiarRetry;
  bool _familiarPending = false;
  int _familiarRequest = 0, _lastKnownCount = 0;
  List<Map<String, dynamic>> _communityPicks = const [];
  DateTime? _communityReadAt;
  Timer? _communityRefresh;
  String _communityArtists = '';
  bool _communityLoaded = false;
  bool _communityWarming = false;
  bool _communityUnavailable = false;
  int? _communityVisibleEdition;
  int _communityOpen = 0, _communityRequest = 0;
  static const _homeStoreLimit = 1024 * 1024;
  static const _homeRowOrder = {
    'featured_new_albums': 0,
    'todays_pick': 1,
    'trending': 2,
    'jump_back_in': 4,
    'guest_chart': 5,
    'rediscover': 5,
    'because_you_played': 6,
    'tiktok_trending': 7,
    'made_for_you': 8,
    'quiet_picks': 9,
    'adaptive_discovery_1': 9,
    'adaptive_discovery_2': 10,
    'adaptive_discovery_3': 11,
    'recommended_artists': 13,
    'recommended_albums': 14,
  };
  DateTime? lastHomeRevalidatedAt;
  DateTime? _homeFullResponseAt;
  String homeLane = 'all';
  Map<String, dynamic>? _homeShelf;
  String _homeShelfSession = '';
  bool _homeShelfLoading = false;
  String? _homeShelfError;
  bool get homeActive => widget.active && widget.foreground;
  final _detailEntries = <_DetailEntry>[];
  _Destination? get detail => _detailEntries.lastOrNull?.destination;
  static const surfaces = {
    'tracks': 'tracks',
    'results': 'tracks',
    'artists': 'artists',
    'albums': 'albums',
    'artist_tracks': 'tracks',
    'similar_tracks': 'tracks',
    'artist_albums': 'albums',
    'related_albums': 'albums',
    'similar_artists': 'artists'
  };
  static const labels = {
    'tracks': 'Songs',
    'artists': 'Artists',
    'albums': 'Albums'
  };

  @override
  void initState() {
    super.initState();
    if (!widget.home) _catalogScroll.addListener(_continueSearchOnScroll);
    _selectedTrackId = extractTrackId(widget.player.current);
    widget.player.addListener(_playbackSelectionChanged);
    // Persisted Home can arrive independently of cloud library hydration.
    // Updated signals prepare successors without replacing the active feed.
    if (widget.home) {
      _restoreHome();
      if (homeActive) unawaited(_openHome());
    }
    if (!widget.home && widget.active) unawaited(_loadHistory());
    if (!widget.home && widget.active) _focusSearchInput();
  }

  Future<void> _openHome() async {
    // Keep restored rows stable while the initial reads finish together.
    final scope = widget.api.homeRequestScopeId;
    final batch = _openingUpdates = <VoidCallback>[];
    // Each request has its own network timeout. A separate UI timeout used
    // to split this batch and commit every late shelf independently.
    await Future.wait([
      load(),
      _loadPublicCollections(),
      _loadHomeFamiliar(),
      _loadCommunityPicks(),
    ]);
    if (!mounted || scope != widget.api.homeRequestScopeId || !identical(batch, _openingUpdates)) return;
    final updates = _openingUpdates;
    _openingUpdates = null;
    if (updates == null) return;
    setState(() {
      for (final update in updates) {
        update();
      }
    });
    _scheduleSnapshot();
  }

  void _updateShelf(VoidCallback update) {
    if (_openingUpdates case final updates?) {
      updates.add(update);
    } else {
      setState(update);
      _scheduleSnapshot();
    }
  }

  Future<void> _loadPublicCollections() async {
    if (!widget.home || !homeActive || _publicCollectionsPending) return;
    _publicCollectionsPoll?.cancel();
    _publicCollectionsPending = true;
    var delay = const Duration(seconds: 45);
    try {
      final result = await catalog.homePublicCollections(background: _homeSavedAt != null);
      if (!mounted) return;
      if (result['country'] == 'ALL') {
        final cards = {for (final card in maps(result['cards'])) card['id']: card};
        _updateShelf(() {
          _publicCollections = [
            for (final current in _publicCollections)
              if (cards.remove(current['id']) case final updated?) updated,
            ...cards.values,
          ];
        });
        delay = result['refreshing'] == true
            ? const Duration(seconds: 12)
            : const Duration(minutes: 10);
      }
    } catch (_) {
      // Keep already displayed editions during a transient read failure.
    } finally {
      _publicCollectionsPending = false;
      if (mounted && homeActive) {
        _publicCollectionsPoll = Timer(delay, () => unawaited(_loadPublicCollections()));
      }
    }
  }

  bool _completeHome(Map<String, dynamic> feed, List<Map<String, dynamic>> quick,
      List<Map<String, dynamic>> charts, bool preview) {
    if (preview || charts.isEmpty || feed['feed_action'] == 'served_public' ||
        feed['feed_action'] == 'preparing_initial') return false;
    final shelves = _visibleHomeRows(feed)
        .where((row) => maps(row['items']).isNotEmpty)
        .map((row) => row['kind']).toSet();
    if (shelves.length < 2) return false;
    final hasHistory = maps(feed['rows']).any((row) =>
        (row['kind'] == 'last_played' || row['kind'] == 'frequently_listened') &&
        maps(row['items']).isNotEmpty);
    return quick.isNotEmpty || (!hasHistory && widget.api.knownTracks.isEmpty);
  }

  void _restoreHome() {
    try {
      final stored = widget.homeStore?.read();
      if (stored == null) return;
      final raw = stored.startsWith('gzip:')
          ? utf8.decode(GZipDecoder().decodeBytes(base64Decode(stored.substring(5))))
          : stored;
      final entry = jsonDecode(raw) as Map<String, dynamic>;
      if (entry['schema'] != 2 || entry['scope'] != widget.api.homeRequestScopeId) {
        return;
      }
      final savedAt = DateTime.fromMillisecondsSinceEpoch(entry['savedAt'] as int);
      final age = widget.api.clock().difference(savedAt);
      final feed = entry['feed'] as Map<String, dynamic>;
      if (age.isNegative ||
          age > const Duration(hours: 24) ||
          !_hasHomeRows(feed)) return;
      final eligible = (entry['eligible'] as List).cast<String>().toSet();
      final quick = maps(entry['quick']);
      final likes = maps(entry['likes']);
      final cards = maps(entry['collections']);
      if (!_completeHome(feed, quick, cards, entry['preview'] == true)) return;
      final community = maps(entry['community']);
      final edition = entry['communityEdition'] as int?;
      data = feed;
      submitted = true;
      _homeSavedAt = savedAt;
      _savedLikes = likes;
      _quickPlay = quick;
      _showingQuickPreview = entry['preview'] == true;
      _eligibleKnown = eligible;
      _publicCollections = cards;
      _communityPicks = community;
      _communityVisibleEdition = edition;
    } catch (_) {
      // Invalid or unavailable browser storage is a cache miss.
    }
  }

  List<Map<String, dynamic>> _visibleHomeRows(Map<String, dynamic> feed) =>
      maps(feed['rows'])
          .where((row) => _homeRowOrder.containsKey(row['kind']))
          .map((row) => row['kind'] == 'recommended_artists'
              ? {...row, 'items': maps(row['items']).where((item) =>
                  item['home_artist_relevance_verified'] == true &&
                  '${item['thumbnail'] ?? ''}'.startsWith('/artist_artwork/')).toList()}
              : row)
          .toList();

  bool _hasHomeRows(Map<String, dynamic> feed) =>
      _visibleHomeRows(feed).any((row) => maps(row['items']).isNotEmpty);

  bool get _publicStarter => data['feed_action'] == 'served_public';
  bool get _needsHomeWait => _publicStarter || !_hasHomeRows(data);

  List<Map<String, dynamic>> _orderedHomeRows(
    Map<String, dynamic> feed, {
    List<Map<String, dynamic>> frequent = const [],
    List<Map<String, dynamic>> recent = const [],
  }) {
    final rows = _visibleHomeRows(feed);
    final history = maps(feed['rows']);
    final live = _openingUpdates == null && widget.homeSignals?.call()['listening_history_available'] == true;
    final recentTracks = live || (_openingUpdates == null && !_hasHomeRows(feed) && recent.isNotEmpty) ? recent : maps(history
        .where((row) => row['kind'] == 'last_played').firstOrNull?['items']);
    final frequentTracks = live ? frequent : maps(history
        .where((row) => row['kind'] == 'frequently_listened').firstOrNull?['items']);
    final guest = widget.api.userScopeId == 'guest';
    final tracks = guest ? GuestHomeState.jumpBackIn(recentTracks, frequentTracks)
        : recentRecordings(recentTracks);
    if (tracks.isNotEmpty) {
      rows.add({'id': 'jump_back_in', 'kind': 'jump_back_in',
        'title': guest ? 'Jump back in' : 'Recently played', 'items': tracks, 'item_type': 'track'});
    }
    final occupied = tracks.map(GuestHomeState.recordingIdentity).toSet();
    final rediscovered = _rediscoverCandidates(occupied).where((track) =>
        _eligibleKnown.contains(extractTrackId(track))).take(48).toList();
    if (rediscovered.length >= 3) {
      rows.add({'id': 'rediscover', 'kind': 'rediscover',
        'title': 'Rediscover', 'items': rediscovered, 'item_type': 'track'});
    }
    return rows
        ..sort((a, b) =>
            (_homeRowOrder[a['kind']] ?? 12)
                .compareTo(_homeRowOrder[b['kind']] ?? 12));
  }

  List<Map<String, dynamic>> _rediscoverCandidates([Set<String>? recentIds]) {
    final occupied = recentIds ?? _recentRecordingIds();
    return rediscoverTracks(
      history: widget.listeningHistory?.call() ?? const [],
      likes: _homeLikes,
      now: widget.api.clock(),
    ).where((track) => !occupied.contains(GuestHomeState.recordingIdentity(track))).toList();
  }

  Set<String> _recentRecordingIds() {
    final signals = widget.homeSignals?.call() ?? const {};
    return recentRecordings(maps(
        signals['last_played_tracks'] ?? signals['recent_track_snapshots']))
        .map(GuestHomeState.recordingIdentity).toSet();
  }

  Future<void> _loadHomeFamiliar({
    bool invalidate = false,
    bool retry = false,
  }) async {
    if (!widget.home || !homeActive) return;
    if (_familiarPending && !invalidate) return;
    final known = widget.api.knownTracks;
    if (known.isEmpty && widget.api.userScopeId == 'guest') return;
    final now = widget.api.clock();
    // History and likes finish independently on the first entry. A broader
    // history can fill a shelf that the initial, smaller request could not.
    final old = _rediscoverCandidates().take(48).toList();
    final requestedOlder = old.map(extractTrackId).whereType<String>().toSet();
    final canFillEmptyShelf = ((_quickPlay.isEmpty || _showingQuickPreview) &&
        known.length > _lastKnownCount) || !_checkedOlderPlays.containsAll(requestedOlder);
    if (_familiarRequestedAt case final previous?
        when !invalidate && !retry && !canFillEmptyShelf) {
      if (now.difference(previous) < const Duration(minutes: 10)) return;
    }
    _familiarRetry?.cancel();
    _familiarPending = true;
    _familiarRequestedAt = now;
    _lastKnownCount = known.length;
    final request = ++_familiarRequest;
    final scope = widget.api.userScopeId;
    bool current() =>
        mounted && request == _familiarRequest && scope == widget.api.userScopeId;
    if (invalidate && _homeSavedAt == null) {
      _quickPlay = const [];
      _showingQuickPreview = false;
      _eligibleKnown = const {};
    }
    // Reserve space for older favourites even when the recent list is full.
    final ids = <String?>{};
    final evidence = [
      ...known.take(36), ...old.take(12), ...known.skip(36),
    ].where((track) => ids.add(extractTrackId(track))).take(48).toList();
    if (!retry && _quickPlay.isEmpty && widget.homeStore == null && !_hasHomeRows(data)) {
      unawaited(widget.api.familiar(known: evidence, limit: 8, quickPreview: true)
          .then<void>((preview) {
        if (!current() || !homeActive || _quickPlay.isNotEmpty ||
            preview.tracks.isEmpty) return;
        // A non-persistent first visit may have no other playable content.
        if (!_hasHomeRows(data)) {
          setState(() {
            _quickPlay = preview.tracks;
            _showingQuickPreview = true;
          });
        }
        _scheduleSnapshot();
      }, onError: (Object _, StackTrace __) {}));
    }
    try {
      final result = await widget.api.familiar(known: evidence, rediscover: old, limit: 64);
      if (!current()) return;
      _updateShelf(() {
        if (!current()) return;
        _checkedOlderPlays = requestedOlder;
        _eligibleKnown = result.eligibleKnown;
        if (result.tracks.isNotEmpty) {
          _quickPlay = result.tracks;
          _showingQuickPreview = false;
        }
      });
      if (!retry && result.supplyPending && result.tracks.length < 64) {
        _familiarRetry = Timer(const Duration(seconds: 30), () {
          if (current()) unawaited(_loadHomeFamiliar(retry: true));
        });
      }
    } catch (_) {
      // These shelves are optional utility views of the signed-in library.
      // A failed request must not interrupt the backend-owned Home snapshot.
      if (!retry && current() && (_quickPlay.isEmpty || _showingQuickPreview)) {
        _familiarRetry = Timer(const Duration(seconds: 2), () {
          if (current()) unawaited(_loadHomeFamiliar(retry: true));
        });
      }
    } finally {
      if (current()) {
        _familiarPending = false;
        if (((_quickPlay.isEmpty || _showingQuickPreview) &&
            widget.api.knownTracks.length > _lastKnownCount) ||
            !requestedOlder.containsAll(_rediscoverCandidates()
                .take(48).map(extractTrackId).whereType<String>())) {
          unawaited(_loadHomeFamiliar());
        }
      }
    }
  }

  Future<void> _loadCommunityPicks({bool retry = false, int followUp = 0}) async {
    if (!widget.home || !homeActive || !widget.homeSignalsReady ||
        widget.api.userScopeId == 'guest') return;
    final seen = <String>{};
    final artists = <String>[];
    bool addArtist(String artist) {
      final name = artist.trim();
      if (name.isEmpty || name.toLowerCase() == 'unknown artist' ||
          !seen.add(name.toLowerCase())) return false;
      artists.add(name);
      return true;
    }
    void addTracks(Iterable<Map<String, dynamic>> tracks, int maxAdded) {
      var remaining = maxAdded;
      for (final track in tracks) {
        if (addArtist(extractTrackArtists(track).firstOrNull ?? '') &&
            --remaining == 0) break;
      }
    }
    final recent = (widget.listeningHistory?.call() ?? const <Map<String, dynamic>>[])
        .where((item) => item['last_played_at'] is num).toList()
      ..sort((a, b) => (b['last_played_at'] as num).compareTo(a['last_played_at'] as num));
    final known = widget.api.knownTracks;
    addTracks(widget.likedTracks, 2);
    addTracks(known.where((item) => ((item['play_count'] as num?) ?? 0) >= 2), 2);
    addTracks(recent, 2);
    if (artists.length < 6) addTracks(known, 6 - artists.length);
    if (artists.isEmpty) return;
    final related = maps(maps(data['rows']).where((row) =>
        row['kind'] == 'recommended_artists').firstOrNull?['items']);
    final personalCount = artists.length;
    for (final item in related) {
      addArtist((item['name'] ?? item['title'] ?? '').toString());
      if (artists.length >= personalCount + 2) break;
    }
    final edition = _homeVersion(data);
    final anchorKey = '$edition\n${artists.join('\n')}';
    final now = widget.api.clock();
    if (_communityReadAt case final previous?
        when !retry && followUp == 0 &&
            _communityArtists == anchorKey &&
            now.difference(previous) < const Duration(minutes: 5)) return;
    _communityRefresh?.cancel();
    _communityReadAt = now;
    _communityArtists = anchorKey;
    final request = ++_communityRequest;
    final scope = widget.api.userScopeId;
    bool current() => mounted && request == _communityRequest &&
        scope == widget.api.userScopeId;
    if (retry) setState(() {
      _communityWarming = true;
      _communityUnavailable = false;
    });
    try {
      final result = await catalog.communityPlaylists(artists, homeVersion: edition);
      if (!current()) return;
      final warming = result['warming'] == true;
      final picks = maps(result['playlists']);
      _updateShelf(() {
        if (!current()) return;
        if (picks.isNotEmpty) {
          // Add new cards as their searches finish without moving visible cards.
          final byId = {for (final item in picks) item['id']: item};
          _communityPicks = _communityVisibleEdition == edition ? [
            for (final item in _communityPicks)
              if (byId.remove(item['id']) case final replacement?) replacement,
            ...byId.values,
          ] : picks;
          _communityVisibleEdition = edition;
        } else if (!warming && result['status'] == 'empty') {
          _communityPicks = const [];
        }
        _communityLoaded = true;
        _communityWarming = warming && followUp < 3;
        _communityUnavailable = result['status'] == 'unavailable' ||
            warming && followUp == 3 && _communityPicks.isEmpty;
      });
      if (warming && followUp < 3) {
        _communityRefresh = Timer(Duration(seconds: followUp == 0 ? 3 : 7), () {
          if (!current()) return;
          if (homeActive) {
            unawaited(_loadCommunityPicks(followUp: followUp + 1));
          } else {
            _communityReadAt = null;
          }
        });
      }
    } catch (_) {
      if (current()) setState(() {
        _communityWarming = false;
        _communityUnavailable = true;
      });
    }
  }

  void _openCommunityPlaylist(Map<String, dynamic> item) {
    _communityDetailLoading = false;
    _communityDetailOffset = 0;
    _communityDetailError = null;
    _openHomeCollection('community', item, const []);
    unawaited(_loadCommunityDetail());
  }

  bool _communityDetailLoading = false;
  int? _communityDetailOffset;
  String? _communityDetailError;

  Future<void> _loadCommunityDetail() async {
    final selected = detail;
    final offset = _communityDetailOffset;
    if (_communityDetailLoading || selected == null || offset == null) return;
    final id = '${_collectionDetailItem['id']}';
    final attempt = ++_communityOpen;
    final scope = widget.api.userScopeId;
    bool current() => mounted && attempt == _communityOpen &&
        scope == widget.api.userScopeId && detail == selected;
    setState(() {
      _communityDetailLoading = true;
      _communityDetailError = null;
    });
    try {
      final result = await catalog.communityPlaylist(id, offset: offset);
      if (!current()) return;
      final playlist = result['playlist'];
      final tracks = MusicApi.tracks(result['tracks']);
      if (result['status'] == 'not_public') {
        setState(() {
          _communityPicks = _communityPicks.where((item) => item['id'] != id).toList();
          _collectionDetailTracks = const [];
          _communityDetailOffset = null;
          _communityDetailError = 'This playlist is no longer public.';
        });
        _scheduleSnapshot();
        return;
      }
      if (result['status'] != 'success' || playlist is! Map || playlist['id'] != id) {
        setState(() => _communityDetailError = 'Could not load this playlist. Try again.');
        return;
      }
      final seen = _collectionDetailTracks.map(extractTrackId).toSet();
      setState(() {
        _collectionDetailItem = {..._collectionDetailItem, ...Map<String, dynamic>.from(playlist)};
        _collectionDetailTracks = [
          ..._collectionDetailTracks,
          ...tracks.where((track) => seen.add(extractTrackId(track))),
        ];
        final next = result['next_offset'];
        _communityDetailOffset = next is int && next > offset ? next : null;
        if (_communityDetailOffset == null && _collectionDetailTracks.isEmpty) {
          _communityDetailError = 'This public playlist has no available tracks.';
        }
      });
    } catch (_) {
      if (current()) {
        setState(() => _communityDetailError = 'Could not load this playlist. Try again.');
      }
    } finally {
      if (current()) setState(() => _communityDetailLoading = false);
    }
  }

  Widget _communityShelf() => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const SectionHeading(title: 'Community playlists'),
      if (_communityPicks.isNotEmpty) SizedBox(
        height: 226 + 48 * (MediaQuery.textScalerOf(context).scale(16) / 16 - 1)
            .clamp(0, 4).toDouble(),
        child: ListView.builder(
          key: const PageStorageKey('community-playlists'),
          scrollDirection: Axis.horizontal,
          itemCount: _communityPicks.length,
          itemBuilder: (context, index) {
            final item = _communityPicks[index];
            return HomeCollectionCard(
              api: widget.api, item: item, kind: 'community', width: 160,
              title: '${item['title']}', subtitle: '${item['author'] ?? ''}', onPlay: null,
              onOpen: () => _openCommunityPlaylist(item),
            );
          },
        ),
      ),
      if (_communityUnavailable || _communityLoaded && _communityPicks.isEmpty)
        Row(children: [
          Expanded(child: Text(
            _communityWarming ? 'Finding public playlists…'
                : _communityUnavailable ? 'Could not load public playlists.'
                : 'No public playlists match your listening yet.',
            style: const TextStyle(color: NeatieDesign.muted),
          )),
          if (_communityUnavailable)
            TextButton(onPressed: () => unawaited(_loadCommunityPicks(retry: true)),
                child: const Text('Retry')),
        ]),
    ],
  );

  void _acceptHome(Map<String, dynamic> feed) {
    _reportHomeHypotheses(feed['diagnostics']);
    if (!_hasHomeRows(feed)) {
      if (!_hasHomeRows(data)) data = feed;
      return;
    }
    // A public starter is useful on first launch. It must not displace an
    // already available personal edition while a fresh one is prepared.
    if (_homeSavedAt != null && feed['feed_action'] == 'served_public') return;
    if (_completeHome(data, _quickPlay, _publicCollections, _showingQuickPreview) &&
        !_completeHome(feed, _quickPlay, _publicCollections, _showingQuickPreview)) return;
    // Do not cache a partial starter over a complete, current edition.
    if (_homeSavedAt != null &&
        widget.api.clock().difference(_homeSavedAt!) < const Duration(hours: 24) &&
        (feed['feed_action'] == 'preparing_initial' ||
            feed['feed_action'] == 'served_stale_active_fallback') && !_publicStarter &&
        _visibleHomeRows(data).any((r) => r['kind'] == 'because_you_played' &&
            maps(r['items']).length >= 21) &&
        !_visibleHomeRows(feed).any((r) => r['kind'] == 'because_you_played' &&
            maps(r['items']).length >= 21)) return;
    final editionChanged = _homeVersion(data) != _homeVersion(feed);
    data = feed;
    if (editionChanged) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted || !identical(data, feed)) return;
        widget.api.onDiagnostic?.call('home-edition-rendered', {
          'feedVersion': _homeVersion(feed),
          'feedAction': feed['feed_action'],
        });
        unawaited(_loadCommunityPicks());
      });
    }
    _homeFullResponseAt = widget.api.clock();
    _homeSavedAt = _homeFullResponseAt;
    _scheduleSnapshot();
  }

  void _scheduleSnapshot() {
    final store = widget.homeStore;
    if (store == null || _homeSavedAt == null || _snapshotScheduled ||
        _openingUpdates != null || _publicStarter) return;
    final scope = widget.api.homeRequestScopeId;
    _snapshotScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _snapshotScheduled = false;
      if (!mounted || scope != widget.api.homeRequestScopeId ||
          _openingUpdates != null || _publicStarter || !_hasHomeRows(data)) return;
      try {
        // The timestamp belongs to the feed. A chart refresh must not keep
        // yesterday's recommendations alive indefinitely. Never skip a row
        // to meet the size bound or replace the prior value on quota errors.
        final signals = widget.homeSignals?.call();
        final synced = signals?['listening_history_available'] == true;
        final recent = maps(signals?['last_played_tracks'] ?? signals?['recent_track_snapshots']);
        final frequent = maps(signals?['top_track_snapshots']);
        if (!_completeHome(data, _quickPlay, _publicCollections, _showingQuickPreview) ||
            (!widget.likesReady && _savedLikes.isEmpty) ||
            ((recent.isNotEmpty || frequent.isNotEmpty) && _quickPlay.isEmpty)) return;
        final entry = jsonEncode({
          'schema': 2,
          'scope': scope,
          'savedAt': _homeSavedAt!.millisecondsSinceEpoch,
          'feed': {
            'session_id': data['session_id'],
            'feed_version': _homeVersion(data),
            'rows': [
              ..._visibleHomeRows(data),
              if (synced) ...[
                {'kind': 'last_played', 'items': recent.take(32).toList()},
                {'kind': 'frequently_listened', 'items': frequent.take(32).toList()},
              ] else
                ...maps(data['rows']).where((row) =>
                    row['kind'] == 'last_played' ||
                    row['kind'] == 'frequently_listened'),
            ],
          },
          'quick': _quickPlay,
          'preview': _showingQuickPreview,
          'eligible': _eligibleKnown.toList(),
          'likes': _homeLikes.take(64).toList(),
          'collections': _publicCollections,
          'community': _communityPicks,
          'communityEdition': _communityVisibleEdition,
        });
        if (entry.length <= _homeStoreLimit) {
          store.write(entry);
        } else if (entry.length <= 8 * _homeStoreLimit) {
          final packed = base64Encode(GZipEncoder().encode(utf8.encode(entry), level: 1));
          if (packed.length <= _homeStoreLimit) store.write('gzip:$packed');
        }
      } catch (_) {
        // A full or unavailable cache must not prevent Home from opening.
      }
    });
  }

  void _reportHomeHypotheses(dynamic diagnostics) {
    if (diagnostics is! Map) return;
    final report = diagnostics['home_hypothesis_attempt'] ?? diagnostics['home_hypotheses'];
    if (report is Map) {
      widget.onHomeHypotheses?.call(Map<String, dynamic>.from(report));
    }
  }

  void _focusSearchInput() {
    final revision = widget.searchFocusRevision;
    bool relevant() =>
        mounted &&
        !widget.home &&
        widget.active &&
        detail == null &&
        revision == widget.searchFocusRevision;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!relevant()) return;
      if (_catalogScroll.hasClients) _catalogScroll.jumpTo(0);
      if (_activeInputFocus.hasFocus) {
        _activeInputFocus.unfocus();
        FocusManager.instance.applyFocusChangesIfNeeded();
      }
      // Let the old native input detach before reopening it after navigation.
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (relevant()) _activeInputFocus.requestFocus();
      });
      WidgetsBinding.instance.scheduleFrame();
    });
  }

  void _clearSearchInput() {
    query.clear();
    _queryChanged('');
    _focusSearchInput();
  }

  void _playbackSelectionChanged() {
    final selected = extractTrackId(widget.player.current);
    if (selected == _selectedTrackId) return;
    _selectedTrackId = selected;
    if (mounted && widget.active) setState(() {});
  }

  void _queryChanged(String value) {
    searchWatch = Stopwatch()..start();
    generation++;
    suggestionVersion++;
    _cancelSearchRequests();
    poll?.cancel();
    searchDebounce?.cancel();
    widget.api.clearSearchContext();
    displayedQuery = '';
    setState(() {
      suggestions = _localSuggestions(value);
      error = null;
      _detailEntries.clear();
      // A new input owns a new result set. Keep suggestions separate from the
      // previous query; enrichment of an unchanged query still preserves it.
      data = {};
      extras.clear();
      pagination = {};
      pagedItems.clear();
      pagedCursors.clear();
      submitted = false;
      busy = false;
    });
    if (value.trim().isEmpty) return;
    searchDebounce = Timer(const Duration(milliseconds: 160), () {
      final version = suggestionVersion;
      unawaited(_suggest(value.trim(), version));
    });
  }

  Future<void> _suggest(String value, int version) async {
    if (suggestionCancel?.isCompleted == false) suggestionCancel!.complete();
    final cancel = suggestionCancel = Completer<void>();
    try {
      final incoming = await catalog.suggest(value,
          recentQueries: history.queries,
          recentTracks:
              maps(widget.homeSignals?.call()['recent_track_snapshots']),
          cancel: cancel.future);
      if (mounted &&
          suggestionVersion == version &&
          (busy || displayedQuery != value) &&
          query.text.trim() == value) {
        // Text completion may augment a saved playable match, never erase it.
        final merged = <Map<String, dynamic>>[];
        final keys = <String>{};
        for (final suggestion in [..._localSuggestions(value), ...incoming]) {
          final track = suggestion['track'];
          final key = track is Map
              ? 'track:${extractTrackId(Map<String, dynamic>.from(track))}'
              : 'query:${suggestion['text'] ?? suggestion['query'] ?? ''}'
                  .toLowerCase();
          if (keys.add(key)) merged.add(suggestion);
        }
        setState(() => suggestions = merged.take(6).toList());
      }
    } catch (_) {/* Suggestions never prevent full search. */}
  }

  void _cancelSearchRequests() {
    for (final request in [searchCancel, suggestionCancel]) {
      if (request?.isCompleted == false) request!.complete();
    }
  }

  List<Map<String, dynamic>> _localSuggestions(String value) {
    final needle = value.trim().toLowerCase();
    if (needle.isEmpty) return [];
    return [
      for (final entry in history.entries)
        if ('${entry['query']}'.toLowerCase().contains(needle))
          {
            'text': entry['query'],
            'track': entry['track'],
            'direct_play': entry['track'] != null
          }
    ].take(5).toList();
  }

  Future<void> _loadHistory() async {
    if (widget.home ||
        !widget.active ||
        historyLoading ||
        (historyLoadedAt != null &&
            DateTime.now().difference(historyLoadedAt!) <
                const Duration(seconds: 45))) return;
    historyLoading = true;
    final scope = widget.api.userScopeId;
    final incoming = <Map<String, dynamic>>[];
    await Future.wait([
      if (widget.recentQueries != null)
        () async {
          try {
            incoming.addAll(await widget.recentQueries!());
          } catch (_) {}
        }(),
      () async {
        try {
          incoming.addAll(await catalog.recentSearchPicks());
        } catch (_) {}
      }(),
    ]);
    if (!mounted || scope != widget.api.userScopeId) return;
    setState(() {
      history.merge(incoming);
      historyLoading = false;
      historyLoadedAt = DateTime.now();
    });
  }

  void _recordQuery(String value, {Map<String, dynamic>? track}) {
    history.record(value, track: track);
  }

  void _selectSuggestion(Map<String, dynamic> suggestion) {
    final value = '${suggestion['text'] ?? suggestion['query'] ?? ''}'.trim();
    final raw = suggestion['track'];
    if ((suggestion['direct_play'] == true ||
            suggestion['directPlay'] == true) &&
        raw is Map) {
      final track = normalizeTrack(Map<String, dynamic>.from(raw));
      if (extractTrackId(track) != null && track['playable'] != false) {
        generation++;
        suggestionVersion++;
        poll?.cancel();
        searchDebounce?.cancel();
        _cancelSearchRequests();
        suggestions = [];
        widget.api.setManualSearchContext(value);
        unawaited(widget.player.start(track));
        _recordQuery(value, track: track);
        setState(() => busy = false);
        return;
      }
    }
    query.text = value;
    _queryChanged(value);
    _recordQuery(value);
    unawaited(load(manualSearch: true));
  }

  Widget _suggestionTile(Map<String, dynamic> suggestion) {
    final raw = suggestion['track'];
    final track =
        raw is Map ? normalizeTrack(Map<String, dynamic>.from(raw)) : null;
    final direct = (suggestion['direct_play'] == true ||
            suggestion['directPlay'] == true) &&
        track != null &&
        extractTrackId(track) != null &&
        track['playable'] != false;
    return ListTile(
        dense: true,
        leading: direct
            ? HomeArtwork(api: widget.api, item: track, kind: 'track', size: 40)
            : const Icon(Icons.search),
        title: Text(
            direct ? '${track['title']}' : '${suggestion['text'] ?? ''}',
            maxLines: 1,
            overflow: TextOverflow.ellipsis),
        subtitle: direct
            ? Text('${track['artist'] ?? track['channel'] ?? ''}',
                maxLines: 1, overflow: TextOverflow.ellipsis)
            : null,
        trailing: direct
            ? const NeatiePlayGlyph()
            : const Icon(Icons.north_west_rounded),
        onTap: () => _selectSuggestion(suggestion));
  }

  void _selectFilter(String value) {
    if (filter == value) return;
    // Every Search response includes all surfaces and their cursors.
    setState(() => filter = value);
  }

  @override
  void didUpdateWidget(covariant CatalogScreen old) {
    super.didUpdateWidget(old);
    if (widget.home && widget.likesReady &&
        (!old.likesReady || !listEquals(widget.likedTracks, old.likedTracks))) {
      if (_openingUpdates == null) _savedLikes = const [];
      _scheduleSnapshot();
    }
    if (widget.home && homeActive && (!old.active || !old.foreground)) {
      unawaited(_loadPublicCollections());
    } else if (!homeActive) {
      _publicCollectionsPoll?.cancel();
    }
    final shortcut = widget.shortcut;
    if (widget.home && homeActive &&
        (!old.active || !old.foreground || !old.homeSignalsReady ||
            widget.homeSignalRevision != old.homeSignalRevision ||
            widget.recommendationRevision != old.recommendationRevision)) {
      unawaited(_loadHomeFamiliar(
        invalidate: widget.recommendationRevision != old.recommendationRevision,
      ));
      unawaited(_loadCommunityPicks());
    }
    final searchRetapped =
        !widget.home && widget.searchFocusRevision != old.searchFocusRevision;
    if (widget.active && searchRetapped) {
      _detailEntries.clear();
      _focusSearchInput();
    }
    if (!widget.home && shortcut != null && shortcut != old.shortcut) {
      final item = shortcut.item;
      open(shortcut.kind, '${item['id']}', '${item['title'] ?? item['name']}',
          seed: item, onBack: shortcut.onBack);
    }
    if (old.player != widget.player) {
      old.player.removeListener(_playbackSelectionChanged);
      _selectedTrackId = extractTrackId(widget.player.current);
      widget.player.addListener(_playbackSelectionChanged);
    }
    if (widget.home && homeActive &&
        _seenRecommendationRevision != widget.recommendationRevision) {
      _seenRecommendationRevision = widget.recommendationRevision;
      pagedItems.clear();
      pagedCursors.clear();
      unawaited(_loadHomeArtifact(generation));
    } else if (widget.home &&
        homeActive &&
        (!old.active ||
            !old.foreground ||
            widget.foregroundRevision != old.foregroundRevision)) {
      if (maps(data['rows']).isEmpty && !busy)
        unawaited(load());
      else
        _revalidateHome();
    }
    if (!homeActive) homePoll?.cancel();
    if (widget.home &&
        widget.homeSignalsReady &&
        (widget.homeSignalRevision != old.homeSignalRevision ||
            !old.homeSignalsReady)) {
      _scheduleHomePrepare();
    }
    if (!widget.home && old.active && !widget.active) {
      _activeInputFocus.unfocus();
      poll?.cancel();
      generation++;
      suggestionVersion++;
      searchDebounce?.cancel();
      _cancelSearchRequests();
      busy = false;
    }
    if (!widget.home && widget.active && !old.active) {
      unawaited(_loadHistory());
      if (detail == null && submitted && query.text.trim() != displayedQuery) {
        unawaited(load());
        return;
      }
      if (submitted && detail == null)
        _scheduleEnrichment(generation, pollAttempts);
    }
  }

  void _revalidateHome() {
    if (!widget.home ||
        !homeActive ||
        busy ||
        homeStatusInFlight ||
        !widget.homeSignalsReady) return;
    if (lastHomeRevalidatedAt != null &&
        widget.api.clock().difference(lastHomeRevalidatedAt!) <
            const Duration(seconds: 30)) {
      if (homeAwaitingPreparation) _scheduleHomeStatus(generation);
      return;
    }
    lastHomeRevalidatedAt = widget.api.clock();
    // A return is an opportunity, not a forced refresh. The backend applies
    // the durable age/ready-bundle gates across tabs and devices.
    if (detail != null || _homeShelf != null) {
      unawaited(_pollHomeStatus(generation, wait: false));
    } else {
      unawaited(_returnHome(generation));
    }
  }

  Future<void> _returnHome(int version) async {
    homeStatusInFlight = true;
    try {
      final id = data['session_id'];
      final fullAt = _homeFullResponseAt;
      // Periodically fetch presentation updates for the same immutable feed.
      // A restored disk preview can be partial, so it never sends a validator.
      final knownHome = fullAt != null &&
              widget.api.clock().difference(fullAt) < const Duration(minutes: 5) &&
              id is String && id.isNotEmpty && _hasHomeRows(data)
          ? (id: id, version: _homeVersion(data))
          : null;
      final result = await catalog.home(
        launchToken:
            '$launchToken:return:${widget.api.clock().microsecondsSinceEpoch}',
        signals: widget.homeSignals?.call() ?? const {},
        knownHome: knownHome,
      );
      if (!mounted || !homeActive || version != generation) return;
      setState(() {
        // An unchanged response must not disturb rows or paging while browsing.
        if (result['feed_action'] == 'promoted_prepared' ||
            _homeVersion(result) > _homeVersion(data)) {
          _acceptHome(result);
          pagedItems.clear();
          pagedCursors.clear();
        } else if (_hasHomeRows(result) &&
            (!_hasHomeRows(data) ||
                result['session_id'] == data['session_id'] &&
                    _homeVersion(result) == _homeVersion(data))) {
          _acceptHome(result);
        } else {
          data = {
            ...data,
            'diagnostics': {
              ...?data['diagnostics'] as Map?,
              ...?result['diagnostics'] as Map?,
            },
          };
        }
      });
      widget.api.onDiagnostic?.call('home-return', {
        'action': result['feed_action'] ?? 'served_active',
        'sessionId': result['session_id'],
        'queueRevision': (result['diagnostics'] as Map?)?['queue_revision'],
      });
      homeAwaitingPreparation = _needsHomeWait && _homePreparing(result);
      if (homeAwaitingPreparation) _scheduleHomeStatus(version);
    } catch (_) {
      // Keep the active feed until the next return check.
    } finally {
      homeStatusInFlight = false;
    }
  }

  List<Map<String, dynamic>> maps(dynamic value) => value is List
      ? value.whereType<Map>().map((v) => Map<String, dynamic>.from(v)).toList()
      : [];
  String identity(String type, Map<String, dynamic> item) =>
      '$type:${item['id'] ?? item['browseId'] ?? item['videoId'] ?? '${item['title']}:${item['name']}'}';

  String _homeType(Map<String, dynamic> row) {
    final declared = '${row['item_type'] ?? ''}'.trim().toLowerCase();
    if (const {'track', 'album', 'artist', 'mix', 'radio', 'community'}.contains(declared))
      return declared;
    final kind = '${row['kind'] ?? row['id'] ?? ''}'.trim().toLowerCase();
    if (kind == 'featured_new_albums' || kind == 'recommended_albums')
      return 'album';
    if (kind == 'recommended_artists') return 'artist';
    if (kind == 'made_for_you') return 'mix';
    return 'track';
  }

  List<Map<String, dynamic>> _collectionTracks(Map<String, dynamic> item) {
    final tracks = MusicApi.tracks(
        item['tracks'] ?? item['items'] ?? item['recommendations']);
    if (tracks.isEmpty && item['preview_track'] is Map)
      tracks.addAll(MusicApi.tracks([item['preview_track']]));
    return tracks.where((track) => track['playable'] != false).toList();
  }

  String _mixSummary(List<Map<String, dynamic>> tracks, {bool inside = false}) {
    final duration = inside && tracks.every((track) => trackDurationSeconds(track) > 0)
        ? formatCollectionDuration(tracks) : '';
    return [
      '${tracks.length} ${tracks.length == 1 ? 'song' : 'songs'}',
      if (duration.isNotEmpty) duration,
    ].join(' · ');
  }

  Widget _homeCollectionCard(
    String kind,
    Map<String, dynamic> item, {
    double? width,
  }) {
    final title = (item['radio_title'] ??
            item['title'] ??
            item['name'] ??
            item['artist_name'] ??
            'Recommended mix')
        .toString();
    final artist =
        (item['artist_name'] ?? item['artist'] ?? item['channel'] ?? '')
            .toString();
    final collection = _collectionTracks(item);
    if (kind == 'artist')
      return HomeArtistCard(
        api: widget.api,
        item: item,
        onOpen: _homeDetailId(item, kind).isEmpty
            ? null
            : () => _openHomeItem(kind, item),
      );
    return HomeCollectionCard(
      width: width,
      onArtworkOpen: kind == 'album'
          ? (rect) => open(
                'album',
                _homeDetailId(item, kind),
                title,
                seed: item,
                origin: rect,
              )
          : null,
      api: widget.api,
      item: item,
      kind: kind,
      title: title,
      subtitle: kind == 'radio'
          ? (artist.isEmpty ? 'Artist radio' : artist)
          : kind == 'album'
              ? [(artist.isEmpty ? 'Album' : artist), catalogReleaseYear(item)]
                  .where((v) => v.isNotEmpty)
                  .join(' · ')
              : kind == 'mix'
                  ? _mixSummary(collection)
                  : [
                      if ('${item['subtitle'] ?? ''}'.isNotEmpty) '${item['subtitle']}',
                      if (collection.isNotEmpty) '${collection.length} songs',
                    ].join(' · '),
      onOpen: kind == 'community' ? () => _openCommunityPlaylist(item)
          : collection.isNotEmpty || _homeDetailId(item, kind).isNotEmpty
          ? () => _openHomeItem(kind, item)
          : null,
      onPlay: collection.isEmpty
          ? null
          : () => unawaited(widget.player.startQueue(collection, 0, title)),
    );
  }

  void _openHomeItem(String kind, Map<String, dynamic> item) {
    final title =
        '${item['radio_title'] ?? item['title'] ?? item['name'] ?? item['artist_name'] ?? ''}';
    if (kind == 'mix' || kind == 'radio') {
      final tracks = _collectionTracks(item);
      if (tracks.isNotEmpty) _openHomeCollection(kind, item, tracks);
    } else {
      final id = _homeDetailId(item, kind);
      if (id.isNotEmpty) open(kind, id, title, seed: item);
    }
  }

  int _albumPlayRequest = 0;

  Future<void> _playHomeAlbum(Map<String, dynamic> album) async {
    final request = ++_albumPlayRequest;
    var tracks = _collectionTracks(album);
    if (tracks.isEmpty) {
      final id = _homeDetailId(album, 'album');
      if (id.isEmpty) return;
      final scope = widget.api.userScopeId;
      final player = widget.player;
      final revision = player.queueRevision;
      final current = player.current;
      bool stillSelected() =>
          mounted &&
          request == _albumPlayRequest &&
          homeActive &&
          detail == null &&
          widget.api.userScopeId == scope &&
          widget.player == player &&
          player.queueRevision == revision &&
          player.current == current &&
          !player.preparingSelection;

      try {
        final release = await catalog.album(id);
        if (!stillSelected()) return;
        tracks = _collectionTracks(release);
      } catch (_) {
        if (!stillSelected()) return;
      }
      if (tracks.isEmpty) {
        _openHomeItem('album', album);
        return;
      }
    }
    await widget.player.startQueue(
      tracks,
      0,
      '${album['title'] ?? album['name'] ?? 'Album'}',
    );
  }

  String _homeDetailId(Map<String, dynamic> item, String kind) {
    if (kind == 'album') return catalogAlbumId(item);
    return (item['id'] ??
                item['browseId'] ??
                item['browse_id'] ??
                item['artist_id'])
            ?.toString()
            .trim() ??
        '';
  }

  void _openHomeCollection(
    String kind,
    Map<String, dynamic> item,
    List<Map<String, dynamic>> tracks,
  ) {
    final title = (item['radio_title'] ??
            item['title'] ??
            item['name'] ??
            item['artist_name'] ??
            'Recommended')
        .toString();
    if (kind == 'mix' || kind == 'radio' || kind == 'community') {
      _collectionDetailTracks = tracks;
      _collectionDetailItem = item;
      _collectionDetailKind = kind;
      _pushDetail(
          (kind: 'collection', id: identity(kind, item), title: title));
      if (kind == 'mix' && item['mix_library_version'] != null) {
        unawaited(catalog.recordRotationOpen(
          '${data['session_id'] ?? ''}',
          '${item['id'] ?? ''}',
        ).catchError((Object _) {}));
      }
    }
  }

  List<Map<String, dynamic>> _collectionDetailTracks = const [];
  Map<String, dynamic> _collectionDetailItem = const {};
  String _collectionDetailKind = 'mix';

  void _openHomeShelf(Map<String, dynamic> row) {
    final shelf = Map<String, dynamic>.from(row);
    if (row['kind'] == 'because_you_played') shelf['title'] = _moreLikeTitle;
    setState(() {
      _homeShelf = shelf;
      _homeShelfSession = '${data['session_id'] ?? ''}';
      _homeShelfLoading = false;
      _homeShelfError = null;
    });
    _pushDetail((
      kind: 'home_shelf',
      id: '${row['id'] ?? row['title']}',
      title: '${shelf['title'] ?? ''}'
    ));
    if (shelf['has_more'] == true) unawaited(moreHome(shelf));
  }

  void _playHomeShelfTrack(Map<String, dynamic>? row,
      List<Map<String, dynamic>> tracks, int index, String title) {
    if (row?['kind'] == 'quick_play') {
      widget.api.clearSearchContext();
      unawaited(widget.player.startFamiliar(tracks[index]));
      return;
    }
    if (const {
      'jump_back_in', 'rediscover', 'quiet_picks', 'because_you_played',
    }.contains(row?['kind'] ?? row?['id'])) {
      widget.api.clearSearchContext();
      unawaited(widget.player.start(tracks[index]));
    } else {
      unawaited(widget.player.startQueue(tracks, index, title));
    }
  }

  Widget _homeShelfPage(Map<String, dynamic> row) {
    final kind = _homeType(row), title = '${row['title'] ?? ''}';
    final items = maps(row['items']);
    final tracks =
        kind == 'track' ? MusicApi.tracks(items) : <Map<String, dynamic>>[];
    return PageEntrance(
        key: ValueKey('home-shelf:${row['id'] ?? title}'),
        active: widget.active,
        child: Scaffold(
            appBar: AppBar(
                title: Text(title),
                leading: IconButton(
                    tooltip: 'Back to Home',
                    icon: const Icon(Icons.arrow_back),
                    onPressed: _closeDetail)),
            body: CustomScrollView(
                key: PageStorageKey(
                    'home-shelf-scroll:${row['id'] ?? title}'),
                slivers: [
                  SliverPadding(
                    padding: const EdgeInsets.all(24),
                    sliver: kind == 'track'
                        ? HomeTrackStrip(
                            api: widget.api,
                            tracks: tracks,
                            sliver: true,
                            onMenu: _trackOptions,
                            onPlay: (index) => _playHomeShelfTrack(
                                row, tracks, index, title),
                          )
                        : SliverGrid.builder(
                            gridDelegate:
                                SliverGridDelegateWithMaxCrossAxisExtent(
                              maxCrossAxisExtent: 222,
                              mainAxisExtent: kind == 'artist' ? 216 : 310,
                              crossAxisSpacing: 12,
                              mainAxisSpacing: 20,
                            ),
                            itemCount: items.length,
                            itemBuilder: (_, index) =>
                                _homeCollectionCard(kind, items[index]),
                          ),
                  ),
                  if (_homeShelfError != null)
                    SliverToBoxAdapter(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Text(_homeShelfError!),
                      ),
                    ),
                  if (row['has_more'] == true)
                    SliverToBoxAdapter(
                      child: Align(
                        alignment: Alignment.center,
                        child: TextButton.icon(
                          onPressed: _homeShelfLoading
                              ? null
                              : () => unawaited(moreHome(row)),
                          icon: _homeShelfLoading
                              ? const NeatieLoading(
                                  label: 'Loading recommendations', size: 16)
                              : const Icon(Icons.add),
                          label: Text(_homeShelfLoading ? 'Loading' : 'Load more'),
                        ),
                      ),
                    ),
                ])));
  }

  bool _isLiked(Map<String, dynamic> track) => _homeLikes.any(
        (item) => extractTrackId(item) == extractTrackId(track),
      );

  void _trackOptions(Map<String, dynamic> track) {
    final accountScope = widget.api.userScopeId;
    final title = '${track['title'] ?? ''}',
        artist = '${track['artist'] ?? track['channel'] ?? ''}';
    final albumId = '${track['album_id'] ?? track['album_browse_id'] ?? ''}';
    final artistId = '${track['artist_id'] ?? track['artist_browse_id'] ?? ''}';
    final recommendationArtist = CatalogApi.recommendationArtist(track);
    unawaited(
      showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        useSafeArea: true,
        showDragHandle: true,
        constraints: const BoxConstraints(maxWidth: 510),
        builder: (sheet) => SafeArea(
          child: SingleChildScrollView(
            child: Padding(
              padding: const EdgeInsets.fromLTRB(15, 0, 15, 12),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      HomeArtwork(
                        api: widget.api,
                        item: track,
                        kind: 'track',
                        size: 72,
                      ),
                      const SizedBox(width: 16),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              title,
                              style: Theme.of(context).textTheme.titleLarge,
                            ),
                            Text(artist),
                            if ('${track['album'] ?? ''}'.isNotEmpty)
                              Text('${track['album']}'),
                            if (trackDurationSeconds(track) > 0)
                              Text(
                                '${trackDurationSeconds(track) ~/ 60}:${(trackDurationSeconds(track) % 60).toString().padLeft(2, '0')}',
                              ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const Divider(height: 22),
                  ListTile(
                    leading: const NeatiePlayGlyph(),
                    title: const Text('Play song and discover'),
                    enabled: track['playable'] != false,
                    onTap: () {
                      Navigator.pop(sheet);
                      unawaited(widget.player.start(track));
                    },
                  ),
                  ListTile(
                    leading: const Icon(songNextIcon),
                    title: const Text(songNextLabel),
                    enabled: track['playable'] != false,
                    onTap: () {
                      Navigator.pop(sheet);
                      if (mounted && widget.api.userScopeId == accountScope)
                        widget.player.playNext(track);
                    },
                  ),
                  const Divider(height: 14),
                  ListTile(
                    leading: Icon(
                      _isLiked(track) ? Icons.favorite : Icons.favorite_border,
                    ),
                    title: Text(songLikeLabel(_isLiked(track))),
                    onTap: () {
                      Navigator.pop(sheet);
                      unawaited(widget.onLike(track));
                    },
                  ),
                  if (widget.onAddToPlaylist != null)
                    ListTile(
                        leading: const Icon(songPlaylistIcon),
                        title: const Text(songPlaylistLabel),
                        onTap: () {
                          Navigator.pop(sheet);
                          if (mounted && widget.api.userScopeId == accountScope)
                            unawaited(widget.onAddToPlaylist!(track));
                        }),
                  if (widget.onDownload != null && track['offline_local'] != true)
                    ListTile(
                      leading: const Icon(Icons.download_outlined),
                      title: Text(songDownloadLabel(track)),
                      onTap: () {
                        Navigator.pop(sheet);
                        if (mounted && widget.api.userScopeId == accountScope) {
                          unawaited(widget.onDownload!(track));
                        }
                      },
                    ),
                  if (albumId.isNotEmpty)
                    ListTile(
                      leading: const Icon(Icons.album_outlined),
                      title: const Text('Open album'),
                      onTap: () {
                        Navigator.pop(sheet);
                        open('album', albumId, '${track['album'] ?? 'Album'}');
                      },
                    ),
                  if (artistId.isNotEmpty)
                    ListTile(
                      leading: const Icon(Icons.person_outline),
                      title: const Text('Open artist'),
                      onTap: () {
                        Navigator.pop(sheet);
                        open('artist', artistId, artist);
                      },
                    ),
                  if (widget.onExcludeRecommendation != null &&
                      extractTrackId(track) != null)
                    const Divider(height: 14),
                  if (widget.onExcludeRecommendation != null &&
                      extractTrackId(track) != null)
                    for (final hideArtist in [false, if (recommendationArtist.isNotEmpty) true])
                      ListTile(
                        leading: Icon(hideArtist ? Icons.person_off_outlined : Icons.hide_source),
                        title: Text(hideArtist
                            ? 'Hide $recommendationArtist from recommendations'
                            : 'Hide song from recommendations'),
                        onTap: () {
                          Navigator.pop(sheet);
                          if (mounted && widget.api.userScopeId == accountScope) {
                            widget.onExcludeRecommendation!(track, hideArtist);
                          }
                        },
                      ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _trackStrip(
    String title,
    List<Map<String, dynamic>> tracks, {
    Map<String, dynamic>? row,
  }) {
    final previewSize = const {'quiet_picks', 'because_you_played'}
        .contains(row?['kind']) ? 8 : 5;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionHeading(
          title: title,
          action: tracks.length > 5 || row?['has_more'] == true
              ? BrowseMoreButton(
                  label: 'View all $title',
                  onPressed: () => _openHomeShelf({
                        ...?row,
                        'title': title,
                        'item_type': 'track',
                        'items': tracks
                      }))
              : null,
        ),
        HomeTrackStrip(
          key: PageStorageKey('home-tracks:$title'),
          api: widget.api,
          tracks: tracks.take(previewSize).toList(),
          onMenu: _trackOptions,
          onPlay: (index) => _playHomeShelfTrack(row, tracks, index, title),
        ),
      ],
    );
  }

  Map<String, dynamic> get _homeDiagnostics => Map<String, dynamic>.from(
        (widget.home
                ? data['diagnostics']
                : PageStorage.maybeOf(context)?.readState(
                    context,
                    identifier:
                        'discovery-lanes:${widget.api.homeRequestScopeId}',
                  )) as Map? ??
            {},
      );
  List<Map<String, dynamic>> _laneItems(String lane, String type) {
    final lanes = _homeDiagnostics['home_tab_lanes'];
    final raw = lanes is Map ? lanes[lane] : null;
    return type == 'tracks'
        ? MusicApi.tracks(raw is Map ? raw[type] : raw)
        : maps(raw is Map ? raw[type] : null);
  }

  List<String> get _availableLanes {
    final diagnostics = _homeDiagnostics['home_tab_diagnostics'];
    final requestedMinimum =
        diagnostics is Map ? diagnostics['min_count'] : null;
    final minimum = diagnostics is Map && diagnostics['accepted'] == true
        ? (requestedMinimum is num && requestedMinimum > 0
            ? requestedMinimum.toInt()
            : 8)
        : 6;
    return [
      'all',
      for (final lane in ['chill', 'workout', 'focus', 'mood'])
        if (_laneItems(lane, 'tracks').length >= minimum) lane
    ];
  }

  Future<void> load(
      {bool refresh = false,
      bool retryHome = false,
      bool autoCorrect = true,
      bool manualSearch = false}) async {
    if (widget.home && busy) return;
    if (!widget.home && query.text.trim().isEmpty) return;
    if (widget.home) {
      homeRetry?.cancel();
      if (!retryHome) homeWaitStartedAt = widget.api.clock();
      if (!retryHome) homeFailures = 0;
    }
    if (!widget.home) {
      if (refresh || submittedQuery != query.text.trim()) {
        _spotlightArtist = null;
        _relatedReleaseLookups.clear();
      }
      searchDebounce?.cancel();
      if (searchCancel?.isCompleted == false) searchCancel!.complete();
      searchCancel = Completer<void>();
      if (manualSearch) {
        _recordQuery(query.text.trim());
        searchWatch = Stopwatch()..start();
      }
    }
    if (!widget.home && manualSearch) widget.api.clearSearchContext();
    final version = ++generation;
    final retryEmptySearch = !widget.home &&
        manualSearch &&
        submittedQuery == query.text.trim() &&
        !surfaces.keys.any((key) => maps(data[key]).isNotEmpty) &&
        maps(data['playlists']).isEmpty;
    final renderWatch = searchWatch ?? (Stopwatch()..start());
    poll?.cancel();
    homePoll?.cancel();
    homeAwaitingPreparation = false;
    pagedItems.clear();
    pagedCursors.clear();
    pollAttempts = 0;
    enrichmentStopped = false;
    widget.player.preloadSearch([]);
    submittedQuery = query.text.trim();
    automatic = autoCorrect;
    setState(() {
      busy = true;
      submitted = true;
      error = null;
      if (!widget.home) _detailEntries.clear();
      if (data.isEmpty) data = {};
      extras.clear();
      seen.clear();
      pagination = {};
    });
    try {
      final result = widget.home
          ? await catalog.home(
              launchToken: !launchedHome ? launchToken : '',
              signals: widget.homeSignals?.call() ?? const {})
          : await catalog.search(submittedQuery,
              autoCorrect: automatic,
              preview: false,
              forceRefresh: refresh || retryEmptySearch,
              cancel: searchCancel!.future,
              continuation: filter == 'all' ? null : {'result_type': filter});
      if (!mounted || version != generation) return;
      if (widget.home) {
        homeFailures = 0;
        launchedHome = true;
        lastHomeRevalidatedAt = widget.api.clock();
      }
      if (!widget.home && manualSearch)
        widget.api.setManualSearchContext(submittedQuery);
      if (!widget.home) {
        suggestionVersion++;
        if (suggestionCancel?.isCompleted == false)
          suggestionCancel!.complete();
      }
      setState(() {
        if (widget.home) {
          if (_openingUpdates != null && _hasHomeRows(result) &&
              result['feed_action'] != 'served_public') {
            _openingUpdates!.add(() {
              if (version == generation) _acceptHome(result);
            });
          } else {
            _acceptHome(result);
          }
        } else {
          data = result;
        }
        if (!widget.home) {
          displayedQuery = submittedQuery;
          suggestions = [];
        }
        revision = (((result['diagnostics']
                            as Map?)?['search_snapshot_revision'] ??
                        (result['diagnostics'] as Map?)?['snapshot_revision'])
                    as num? ??
                0)
            .toInt();
        pagination =
            Map<String, dynamic>.from(result['pagination'] as Map? ?? {});
        for (final entry in surfaces.entries) {
          if (entry.key == 'results' && result['tracks'] is List) continue;
          for (final item in maps(result[entry.key])) {
            seen.add(identity(entry.value, item));
          }
        }
      });
      if (!widget.home) {
        searchWatch = null;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (!mounted || version != generation || !widget.active) return;
          widget.api.onDiagnostic?.call('search-rendered', {
            'imagePlayerKey': 'search-top-$version',
            'topResultId':
                ((result['top_result'] as Map?)?['item'] as Map?)?['id'],
            'topResultType': (result['top_result'] as Map?)?['entity_type'],
            'inputToResultsMs': renderWatch.elapsedMilliseconds,
            'resultCount':
                MusicApi.tracks(result['tracks'] ?? result['results']).length,
            'preview': false,
            'queryLength': submittedQuery.length,
            'pendingSurfaceCount': ((result['diagnostics']
                        as Map?)?['search_pending_surfaces'] as List?)
                    ?.length ??
                0,
            'artworkReadyCount':
                MusicApi.tracks(result['tracks'] ?? result['results'])
                    .where((track) =>
                        widget.api.artworkUrls(track, 'track').isNotEmpty)
                    .length,
          });
        });
        widget.player
            .preloadSearch(MusicApi.tracks(data['tracks'] ?? data['results']));
        _scheduleEnrichment(version, 0);
      } else if (_needsHomeWait && _homeFailed(result)) {
        _finishHomeWait(_homeStatusMessage(result));
      } else if (_needsHomeWait && _homePreparing(result)) {
        homeAwaitingPreparation = true;
        _scheduleHomeStatus(version);
      } else {
        homeAwaitingPreparation = false;
        homePoll?.cancel();
      }
    } catch (_) {
      if (mounted && version == generation)
        setState(() {
          // Keep an intact edition on screen during a background retry.
          error = widget.home && _homeSavedAt != null && _hasHomeRows(data)
              ? null
              : 'Could not load ${widget.home ? 'Home' : 'search'}. Please retry.';
          if (!widget.home && displayedQuery != submittedQuery) data = {};
        });
      if (widget.home) _scheduleHomeRetry(version);
    } finally {
      if (mounted && version == generation) setState(() => busy = false);
    }
  }

  void _scheduleHomeRetry(int version) {
    homeRetry?.cancel();
    if (!mounted || !homeActive || version != generation || homeFailures >= 3)
      return;
    homeFailures++;
    homeRetry = Timer(Duration(seconds: 1 << homeFailures), () {
      if (mounted && homeActive && version == generation)
        unawaited(load(retryHome: true));
    });
  }

  void _scheduleHomePrepare() {
    homePrepare?.cancel();
    homePrepare = Timer(
        const Duration(milliseconds: 750), () => unawaited(_prepareHome()));
  }

  Future<void> _prepareHome() async {
    if (!mounted || !widget.home || !widget.homeSignalsReady) return;
    if (prepareInFlight) {
      prepareAgain = true;
      return;
    }
    final signals = widget.homeSignals?.call() ?? const <String, dynamic>{};
    final signature = jsonEncode(signals);
    if (_publicStarter && signals['fresh_account_empty_home'] == true) return;
    if (signature == lastPreparedSignals &&
        lastPreparedAt != null &&
        DateTime.now().difference(lastPreparedAt!) <
            const Duration(seconds: 45)) return;
    final version = generation;
    prepareInFlight = true;
    try {
      final response = await catalog.home(prepare: true, signals: signals);
      if (!mounted || version != generation) return;
      lastPreparedSignals = signature;
      lastPreparedAt = DateTime.now();
      // Preparation only updates availability. It never replaces visible rows.
      final current = data['diagnostics'] as Map? ?? const {};
      final incoming = response['diagnostics'] as Map? ?? const {};
      if ((incoming['queue_revision'] as num? ?? 0) >=
          (current['queue_revision'] as num? ?? 0)) {
        setState(() => data['diagnostics'] = {...current, ...incoming});
        _reportHomeHypotheses(incoming);
      }
      // Background preparation builds a successor while the active feed stays visible.
      if (!_needsHomeWait) return;
      if ((incoming['queue_revision'] as num? ?? 0) >=
              (current['queue_revision'] as num? ?? 0) &&
          _homeReady(response)) {
        await _loadHomeArtifact(version);
        if (homeAwaitingPreparation) _scheduleHomeStatus(version);
        return;
      }
      if (!homeAwaitingPreparation) homeWaitStartedAt = widget.api.clock();
      homeAwaitingPreparation = true;
      _scheduleHomeStatus(version);
    } catch (_) {
      /* A later listening signal or explicit refresh can retry. */
    } finally {
      prepareInFlight = false;
      if (prepareAgain && mounted) {
        prepareAgain = false;
        _scheduleHomePrepare();
      }
    }
  }

  bool _homePreparing(Map<String, dynamic> payload) {
    final diagnostics = payload['diagnostics'] is Map
        ? payload['diagnostics'] as Map
        : const {};
    final action =
        '${payload['feed_action'] ?? diagnostics['feed_action'] ?? ''}';
    final state =
        '${payload['preparation_state'] ?? diagnostics['artifact_status'] ?? diagnostics['preparation_state'] ?? ''}'
            .toLowerCase();
    final rows = maps(payload['rows']);
    return rows.isEmpty &&
        (action == 'preparing_initial' ||
            state.contains('prepar') ||
            diagnostics['queue_build_inflight'] == true);
  }

  void _scheduleHomeStatus(int version) {
    homePoll?.cancel();
    if (!widget.home ||
        !homeActive ||
        !mounted ||
        version != generation ||
        !homeAwaitingPreparation ||
        !_needsHomeWait) return;
    homeWaitStartedAt ??= widget.api.clock();
    if (widget.api.clock().difference(homeWaitStartedAt!) >=
        const Duration(seconds: 90)) {
      _finishHomeWait(_homeStatusMessage(data, timedOut: true));
      return;
    }
    homePoll = Timer(const Duration(seconds: 1), () {
      homePoll = null;
      unawaited(_pollHomeStatus(version));
    });
  }

  Future<void> _pollHomeStatus(int version, {bool wait = true}) async {
    if (!widget.home || !homeActive || !mounted || version != generation)
      return;
    if (homeStatusInFlight) {
      _scheduleHomeStatus(version);
      return;
    }
    homeStatusInFlight = true;
    try {
      final diagnostics =
          data['diagnostics'] is Map ? data['diagnostics'] as Map : const {};
      final status = await catalog.homeQueueStatus(
        revision: (diagnostics['queue_revision'] as num?)?.toInt() ?? 0,
        wait: wait,
      );
      if (!mounted || !homeActive || version != generation) return;
      final incomingDiagnostics = status['diagnostics'] is Map
          ? status['diagnostics'] as Map
          : const {};
      final currentRevision =
          (diagnostics['queue_revision'] as num?)?.toInt() ?? 0;
      final incomingRevision =
          (incomingDiagnostics['queue_revision'] as num?)?.toInt() ??
              currentRevision;
      if (incomingRevision < currentRevision) {
        _scheduleHomeStatus(version);
        return;
      }
      if (incomingRevision >= currentRevision) {
        setState(() => data = {
              ...data,
              'diagnostics': {
                ...Map<String, dynamic>.from(diagnostics),
                ...Map<String, dynamic>.from(incomingDiagnostics)
              }
            });
        _reportHomeHypotheses(incomingDiagnostics);
      }
      widget.api.onDiagnostic?.call('home-queue-state', {
        'phase': incomingDiagnostics['preparation_state'],
        'blockedReason': incomingDiagnostics['preparation_blocked_reason'],
        'readyCount': incomingDiagnostics['ready_feed_count'],
        'feedVersion': _homeVersion(status),
      });
      if ('${incomingDiagnostics['active_artifact_id'] ?? ''}'.isNotEmpty &&
          (_needsHomeWait ||
              homeAwaitingPreparation && _homeVersion(status) > _homeVersion(data))) {
        await _loadHomeArtifact(version);
      } else if (incomingRevision >= currentRevision && _homeReady(status)) {
        if (_needsHomeWait)
          await _loadHomeArtifact(version);
        else {
          setState(() {
            homeAwaitingPreparation = false;
            homeWaitStartedAt = null;
            error = null;
          });
        }
      } else if (!_homeFailed(status) &&
          (_homePreparing(data) || _homePreparing(status))) {
        _scheduleHomeStatus(version);
      } else if (!_homeFailed(status) &&
          (incomingDiagnostics['queue_build_inflight'] == true ||
              '${incomingDiagnostics['preparation_state'] ?? ''}'
                  .contains('prepar'))) {
        _scheduleHomeStatus(version);
      } else {
        homeAwaitingPreparation = false;
        if (_homeFailed(status) && !_hasHomeRows(data)) {
          _finishHomeWait(_homeStatusMessage(status));
        }
      }
    } catch (_) {
      if (mounted && homeActive && version == generation)
        _scheduleHomeStatus(version);
    } finally {
      homeStatusInFlight = false;
      if (mounted &&
          widget.home &&
          homeActive &&
          version == generation &&
          homeAwaitingPreparation &&
          homePoll == null) {
        _scheduleHomeStatus(version);
      }
    }
  }

  String _homeStatusMessage(Map<String, dynamic> payload, {bool timedOut = false}) {
    final diagnostics = payload['diagnostics'] as Map? ?? const {};
    final phase = diagnostics['preparation_state'] ?? payload['preparation_state'];
    final reason = diagnostics['preparation_blocked_reason'];
    if (phase == 'building' || diagnostics['queue_build_inflight'] == true) {
      return 'Home is still preparing recommendations. You can check again in a moment.';
    }
    if (phase == 'blocked') {
      return switch (reason) {
        'artifact_contract_rejected' =>
          'Home needs more songs and albums that meet its quality checks.',
        'artifact_unchanged' || 'artifact_too_similar' =>
          'Home needs more distinct recommendations for a fresh edition.',
        _ => 'Home couldn’t prepare a fresh edition yet.',
      };
    }
    return timedOut
        ? 'Home couldn’t confirm the refresh status in time. Please try again.'
        : 'No fresh recommendations are ready yet.';
  }

  void _finishHomeWait(String message) {
    homePoll?.cancel();
    homePoll = null;
    setState(() {
      homeAwaitingPreparation = false;
      homeWaitStartedAt = null;
      error = message;
    });
  }

  bool _homeReady(Map<String, dynamic> payload) {
    final diagnostics = payload['diagnostics'] is Map
        ? payload['diagnostics'] as Map
        : const {};
    final ready = (diagnostics['ready_feed_count'] as num?)?.toInt() ??
        (diagnostics['ready_feed_depth'] as num?)?.toInt() ??
        0;
    return ready > 0;
  }

  int _homeVersion(Map<String, dynamic> payload) =>
      (payload['feed_version'] as num? ??
              (payload['diagnostics'] as Map?)?['feed_version'] as num? ??
              0)
          .toInt();

  bool _homeFailed(Map<String, dynamic> payload) {
    final diagnostics = payload['diagnostics'] is Map
        ? payload['diagnostics'] as Map
        : const {};
    final state =
        '${diagnostics['artifact_status'] ?? diagnostics['preparation_state'] ?? ''}'
            .toLowerCase();
    final action =
        '${payload['feed_action'] ?? diagnostics['feed_action'] ?? ''}'
            .toLowerCase();
    return '${diagnostics['preparation_state'] ?? payload['preparation_state'] ?? ''}' ==
            'blocked' ||
        state.contains('fail') ||
        state.contains('error') ||
        action.contains('fail') ||
        action.contains('error');
  }

  Future<void> _loadHomeArtifact(int version) async {
    if (!homeActive || version != generation) return;
    try {
      final result =
          await catalog.home(signals: widget.homeSignals?.call() ?? const {});
      if (!mounted || !homeActive || version != generation) return;
      // A new hero above the pointer would move the current song mid-tap.
      // Finish the scroll gesture before placing the first full edition.
      if (_catalogScroll.hasClients &&
          _catalogScroll.position.isScrollingNotifier.value) {
        _scheduleHomeStatus(version);
        return;
      }
      setState(() {
        _acceptHome(result);
        error = null;
      });
      homeAwaitingPreparation = _needsHomeWait && _homePreparing(result);
      if (homeAwaitingPreparation)
        _scheduleHomeStatus(version);
      else
        homePoll?.cancel();
    } catch (_) {
      if (mounted && version == generation) _scheduleHomeStatus(version);
    }
  }

  void _scheduleEnrichment(int version, int count) {
    poll?.cancel();
    if (!mounted || version != generation || !widget.active || detail != null)
      return;
    final diagnostics = data['diagnostics'] as Map?;
    if (diagnostics?.containsKey('search_pending_surfaces') == true &&
        (diagnostics!['search_pending_surfaces'] as List?)?.isEmpty == true)
      return;
    if (count >= 8) {
      setState(() => enrichmentStopped = true);
      widget.api.onDiagnostic?.call('search-enrichment-stopped', {
        'pollAttempts': count,
        'revision': revision,
        'queryLength': submittedQuery.length,
      });
      return;
    }
    // Long-poll the existing snapshot promptly; do not start a second search.
    // Back off after the first update and retain the eight-request budget.
    poll = Timer(
        Duration(
            milliseconds: count == 0
                ? 350
                : count == 1
                    ? 900
                    : 1500), () async {
      if (!mounted || version != generation || !widget.active) return;
      try {
        final preferred =
            (data['search_preference'] as Map?)?['query']?.toString();
        final corrected =
            (data['query_correction'] as Map?)?['corrected']?.toString();
        final next = await catalog.search(
            preferred ?? corrected ?? submittedQuery,
            limit: filter == 'artists'
                ? (maps(data['artists']).length +
                        (pagedItems['artists']?.length ?? 0))
                    .clamp(24, 100)
                : 24,
            autoCorrect: false,
            preview: false,
            cancel: searchCancel?.future,
            continuation: {'revision': revision, 'revision_wait_ms': 1000});
        if (!mounted || version != generation) return;
        _append(next);
      } catch (_) {
        /* Existing results remain usable; explicit retry is available. */
      }
      pollAttempts = count + 1;
      _scheduleEnrichment(version, pollAttempts);
    });
  }

  void _append(Map<String, dynamic> next, {String? pageSurface}) {
    if (next['pagination_expired'] == true) {
      setState(() =>
          error = 'These results have refreshed. Search again to load more.');
      return;
    }
    final nextDiagnostics = next['diagnostics'] as Map?;
    // A long-poll timeout acknowledges the current revision; it is not an
    // authoritative empty first page. Keep both results and pagination.
    if (pageSurface == null &&
        (nextDiagnostics?['revision_wait_timed_out'] == true ||
            next['not_modified'] == true)) return;
    final incomingRevision = ((nextDiagnostics?['search_snapshot_revision'] ??
                nextDiagnostics?['snapshot_revision']) as num? ??
            revision)
        .toInt();
    if (incomingRevision < revision) return;
    setState(() {
      if (pageSurface == null) {
        final previousInventory =
            (data['diagnostics'] as Map?)?['inventory_id'];
        final nextInventory = nextDiagnostics?['inventory_id'];
        if (previousInventory != null &&
            nextInventory != null &&
            previousInventory != nextInventory) {
          pagedItems.clear();
          pagedCursors.clear();
        }
        // A revision is an authoritative first page, including removals,
        // reordering and cleared targets. Separately fetched pages survive.
        for (final surface in surfaces.keys) {
          if (next.containsKey(surface)) data[surface] = maps(next[surface]);
        }
        for (final key in const [
          'top_result',
          'lead_artist',
          'containing_album',
          'query_correction'
        ]) {
          if (next.containsKey(key)) data[key] = next[key];
        }
      } else {
        final incoming = maps(next[pageSurface]);
        final values = pagedItems.putIfAbsent(pageSurface, () => []);
        for (final item in incoming) {
          final key = identity(pageSurface, item);
          final index =
              values.indexWhere((value) => identity(pageSurface, value) == key);
          if (index < 0)
            values.add(item);
          else
            values[index] = {...values[index], ...item};
        }
      }
      seen.clear();
      extras.clear();
      for (final entry in surfaces.entries) {
        if (entry.key == 'results' && data['tracks'] is List) continue;
        for (final item in maps(data[entry.key])) {
          seen.add(identity(entry.value, item));
        }
      }
      for (final entry in pagedItems.entries) {
        for (final item in entry.value) {
          if (seen.add(identity(entry.key, item)))
            extras.add((type: entry.key, item: item));
        }
      }
      if (next['diagnostics'] is Map) data['diagnostics'] = next['diagnostics'];
      if (next['pagination'] is Map)
        pagination = Map<String, dynamic>.from(next['pagination']);
      if (pageSurface != null &&
          (next['pagination'] as Map?)?[pageSurface] is Map) {
        pagedCursors[pageSurface] = Map<String, dynamic>.from(
            (next['pagination'] as Map)[pageSurface] as Map);
      }
      for (final entry in pagedCursors.entries) {
        final firstPage = pagination[entry.key] as Map? ?? const {};
        if ((entry.value['next_offset'] as num? ?? 0) >=
            (firstPage['next_offset'] as num? ?? 0)) {
          pagination[entry.key] = {...firstPage, ...entry.value};
        }
      }
      revision = incomingRevision;
    });
  }

  Future<void> more(String type) async {
    final page = pagination[type] as Map?;
    if (page == null || page['has_more'] != true || busy) return;
    final version = generation;
    poll?.cancel();
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final preferred =
          (data['search_preference'] as Map?)?['query']?.toString();
      final corrected =
          (data['query_correction'] as Map?)?['corrected']?.toString();
      final next = await catalog.search(
          preferred ?? corrected ?? submittedQuery,
          autoCorrect: false,
          cancel: searchCancel?.future,
          offset: (page['next_offset'] as num? ?? 0).toInt(),
          continuation: {
            'result_type': type,
            if (page['cursor'] != null) 'cursor': page['cursor']
          });
      if (mounted && version == generation) {
        final nextPage = (next['pagination'] as Map?)?[type] as Map?;
        if (next['pagination_expired'] == true ||
            nextPage == null ||
            (nextPage['has_more'] == true &&
                nextPage['next_offset'] == page['next_offset'])) {
          setState(() => error = 'Search results changed. Refresh to continue.');
        } else {
          _append(next, pageSurface: type);
        }
      }
    } catch (_) {
      if (mounted && version == generation)
        setState(() => error = 'More results could not load. Retry.');
    } finally {
      if (mounted && version == generation) {
        setState(() => busy = false);
        _scheduleEnrichment(version, pollAttempts);
      }
    }
  }

  Iterable<String> get _searchPageTypes => filter == 'all' ? labels.keys : [filter];

  void _continueSearchOnScroll() {
    if (!widget.active || !widget.foreground || detail != null || busy ||
        error != null || !_catalogScroll.hasClients) return;
    final position = _catalogScroll.position;
    if (position.userScrollDirection == ScrollDirection.forward ||
        position.extentAfter > 380) return;
    for (final type in _searchPageTypes) {
      if ((pagination[type] as Map?)?['has_more'] == true) {
        unawaited(more(type));
        break;
      }
    }
  }

  void _pushDetail(_Destination destination, {
    Map<String, dynamic>? seed,
    Rect? origin,
    VoidCallback? onBack,
  }) {
    if (detail?.kind == destination.kind && detail?.id == destination.id &&
        onBack == null) return;
    setState(() => _detailEntries.add((
      destination: destination, seed: seed, origin: origin, onBack: onBack,
    )));
  }

  void open(
    String kind,
    String id,
    String title, {
    Map<String, dynamic>? seed,
    Rect? origin,
    VoidCallback? onBack,
  }) {
    if (id.isEmpty) return;
    if (!widget.home && displayedQuery.isNotEmpty) _recordQuery(displayedQuery);
    if (!widget.home) _activeInputFocus.unfocus();
    poll?.cancel();
    _pushDetail((kind: kind, id: id, title: title),
        seed: seed, origin: origin, onBack: onBack);
  }

  void _closeDetail() {
    if (_detailEntries.isEmpty) return;
    final closing = _detailEntries.last;
    if (closing.destination.kind == 'collection') _communityOpen++;
    setState(() {
      _detailEntries.removeLast();
      if (closing.destination.kind == 'home_shelf') _homeShelf = null;
    });
    closing.onBack?.call();
    if (!widget.home && detail == null) {
      _scheduleEnrichment(generation, pollAttempts);
    }
  }

  void _playSearchSelection(Map<String, dynamic> track) {
    // Start playback in this synchronous gesture turn; feedback is best effort.
    if (displayedQuery == query.text.trim()) {
      widget.api.setManualSearchContext(displayedQuery);
    } else {
      widget.api.clearSearchContext();
    }
    final top = data['top_result'];
    final artist = top is Map && top['entity_type'] == 'artist' ? top['item'] : null;
    final artistId = artist is Map ? '${artist['id'] ?? ''}' : '';
    final artistName = artist is Map ? '${artist['name'] ?? ''}' : '';
    final artistContext = (id: artistId, name: artistName,
      providerId: artist is Map ? '${artist['provider_artist_id'] ?? ''}' : '');
    if (artistId.isNotEmpty &&
        artistName.trim().toLowerCase() == displayedQuery.trim().toLowerCase() &&
        displayedQuery == query.text.trim() && matchesQueueArtist(track, artistContext)) {
      unawaited(widget.player.startArtistQueue(
        track,
        maps(data['artist_tracks']),
        artistName,
        artistContext: artistContext,
        loadSongs: () => catalog.artistWorks(artistId, 'songs'),
      ));
    } else {
      unawaited(widget.player.start(track));
    }
    if (displayedQuery == query.text.trim())
      _recordQuery(displayedQuery, track: track);
  }

  Future<void> moreHome(Map<String, dynamic> row) async {
    final session = _homeShelfSession;
    if (_homeShelfLoading ||
        session.isEmpty ||
        row['has_more'] != true ||
        !identical(row, _homeShelf)) return;
    final api = widget.api;
    final scope = api.homeRequestScopeId;
    final offset = (row['next_offset'] as num? ?? 0).toInt();
    bool ownsShelf() => mounted && identical(row, _homeShelf) &&
        identical(api, widget.api) && scope == api.homeRequestScopeId;
    setState(() {
      _homeShelfLoading = true;
      _homeShelfError = null;
    });
    try {
      final response = await catalog.homeRow(session, '${row['id']}', offset);
      if (!ownsShelf()) return;
      if (response['row_page_expired'] == true) {
        final refreshed = await catalog.home(
            signals: widget.homeSignals?.call() ?? const {});
        if (!ownsShelf()) return;
        final refreshedSession = '${refreshed['session_id'] ?? ''}';
        final replacements = maps(refreshed['rows'])
            .where((item) => item['kind'] == row['kind']);
        setState(() {
          _acceptHome(refreshed);
          if (refreshedSession.isNotEmpty &&
              refreshedSession != session &&
              replacements.isNotEmpty) {
            row
              ..clear()
              ..addAll(replacements.first);
            _homeShelfSession = refreshedSession;
          } else {
            row['has_more'] = false;
            _homeShelfError = 'This feed expired. Return to Home for the latest recommendations.';
          }
        });
        return;
      }
      if (response['row'] is! Map) throw StateError('Missing row');
      final next = Map<String, dynamic>.from(response['row']);
      if (response['session_id'] != session || next['id'] != row['id'] ||
          (next['has_more'] == true &&
              (next['next_offset'] as num? ?? 0) <= offset)) {
        throw StateError('Invalid recommendation page');
      }
      final ids = <String>{};
      final items = [...maps(row['items']), ...maps(next['items'])]
          .where((item) => ids.add(identity('${row['item_type']}', item)))
          .toList();
      setState(() {
        row.addAll(next);
        row['items'] = items;
      });
    } catch (_) {
      if (ownsShelf()) {
        setState(() =>
            _homeShelfError = 'Could not load more recommendations. Retry.');
      }
    } finally {
      if (ownsShelf()) setState(() => _homeShelfLoading = false);
    }
  }

  void _openSearchEntity(
    String type,
    Map<String, dynamic> item, {
    Rect? origin,
  }) {
    final id = '${item['id'] ?? item['browseId'] ?? ''}';
    if (id.isNotEmpty)
      open(
        type == 'artists' ? 'artist' : 'album',
        id,
        '${item['title'] ?? item['name'] ?? ''}',
        seed: item,
        origin: origin,
      );
  }

  String _songLength(Map<String, dynamic> track) {
    final seconds = trackDurationSeconds(track);
    return seconds > 0
        ? '${seconds ~/ 60}:${(seconds % 60).toString().padLeft(2, '0')}'
        : '';
  }

  QuickPlayShelf _quickShelf({required bool desktop}) => QuickPlayShelf(
      desktop: desktop,
      mobile: !desktop,
      key: const ValueKey('home-quick-play'),
      api: widget.api,
      tracks: _quickPlay,
      initialPage: _quickPlayPage,
      onPageChanged: (page) => _quickPlayPage = page,
      onMenu: _trackOptions,
      onExpand: () => _openHomeShelf({'kind':'quick_play','title':'Quick Play',
          'items': _quickPlay, 'item_type':'track'}),
      onPlayAll: _showingQuickPreview ? null : () {
        widget.api.clearSearchContext();
        unawaited(widget.player.startQueue(
          _quickPlay, 0, 'Quick Play', allowRelated: false,
        ));
      },
      onPlay: (track) {
        widget.api.clearSearchContext();
        unawaited(widget.player.startFamiliar(track));
      },
    );

  HomeLikesSection _likesShelf() => HomeLikesSection(
      api: widget.api,
      tracks: _homeLikes,
      onOpen: () => _openHomeShelf({
        'title': 'Your likes',
        'item_type': 'track',
        'items': _homeLikes,
      }),
      onPlay: (index) => unawaited(widget.player.startQueue(
        _homeLikes, index, 'Your likes',
      )),
      onShuffle: () {
        final tracks = [..._homeLikes]..shuffle();
        unawaited(widget.player.startQueue(tracks, 0, 'Your likes'));
      },
    );

  List<Map<String, dynamic>> _uniqueResults(
      String type, Iterable<Map<String, dynamic>> items,
      [Iterable<Map<String, dynamic>> exclude = const []]) {
    final keys = {for (final item in exclude) identity(type, item)};
    return items.where((item) => keys.add(identity(type, item))).toList();
  }

  Widget _searchResults(
    Map<String, List<Map<String, dynamic>>> initial,
    String topType,
    Map<String, dynamic>? top,
    Map<String, dynamic>? lead,
    Map<String, dynamic>? containingAlbum,
  ) {
    final artist = topType == 'artists' ? top : filter == 'artists' ? lead : null;
    final id = '${artist?['id'] ?? artist?['browseId'] ?? ''}';
    if (id.isNotEmpty && _spotlightArtist?.id != id) {
      _spotlightArtist = (id: id, details: catalog.artist(id));
    }
    return FutureBuilder<Map<String, dynamic>>(
      key: ValueKey('search-results:$displayedQuery:$id'),
      future: id.isEmpty ? null : _spotlightArtist?.details,
      builder: (context, snapshot) {
        final profile = snapshot.data ?? const <String, dynamic>{};
        final all = filter == 'all';
        List<Map<String, dynamic>> matching(String type) => [
              ...initial[type] ?? const [],
              for (final value in extras)
                if (value.type == type) value.item,
            ];
        final topSongs = _uniqueResults('tracks', [
          ...maps(profile['top_songs']),
          if (artist != null &&
              lead != null &&
              identity('artists', artist) == identity('artists', lead))
            ...maps(data['artist_tracks']),
        ].where((item) => extractTrackId(item) != null && item['playable'] != false));
        final songs = _uniqueResults('tracks', [
          ...matching('tracks'),
          if (artist == null) ...maps(data['artist_tracks']),
        ], [...topSongs, if (topType == 'tracks' && top != null) top]);
        final artists = _uniqueResults('artists', [
          if (lead != null) lead,
          ...matching('artists'),
        ], [if (artist != null) artist]);
        final adjacent = _uniqueResults('artists', [
          ...maps(profile['related_artists']),
          ...maps(data['similar_artists']),
        ], [...artists, if (artist != null) artist]);
        final albums = _uniqueResults('albums', [
          ...maps(profile['albums']),
          ...maps(profile['singles']),
          ...maps(data['artist_albums']),
          if (containingAlbum != null) containingAlbum,
          ...matching('albums'),
        ], [if (topType == 'albums' && top != null) top]);
        final artistName = '${artist?['name'] ?? artist?['title'] ?? ''}';
        final feature = artist != null && (all || filter == 'artists')
            ? _artistSearchMatch(artist, artistName)
            : top != null && (all || filter == topType)
                ? _resultsGroup('Top result', _topResult(topType, top))
                : null;
        final side = [
          if (artists.isNotEmpty && (all || filter == 'artists'))
            _resultsGroup('Artists', _resultTiles('artists', artists)),
          if (adjacent.isNotEmpty && (all || filter == 'artists'))
            _resultsGroup('Similar artists', _resultTiles('artists', adjacent)),
          if (albums.isNotEmpty && (all || filter == 'albums' || artist != null && filter == 'artists'))
            _resultsGroup(artist == null ? 'Albums' : 'Albums & releases',
                _resultTiles('albums', albums)),
          if (all || filter == 'albums')
            _relatedReleases(profile, adjacent, albums),
        ];
        final tracks = [
          if (topSongs.isNotEmpty && (all || filter != 'albums'))
            _resultsGroup(artistName.isEmpty ? 'Top songs' : 'Top songs by $artistName',
                _resultSongs(topSongs)),
          if (songs.isNotEmpty && (all || filter == 'tracks'))
            _resultsGroup('Song results', _resultSongs(songs)),
        ];
        return LayoutBuilder(builder: (context, bounds) {
          Widget column(List<Widget> children) => Column(
              crossAxisAlignment: CrossAxisAlignment.stretch, children: children);
          final columns = bounds.maxWidth >= 640 && filter == 'all' &&
              tracks.isNotEmpty && (feature != null || albums.isNotEmpty ||
                  artists.isNotEmpty || adjacent.isNotEmpty);
          if (!columns) return column([if (feature != null) feature, ...tracks, ...side]);
          return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(flex: 4, child: column([if (feature != null) feature, ...side])),
            const SizedBox(width: 24),
            Expanded(flex: 6, child: Container(
              padding: const EdgeInsets.only(left: 24),
              decoration: const BoxDecoration(
                  border: Border(left: BorderSide(color: NeatieDesign.line))),
              child: column(tracks),
            )),
          ]);
        });
      },
    );
  }

  Widget _relatedReleases(Map<String, dynamic> profile,
      List<Map<String, dynamic>> adjacent, List<Map<String, dynamic>> albums) {
    final supplied = maps(data['related_albums']);
    final ids = adjacent
        .map((item) => '${item['id'] ?? item['browseId'] ?? ''}')
        .where((id) => id.isNotEmpty)
        .take(2).toList();
    final key = ids.join('|');
    return _RelatedSearchReleases(
      key: ValueKey('related-releases:$displayedQuery:$key'),
      load: supplied.isNotEmpty || profile.isEmpty || ids.isEmpty ||
          !widget.active || !widget.foreground ? null : () async {
        final profiles = await Future.wait(ids.map((id) =>
            _relatedReleaseLookups.putIfAbsent(id, () async {
              try {
                return await catalog.artist(id);
              } catch (_) {
                return const <String, dynamic>{};
              }
            })));
        return [
          for (final match in profiles)
            ...maps(match['albums']).take(2),
        ];
      },
      buildResults: (fetched) {
        final related = _uniqueResults('albums', [...supplied, ...fetched], albums);
        return related.isEmpty
            ? const SizedBox.shrink()
            : _resultsGroup('Related releases', _resultTiles('albums', related));
      },
    );
  }

  Widget _artistSearchMatch(Map<String, dynamic> artist, String name) =>
      _resultsGroup('Artist match', EditorialSurface(
        radius: 12,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(children: [
            ClipRRect(
              borderRadius: BorderRadius.circular(8),
              child: HomeArtwork(api: widget.api, item: artist, kind: 'artist', size: 76),
            ),
            const SizedBox(width: 14),
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(name, style: NeatieDesign.display(25), maxLines: 2,
                  overflow: TextOverflow.ellipsis),
              TextButton.icon(
                onPressed: () => _openSearchEntity('artists', artist),
                label: const Text('Open profile'),
                iconAlignment: IconAlignment.end,
                icon: const Icon(Icons.north_east_rounded, size: 14),
              ),
            ])),
          ]),
        ),
      ));

  Widget _resultsGroup(String title, Widget body) => Padding(
      padding: const EdgeInsets.only(top: 12, bottom: 16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(title, style: NeatieDesign.display(21)),
        const SizedBox(height: 10),
        body,
      ]));

  Widget _resultSongs(List<Map<String, dynamic>> tracks) => Column(
      children: [
        const Divider(height: 1),
        for (final (index, track) in tracks.indexed) ...[
          _searchSong(track, number: index + 1),
          const Divider(height: 1),
        ],
      ]);

  Widget _resultTiles(String type, List<Map<String, dynamic>> items) =>
      LayoutBuilder(builder: (context, bounds) {
        final count = (bounds.maxWidth / 109).floor().clamp(2, 6);
        final width = (bounds.maxWidth - (count - 1) * 12) / count;
        final person = type == 'artists';
        return Wrap(spacing: 12, runSpacing: 14, children: [
          for (final item in items)
            SizedBox(width: width, child: InkWell(
              borderRadius: BorderRadius.circular(8),
              onTap: () => _openSearchEntity(type, item),
              child: Column(
                crossAxisAlignment: person ? CrossAxisAlignment.center : CrossAxisAlignment.start,
                children: [
                  HomeArtwork(api: widget.api, item: item,
                      kind: person ? 'artist' : 'album',
                      size: person ? width.clamp(0.0, 76.0).toDouble() : width),
                  const SizedBox(height: 6),
                  Text('${item['name'] ?? item['title'] ?? ''}', maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
                  if (!person)
                    Text([
                      '${item['artist'] ?? item['channel'] ?? ''}',
                      catalogReleaseDate(item),
                    ].where((value) => value.isNotEmpty).join(' · '),
                      maxLines: 1, overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: NeatieDesign.muted, fontSize: 11)),
                ],
              ),
            )),
        ]);
      });

  Widget _topResult(String type, Map<String, dynamic> item) => LayoutBuilder(
        builder: (context, bounds) {
          final track = type == 'tracks';
          final title = '${item['title'] ?? item['name'] ?? ''}';
          final albumMeta = data['containing_album'] as Map? ?? const {};
          final leadMeta = data['lead_artist'] as Map? ?? const {};
          final artist =
              '${item['artist'] ?? item['channel'] ?? item['artist_name'] ?? (track ? leadMeta['name'] : null) ?? ''}';
          final album =
                  '${item['album'] ?? (track ? albumMeta['title'] : null) ?? ''}',
              albumId =
                  '${item['album_id'] ?? (track ? albumMeta['id'] : null) ?? ''}';
          final canPlay = track &&
              extractTrackId(item) != null &&
              item['playable'] != false;
          return BrowseHero(
            key: const ValueKey('search-top-result'),
            title: title,
            eyebrow: track
                ? 'SONG'
                : type == 'artists'
                    ? 'ARTIST'
                    : 'ALBUM',
            compact: true,
            spotlight: true,
            artist: type == 'artists',
            backgroundArtwork: (size) => HomeArtwork(
              api: widget.api,
              item: item,
              kind: track ? 'track' : 'album',
              size: size,
            ),
            artwork: (size) => ArtworkOpen(
              onOpen: (rect) {
                if (track) {
                  if (canPlay) _playSearchSelection(normalizeTrack(item));
                } else {
                  _openSearchEntity(type, item, origin: rect);
                }
              },
              child: HomeArtwork(
                api: widget.api,
                item: item,
                kind: track
                    ? 'track'
                    : type == 'artists'
                        ? 'artist'
                        : 'album',
                size: size,
                diagnosticKey: 'search-top-$generation',
              ),
            ),
            subtitle:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (artist.isNotEmpty && type != 'artists')
                TextButton(
                  style: TextButton.styleFrom(
                    padding: EdgeInsets.zero,
                    alignment: Alignment.centerLeft,
                  ),
                  onPressed:
                      '${item['artist_id'] ?? leadMeta['id'] ?? ''}'.isEmpty
                          ? null
                          : () => open(
                                'artist',
                                '${item['artist_id'] ?? leadMeta['id']}',
                                artist,
                              ),
                  child: Text(
                    artist,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              if (album.isNotEmpty)
                TextButton(
                  style: TextButton.styleFrom(
                    padding: EdgeInsets.zero,
                    alignment: Alignment.centerLeft,
                  ),
                  onPressed: albumId.isEmpty
                      ? null
                      : () => open('album', albumId, album),
                  child: Text(
                    album,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
            ]),
            metadata: [catalogReleaseDate(item), if (track) _songLength(item)]
                .where((value) => value.isNotEmpty)
                .join('  ·  '),
            actions: [
              if (track)
                NeatiePlayButton(
                  label: 'Play $title',
                  onPressed: canPlay
                      ? () => _playSearchSelection(normalizeTrack(item))
                      : null,
                )
              else
                FilledButton.icon(
                  onPressed: () => _openSearchEntity(type, item),
                  icon: const Icon(Icons.arrow_forward_rounded),
                  label: const Text('Open'),
                ),
              if (canPlay)
                IconButton(
                  tooltip: 'Like $title',
                  onPressed: () => widget.onLike(normalizeTrack(item)),
                  icon: Icon(
                    _isLiked(item) ? Icons.favorite : Icons.favorite_border,
                  ),
                ),
              if (canPlay && widget.onAddToPlaylist != null)
                IconButton(
                    tooltip: 'Add $title to playlist',
                    onPressed: () =>
                        widget.onAddToPlaylist!(normalizeTrack(item)),
                    icon: const Icon(songPlaylistIcon)),
            ],
          );
        },
      );

  Widget _searchSong(Map<String, dynamic> item, {int? number}) => LayoutBuilder(
        key: ValueKey(identity('tracks', item)),
        builder: (context, bounds) {
          final track = normalizeTrack(item), wide = bounds.maxWidth >= 620;
          final title = '${item['title'] ?? ''}',
              artist = '${item['artist'] ?? item['channel'] ?? ''}';
          final album = '${item['album'] ?? ''}',
              albumId = '${item['album_id'] ?? ''}';
          final playable =
              extractTrackId(track) != null && track['playable'] != false;
          return BrowseTrackRow(
            number: number,
            title: title,
            artist: artist,
            duration: _songLength(item),
            albumTitle: [album, catalogReleaseDate(item)]
                .where((value) => value.isNotEmpty)
                .join(' · '),
            artwork: HomeArtwork(
                api: widget.api, item: track, kind: 'track', size: 46),
            onTap: playable ? () => _playSearchSelection(track) : null,
            album: TextButton(
              style: TextButton.styleFrom(
                alignment: Alignment.centerLeft,
              ),
              onPressed:
                  albumId.isEmpty ? null : () => open('album', albumId, album),
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(album, maxLines: 1, overflow: TextOverflow.ellipsis),
                    if (catalogReleaseDate(item).isNotEmpty)
                      Text(catalogReleaseDate(item),
                          style: const TextStyle(
                              fontSize: 10, color: NeatieDesign.muted)),
                  ]),
            ),
            actions: [
              if (wide)
                IconButton(
                  tooltip: 'Like $title',
                  onPressed: playable ? () => widget.onLike(track) : null,
                  icon: Icon(
                    _isLiked(track) ? Icons.favorite : Icons.favorite_border,
                    size: 20,
                  ),
                ),
              NeatiePlayButton(
                label: 'Play $title',
                onPressed: playable ? () => _playSearchSelection(track) : null,
              ),
              IconButton(
                tooltip: 'Options for $title',
                onPressed: () => _trackOptions(track),
                icon: const Icon(Icons.more_horiz, size: 20),
              ),
            ],
          );
        },
      );

  Widget homeRow(Map<String, dynamic> row) {
    final kind = _homeType(row);
    final rowTitle = '${row['title'] ?? ''}';
    final items = maps(row['items']);
    if (kind == 'track' && row['kind'] == 'todays_pick' && items.isNotEmpty) {
      final track = normalizeTrack(items.first);
      return HomePickCard(
        api: widget.api,
        track: track,
        onPlay: extractTrackId(track) == null || track['playable'] == false
            ? null
            : () => unawaited(
                  widget.player.startQueue(
                    items.map(normalizeTrack).toList(),
                    0,
                    rowTitle.isEmpty ? "Today's Pick" : rowTitle,
                  ),
                ),
      );
    }
    if (kind == 'album' ||
        kind == 'artist' ||
        kind == 'mix' ||
        kind == 'radio') {
      if (items.isEmpty) return const SizedBox.shrink();
      final prominent = row['kind'] == 'made_for_you';
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SectionHeading(
            title: prominent ? 'Your rotation' : rowTitle,
            action: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (items.length > 3 || row['has_more'] == true)
                  BrowseMoreButton(
                    label: 'View all $rowTitle',
                    onPressed: () => _openHomeShelf(row),
                  ),
              ],
            ),
          ),
          LayoutBuilder(
            builder: (context, bounds) {
              final width = NeatieDesign.isMobile(context)
                  ? (bounds.maxWidth * .41).clamp(126.0, 172.0).toDouble()
                  : prominent ? _rotationWidth(bounds.maxWidth) : 202.0;
              final height = kind == 'artist'
                  ? 216.0
                  : width -
                      (NeatieDesign.isMobile(context) ? 14 : 38) +
                      (kind == 'mix' ? 128 : 118) +
                      (MediaQuery.textScalerOf(context).scale(16) / 16 - 1)
                              .clamp(0.0, double.infinity) *
                          100;
              return SizedBox(
                height: height,
                child: ListView.builder(
                  key: PageStorageKey(
                    'home-collection:$kind:${row['id'] ?? row['kind'] ?? rowTitle}',
                  ),
                  scrollDirection: Axis.horizontal,
                  itemCount: items.length,
                  itemBuilder: (context, index) => _homeCollectionCard(
                    kind,
                    items[index],
                    width: kind == 'artist' ? null : width,
                  ),
                ),
              );
            },
          ),
        ],
      );
    }
    final tracks = MusicApi.tracks(items);
    if (tracks.isEmpty) return const SizedBox.shrink();
    if (row['kind'] == 'because_you_played') {
      return _moreLike(row, tracks);
    }
    if (row['kind'] == 'trending') {
      return HomeChartShelf(
        api: widget.api,
        tracks: tracks,
        onPlay: (index) => _playHomeShelfTrack(row, tracks, index, rowTitle),
        onOpen: tracks.length > 3 || row['has_more'] == true
            ? () => _openHomeShelf(row)
            : null,
      );
    }
    return _trackStrip(rowTitle, tracks, row: row);
  }

  static const _moreLikeTitle = 'More Like Your Plays';

  String? _listeningReason(Map<String, dynamic> song) {
    if (song['listening_seed_title'] case final String title when title.isNotEmpty) {
      return 'Similar to $title';
    }
    if (song['related_to_artist'] case final String artist when artist.isNotEmpty) {
      return 'Related to $artist';
    }
    return null;
  }

  Widget _moreLike(Map<String, dynamic> row, List<Map<String, dynamic>> tracks) {
    // A short edition is still a listening shelf. Keep its ranked order and
    // let the existing tab loader fetch more, without claiming stream readiness.
    tracks = tracks.where((t) => t['playable'] != false && t['isHidden'] != true).toList();
    if (tracks.isEmpty) return const SizedBox.shrink();

    return ListeningMixShelf(
      desktop: widget.home && NeatieDesign.desktopHome(context),
      key: ValueKey((widget.api.userScopeId, row['id'], tracks.map(extractTrackId).join('|'))),
      api: widget.api,
      title: _moreLikeTitle,
      onExpand: (items) => _openHomeShelf({...row,'items':items,'has_more':false}),
      tracks: tracks,
      anchors: [
        ...?widget.listeningHistory?.call(),
        for (final history in maps(data['rows']))
          if (const {'last_played', 'frequently_listened'}.contains(history['kind']))
            ...MusicApi.tracks(history['items']),
        ...widget.api.knownTracks,
        ...widget.likedTracks,
      ],
      onPlay: (track) => _playHomeShelfTrack(row, [track], 0, _moreLikeTitle),
      isLiked: _isLiked,
      onLike: widget.onLike,
      onMenu: _trackOptions,
      caption: _listeningReason,
    );
  }

  double _rotationWidth(double width) =>
      width >= 700 ? 216 : (width * .48).clamp(150.0, 176.0);

  List<({List<String> urls, double size})> _warmArtwork(double width, int limit) {
    final result = <({List<String> urls, double size})>[];
    var target = result;
    final sections = <List<({List<String> urls, double size})>>[];
    void add(Map<String, dynamic> item, String kind, double size) {
      final urls = widget.api.artworkUrls(item, kind);
      if (urls.isNotEmpty) target.add((urls: urls, size: size));
    }

    if (widget.home) {
      for (final row in _visibleHomeRows(data)) {
        target = <({List<String> urls, double size})>[];
        sections.add(target);
        final kind = _homeType(row);
        final limit = kind == 'track' && row['kind'] != 'trending' ? 4 : 3;
        for (final item in maps(row['items']).take(limit)) {
          final tracks =
              kind == 'mix' ? MusicApi.tracks(item['tracks'] ?? item['items']) : const [];
          if (kind == 'mix' && tracks.isNotEmpty) {
            // The visible collage owns its small tiles.
            continue;
          } else {
            add(
                item,
                kind,
                kind == 'track'
                    ? row['kind'] == 'todays_pick'
                        ? (width < 580 ? 72 : 96)
                        : row['kind'] == 'trending'
                            ? HomeChartShelf.artworkSize(width)
                            : 44
                    : kind == 'artist'
                        ? 116
                        : row['kind'] == 'featured_new_albums'
                            ? width < 520
                                ? 112
                                : 240
                            : 164);
          }
        }
      }
      // Give early shelves a slot before warming a second image for any shelf.
      for (var depth = 0; result.length < limit; depth++) {
        var added = false;
        for (final section in sections) {
          if (depth < section.length && result.length < limit) {
            result.add(section[depth]);
            added = true;
          }
        }
        if (!added) break;
      }
    } else {
      for (final type in ['tracks', 'artists', 'albums', 'similar_artists']) {
        if (type == 'tracks' && data['top_result'] is Map) {
          final top = data['top_result'] as Map;
          if (top['item'] is Map)
            add(
                Map<String, dynamic>.from(top['item'] as Map),
                '${top['entity_type'] ?? 'track'}',
                MediaQuery.sizeOf(context).width < 600 ? 92 : 164);
        }
        for (final item in maps(data[type]).take(3)) {
          add(
              item,
              type == 'tracks'
                  ? 'track'
                  : type == 'albums'
                      ? 'album'
                      : 'artist',
              type == 'tracks'
                  ? 46
                  : type == 'albums'
                      ? 144
                      : 116);
        }
      }
    }
    return result.take(limit).toList();
  }

  @override
  Widget build(BuildContext context) {
    return BrowsePageStack(children: [
      _buildCatalog(),
      for (var i = 0; i < _detailEntries.length; i++)
        _buildDetail(_detailEntries[i], i == _detailEntries.length - 1),
    ]);
  }

  Widget _buildDetail(_DetailEntry entry, bool visible) {
    final selected = entry.destination;
    if (selected.kind == 'home_shelf' && _homeShelf != null)
      return _homeShelfPage(_homeShelf!);
    if (selected.kind == 'collection') {
      return Scaffold(
        appBar: AppBar(
          title: Text(selected.title),
          leading: IconButton(
            icon: const Icon(Icons.arrow_back),
            tooltip: 'Back',
            onPressed: _closeDetail,
          ),
        ),
        body: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Row(
              children: [
                HomeArtwork(
                  api: widget.api,
                  item: _collectionDetailItem,
                  kind: _collectionDetailKind,
                  size: MediaQuery.sizeOf(context).width >= 850 ? 184 : 112,
                ),
                const SizedBox(width: 18),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        selected.title,
                        style: NeatieDesign.display(
                          MediaQuery.sizeOf(context).width >= 850 ? 40 : 28,
                        ),
                      ),
                      const SizedBox(height: 6),
                      if (_collectionDetailTracks.isNotEmpty || _collectionDetailKind != 'community')
                        Text(_collectionDetailKind == 'community' && _communityDetailOffset != null
                            ? '${_collectionDetailTracks.length} songs loaded'
                            : _mixSummary(_collectionDetailTracks, inside: true)),
                      if (_collectionDetailKind == 'community')
                        Text([
                          '${_collectionDetailItem['author'] ?? ''}',
                          'YouTube Music',
                        ].where((value) => value.isNotEmpty).join(' · ')),
                      if ('${_collectionDetailItem['description'] ?? ''}'
                          .isNotEmpty)
                        Text(
                          '${_collectionDetailItem['description']}',
                          maxLines: 3,
                          overflow: TextOverflow.ellipsis,
                        ),
                    ],
                  ),
                ),
                if (_collectionDetailKind == 'mix' &&
                    _collectionDetailItem['source'] is String)
                  IconButton(
                    tooltip: 'Chart information',
                    icon: const Icon(Icons.info_outline, size: 18),
                    onPressed: () => showDialog<void>(
                      context: context,
                      builder: (context) => AlertDialog(
                        title: const Text('Chart information'),
                        content: Text([
                          _collectionDetailItem['source'],
                          if (_collectionDetailItem['edition'] case final String edition
                              when edition.isNotEmpty) edition,
                        ].join(' · ')),
                      ),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 18),
            if (_collectionDetailTracks.isNotEmpty)
              Align(
                alignment: Alignment.centerLeft,
                child: NeatiePlayButton(
                  label: 'Play all',
                  onPressed: () => unawaited(
                    widget.player.startQueue(
                      _collectionDetailTracks,
                      0,
                      selected.title,
                    ),
                  ),
                ),
              ),
            const SizedBox(height: 14),
            HomeTrackStrip(
                api: widget.api,
                tracks: _collectionDetailTracks,
                onMenu: _trackOptions,
                onPlay: (index) => unawaited(widget.player.startQueue(
                    _collectionDetailTracks, index, selected.title))),
            if (_collectionDetailKind == 'community') ...[
              if (_communityDetailLoading)
                const Center(child: NeatieLoading(label: 'Loading playlist'))
              else ...[
                if (_communityDetailError case final message?)
                  Text(message, textAlign: TextAlign.center),
                if (_communityDetailOffset != null)
                  TextButton(
                    onPressed: _loadCommunityDetail,
                    child: Text(_communityDetailError == null ? 'Load more' : 'Retry'),
                  ),
              ],
            ],
          ],
        ),
      );
    }
    return CatalogDetail(
        key: ValueKey('${selected.kind}:${selected.id}'),
        active: visible && widget.active && widget.foreground && widget.motionActive,
        api: catalog,
        initialItem: entry.seed,
        artworkOrigin: entry.origin,
        id: selected.id,
        kind: selected.kind,
        title: selected.title,
        player: widget.player,
        onLike: widget.onLike,
        isLiked: _isLiked,
        onTrackOptions: _trackOptions,
        onAddToPlaylist: widget.onAddToPlaylist,
        isAlbumSaved: (album) => widget.savedAlbums.any(
            (item) => catalogAlbumId(item) == catalogAlbumId(album)),
        onSaveAlbum: widget.onSaveAlbum,
        following: widget.followedArtists.any((artist) => artist['id'] == selected.id),
        onFollow: widget.onFollowArtist,
        onOpen: open,
        onBack: _closeDetail,
      );
  }

  Widget _buildCatalog() {
    final correction = data['query_correction'] as Map?;
    final signals = widget.home
        ? widget.homeSignals?.call() ?? const <String, dynamic>{}
        : const <String, dynamic>{};
    final rows = widget.home
        ? _orderedHomeRows(data,
            recent: maps(signals['last_played_tracks'] ?? signals['recent_track_snapshots']),
            frequent: maps(signals['top_track_snapshots']))
        : maps(data['rows']);
    if (widget.home &&
        !homePaintReported &&
        (rows.isNotEmpty ||
            error != null ||
            (submitted && !busy && !_homePreparing(data)))) {
      final version = generation;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted || version != generation || homePaintReported) return;
        homePaintReported = true;
        widget.onHomePainted?.call();
      });
    }
    final albumKeys = <String>{};
    final heroAlbums = [
      for (final row in rows)
        if (row['kind'] == 'featured_new_albums' ||
            (!rows.any((r) => r['kind'] == 'featured_new_albums') &&
                _homeType(row) == 'album'))
          ...maps(row['items']),
    ]
        .where(
          (album) => albumKeys.add(
            _homeDetailId(album, 'album').isNotEmpty
                ? _homeDetailId(album, 'album')
                : identity('album', album),
          ),
        )
        .toList();
    if (widget.home)
      PageStorage.maybeOf(context)?.writeState(
        context,
        _homeDiagnostics,
        identifier: 'discovery-lanes:${widget.api.homeRequestScopeId}',
      );
    final selectedLane = widget.home
        ? 'all'
        : (_availableLanes.contains(homeLane) ? homeLane : 'all');
    final initial = <String, List<Map<String, dynamic>>>{};
    final displayed = <String>{};
    for (final entry in surfaces.entries) {
      if (entry.key == 'results' && data['tracks'] is List) continue;
      if (const {'artist_tracks', 'similar_artists', 'artist_albums', 'related_albums'}
          .contains(entry.key))
        continue;
      for (final item in maps(data[entry.key])) {
        if (displayed.add(identity(entry.value, item)))
          initial.putIfAbsent(entry.value, () => []).add(item);
      }
    }
    final top = data['top_result'] is Map
        ? Map<String, dynamic>.from(data['top_result'] as Map)
        : null;
    final topItem = top?['item'] is Map
        ? Map<String, dynamic>.from(top!['item'] as Map)
        : null;
    final topType =
        top == null ? '' : (top['entity_type'] ?? 'track').toString();
    final topSurface = topType == 'artist'
        ? 'artists'
        : topType == 'album'
            ? 'albums'
            : 'tracks';
    final lead = data['lead_artist'] is Map
        ? Map<String, dynamic>.from(data['lead_artist'] as Map)
        : null;
    final containingAlbum = data['containing_album'] is Map
        ? Map<String, dynamic>.from(data['containing_album'] as Map)
        : null;
    final topKey = topItem == null ? '' : identity(topSurface, topItem);
    for (final type in initial.keys.toList()) {
      initial[type] = initial[type]!.where((item) {
        final key = identity(type, item);
        if (key == topKey) return false;
        return true;
      }).toList();
    }
    final hasResults = query.text.trim().isNotEmpty && (
            initial.values.any((items) => items.isNotEmpty) ||
            extras.isNotEmpty ||
            maps(data['artist_tracks']).isNotEmpty ||
            topItem != null ||
            lead != null ||
            containingAlbum != null ||
            maps(data['playlists']).isNotEmpty);
    final hasSearchResult = filter == 'all'
        ? hasResults
        : maps(data[filter]).isNotEmpty ||
            (filter == 'tracks' && maps(data['artist_tracks']).isNotEmpty) ||
            (filter == 'artists' && lead != null) ||
            (filter == 'albums' && containingAlbum != null) ||
            (topSurface == filter && topItem != null);
    final pendingSurfaces =
        (data['diagnostics'] as Map?)?['search_pending_surfaces'] as List? ??
            const [];
    final selectedPending = filter == 'all'
        ? pendingSurfaces.isNotEmpty
        : pendingSurfaces.contains(filter);
    final exhaustedSurfaces =
        (data['diagnostics'] as Map?)?['search_exhausted_surfaces'] as List? ??
            const [];
    final selectedExhausted = filter == 'all'
        ? exhaustedSurfaces.isNotEmpty
        : exhaustedSurfaces.contains(filter);
    if (!widget.home && hasSearchResult && !busy && error == null &&
        _searchPageTypes.any((type) => (pagination[type] as Map?)?['has_more'] == true)) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _continueSearchOnScroll();
      });
    }
    final policy = widget.api.preparationPolicy();
    final desktopHome = widget.home && NeatieDesign.desktopHome(context);
    final horizontalPadding = desktopHome ? NeatieDesign.homePadding(context)
        : widget.home ? mobileHomePadding(context)
        : NeatieDesign.isMobile(context) ? 16.0 : 36.0;
    final preparingFirst = widget.home && !_hasHomeRows(data) &&
        error == null && (busy || _homePreparing(data));
    final homeRows = widget.home
        ? groupRotationRows(rows, publicCards: _publicCollections, familiar: [..._homeLikes, ..._quickPlay])
        : const <Map<String, dynamic>>[];
    final featured = rows.any((r) => r['kind'] == 'featured_new_albums');
    final likedShelf = _likesShelf();
    final hero = HomeAlbumHero(
      key: const ValueKey('home-album-hero'),
      desktop: desktopHome,
      api: widget.api,
      albums: heroAlbums,
      active: homeActive && widget.motionActive && detail == null,
      onOpen: (album) => _openHomeItem('album', album),
      onArtworkOpen: (album, rect) => open(
        'album', _homeDetailId(album, 'album'),
        '${album['title'] ?? album['name'] ?? ''}',
        seed: album, origin: rect,
      ),
      onPlay: _playHomeAlbum,
    );
    final warmArtwork = widget.active && widget.foreground &&
        widget.motionActive && !widget.player.busy &&
        policy != PreparationPolicy.dataSaver;
    return LayoutBuilder(builder: (context, bounds) => ArtworkWarmup(
        enabled: warmArtwork,
        items: warmArtwork
            ? _warmArtwork(bounds.maxWidth - 2 * horizontalPadding,
                policy == PreparationPolicy.balanced ? 12 : 6)
            : const [],
        child: PageEntrance(
          active: true,
          duration: const Duration(milliseconds: 420),
          child: ListView(
            key: PageStorageKey(
                'catalog:${widget.api.userScopeId}:${widget.home ? 'home' : 'search'}'),
            controller: _catalogScroll,
            scrollCacheExtent: const ScrollCacheExtent.pixels(700),
            padding: EdgeInsets.fromLTRB(
              horizontalPadding,
              0,
              horizontalPadding,
              36,
            ),
            children: [
              if (!widget.home) ...[
                SizedBox(height: NeatieDesign.isMobile(context) ? 8 : 20),
                Semantics(
                  label: 'Search songs',
                  child: TextField(
                    controller: query,
                    focusNode: _activeInputFocus,
                    onChanged: _queryChanged,
                    textInputAction: TextInputAction.search,
                    onSubmitted: (_) => load(manualSearch: true),
                    decoration: InputDecoration(
                      contentPadding: const EdgeInsets.symmetric(
                        horizontal: 20,
                        vertical: 24,
                      ),
                      prefixIcon: const Icon(Icons.search_rounded),
                      suffixIcon: IconButton(
                        tooltip: query.text.isEmpty ? 'Search' : 'Clear search',
                        onPressed: query.text.isEmpty
                            ? () => load(manualSearch: true)
                            : _clearSearchInput,
                        icon:
                            SearchFieldActionIcon(clear: query.text.isNotEmpty),
                      ),
                    ),
                  ),
                ),
                const SizedBox(height: 18),
                if (suggestions.isNotEmpty &&
                    query.text.trim().isNotEmpty &&
                    (busy || displayedQuery != query.text.trim()))
                  EditorialSurface(
                    child: Material(
                      color: Colors.transparent,
                      child: Column(
                        children: [
                          for (final suggestion in suggestions)
                            _suggestionTile(suggestion),
                        ],
                      ),
                    ),
                  ),
                if (query.text.trim().isEmpty &&
                    _availableLanes.length > 1) ...[
                  const SectionHeading(title: 'Explore a mood'),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      for (final lane in _availableLanes)
                        ChoiceChip(
                          label: Text(
                            lane == 'all'
                                ? 'All'
                                : '${lane[0].toUpperCase()}${lane.substring(1)}',
                          ),
                          selected: selectedLane == lane,
                          onSelected: (_) => setState(() => homeLane = lane),
                        ),
                    ],
                  ),
                  if (selectedLane != 'all')
                    homeRow({
                      'kind': 'discoveries',
                      'item_type': 'track',
                      'title':
                          'Explore ${selectedLane[0].toUpperCase()}${selectedLane.substring(1)}',
                      'items': _laneItems(selectedLane, 'tracks'),
                    }),
                ],
                if (query.text.trim().isEmpty &&
                    history.entries.isNotEmpty) ...[
                  SectionHeading(
                    title: 'Recent searches',
                    action: TextButton(
                      onPressed: () => setState(() => history.clear()),
                      child: const Text('Clear'),
                    ),
                  ),
                  for (final entry in history.entries.take(8))
                    ListTile(
                      leading: entry['track'] is Map
                          ? HomeArtwork(
                              api: widget.api,
                              item: Map<String, dynamic>.from(entry['track']),
                              kind: 'track',
                              size: 40,
                            )
                          : const Icon(Icons.history),
                      title: Text(
                        entry['track'] is Map
                            ? '${entry['track']['title'] ?? entry['query']}'
                            : '${entry['query']}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      subtitle: entry['track'] is Map
                          ? Text(
                              '${entry['track']['artist'] ?? entry['track']['channel'] ?? entry['query']}',
                            )
                          : null,
                      onTap: () => _selectSuggestion({
                        'text': entry['query'],
                        'track': entry['track'],
                        'direct_play': entry['track'] != null,
                      }),
                      trailing: IconButton(
                        tooltip: 'Remove recent search',
                        icon: const Icon(Icons.close),
                        onPressed: () =>
                            setState(() => history.remove('${entry['query']}')),
                      ),
                    ),
                ],
                if (hasResults) Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final type in ['all', ...labels.keys])
                      ChoiceChip(
                        label: Text(type == 'all' ? 'Top' : labels[type]!),
                        selected: filter == type,
                        onSelected: (_) => _selectFilter(type),
                      ),
                  ],
                ),
              ],
              if (busy && !widget.home)
                const Padding(
                  padding: EdgeInsets.only(top: 18),
                  child: NeatieLoading(
                    label: 'Finding your music',
                    showLabel: true,
                  ),
                ),
              if (error != null) ...[
                Text(error!),
                TextButton(
                  onPressed: () => load(refresh: !widget.home),
                  child: const Text('Retry'),
                ),
              ],
              if (correction != null) ...[
                Text('Showing results for ${correction['corrected']}'),
                TextButton(
                  onPressed: () {
                    query.text = '${correction['original']}';
                    unawaited(load(autoCorrect: false));
                  },
                  child: Text('Search instead for ${correction['original']}'),
                ),
              ],
              if (!widget.home && data['search_preference'] is Map)
                const Padding(
                  padding: EdgeInsets.only(top: 8),
                  child: Text('Based on your previous selection'),
                ),
              if (widget.home) ...[
                if (selectedLane == 'all')
                  PageStorage(bucket: _shelfStorage, child: DesktopHome(
                    api: widget.api,
                    rows: homeRows,
                    mobile: !desktopHome,
                    featured: featured && heroAlbums.isNotEmpty ? hero : null,
                    quick: _quickPlay.isEmpty ? null : _quickShelf(desktop: desktopHome),
                    likes: _homeLikes,
                    community: _communityPicks,
                    communityFallback: _communityLoaded || _communityUnavailable ? _communityShelf() : null,
                    onMenu: _trackOptions,
                    onPlay: (row, tracks, i) => _playHomeShelfTrack(row, tracks, i, '${row['title'] ?? ''}'),
                    onLike: widget.onLike,
                    isLiked: _isLiked,
                    open: (kind, item) => kind == 'community'
                        ? _openCommunityPlaylist(item) : _openHomeItem(kind, item),
                    playLikes: likedShelf.onPlay,
                    openLikes: likedShelf.onOpen,
                    shuffleLikes: likedShelf.onShuffle,
                    renderRow: homeRow,
                    openShelf: _openHomeShelf,
                  )),
                for (final row in rows.where((r) => r['kind'] == 'guest_chart'))
                  homeRow(row),
                if (preparingFirst)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 16),
                    child: LinearProgressIndicator(
                      minHeight: 2,
                      semanticsLabel: 'Preparing personalized recommendations',
                    ),
                  ),
                if (!preparingFirst && !busy && error == null && rows.isEmpty)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 24),
                    child: Column(
                      children: [
                        Text(_homeEmptyMessage(), textAlign: TextAlign.center),
                        const SizedBox(height: 8),
                        TextButton(
                          onPressed: () => load(),
                          child: const Text('Retry Home'),
                        ),
                      ],
                    ),
                  ),
                if (selectedLane != 'all') ...[
                  homeRow({
                    'kind': 'discoveries',
                    'item_type': 'track',
                    'title': 'Discoveries',
                    'items': _laneItems(selectedLane, 'tracks'),
                  }),
                  if (_laneItems(selectedLane, 'albums').isNotEmpty)
                    homeRow({
                      'item_type': 'album',
                      'title': 'Albums',
                      'items': _laneItems(selectedLane, 'albums'),
                    }),
                  if (_laneItems(selectedLane, 'artists').isNotEmpty)
                    homeRow({
                      'item_type': 'artist',
                      'title': 'Artists to explore',
                      'items': _laneItems(selectedLane, 'artists'),
                    }),
                ],
              ] else ...[
                if (submitted &&
                    !busy &&
                    error == null &&
                    !hasSearchResult) ...[
                  Text(
                    selectedPending && !enrichmentStopped
                        ? 'Still finding matches…'
                        : selectedExhausted ||
                                enrichmentStopped ||
                                (data['diagnostics'] as Map?)?['search_outcome'] ==
                                    'provider_unavailable'
                            ? 'Search could not finish. Try again.'
                            : 'No results found.',
                  ),
                  if (!selectedPending || enrichmentStopped)
                    Align(
                      alignment: Alignment.centerLeft,
                      child: TextButton.icon(
                        onPressed: () => load(refresh: true),
                        icon: const Icon(Icons.refresh_rounded),
                        label: const Text('Retry search'),
                      ),
                    ),
                ],
                if (hasSearchResult)
                  _searchResults(initial, topSurface, topItem, lead, containingAlbum),
              ],
            ],
          ),
        )));
  }

  String _homeEmptyMessage() {
    if (error != null) return error!;
    final diagnostics =
        data['diagnostics'] is Map ? data['diagnostics'] as Map : const {};
    final action = '${data['feed_action'] ?? diagnostics['feed_action'] ?? ''}';
    final state =
        '${diagnostics['artifact_status'] ?? diagnostics['preparation_state'] ?? ''}'
            .toLowerCase();
    if (action == 'preparing_initial' ||
        state.contains('prepar') ||
        diagnostics['queue_build_inflight'] == true) {
      return 'Your Home feed is being prepared. This can take a little while.';
    }
    if (error != null || state.contains('fail') || state.contains('error')) {
      return 'Home could not load right now. Please retry.';
    }
    return 'Your Home feed is empty. Listen to a few songs, then retry.';
  }

  @override
  void dispose() {
    widget.player.removeListener(_playbackSelectionChanged);
    _familiarRetry?.cancel();
    _communityRefresh?.cancel();
    homeRetry?.cancel();
    _cancelSearchRequests();
    generation++;
    poll?.cancel();
    homePoll?.cancel();
    homePrepare?.cancel();
    searchDebounce?.cancel();
    query.dispose();
    _inputFocus.dispose();
    _catalogScroll.dispose();
    _publicCollectionsPoll?.cancel();
    super.dispose();
  }
}

class _RelatedSearchReleases extends StatefulWidget {
  const _RelatedSearchReleases({
    super.key,
    required this.load,
    required this.buildResults,
  });

  final Future<List<Map<String, dynamic>>> Function()? load;
  final Widget Function(List<Map<String, dynamic>>) buildResults;

  @override
  State<_RelatedSearchReleases> createState() => _RelatedSearchReleasesState();
}

class _RelatedSearchReleasesState extends State<_RelatedSearchReleases> {
  Future<List<Map<String, dynamic>>>? _releases;

  @override
  void initState() {
    super.initState();
    _releases = widget.load?.call();
  }

  @override
  void didUpdateWidget(covariant _RelatedSearchReleases old) {
    super.didUpdateWidget(old);
    if (old.load == null && widget.load != null) {
      _releases ??= widget.load!.call();
    }
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<List<Map<String, dynamic>>>(
      future: _releases,
      builder: (context, snapshot) => widget.buildResults(snapshot.data ?? const []));
}
