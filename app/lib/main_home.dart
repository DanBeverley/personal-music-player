import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'home_screen_controller.dart';
import 'logic/audio_provider.dart';
import 'logic/audio_provider_history.dart';
import 'logic/audio_provider_queue.dart';
import 'logic/audio_provider_recommendation.dart';
import 'logic/auth_provider.dart';
import 'logic/collection_likes_provider.dart';
import 'logic/details_provider.dart';
import 'logic/playlist_provider.dart';
import 'logic/search_provider.dart';
import 'logic/song_match_provider.dart';
import 'main_details.dart';
import 'main_player.dart';
import 'navigation/player_navigation.dart';
import 'screens/assistant_screen.dart';
import 'screens/charts_screen.dart';
import 'screens/new_releases_screen.dart';
import 'screens/personal_mix_detail_screen.dart';
import 'screens/playlist_detail_screen.dart';
import 'screens/radio_detail_screen.dart';
import 'screens/recommendation_row_detail_screen.dart';
import 'ui/app_theme_tokens.dart';
import 'widgets/home/neatie_home_sections.dart';
import 'widgets/home/recent_search_history_section.dart';
import 'widgets/home/search_surface_widgets.dart';
import 'widgets/home/song_match_widgets.dart';
import 'widgets/home/track_menu_button.dart';
import 'widgets/playlist/add_to_playlist_dialog.dart';
import 'widgets/track_list_skeleton.dart';

const _accentGrey = neatieActive;
const _surfaceGreyAlt = neatieGlass;

class HomeScreen extends ConsumerStatefulWidget {
  final bool searchOnly;
  final HomeScreenController? controller;
  final VoidCallback? onOpenSearchTab;
  final VoidCallback? onOpenProfileTab;

  const HomeScreen({
    super.key,
    this.searchOnly = false,
    this.controller,
    this.onOpenSearchTab,
    this.onOpenProfileTab,
  });

  @override
  ConsumerState<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends ConsumerState<HomeScreen> {
  final TextEditingController _urlController = TextEditingController();
  final FocusNode _searchFocusNode = FocusNode();
  final ScrollController _homeScrollController = ScrollController();
  final int _radioColorSeed = math.Random().nextInt(1 << 30);
  bool _isSearching = false;
  bool _isProgrammaticSearchTextChange = false;
  bool _hasSubmittedSearch = false;
  String _submittedSearchQuery = '';
  bool _refreshRecommendationsOnSearchExit = false;
  String _lastSearchRecommendationQuery = '';
  List<String> _lastSearchRecommendationArtistHints = const <String>[];
  List<Map<String, dynamic>> _lastSearchRecommendationAnchorTracks =
      const <Map<String, dynamic>>[];
  Future<void> _pendingSearchIntentWrite = Future<void>.value();
  bool _isClearingSearch = false;
  Timer? _suggestDebounce;
  final Set<String> _recordedHomeTabTaps = <String>{};
  NeatieHomeTab _selectedHomeTab = NeatieHomeTab.all;
  String _selectedSearchTab = 'Top';
  List<String> _recentSearchHistory = const <String>[];
  List<RecentSearchPick> _recentSearchPicks = const <RecentSearchPick>[];
  bool _isRecentSearchHistoryLoading = false;
  int _lastSongMatchPresentationToken = 0;
  bool _isSongMatchSheetOpen = false;
  int _lastFocusSearchRequestId = 0;
  int _lastShowHomeFeedRequestId = 0;
  int _lastHandleBackRequestId = 0;
  int _lastOpenSongMatchRequestId = 0;
  bool _isLoadingHomeQuietPicks = false;

  @override
  void initState() {
    super.initState();
    _isSearching = widget.searchOnly;
    widget.controller?.addListener(_handleControllerChanged);
    _homeScrollController.addListener(_handleHomeScroll);
    unawaited(_loadRecentSearchHistory());
    _urlController.addListener(() {
      if (_isClearingSearch || _isProgrammaticSearchTextChange) {
        return;
      }
      final text = _urlController.text.trim();
      if (mounted) {
        setState(() {
          if (_hasSubmittedSearch && text != _submittedSearchQuery) {
            _hasSubmittedSearch = false;
            _submittedSearchQuery = '';
            _selectedSearchTab = 'Top';
          }
        });
      }
      if (!_hasSubmittedSearch &&
          text.isNotEmpty &&
          ref.read(searchPageProvider).requestState != 'idle') {
        ref.read(searchPageProvider.notifier).clear();
      }
      _syncControllerCanHandleBack();
      if (text.isNotEmpty) {
        _suggestDebounce?.cancel();
        _suggestDebounce = Timer(const Duration(milliseconds: 280), () {
          if (mounted) {
            ref.read(suggestProvider.notifier).fetchSuggestions(
                  text,
                  recentTracks: ref.read(lastPlayedProvider),
                );
          }
        });
      } else if (text.isEmpty) {
        _suggestDebounce?.cancel();
        ref.read(suggestProvider.notifier).clear();
        ref.read(searchPageProvider.notifier).clear();
        if (widget.searchOnly) {
          _setSearchMode(true);
        } else if (_isSearching) {
          _setSearchMode(false);
        }
      }
    });
    _searchFocusNode.addListener(() {
      if (!mounted || !_searchFocusNode.hasFocus) return;
      _syncControllerCanHandleBack();
    });
    if (widget.searchOnly) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        _searchFocusNode.requestFocus();
      });
    }
    _syncControllerCanHandleBack();
  }

  @override
  void didUpdateWidget(covariant HomeScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.controller != widget.controller) {
      oldWidget.controller?.removeListener(_handleControllerChanged);
      widget.controller?.addListener(_handleControllerChanged);
      _syncControllerCanHandleBack();
    }
  }

  void _setSearchMode(bool value) {
    final nextValue = widget.searchOnly ? true : value;
    if (_isSearching == nextValue) {
      return;
    }
    setState(() => _isSearching = nextValue);
    _syncControllerCanHandleBack();
  }

  @override
  void dispose() {
    widget.controller?.removeListener(_handleControllerChanged);
    _suggestDebounce?.cancel();
    _homeScrollController
      ..removeListener(_handleHomeScroll)
      ..dispose();
    _urlController.dispose();
    _searchFocusNode.dispose();
    super.dispose();
  }

  void _handleControllerChanged() {
    final controllerState = widget.controller?.value;
    if (controllerState == null || !mounted) return;

    if (controllerState.focusSearchRequestId != _lastFocusSearchRequestId) {
      _lastFocusSearchRequestId = controllerState.focusSearchRequestId;
      focusSearch();
    }
    if (controllerState.showHomeFeedRequestId != _lastShowHomeFeedRequestId) {
      _lastShowHomeFeedRequestId = controllerState.showHomeFeedRequestId;
      showHomeFeed();
    }
    if (controllerState.handleBackRequestId != _lastHandleBackRequestId) {
      _lastHandleBackRequestId = controllerState.handleBackRequestId;
      handleSystemBack();
    }
    if (controllerState.openSongMatchRequestId != _lastOpenSongMatchRequestId) {
      _lastOpenSongMatchRequestId = controllerState.openSongMatchRequestId;
      unawaited(
        openSongMatchSheet(
          preferPendingShared: controllerState.preferPendingSharedForSongMatch,
        ),
      );
    }
  }

  void _syncControllerCanHandleBack() {
    widget.controller?.updateCanHandleBack(handleSystemBackCandidate);
  }

  void _handleHomeScroll() {
    if (!_homeScrollController.hasClients) return;
    if (_isSearching) {
      if (_homeScrollController.position.extentAfter > 700 ||
          !_hasSubmittedSearch) {
        return;
      }
      final surface = switch (_selectedSearchTab.toLowerCase()) {
        'artists' => 'artists',
        'albums' => 'albums',
        'playlists' => 'playlists',
        _ => 'tracks',
      };
      unawaited(ref.read(searchPageProvider.notifier).loadMore(surface));
      return;
    }
    if (_selectedHomeTab != NeatieHomeTab.all || _isLoadingHomeQuietPicks) {
      return;
    }
    if (_homeScrollController.position.extentAfter > 900) return;
    final feed = ref.read(recommendationProvider);
    final quietPicks = _feedRowByKind(feed, 'quiet_picks');
    if (quietPicks == null ||
        !quietPicks.hasMore ||
        quietPicks.items.length >= 48) {
      return;
    }
    unawaited(_loadMoreHomeQuietPicks());
  }

  Future<void> _loadMoreHomeQuietPicks() async {
    if (_isLoadingHomeQuietPicks) return;
    if (mounted) setState(() => _isLoadingHomeQuietPicks = true);
    try {
      await ref
          .read(recommendationProvider.notifier)
          .loadMoreRow('quiet_picks');
    } finally {
      if (mounted) setState(() => _isLoadingHomeQuietPicks = false);
    }
  }

  bool _handleHomeScrollNotification(ScrollNotification notification) {
    if (notification.metrics.axis == Axis.vertical) {
      _handleHomeScroll();
    }
    return false;
  }

  String _homeTrackKey(Map<String, dynamic> track) {
    final trackId = extractTrackId(track)?.trim() ?? '';
    if (trackId.isNotEmpty) {
      return 'track:$trackId';
    }
    final title = track['title']?.toString().trim().toLowerCase() ?? '';
    final artist = (track['channel'] ?? track['author'] ?? track['artist'])
            ?.toString()
            .trim()
            .toLowerCase() ??
        '';
    return 'track:$title|$artist';
  }

  List<Map<String, dynamic>> _deriveSearchAnchorTracks(
    Iterable<dynamic> tracks, {
    int limit = 4,
  }) {
    final anchors = <Map<String, dynamic>>[];
    final seen = <String>{};
    for (final rawTrack in tracks) {
      if (rawTrack is! Map) continue;
      final track = normalizeTrack(Map<String, dynamic>.from(rawTrack));
      final key = _homeTrackKey(track);
      if (key.trim().isEmpty || !seen.add(key)) continue;
      anchors.add(track);
      if (anchors.length >= limit) {
        break;
      }
    }
    return anchors;
  }

  List<String> _deriveSearchArtistHints({
    required Iterable<dynamic> trackResults,
    required Iterable<Map<String, dynamic>> artistResults,
  }) {
    final seen = <String>{};
    final hints = <String>[];

    void addHint(String? rawValue) {
      final value = rawValue?.trim() ?? '';
      if (value.isEmpty) return;
      final normalized = value.toLowerCase();
      if (!seen.add(normalized)) return;
      hints.add(value);
    }

    for (final track in trackResults) {
      for (final artist in extractTrackArtists(track)) {
        addHint(artist);
        if (hints.length >= 6) {
          return hints;
        }
      }
    }
    for (final artist in artistResults.take(4)) {
      addHint(artist['name']?.toString());
      if (hints.length >= 6) {
        break;
      }
    }
    return hints;
  }

  void _captureSearchRecommendationContext({
    required String query,
    required Iterable<dynamic> trackResults,
    required Iterable<Map<String, dynamic>> artistResults,
  }) {
    _lastSearchRecommendationQuery = query.trim();
    _lastSearchRecommendationAnchorTracks =
        _deriveSearchAnchorTracks(trackResults);
    _lastSearchRecommendationArtistHints = _deriveSearchArtistHints(
      trackResults: _lastSearchRecommendationAnchorTracks,
      artistResults: artistResults,
    );
    _refreshRecommendationsOnSearchExit =
        _lastSearchRecommendationQuery.isNotEmpty ||
            _lastSearchRecommendationArtistHints.isNotEmpty;
    if (_refreshRecommendationsOnSearchExit) {
      // Queue intent as soon as search succeeds. Waiting for a particular back
      // navigation path allowed valid searches to return home as plain launch.
      ref.read(recommendationProvider.notifier).queueSessionIntent(
            artistHints: List<String>.from(
              _lastSearchRecommendationArtistHints,
            ),
            sessionQueries: _lastSearchRecommendationQuery.isEmpty
                ? const <String>[]
                : <String>[_lastSearchRecommendationQuery],
          );
    }
  }

  void _clearSearchRecommendationContext() {
    _lastSearchRecommendationQuery = '';
    _lastSearchRecommendationArtistHints = const <String>[];
    _lastSearchRecommendationAnchorTracks = const <Map<String, dynamic>>[];
    _refreshRecommendationsOnSearchExit = false;
  }

  Future<void> _loadRecentSearchHistory() async {
    if (_isRecentSearchHistoryLoading) return;
    final cached = peekRecentCloudSearchQueries(limit: 8);
    final cachedPicks = peekRecentSearchPicks(limit: 8);
    if ((cached.isNotEmpty || cachedPicks.isNotEmpty) && mounted) {
      setState(() {
        _recentSearchHistory = cached;
        _recentSearchPicks = cachedPicks;
      });
    }
    _isRecentSearchHistoryLoading = true;
    try {
      final recent = await Future.wait<Object>([
        getRecentCloudSearchQueries(limit: 8),
        getRecentSearchPicks(limit: 8),
      ]);
      if (!mounted) return;
      setState(() {
        _recentSearchHistory = recent[0] as List<String>;
        _recentSearchPicks = recent[1] as List<RecentSearchPick>;
      });
    } finally {
      _isRecentSearchHistoryLoading = false;
    }
  }

  Future<void> _removeRecentSearchPick(RecentSearchPick pick) async {
    await removeRecentSearchPick(pick.key);
    if (!mounted) return;
    await _loadRecentSearchHistory();
  }

  Future<void> _refreshHomeFromSearchContext() async {
    final query = _lastSearchRecommendationQuery.trim();
    final artistHints = List<String>.from(_lastSearchRecommendationArtistHints);
    _clearSearchRecommendationContext();
    final notifier = ref.read(recommendationProvider.notifier);
    notifier.queueSessionIntent(
      artistHints: artistHints,
      sessionQueries: query.isEmpty ? const <String>[] : <String>[query],
    );
    await _pendingSearchIntentWrite;
    // Search intent is a weak signal for the next backend-owned preparation;
    // returning Home must not promote, poll, or rebuild the active feed.
  }

  Future<void> _performSearch(WidgetRef ref, [String? query]) async {
    final q = query ?? _urlController.text.trim();
    if (q.isEmpty) {
      ref.read(searchPageProvider.notifier).clear();
      _setSearchMode(widget.searchOnly);
      return;
    }
    _suggestDebounce?.cancel();
    _isProgrammaticSearchTextChange = true;
    _urlController.text = q;
    _isProgrammaticSearchTextChange = false;
    _searchFocusNode.unfocus();
    setState(() {
      _hasSubmittedSearch = true;
      _submittedSearchQuery = q;
      _selectedSearchTab = 'Top';
    });
    _setSearchMode(true);
    ref.read(suggestProvider.notifier).clear();
    await ref.read(searchPageProvider.notifier).search(q);
    unawaited(_loadRecentSearchHistory());
    final searchPage = ref.read(searchPageProvider);
    if (searchPage.requestState == 'complete' && searchPage.hasResults) {
      _captureSearchRecommendationContext(
        query: q,
        trackResults: searchPage.tracks,
        artistResults: searchPage.artists,
      );
    } else {
      _clearSearchRecommendationContext();
    }
  }

  void _clearSearch({bool refreshRecommendations = true}) {
    _isClearingSearch = true;
    _urlController.clear();
    _isClearingSearch = false;
    _searchFocusNode.unfocus();
    ref.read(suggestProvider.notifier).clear();
    ref.read(searchPageProvider.notifier).clear();
    _hasSubmittedSearch = false;
    _submittedSearchQuery = '';
    _selectedSearchTab = 'Top';
    _setSearchMode(widget.searchOnly);
    if (!widget.searchOnly &&
        refreshRecommendations &&
        _refreshRecommendationsOnSearchExit) {
      _refreshRecommendationsOnSearchExit = false;
      unawaited(_refreshHomeFromSearchContext());
    } else {
      _clearSearchRecommendationContext();
    }
    if (widget.searchOnly) {
      unawaited(_loadRecentSearchHistory());
    }
    _syncControllerCanHandleBack();
  }

  void focusSearch() {
    if (!mounted) return;
    if (!_hasSubmittedSearch && _homeScrollController.hasClients) {
      _homeScrollController.animateTo(
        0,
        duration: const Duration(milliseconds: 240),
        curve: Curves.easeOutCubic,
      );
    }
    _setSearchMode(true);
    unawaited(_loadRecentSearchHistory());
    _syncControllerCanHandleBack();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _searchFocusNode.requestFocus();
      _urlController.selection = TextSelection.fromPosition(
        TextPosition(offset: _urlController.text.length),
      );
    });
  }

  Future<void> openSongMatchSheet({bool preferPendingShared = false}) async {
    if (!mounted || _isSongMatchSheetOpen) return;
    _setSearchMode(true);
    _isSongMatchSheetOpen = true;
    final notifier = ref.read(songMatchProvider.notifier);
    try {
      await showSongMatchOptionsSheet(
        context: context,
        songMatchState: ref.read(songMatchProvider),
        preferPendingShared: preferPendingShared,
        onUsePendingShared: () {
          unawaited(notifier.matchPendingSharedFile());
        },
        onRecordSnippet: () {
          unawaited(notifier.startRecordingSnippet());
        },
        onChooseFile: () {
          unawaited(notifier.pickFileAndMatch());
        },
      );
    } finally {
      _isSongMatchSheetOpen = false;
    }
  }

  Future<void> showHomeFeed() async {
    if (!mounted) return;
    if (widget.searchOnly) return;
    if (_refreshRecommendationsOnSearchExit) {
      ref.read(recommendationProvider.notifier).queueSessionIntent(
            artistHints: List<String>.from(
              _lastSearchRecommendationArtistHints,
            ),
            sessionQueries: _lastSearchRecommendationQuery.trim().isEmpty
                ? const <String>[]
                : <String>[_lastSearchRecommendationQuery.trim()],
          );
    }
    _refreshRecommendationsOnSearchExit = false;
    // Home and Search are retained tabs sharing the backend result provider.
    // Returning Home must not erase the other tab's submitted snapshot.
    _setSearchMode(false);
    if (_homeScrollController.hasClients) {
      _homeScrollController.animateTo(
        0,
        duration: const Duration(milliseconds: 240),
        curve: Curves.easeOutCubic,
      );
    }
    await _pendingSearchIntentWrite;
    if (!mounted) return;
    _syncControllerCanHandleBack();
  }

  Future<void> _refreshContent() async {
    if (_isSearching || widget.searchOnly) {
      await _performSearch(ref);
      return;
    }
    await ref
        .read(recommendationProvider.notifier)
        .refreshFromSignals(forceRefresh: true);
    // These rows are secondary signals. They must never extend the pull
    // spinner after the feed promotion/wait contract has completed.
    unawaited(_refreshSecondaryHomeRows());
  }

  Future<void> _refreshSecondaryHomeRows() async {
    try {
      await Future.wait([
        ref.read(lastPlayedProvider.notifier).loadTracks(forceRefresh: true),
        ref
            .read(frequentlyPlayedProvider.notifier)
            .loadTracks(forceRefresh: true),
      ]);
    } catch (error) {
      debugProxyLog('recommend', 'secondary rows refresh failed=$error');
    }
  }

  bool handleSystemBack() {
    if (widget.searchOnly) {
      if (handleSystemBackCandidate) {
        _clearSearch(refreshRecommendations: false);
        return true;
      }
      return false;
    }
    if (hasActiveSearch) {
      _clearSearch();
      return true;
    }
    return false;
  }

  bool get handleSystemBackCandidate {
    if (widget.searchOnly) {
      return _urlController.text.trim().isNotEmpty ||
          ref.read(searchPageProvider).hasResults ||
          ref.read(suggestProvider).isNotEmpty;
    }
    return hasActiveSearch;
  }

  bool get hasActiveSearch =>
      _isSearching || _urlController.text.trim().isNotEmpty;

  Future<void> _openMatchedTrackActions(Map<String, dynamic> track) async {
    if (!mounted) return;
    final normalizedTrack = normalizeTrack(track);
    await showTrackActionSheet(
      context: context,
      ref: ref,
      track: normalizedTrack,
      onOpenDetails: () =>
          _openTrackDetails(normalizedTrack, extractTrackId(normalizedTrack)),
      onAddToPlaylist: _addTrackToPlaylistFromMenu,
      onStartStation: _startTrackStationFromMenu,
    );
  }

  Future<void> _showSongMatchAlternatives(
    List<Map<String, dynamic>> alternatives,
  ) async {
    if (!mounted) return;
    await showSongMatchAlternativesSheet(
      context: context,
      alternatives: alternatives,
      onSelectAlternative: (track) async {
        if (!mounted) return;
        await _openMatchedTrackActions(normalizeTrack(track));
      },
    );
  }

  Widget _buildSongMatchLauncher(SongMatchState songMatchState) {
    return SongMatchLauncher(
      songMatchState: songMatchState,
      onOpen: () => openSongMatchSheet(
        preferPendingShared: songMatchState.pendingSharedMedia != null,
      ),
      onCancelRecording: () {
        ref.read(songMatchProvider.notifier).cancelRecording();
      },
      onStopRecording: () {
        ref.read(songMatchProvider.notifier).stopRecordingAndMatch();
      },
    );
  }

  void _warmTrack(String? videoId) {
    if (videoId == null || videoId.isEmpty) return;
    unawaited(
      ref.read(audioPlayerProvider.notifier).prepareImmediatePlayback(videoId),
    );
  }

  void _selectHomeTab(
    RecommendationFeedState feedState,
    NeatieHomeTab tab,
  ) {
    setState(() => _selectedHomeTab = tab);
    if (tab == NeatieHomeTab.all || feedState.sessionId.isEmpty) return;
    final tracks = _backendHomeTabTracks(feedState, tab);
    if (tracks.isEmpty) return;
    final track = tracks.first;
    final trackId = extractTrackId(track);
    if (trackId == null || trackId.isEmpty) return;
    final key = '${feedState.sessionId}:${tab.id}';
    if (!_recordedHomeTabTaps.add(key)) return;
    unawaited(
      recordProxyInteractionEvent(
        'tab_tap',
        trackId: trackId,
        rawTrack: track,
        metadata: {
          'surface': 'home',
          'tab_id': tab.id,
          'session_id': feedState.sessionId,
        },
      ),
    );
  }

  List<Map<String, dynamic>> _dedupeTracks(List<Map<String, dynamic>> tracks) {
    final seen = <String>{};
    final output = <Map<String, dynamic>>[];
    for (final track in tracks) {
      final id = extractTrackId(track) ??
          '${track['title'] ?? ''}|${track['channel'] ?? track['artist'] ?? ''}';
      final key = id.trim().toLowerCase();
      if (key.isEmpty || seen.contains(key)) continue;
      seen.add(key);
      output.add(Map<String, dynamic>.from(track));
    }
    return output;
  }

  List<Map<String, dynamic>> _tracksForHomeTab(
    RecommendationFeedState feedState,
    NeatieHomeTab tab,
  ) {
    final backendLane = _backendHomeTabTracks(feedState, tab);
    if (backendLane.isNotEmpty) {
      return backendLane;
    }
    final all = _dedupeTracks([
      ...rowTracks(feedState, const ['todays_pick']),
      ..._madeForYouTiles(feedState).expand((tile) => tile.tracks),
      ...rowTracks(feedState, const ['quiet_picks']),
      ...rowTracks(feedState, const ['because_you_played']),
    ]);
    if (tab == NeatieHomeTab.all) return all;
    final keywordMap = <NeatieHomeTab, List<String>>{
      NeatieHomeTab.chill: [
        'acoustic',
        'soft',
        'slow',
        'quiet',
        'chill',
        'soul'
      ],
      NeatieHomeTab.workout: [
        'rock',
        'dance',
        'remix',
        'live',
        'power',
        'beat'
      ],
      NeatieHomeTab.focus: [
        'instrumental',
        'ambient',
        'piano',
        'study',
        'focus'
      ],
      NeatieHomeTab.mood: ['love', 'night', 'dream', 'sad', 'happy', 'mood'],
    };
    final keywords = keywordMap[tab] ?? const <String>[];
    final scored = <MapEntry<Map<String, dynamic>, int>>[];
    for (final track in all) {
      final haystack = [
        track['title'],
        track['channel'],
        track['artist'],
        track['album'],
        track['recommendation_reason'],
      ].whereType<Object>().join(' ').toLowerCase();
      final score = keywords.where(haystack.contains).length;
      scored.add(MapEntry(track, score));
    }
    scored.sort((a, b) => b.value.compareTo(a.value));
    return scored.map((entry) => entry.key).take(24).toList(growable: false);
  }

  List<Map<String, dynamic>> _backendHomeTabTracks(
    RecommendationFeedState feedState,
    NeatieHomeTab tab,
  ) {
    return _backendHomeTabItems(feedState, tab, 'tracks');
  }

  List<Map<String, dynamic>> _backendHomeTabItems(
    RecommendationFeedState feedState,
    NeatieHomeTab tab,
    String collection,
  ) {
    final lanes = feedState.diagnostics['home_tab_lanes'];
    if (lanes is! Map) return const <Map<String, dynamic>>[];
    final laneId = tab.id;
    final lane = lanes[laneId];
    final rawItems = lane is Map
        ? lane[collection]
        : collection == 'tracks'
            ? lane
            : null;
    if (rawItems is! List) return const <Map<String, dynamic>>[];
    final items = rawItems
        .whereType<Map>()
        .map((item) => Map<String, dynamic>.from(item))
        .toList(growable: false);
    return collection == 'tracks' || collection == 'discoveries'
        ? _dedupeTracks(items)
        : items;
  }

  int _homeTabMinItems(RecommendationFeedState feedState) {
    final diagnostics = feedState.diagnostics['home_tab_diagnostics'];
    if (diagnostics is Map) {
      final minCount = diagnostics['min_count'];
      if (minCount is num && minCount.toInt() > 0) {
        return minCount.toInt();
      }
    }
    return 8;
  }

  bool _hasAcceptedBackendHomeTabs(RecommendationFeedState feedState) {
    final diagnostics = feedState.diagnostics['home_tab_diagnostics'];
    return diagnostics is Map && diagnostics['accepted'] == true;
  }

  Set<NeatieHomeTab> _availableHomeTabs(RecommendationFeedState feedState) {
    final tabs = <NeatieHomeTab>{};
    final minItems = _homeTabMinItems(feedState);
    final hasAcceptedBackendTabs = _hasAcceptedBackendHomeTabs(feedState);
    final visibleMinItems =
        hasAcceptedBackendTabs ? minItems : math.min(minItems, 6);
    for (final tab in NeatieHomeTab.values) {
      if (tab == NeatieHomeTab.all) continue;
      final backendLaneCount = _backendHomeTabTracks(feedState, tab).length;
      final tabTrackCount = hasAcceptedBackendTabs
          ? _tracksForHomeTab(feedState, tab).length
          : backendLaneCount;
      if (tabTrackCount >= visibleMinItems) {
        tabs.add(tab);
      }
    }
    return tabs;
  }

  List<NeatieMixTileData> _madeForYouTiles(
    RecommendationFeedState feedState,
  ) {
    final rows = feedState.rows;
    final tiles = <NeatieMixTileData>[];
    for (final row in rows) {
      if (row.kind != 'made_for_you') {
        continue;
      }
      if (row.rowStyle == 'mix_cards') {
        for (final mix in row.items) {
          final tracks = _mixTracks(mix);
          tiles.add(
            NeatieMixTileData(
              title: mix['title']?.toString() ?? 'Daily Mix',
              subtitle:
                  mix['subtitle']?.toString() ?? 'Your daily picks updated',
              tracks: tracks,
              mix: Map<String, dynamic>.from(mix),
              thumbnail: mix['thumbnail'],
              videoId: tracks.isNotEmpty ? extractTrackId(tracks.first) : null,
            ),
          );
        }
      } else if (row.items.isNotEmpty) {
        final tracks =
            _dedupeTracks(row.items).take(12).toList(growable: false);
        tiles.add(
          NeatieMixTileData(
            title: row.title.isNotEmpty ? row.title : 'Made for you',
            subtitle: 'Taste-shaped picks from your orbit.',
            tracks: tracks,
            mix: <String, dynamic>{
              'id': row.id,
              'title': row.title,
              'subtitle': 'Taste-shaped picks from your orbit.',
              'description':
                  'A focused playlist built from your recent listening.',
            },
            thumbnail: tracks.isNotEmpty ? tracks.first['thumbnail'] : null,
            videoId: tracks.isNotEmpty ? extractTrackId(tracks.first) : null,
          ),
        );
      }
    }
    return tiles.take(8).toList(growable: false);
  }

  List<Map<String, dynamic>> _mixTracks(Map<String, dynamic> mix) {
    final rawTracks = mix['tracks'] ?? mix['items'] ?? mix['recommendations'];
    if (rawTracks is! List) {
      return const <Map<String, dynamic>>[];
    }
    return _dedupeTracks(
      rawTracks
          .whereType<Map>()
          .map((track) => normalizeTrack(Map<String, dynamic>.from(track)))
          .where((track) => extractTrackId(track)?.isNotEmpty ?? false)
          .toList(growable: false),
    );
  }

  List<Map<String, dynamic>> _radioTracks(Map<String, dynamic> radio) {
    final rawTracks =
        radio['tracks'] ?? radio['items'] ?? radio['recommendations'];
    if (rawTracks is! List) {
      return const <Map<String, dynamic>>[];
    }
    return _dedupeTracks(
      rawTracks
          .whereType<Map>()
          .map((track) => normalizeTrack(Map<String, dynamic>.from(track)))
          .where((track) => extractTrackId(track)?.isNotEmpty ?? false)
          .toList(growable: false),
    );
  }

  RecommendationFeedRowState? _feedRowByKind(
    RecommendationFeedState feedState,
    String kind,
  ) {
    for (final row in feedState.rows) {
      if (row.kind == kind) return row;
    }
    return null;
  }

  RecommendationFeedRowState _syntheticRow({
    required String id,
    required String title,
    required String itemType,
    required List<Map<String, dynamic>> items,
  }) {
    return RecommendationFeedRowState(
      id: id,
      title: title,
      kind: id,
      itemType: itemType,
      rowStyle: 'lane_detail',
      meta: const <String, dynamic>{},
      items: items,
      nextOffset: items.length,
      hasMore: false,
    );
  }

  List<Map<String, dynamic>> _albumPreviewTracks(Map<String, dynamic> album) {
    final rawTracks = album['tracks'];
    if (rawTracks is List) {
      final tracks = rawTracks
          .whereType<Map>()
          .map((track) => normalizeTrack(Map<String, dynamic>.from(track)))
          .where((track) => extractTrackId(track)?.isNotEmpty ?? false)
          .toList(growable: false);
      if (tracks.isNotEmpty) return tracks;
    }
    final preview = album['preview_track'];
    if (preview is Map) {
      final track = normalizeTrack(Map<String, dynamic>.from(preview));
      if (extractTrackId(track)?.isNotEmpty ?? false) {
        return [track];
      }
    }
    final sourceTrackId = album['source_track_id']?.toString().trim();
    if (sourceTrackId != null && sourceTrackId.isNotEmpty) {
      final fallbackTrack = normalizeTrack({
        ...album,
        'id': sourceTrackId,
        'videoId': sourceTrackId,
        'channel': album['artist'] ?? album['channel'],
        'artist': album['artist'] ?? album['channel'],
      });
      if (extractTrackId(fallbackTrack)?.isNotEmpty ?? false) {
        return [fallbackTrack];
      }
    }
    return const <Map<String, dynamic>>[];
  }

  Future<void> _playAlbumPreview(Map<String, dynamic> album) async {
    final tracks = _albumPreviewTracks(album);
    if (tracks.isEmpty) {
      await _openAlbum(album);
      return;
    }
    final title = album['title']?.toString().trim();
    final albumId = album['id']?.toString().trim();
    final previewId = albumId?.isNotEmpty == true
        ? albumId!
        : title?.isNotEmpty == true
            ? title!
            : 'album';
    await _playTrackFromCollection(
      tracks: tracks,
      track: tracks.first,
      playlistId: 'neatie:album_preview:$previewId',
      playlistName: title?.isNotEmpty == true ? title! : 'Album preview',
    );
  }

  Future<void> _playTrackList({
    required List<Map<String, dynamic>> tracks,
    required Map<String, dynamic> track,
    required String playlistId,
    required String playlistName,
  }) {
    return _playTrackFromCollection(
      tracks: tracks,
      track: track,
      playlistId: playlistId,
      playlistName: playlistName,
    );
  }

  Future<void> _openRecommendationRow(
    RecommendationFeedRowState? row,
  ) async {
    if (row == null || row.items.isEmpty || !mounted) return;
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => RecommendationRowDetailScreen(
          initialRow: row,
          playerScreenBuilder: (_) => const FullPlayerScreen(),
          trackDetailsScreenBuilder: (track) =>
              TrackDetailsScreen(track: track),
          onPrimeTrack: _warmTrack,
          onOpenAlbum: (album) => unawaited(_openAlbum(album)),
          onOpenArtist: (artist) => unawaited(_openArtist(artist)),
          onOpenMix: (mix) => unawaited(_openPersonalMixItem(mix)),
          onOpenRadio: (radio) => unawaited(_openRadioItem(radio)),
        ),
      ),
    );
  }

  Future<void> _openPersonalMix(NeatieMixTileData tile) async {
    if (tile.tracks.isEmpty || !mounted) return;
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => PersonalMixDetailScreen(
          mix: tile.mix,
          tracks: tile.tracks,
          playerScreenBuilder: (_) => const FullPlayerScreen(),
          trackDetailsScreenBuilder: (track) =>
              TrackDetailsScreen(track: track),
          onPrimeTrack: _warmTrack,
        ),
      ),
    );
  }

  Future<void> _openPersonalMixItem(Map<String, dynamic> mix) async {
    final tracks = _mixTracks(mix);
    if (tracks.isEmpty) return;
    await _openPersonalMix(
      NeatieMixTileData(
        title: mix['title']?.toString() ?? 'Mix for you',
        subtitle: mix['subtitle']?.toString() ?? 'Built from your listening.',
        tracks: tracks,
        mix: Map<String, dynamic>.from(mix),
        thumbnail: mix['thumbnail'],
        videoId: extractPlaybackSourceId(tracks.first),
      ),
    );
  }

  Future<void> _openRadioItem(Map<String, dynamic> radio) async {
    final tracks = _radioTracks(radio);
    if (tracks.isEmpty || !mounted) return;
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => RadioDetailScreen(
          radio: Map<String, dynamic>.from(radio),
          tracks: tracks,
          playerScreenBuilder: (_) => const FullPlayerScreen(),
          trackDetailsScreenBuilder: (track) =>
              TrackDetailsScreen(track: track),
          onPrimeTrack: _warmTrack,
        ),
      ),
    );
  }

  Future<void> _playSearchDiscoveryTrack(
    Map<String, dynamic> track, {
    bool recordSelection = true,
  }) async {
    if (recordSelection) {
      _queueSearchSelectionWrite(
        eventType: 'play_start',
        entityType: 'track',
        item: track,
        confidence: 0.94,
      );
    }
    final trackId = extractTrackId(track);
    if (trackId != null && trackId.isNotEmpty) {
      _warmTrack(trackId);
    }
    if (mounted) {
      unawaited(openFullPlayer(context));
    }
    await ref.read(playbackQueueProvider.notifier).startDiscoverySession(
          track,
          sessionName:
              'Inspired by ${track['title']?.toString() ?? 'this track'}',
        );
  }

  Future<void> _playSearchSuggestion(SearchSuggestion suggestion) async {
    final track = suggestion.track;
    if (track == null || track.isEmpty) {
      await _performSearch(ref, suggestion.text);
      return;
    }
    _queueSearchSelectionWrite(
      eventType: 'suggestion_play_start',
      entityType: 'track',
      item: track,
      confidence: 0.9,
    );
    await _playSearchDiscoveryTrack(track, recordSelection: false);
  }

  Future<void> _recordSearchSelection({
    required String eventType,
    required String entityType,
    required Map<String, dynamic> item,
    double confidence = 0.85,
  }) async {
    final query = _submittedSearchQuery.trim().isNotEmpty
        ? _submittedSearchQuery.trim()
        : _urlController.text.trim();
    if (query.isEmpty || item.isEmpty) return;
    if (entityType == 'track') {
      await recordRecentSearchPick(query, item);
      if (mounted) {
        setState(() {
          _recentSearchPicks = peekRecentSearchPicks(limit: 8);
        });
        unawaited(_loadRecentSearchHistory());
      }
    }
    final searchPage = ref.read(searchPageProvider);
    final resultCount = searchPage.tracks.length +
        searchPage.artists.length +
        searchPage.albums.length +
        searchPage.similarTracks.length +
        searchPage.similarArtists.length;
    await recordProxySearchEvent(
      query,
      resultCount: resultCount,
      searchScope: 'search_page',
      metadata: <String, dynamic>{
        'event_type': eventType,
        'selected_entity_type': entityType,
        'selected_item': Map<String, dynamic>.from(item),
        'confidence': confidence,
        'selected_tab': _selectedSearchTab,
      },
    );
    invalidateRecentCloudSearchQueryCache();
  }

  void _queueSearchSelectionWrite({
    required String eventType,
    required String entityType,
    required Map<String, dynamic> item,
    double confidence = 0.85,
  }) {
    _pendingSearchIntentWrite = _recordSearchSelection(
      eventType: eventType,
      entityType: entityType,
      item: item,
      confidence: confidence,
    ).catchError((Object _) {});
    unawaited(_pendingSearchIntentWrite);
  }

  Future<void> _openSearchTrackDetails(Map<String, dynamic> track) async {
    _queueSearchSelectionWrite(
      eventType: 'detail_open',
      entityType: 'track',
      item: track,
      confidence: 0.82,
    );
    await _openTrackDetails(track, extractTrackId(track));
  }

  Future<void> _openSearchArtist(Map<String, dynamic> artist) async {
    _queueSearchSelectionWrite(
      eventType: 'artist_open',
      entityType: 'artist',
      item: artist,
      confidence: 0.86,
    );
    await _openArtist(artist);
    if (mounted) {
      await ref
          .read(searchPageProvider.notifier)
          .refreshVisibleArtistMetadata();
    }
  }

  Future<void> _openSearchAlbum(Map<String, dynamic> album) async {
    _queueSearchSelectionWrite(
      eventType: 'album_open',
      entityType: 'album',
      item: album,
      confidence: 0.84,
    );
    await _openAlbum(album);
  }

  Future<void> _openSearchPlaylist(Map<String, dynamic> playlist) async {
    _queueSearchSelectionWrite(
      eventType: 'playlist_open',
      entityType: 'playlist',
      item: playlist,
      confidence: 0.72,
    );
    if (playlist['provider']?.toString() == 'ytmusic') {
      final playlistId = playlist['id']?.toString().trim() ?? '';
      if (playlistId.isEmpty) return;
      try {
        final response = await proxyControlHttpClient
            .get(buildProxyUri('/search_playlist/$playlistId'))
            .timeout(const Duration(seconds: 10));
        if (response.statusCode == 200) {
          final payload = jsonDecode(response.body);
          final resolved = payload is Map && payload['playlist'] is Map
              ? Map<String, dynamic>.from(payload['playlist'] as Map)
              : <String, dynamic>{};
          if (_mixTracks(resolved).isNotEmpty) {
            await _openPersonalMixItem(resolved);
            return;
          }
        }
      } catch (_) {
        // The result remains visible; a temporary provider failure should not
        // turn the whole search page into an error.
      }
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Playlist is temporarily unavailable.')),
        );
      }
      return;
    }
    await _openPlaylist(playlist);
  }

  Widget _buildNeatieHomeExperience({
    required RecommendationFeedState recState,
    required List<Map<String, dynamic>> lastPlayedTracks,
    required List<Map<String, dynamic>> frequentTracks,
    required List<Map<String, dynamic>> likedTracks,
    required String displayName,
    required String? avatarUrl,
    required bool isLoading,
  }) {
    final availableTabs = _availableHomeTabs(recState);
    final selectedTab = _selectedHomeTab == NeatieHomeTab.all ||
            availableTabs.contains(_selectedHomeTab)
        ? _selectedHomeTab
        : NeatieHomeTab.all;
    final tabTracks = _tracksForHomeTab(recState, selectedTab);
    final heroAlbums = rowAlbums(
      recState,
      const ['featured_new_albums', 'recommended_albums'],
    );
    final todaysPickTracks = rowTracks(recState, const ['todays_pick']);
    final recommendedAlbums = rowAlbums(recState, const ['recommended_albums']);
    final globalArtists = rowArtists(recState, const ['recommended_artists']);
    final becauseYouPlayedTracks =
        rowTracks(recState, const ['because_you_played']);
    final quietPickTracks = rowTracks(recState, const ['quiet_picks']);
    final lastPlayedRow = _feedRowByKind(recState, 'last_played');
    final madeForYouRow = _feedRowByKind(recState, 'made_for_you');
    final becauseYouPlayedRow = _feedRowByKind(recState, 'because_you_played');
    final popularRadioRow = _feedRowByKind(recState, 'popular_radio');
    final frequentRow = _feedRowByKind(recState, 'frequently_listened');
    final quietPicksRow = _feedRowByKind(recState, 'quiet_picks');
    final recommendedAlbumsRow = _feedRowByKind(recState, 'recommended_albums');
    final recommendedArtistsRow =
        _feedRowByKind(recState, 'recommended_artists');
    final popularRadioCards =
        popularRadioRow?.items ?? const <Map<String, dynamic>>[];
    final collectionLikes = ref.watch(collectionLikesProvider);
    final laneAlbums = _backendHomeTabItems(recState, selectedTab, 'albums');
    final laneArtists = _backendHomeTabItems(recState, selectedTab, 'artists');
    final visibleAlbums =
        selectedTab == NeatieHomeTab.all ? recommendedAlbums : laneAlbums;
    final visibleArtists =
        selectedTab == NeatieHomeTab.all ? globalArtists : laneArtists;
    final laneDiscoveryRow = _syntheticRow(
      id: 'lane:${selectedTab.id}:discoveries',
      title: 'Discoveries',
      itemType: 'track',
      items: tabTracks,
    );
    final laneAlbumRow = _syntheticRow(
      id: 'lane:${selectedTab.id}:albums',
      title: 'Albums',
      itemType: 'album',
      items: visibleAlbums,
    );
    final laneArtistRow = _syntheticRow(
      id: 'lane:${selectedTab.id}:artists',
      title: 'Artists to explore',
      itemType: 'artist',
      items: visibleArtists,
    );
    final likedTracksRow = _syntheticRow(
      id: 'library:your_likes',
      title: 'Your likes',
      itemType: 'track',
      items: likedTracks,
    );
    final madeForYou = _madeForYouTiles(recState);
    final backendLastPlayedTracks =
        lastPlayedRow?.items ?? const <Map<String, dynamic>>[];
    final backendFrequentTracks =
        frequentRow?.items ?? const <Map<String, dynamic>>[];
    final recentTracks = selectedTab == NeatieHomeTab.all
        ? (backendLastPlayedTracks.isNotEmpty
            ? backendLastPlayedTracks
            : lastPlayedTracks)
        : tabTracks.take(10).toList(growable: false);
    final visibleFrequentTracks = backendFrequentTracks.isNotEmpty
        ? backendFrequentTracks
        : frequentTracks;

    void playTrack(
      Map<String, dynamic> track,
      List<Map<String, dynamic>> source,
      String name,
    ) {
      unawaited(
        _playTrackList(
          tracks: source,
          track: track,
          playlistId: 'neatie:${selectedTab.id}:$name',
          playlistName: name,
        ),
      );
    }

    final starting = isLoading && recState.rows.isEmpty;
    if (starting && recentTracks.isEmpty && likedTracks.isEmpty && visibleFrequentTracks.isEmpty) {
      return AnimatedSwitcher(
        duration: const Duration(milliseconds: 260),
        switchInCurve: Curves.easeOutCubic,
        child: Column(
          key: const ValueKey<String>('neatie-home-loading'),
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            NeatieHomeTopBar(
              displayName: displayName,
              logoAsset: 'assets/branding/neatie_3rd.png',
              avatarUrl: avatarUrl,
              onSearch: widget.onOpenSearchTab ?? focusSearch,
              onProfile: widget.onOpenProfileTab ?? _openAssistant,
            ),
            const SizedBox(height: 18),
            const TrackListSkeleton(count: 5),
          ],
        ),
      );
    }

    return AnimatedSwitcher(
      duration: const Duration(milliseconds: 280),
      switchInCurve: Curves.easeOutCubic,
      child: Column(
        key: ValueKey<String>(
          'neatie-home:${recState.sessionId}:${recState.rows.length}:${selectedTab.id}',
        ),
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          NeatieHomeTopBar(
            displayName: displayName,
            logoAsset: 'assets/branding/neatie_3rd.png',
            avatarUrl: avatarUrl,
            onSearch: widget.onOpenSearchTab ?? focusSearch,
            onProfile: widget.onOpenProfileTab ?? _openAssistant,
          ),
          if (starting)
            const LinearProgressIndicator(
              minHeight: 2,
              semanticsLabel: 'Preparing personalized recommendations',
            ),
          if (recState.hasRows && _feedPreparationIsActive(recState))
            _buildFeedPreparationStatus(recState),
          NeatieFeaturedAlbumHero(
            albums: heroAlbums,
            onOpen: (album) => unawaited(_openAlbum(album)),
            onPlay: (album) => unawaited(_playAlbumPreview(album)),
          ),
          if (selectedTab == NeatieHomeTab.all) ...[
            const SizedBox(height: 12),
            NeatieAssistantEntryCard(onTap: _openAssistant),
          ],
          const SizedBox(height: 12),
          NeatieHomeTabBar(
            selected: selectedTab,
            availableTabs: availableTabs,
            onSelected: (tab) => _selectHomeTab(recState, tab),
          ),
          if (selectedTab == NeatieHomeTab.all &&
              todaysPickTracks.isNotEmpty) ...[
            const SizedBox(height: 14),
            NeatieHotPickCard(
              track: todaysPickTracks.first,
              onPrime: () => _warmTrack(extractTrackId(todaysPickTracks.first)),
              onPlay: () => playTrack(
                todaysPickTracks.first,
                todaysPickTracks,
                "Today's pick",
              ),
            ),
          ],
          if (selectedTab == NeatieHomeTab.all && likedTracks.isNotEmpty) ...[
            const SizedBox(height: 14),
            NeatieYourLikesRow(
              tracks: likedTracks,
              onPrime: (track) => _warmTrack(extractTrackId(track)),
              onPlay: (track) => playTrack(track, likedTracks, 'Your likes'),
              onViewAll: () =>
                  unawaited(_openRecommendationRow(likedTracksRow)),
              onOpen: () => unawaited(_openRecommendationRow(likedTracksRow)),
            ),
          ],
          const SizedBox(height: 14),
          if (selectedTab == NeatieHomeTab.all)
            NeatieTrackStrip(
              title: 'Recently played',
              tracks: recentTracks,
              onPrime: (track) => _warmTrack(extractTrackId(track)),
              onPlay: (track) =>
                  playTrack(track, recentTracks, 'Recently played'),
              onMenuDetails: (track) =>
                  unawaited(_openTrackDetails(track, extractTrackId(track))),
              onAddToPlaylist: _addTrackToPlaylistFromMenu,
              onStartStation: _startTrackStationFromMenu,
              onViewAll: () => unawaited(_openRecommendationRow(lastPlayedRow)),
            )
          else
            NeatieLongTrackList(
              title: 'Discoveries',
              tracks: tabTracks,
              onPrime: (track) => _warmTrack(extractTrackId(track)),
              onPlay: (track) => playTrack(track, tabTracks, 'Discoveries'),
              onMenuDetails: (track) =>
                  unawaited(_openTrackDetails(track, extractTrackId(track))),
              onAddToPlaylist: _addTrackToPlaylistFromMenu,
              onStartStation: _startTrackStationFromMenu,
              onViewAll: () =>
                  unawaited(_openRecommendationRow(laneDiscoveryRow)),
            ),
          if (selectedTab == NeatieHomeTab.all)
            for (final row in recState.rows.where((r) => r.kind == 'guest_chart')) ...[
              const SizedBox(height: 18),
              NeatieTrackStrip(
                title: row.title,
                tracks: row.items,
                onPrime: (track) => _warmTrack(extractTrackId(track)),
                onPlay: (track) => playTrack(track, row.items, row.title),
                onMenuDetails: (track) =>
                    unawaited(_openTrackDetails(track, extractTrackId(track))),
                onAddToPlaylist: _addTrackToPlaylistFromMenu,
                onStartStation: _startTrackStationFromMenu,
                onViewAll: () => unawaited(_openRecommendationRow(row)),
              ),
            ],
          if (selectedTab == NeatieHomeTab.all && madeForYou.isNotEmpty) ...[
            const SizedBox(height: 18),
            NeatieMadeForYouRow(
              items: madeForYou,
              onPlay: (tile) => unawaited(_openPersonalMix(tile)),
              onViewAll: () => unawaited(_openRecommendationRow(madeForYouRow)),
            ),
          ],
          if (selectedTab == NeatieHomeTab.all &&
              becauseYouPlayedTracks.isNotEmpty) ...[
            const SizedBox(height: 18),
            NeatieTrackStrip(
              title: 'Because you played',
              tracks: becauseYouPlayedTracks,
              onPrime: (track) => _warmTrack(extractTrackId(track)),
              onPlay: (track) => playTrack(
                  track, becauseYouPlayedTracks, 'Because you played'),
              onMenuDetails: (track) =>
                  unawaited(_openTrackDetails(track, extractTrackId(track))),
              onAddToPlaylist: _addTrackToPlaylistFromMenu,
              onStartStation: _startTrackStationFromMenu,
              onViewAll: () =>
                  unawaited(_openRecommendationRow(becauseYouPlayedRow)),
            ),
          ],
          if (selectedTab == NeatieHomeTab.all &&
              popularRadioCards.isNotEmpty) ...[
            const SizedBox(height: 18),
            NeatiePopularRadioRow(
              radios: popularRadioCards,
              colorSeed: _radioColorSeed,
              isLiked: (radio) => collectionLikes.contains(
                'radio:${radio['id'] ?? radio['artist_name'] ?? radio['title']}',
              ),
              onLike: (radio) {
                final key =
                    'radio:${radio['id'] ?? radio['artist_name'] ?? radio['title']}';
                unawaited(
                  ref.read(collectionLikesProvider.notifier).toggle(key),
                );
              },
              onOpen: (radio) => unawaited(_openRadioItem(radio)),
              onPlay: (radio) {
                final tracks = _radioTracks(radio);
                if (tracks.isEmpty) return;
                final title = radio['radio_title']?.toString() ??
                    '${radio['title'] ?? 'Popular'} Radio';
                playTrack(tracks.first, tracks, title);
              },
              onViewAll: () =>
                  unawaited(_openRecommendationRow(popularRadioRow)),
            ),
          ],
          if (visibleAlbums.isNotEmpty) ...[
            const SizedBox(height: 18),
            NeatieAlbumStrip(
              title: selectedTab == NeatieHomeTab.all
                  ? 'Albums for you'
                  : 'Albums',
              albums: visibleAlbums,
              onOpen: (album) => unawaited(_openAlbum(album)),
              onViewAll: selectedTab == NeatieHomeTab.all
                  ? () =>
                      unawaited(_openRecommendationRow(recommendedAlbumsRow))
                  : () => unawaited(_openRecommendationRow(laneAlbumRow)),
            ),
          ],
          if (visibleArtists.isNotEmpty) ...[
            const SizedBox(height: 18),
            NeatieArtistStrip(
              artists: visibleArtists,
              onOpen: (artist) => unawaited(_openArtist(artist)),
              onViewAll: selectedTab == NeatieHomeTab.all
                  ? () =>
                      unawaited(_openRecommendationRow(recommendedArtistsRow))
                  : () => unawaited(_openRecommendationRow(laneArtistRow)),
            ),
          ],
          if (selectedTab == NeatieHomeTab.all &&
              visibleFrequentTracks.isNotEmpty) ...[
            const SizedBox(height: 18),
            NeatieTrackStrip(
              title: 'Frequently listened',
              tracks: visibleFrequentTracks,
              onPrime: (track) => _warmTrack(extractTrackId(track)),
              onPlay: (track) => playTrack(
                  track, visibleFrequentTracks, 'Frequently listened'),
              onMenuDetails: (track) =>
                  unawaited(_openTrackDetails(track, extractTrackId(track))),
              onAddToPlaylist: _addTrackToPlaylistFromMenu,
              onStartStation: _startTrackStationFromMenu,
              onViewAll: () => unawaited(_openRecommendationRow(frequentRow)),
            ),
          ],
          if (selectedTab == NeatieHomeTab.all &&
              quietPickTracks.isNotEmpty) ...[
            const SizedBox(height: 22),
            NeatieLongTrackList(
              title: 'Quiet Picks',
              tracks: quietPickTracks,
              onPrime: (track) => _warmTrack(extractTrackId(track)),
              onPlay: (track) =>
                  playTrack(track, quietPickTracks, 'Quiet Picks'),
              onMenuDetails: (track) =>
                  unawaited(_openTrackDetails(track, extractTrackId(track))),
              onAddToPlaylist: _addTrackToPlaylistFromMenu,
              onStartStation: _startTrackStationFromMenu,
              onViewAll: () => unawaited(_openRecommendationRow(quietPicksRow)),
            ),
            if (_isLoadingHomeQuietPicks && quietPickTracks.length < 48)
              const Padding(
                padding: EdgeInsets.only(top: 14, bottom: 6),
                child: Center(child: NeatieQuietPicksLoadingIndicator()),
              ),
          ],
        ],
      ),
    );
  }

  Widget _buildFeedPreparationStatus(RecommendationFeedState feed) {
    final diagnostics = feed.diagnostics;
    final ready =
        diagnostics['ready_feed_count'] ?? diagnostics['ready_feed_depth'] ?? 0;
    final target = diagnostics['ready_feed_target_depth'] ??
        diagnostics['target_ready_feed_depth'] ??
        2;
    final depthText = '$ready/$target';
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Semantics(
        label: 'Feed preparation depth $depthText',
        liveRegion: true,
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            const SizedBox(
              width: 12,
              height: 12,
              child: CircularProgressIndicator(strokeWidth: 1.5),
            ),
            const SizedBox(width: 8),
            Flexible(
              child: Text(
                depthText,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
          ],
        ),
      ),
    );
  }

  bool _feedPreparationIsActive(RecommendationFeedState feed) {
    final diagnostics = feed.diagnostics;
    final ready = (diagnostics['ready_feed_count'] as num?)?.toInt() ??
        (diagnostics['ready_feed_depth'] as num?)?.toInt() ??
        0;
    final target = (diagnostics['ready_feed_target_depth'] as num?)?.toInt() ??
        (diagnostics['target_ready_feed_depth'] as num?)?.toInt() ??
        2;
    if (ready >= target) return false;
    final phase = (diagnostics['queue_phase'] ?? '').toString();
    final backendState =
        (diagnostics['preparation_state'] ?? feed.preparationState).toString();
    final retryAt = diagnostics['retry_at'];
    return diagnostics['queue_build_inflight'] == true ||
        phase == 'building' ||
        phase == 'scheduled' ||
        phase == 'inventory_building' ||
        phase == 'delayed' ||
        phase == 'retry' ||
        (retryAt is num && retryAt > 0) ||
        backendState == 'preparing' && phase.isNotEmpty;
  }

  Future<void> _openTrackDetails(
      Map<String, dynamic> track, String? videoId) async {
    if (videoId == null || videoId.isEmpty) return;
    _warmTrack(videoId);
    unawaited(ref.read(trackDetailsProvider.notifier).fetchDetails(videoId));
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => TrackDetailsScreen(track: track)),
    );
  }

  Future<void> _addTrackToPlaylistFromMenu(Map<String, dynamic> track) async {
    if (!mounted) return;
    showAddToPlaylistDialog(
      context: context,
      track: Map<String, dynamic>.from(track),
    );
  }

  Future<void> _startTrackStationFromMenu(Map<String, dynamic> track) async {
    await ref.read(playbackQueueProvider.notifier).startRadioSession(track);
    if (!mounted) return;
    unawaited(openFullPlayer(context));
  }

  Future<void> _playTrackFromCollection({
    required List<Map<String, dynamic>> tracks,
    required Map<String, dynamic> track,
    required String playlistId,
    required String playlistName,
  }) async {
    if (tracks.isEmpty) return;
    final trackId = extractTrackId(track);
    if (trackId != null && trackId.isNotEmpty) {
      _warmTrack(trackId);
    }
    if (mounted) {
      unawaited(openFullPlayer(context));
    }
    await ref.read(playbackQueueProvider.notifier).startPlaylistSession(
          playlistId: playlistId,
          playlistName: playlistName,
          tracks: tracks,
          currentTrack: track,
        );
  }

  Future<void> _openAlbum(Map<String, dynamic> album) async {
    final albumId = resolveAlbumDetailId(album);
    if (albumId == null || albumId.isEmpty) return;
    unawaited(ref.read(albumDetailsProvider.notifier).fetchAlbum(albumId));
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => AlbumDetailsScreen(
          albumId: albumId,
          fallbackAlbum: album,
        ),
      ),
    );
  }

  Future<void> _openArtist(Map<String, dynamic> artist) async {
    final resolvedArtist = await resolveArtistReference(ref.read, artist);
    final artistId = resolvedArtist?['id']?.toString().trim() ?? '';
    if (!mounted) return;
    if (resolvedArtist == null || artistId.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Artist details are not available yet.')),
      );
      return;
    }
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => ArtistDetailsScreen(
          artistId: artistId,
          fallbackArtist: resolvedArtist,
        ),
      ),
    );
  }

  Future<void> _openPlaylist(Map<String, dynamic> playlist) async {
    if (playlist['generated'] == true) {
      await _openPersonalMixItem({
        ...playlist,
        'title': playlist['name'] ?? playlist['title'],
        'subtitle': playlist['subtitle'] ?? 'Search discovery mix',
      });
      return;
    }
    final playlistId = playlist['id']?.toString().trim();
    if (playlistId == null || playlistId.isEmpty) return;
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => PlaylistDetailScreen(playlistId: playlistId),
      ),
    );
  }

  List<Map<String, dynamic>> _searchLocalPlaylists(
    List<Playlist> playlists,
    String query,
  ) {
    final normalizedQuery = query.trim().toLowerCase();
    if (normalizedQuery.isEmpty) return const [];
    return playlists.where((playlist) {
      if (playlist.name.toLowerCase().contains(normalizedQuery)) return true;
      return playlist.tracks.any((rawTrack) {
        if (rawTrack is! Map) return false;
        final title = rawTrack['title']?.toString().toLowerCase() ?? '';
        final artist =
            (rawTrack['artist'] ?? rawTrack['channel'] ?? rawTrack['author'])
                    ?.toString()
                    .toLowerCase() ??
                '';
        return title.contains(normalizedQuery) ||
            artist.contains(normalizedQuery);
      });
    }).map((playlist) {
      final firstTrack =
          playlist.tracks.isEmpty || playlist.tracks.first is! Map
              ? null
              : Map<String, dynamic>.from(playlist.tracks.first as Map);
      return <String, dynamic>{
        'id': playlist.id,
        'name': playlist.name,
        'track_count': playlist.tracks.length,
        'thumbnail': firstTrack?['thumbnail'],
      };
    }).toList(growable: false);
  }

  void _openBrowseSurface(WidgetRef ref, String surface) {
    if (surface == 'Charts') {
      unawaited(
        Navigator.of(context).push(
          MaterialPageRoute<void>(builder: (_) => const ChartsScreen()),
        ),
      );
      return;
    }
    if (surface == 'New releases') {
      unawaited(
        Navigator.of(context).push(
          MaterialPageRoute<void>(builder: (_) => const NewReleasesScreen()),
        ),
      );
      return;
    }
    final query = switch (surface) {
      'Mood' => 'mood music',
      'Genres' => 'music genres',
      _ => surface,
    };
    _selectedSearchTab = 'Top';
    unawaited(_performSearch(ref, query));
  }

  Future<void> _openAssistant() async {
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => AssistantScreen(
          onOpenAlbum: _openAlbum,
          onOpenPlayer: () {
            unawaited(openFullPlayer(context));
          },
        ),
      ),
    );
  }

  List<Map<String, dynamic>> _deriveAlbumsFromTracks(List<dynamic> tracks) {
    final seen = <String>{};
    final albums = <Map<String, dynamic>>[];

    for (final rawTrack in tracks) {
      if (rawTrack is! Map) continue;

      final albumTitle =
          (rawTrack['album_title'] ?? rawTrack['album'])?.toString().trim();
      if (albumTitle == null || albumTitle.isEmpty) continue;

      final albumId = rawTrack['album_id']?.toString().trim();
      final artist =
          (rawTrack['channel'] ?? rawTrack['author'] ?? '').toString().trim();
      final key = albumId != null && albumId.isNotEmpty
          ? 'id:$albumId'
          : 'title:${albumTitle.toLowerCase()}|artist:${artist.toLowerCase()}';
      if (!seen.add(key)) continue;

      albums.add({
        'id': albumId,
        'title': albumTitle,
        'artist': artist,
        'thumbnail': rawTrack['thumbnail'],
        'year': '',
        'track_count': 0,
      });
    }

    return albums;
  }

  List<Map<String, dynamic>> _dedupeSearchAlbums(
    Iterable<Map<String, dynamic>> albums,
  ) {
    final output = <Map<String, dynamic>>[];
    final seen = <String>{};
    for (final album in albums) {
      final key = (album['canonical_album_identity'] ??
              album['id'] ??
              '${album['title'] ?? album['name'] ?? ''}|'
                  '${album['artist'] ?? album['artist_name'] ?? ''}')
          .toString()
          .trim()
          .toLowerCase();
      if (key.isEmpty || !seen.add(key)) continue;
      output.add(album);
    }
    return output;
  }

  @override
  Widget build(BuildContext context) {
    final searchPage = ref.watch(searchPageProvider);
    final playlists = ref.watch(playlistProvider);
    final isSearchLoading = ref.watch(searchPageProvider.notifier).isLoading;
    final displaySearchTracks = _dedupeTracks(searchPage.tracks);
    final fallbackAlbums = _isSearching
        ? _deriveAlbumsFromTracks(displaySearchTracks)
        : const <Map<String, dynamic>>[];
    final enrichedAlbums = _dedupeSearchAlbums([
      ...searchPage.albums,
      ...searchPage.relatedAlbums,
    ]);
    final displayAlbums =
        enrichedAlbums.isNotEmpty ? enrichedAlbums : fallbackAlbums;
    final searchTrackIds = displaySearchTracks
        .map((track) => extractTrackId(track) ?? '')
        .where((id) => id.trim().isNotEmpty)
        .toSet();
    final similarTracks = _isSearching
        ? searchPage.similarTracks
            .where((track) => !searchTrackIds.contains(extractTrackId(track)))
            .toList(growable: false)
        : const <Map<String, dynamic>>[];
    final recState = widget.searchOnly
        ? const RecommendationFeedState()
        : ref.watch(recommendationProvider);
    final authState = ref.watch(authProvider);
    final displayName =
        authState.user?.userMetadata?['full_name']?.toString() ??
            authState.user?.userMetadata?['name']?.toString() ??
            authState.user?.email?.split('@').first ??
            'Listener';
    final avatarUrl = authState.user?.userMetadata?['avatar_url']?.toString() ??
        authState.user?.userMetadata?['picture']?.toString();
    final isRecLoading = widget.searchOnly
        ? false
        : ref.watch(recommendationProvider.notifier).isLoading ||
            (!recState.hasRows && recState.preparationState == 'preparing');
    final lastPlayedTracks = ref.watch(lastPlayedProvider);
    final frequentTracks = widget.searchOnly
        ? const <Map<String, dynamic>>[]
        : ref.watch(frequentlyPlayedProvider);
    final likedTracks = widget.searchOnly
        ? const <Map<String, dynamic>>[]
        : ref.watch(libraryProvider).maybeWhen(
              data: (tracks) => tracks
                  .where((track) => track['is_liked_locally'] == true)
                  .toList(growable: false),
              orElse: () => const <Map<String, dynamic>>[],
            );
    final suggestState = ref.watch(suggestProvider);
    final searchInput = _urlController.text.trim();
    final submittedQuery = _submittedSearchQuery.trim();
    final submittedQueryMatchesInput = submittedQuery.isNotEmpty &&
        submittedQuery.toLowerCase() == searchInput.toLowerCase();
    final hasSubmittedSearchForCurrentQuery =
        _isSearching && _hasSubmittedSearch && submittedQueryMatchesInput;
    final showSearchSuggestions = _isSearching &&
        suggestState.isNotEmpty &&
        searchInput.isNotEmpty &&
        !hasSubmittedSearchForCurrentQuery &&
        searchPage.requestState != 'complete' &&
        !searchPage.hasResults &&
        !isSearchLoading;
    final songMatchState = ref.watch(songMatchProvider);
    final showRecentSearchHistory = _isSearching &&
        searchInput.isEmpty &&
        !isSearchLoading &&
        !searchPage.hasResults &&
        (_recentSearchHistory.isNotEmpty || _recentSearchPicks.isNotEmpty);
    final songMatchLauncher = _buildSongMatchLauncher(songMatchState);
    final recentSearchHistorySection = RecentSearchHistorySection(
      queries: _recentSearchHistory,
      picks: _recentSearchPicks,
      isLoading: _isRecentSearchHistoryLoading,
      onSelectQuery: (query) => _performSearch(ref, query),
      onPlayPick: (pick) => unawaited(
        () async {
          unawaited(recordRecentSearchPick(pick.query, pick.track));
          if (mounted) {
            setState(() {
              _recentSearchPicks = peekRecentSearchPicks(limit: 8);
            });
          }
          await _playSearchDiscoveryTrack(pick.track);
        }(),
      ),
      onRemovePick: (pick) => unawaited(_removeRecentSearchPick(pick)),
    );
    final matchingPlaylists = _isSearching
        ? [
            ...searchPage.playlists,
            ..._searchLocalPlaylists(playlists, submittedQuery),
          ]
        : const <Map<String, dynamic>>[];
    final neatieHomeExperience = _buildNeatieHomeExperience(
      recState: recState,
      lastPlayedTracks: lastPlayedTracks,
      frequentTracks: frequentTracks,
      likedTracks: likedTracks,
      displayName: displayName,
      avatarUrl: avatarUrl,
      isLoading: isRecLoading,
    );

    if (widget.searchOnly) {
      ref.listen<SongMatchState>(songMatchProvider, (previous, next) {
        if (!mounted) return;
        if (next.presentationToken == _lastSongMatchPresentationToken) {
          return;
        }
        _lastSongMatchPresentationToken = next.presentationToken;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (!mounted) return;
          if (next.phase == SongMatchPhase.resolved &&
              next.resolvedTrack != null) {
            unawaited(_openMatchedTrackActions(next.resolvedTrack!));
            return;
          }
          if (next.phase == SongMatchPhase.ambiguous &&
              next.alternatives.isNotEmpty) {
            unawaited(_showSongMatchAlternatives(next.alternatives));
            return;
          }
          if (next.phase == SongMatchPhase.failed &&
              next.errorMessage.trim().isNotEmpty) {
            final messenger = ScaffoldMessenger.maybeOf(context);
            messenger
              ?..hideCurrentSnackBar()
              ..showSnackBar(
                SnackBar(
                  content: Text(next.errorMessage.trim()),
                  behavior: SnackBarBehavior.floating,
                ),
              );
          }
        });
      });
    }

    if (!widget.searchOnly) {}
    return SafeArea(
      child: RefreshIndicator(
        color: _accentGrey,
        backgroundColor: _surfaceGreyAlt,
        onRefresh: _refreshContent,
        child: NotificationListener<ScrollNotification>(
          onNotification: _handleHomeScrollNotification,
          child: SingleChildScrollView(
            controller: _homeScrollController,
            physics: const BouncingScrollPhysics(
              parent: AlwaysScrollableScrollPhysics(),
            ),
            padding: EdgeInsets.fromLTRB(
              16,
              16,
              16,
              widget.searchOnly ? 180 : 220,
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (_isSearching) ...[
                  if (widget.searchOnly) const NeatieSearchMasthead(),
                  SearchHeaderBar(
                    controller: _urlController,
                    focusNode: _searchFocusNode,
                    showBackButton: !widget.searchOnly,
                    onBack: () => _clearSearch(refreshRecommendations: false),
                    onClear: () => _clearSearch(refreshRecommendations: false),
                    onSubmitted: (_) => _performSearch(ref),
                  ),
                  const SizedBox(height: 12),
                ],

                if (showSearchSuggestions)
                  SearchSuggestionPanel(
                    suggestions: suggestState,
                    onSelectSuggestion: (query) => _performSearch(ref, query),
                    onPrimeSuggestion: (suggestion) =>
                        _warmTrack(extractTrackId(suggestion.track)),
                    onPlaySuggestion: (suggestion) =>
                        unawaited(_playSearchSuggestion(suggestion)),
                  ),

                SizedBox(height: showSearchSuggestions ? 4 : 20),

                // Content Area (Search vs Recommendations)
                if (_isSearching) ...[
                  if (searchInput.isEmpty &&
                      !searchPage.hasResults &&
                      !isSearchLoading)
                    NeatieSearchLanding(
                      songMatchLauncher: songMatchLauncher,
                      recentSearchHistorySection: recentSearchHistorySection,
                      showRecentSearchHistory: showRecentSearchHistory,
                      onBrowseSelected: (surface) =>
                          _openBrowseSurface(ref, surface),
                    )
                  else if (!hasSubmittedSearchForCurrentQuery)
                    const SizedBox.shrink()
                  else ...[
                    NeatieSearchTabBar(
                      selected: _selectedSearchTab,
                      onSelected: (tab) =>
                          setState(() => _selectedSearchTab = tab),
                    ),
                    const SizedBox(height: 12),
                    NeatieSearchResultsSection(
                      key: ValueKey<String>(
                          'search-results:$_selectedSearchTab'),
                      query: submittedQuery,
                      queryIntent: searchPage.queryIntent,
                      topResult: searchPage.topResult,
                      leadArtist: searchPage.leadArtist,
                      containingAlbum: searchPage.containingAlbum,
                      selectedTab: _selectedSearchTab,
                      isLoading: isSearchLoading,
                      loadingSurfaces: searchPage.loadingSurfaces,
                      appendedItemKeys: searchPage.appendedItemKeys,
                      tracks: displaySearchTracks,
                      artists: searchPage.artists,
                      albums: displayAlbums,
                      recentlyPlayedTracks: lastPlayedTracks,
                      similarArtists: searchPage.similarArtists,
                      similarTracks: similarTracks,
                      playlists: matchingPlaylists,
                      errorMessage: searchPage.errorMessage,
                      onPrimeTrack: (track) =>
                          _warmTrack(extractTrackId(track)),
                      onPlayTrack: (track) =>
                          unawaited(_playSearchDiscoveryTrack(track)),
                      onOpenTrack: (track) =>
                          unawaited(_openSearchTrackDetails(track)),
                      onOpenArtist: (artist) =>
                          unawaited(_openSearchArtist(artist)),
                      onOpenAlbum: (album) =>
                          unawaited(_openSearchAlbum(album)),
                      onOpenPlaylist: (playlist) =>
                          unawaited(_openSearchPlaylist(playlist)),
                    ),
                  ],
                ] else ...[
                  neatieHomeExperience,
                ],
                const SizedBox(height: 28),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
