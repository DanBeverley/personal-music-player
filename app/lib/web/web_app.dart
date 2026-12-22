import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';
import 'dart:js_interop_unsafe';
import 'dart:math';
import 'package:flutter/foundation.dart'
    show defaultTargetPlatform, TargetPlatform;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:web/web.dart' as web;
import '../logic/track_metadata.dart';
import 'browser_audio.dart';
import 'music_api.dart';
import 'web_player.dart';
import 'web_auth.dart';
import 'web_library.dart';
import 'web_downloads.dart';
import 'account_screen.dart';
import 'library_screen.dart';
import 'catalog_screen.dart';
import 'catalog_detail.dart' show catalogAlbumId;
import 'discovery_shelves.dart';
import 'home_signals.dart';
import 'home_widgets.dart';
import 'guest_home_state.dart';
import 'catalog_api.dart';
import 'chart_region.dart';
import 'design_system.dart';
import 'desktop_navigation_icon.dart';
import 'playback_dock.dart';
import 'listening_room.dart';
import 'playback_diagnostics.dart';
import 'ui_performance.dart';
import 'artwork_image.dart';

const webBuild = '2026-12-22-diversity28';

PreparationPolicy _browserPreparationPolicy() {
  final connection = web.window.navigator.getProperty<JSObject?>('connection'.toJS);
  final type = connection?.getProperty<JSString?>('type'.toJS)?.toDart;
  final effectiveType =
      connection?.getProperty<JSString?>('effectiveType'.toJS)?.toDart;
  if (connection?.getProperty<JSBoolean?>('saveData'.toJS)?.toDart == true ||
      const {'slow-2g', '2g', '3g'}.contains(effectiveType)) {
    return PreparationPolicy.dataSaver;
  }
  if (type == 'wifi' || type == 'ethernet') return PreparationPolicy.balanced;
  if (type == 'cellular' ||
      defaultTargetPlatform == TargetPlatform.iOS ||
      defaultTargetPlatform == TargetPlatform.android) {
    return PreparationPolicy.mobile;
  }
  return PreparationPolicy.balanced;
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  web.window.performance.mark('neatie:auth-start');
  final auth = await WebAuth.initialize();
  web.window.performance.mark('neatie:auth-ready');
  runApp(NeatieWebApp(auth: auth));
}

class NeatieWebApp extends StatelessWidget {
  final WebAuth auth;
  const NeatieWebApp({super.key, required this.auth});
  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'Neatie',
        debugShowCheckedModeBanner: false,
        theme: NeatieDesign.theme,
        home: _PlayerPage(auth: auth),
      );
}

class _PlayerPage extends StatefulWidget {
  final WebAuth auth;
  const _PlayerPage({required this.auth});
  @override
  State<_PlayerPage> createState() => _PlayerPageState();
}

class _PlayerPageState extends State<_PlayerPage> {
  final _frameDiagnostics = GlobalKey<UiPerformanceProbeState>();
  final _imageDiagnostics = GlobalKey<ArtworkDiagnosticsState>();
  late final MusicApi api;
  late final CatalogApi _catalog = CatalogApi(api);
  late final BrowserAudio audio;
  late final WebPlayer player;
  bool _roomOpen = false;
  bool _roomVisited = false;
  ({ListeningRoomPane? pane, int revision}) _roomDestination =
      (pane: null, revision: 0);
  final _likesRevision = ValueNotifier<int>(0);
  final _searchInputFocus = FocusNode(debugLabel: 'Search input');
  int _searchFocusRevision = 0;
  late final String storageNamespace;
  late final WebDownloads _downloads;
  late final ChartRegion chartRegion;
  late final JSFunction _lifecycle;
  late final JSFunction _network;
  late final StreamSubscription<String> _guestPlaybackEvents;
  WebLibrary? library;
  String scope = 'guest';
  Map<String, dynamic> _homeHypotheses = const {};
  late GuestHomeState _guestHome;
  late GuestHomeState _listeningHistory;
  final _historyTracker = PlaybackHistoryTracker();
  int _guestHomeRevision = 0;
  int _homeForegroundRevision = 0;
  int _recommendationRevision = 0;
  bool _foreground = true;
  GuestHomeState? _historySyncing;
  Timer? _historyRetry;
  DateTime? _lastHistoryRefreshAt;
  bool _historyAgain = false;
  int _historyFailures = 0;
  int tab = 0;
  var _sidebarArtists = false;
  var _shortcutRevision = 0;
  List<Map<String, dynamic>> _followedArtists = const [];
  List<Map<String, dynamic>> _savedAlbums = const [];
  CatalogShortcut? _catalogShortcut;
  PlaylistShortcut? _playlistShortcut;
  static const names = ['Home', 'Search', 'Library', 'Explore'];
  static const icons = [
    Icons.home_outlined,
    Icons.search,
    Icons.library_music_outlined,
    Icons.explore_outlined,
  ];

  @override
  void initState() {
    super.initState();
    _foreground = web.document.visibilityState == 'visible';
    const configured = String.fromEnvironment('AURALIS_PROXY_URL');
    storageNamespace =
        configured.isEmpty ? Uri.base.origin : Uri.parse(configured).toString();
    const sameOrigin = bool.fromEnvironment(
      'NEATIE_SAME_ORIGIN_API',
      defaultValue: true,
    );
    api = MusicApi(
      configured.isEmpty || sameOrigin
          ? Uri.parse(Uri.base.origin)
          : Uri.parse(configured),
      mediaBase: const String.fromEnvironment('NEATIE_MEDIA_ORIGIN').isEmpty
          ? null
          : Uri.parse(const String.fromEnvironment('NEATIE_MEDIA_ORIGIN')),
      storageBase:
          const String.fromEnvironment('NEATIE_AUDIO_STORAGE_ORIGIN').isEmpty
              ? null
              : Uri.parse(
                  const String.fromEnvironment('NEATIE_AUDIO_STORAGE_ORIGIN')),
    );
    api.catalogMediaHints = true;
    api.preparationPolicy = _browserPreparationPolicy;
    final format = Uri.base.queryParameters['audio_format'];
    final supportsAac = web.HTMLAudioElement()
        .canPlayType('audio/mp4; codecs="mp4a.40.2"').isNotEmpty;
    api.preferredCachedVariant = format == 'opus'
        ? 'opus-v1'
        : format == 'aac' || supportsAac || defaultTargetPlatform == TargetPlatform.iOS ||
                const bool.fromEnvironment('NEATIE_INDEXED_AUDIO_WINDOW') &&
                    defaultTargetPlatform == TargetPlatform.android
            ? 'aac-v1'
            : '';
    api.accessToken =
        () => widget.auth.client?.auth.currentSession?.accessToken;
    api.online = () => web.window.navigator.onLine;
    api.transportRoute =
        api.base.origin == Uri.base.origin ? 'same_origin' : 'cross_origin';
    chartRegion = ChartRegion(
      store: BrowserSessionStore('$storageNamespace::chart-region'),
      detect: detectChartCountry,
    );
    scope = widget.auth.userId ?? 'guest';
    _loadFollowedArtists();
    _loadSavedAlbums();
    api.userScopeId = scope;
    _guestHome = _loadGuestHomeState(storageNamespace);
    api.familiarTrackIds = () => [
      ..._listeningHistory.snapshots.reversed,
      ..._listeningHistory.frequentSnapshots,
    ].map(extractTrackId).whereType<String>().toList();
    api.familiarTrackSnapshots = () => [
      ..._listeningHistory.frequentSnapshots.take(12),
      for (final liked in library?.likes.take(16) ?? const <Map<String, dynamic>>[])
        {...liked, 'liked': true},
      ..._listeningHistory.snapshots.reversed,
    ];
    api.homeScopeId = widget.auth.userId ?? _guestHome.scopeId;
    _listeningHistory = _loadListeningHistory();
    audio =
        BrowserAudio(artworkUrls: (track) => api.artworkUrls(track, 'track'));
    audio.setDiagnosticScope(storageNamespace, scope);
    audio.beforeDiagnosticCapture = () {
      _frameDiagnostics.currentState?.flush();
      _imageDiagnostics.currentState?.flush();
    };
    api.onDiagnostic = audio.record;
    player = WebPlayer(
      api,
      audio,
      BrowserSessionStore(storageNamespace, scope: scope),
    );
    _guestPlaybackEvents = audio.events.listen(_guestPlaybackEvent);
    _downloads = WebDownloads(scope);
    player.offlineSource = _downloads.source;
    unawaited(_downloads.refresh());
    audio.diagnosticContext = () => {'build': webBuild, ...player.diagnostics};
    audio.onReconcile = (reason) {
      player.reconcile();
      audio.record('reconciled', {'reason': reason});
    };
    audio.onPlay = () => unawaited(player.play());
    audio.onPause = player.pause;
    audio.onNext = () => unawaited(player.next());
    audio.onPrevious = () => unawaited(player.previous());
    audio.onSeek = player.seek;
    _lifecycle = ((web.Event event) {
      final visible =
          event.type != 'pagehide' && web.document.visibilityState == 'visible';
      if (visible) {
        audio.foreground();
      } else {
        audio.background();
      }
      audio.record('lifecycle', {'kind': event.type});
      player.lifecycle(event.type, visible: visible);
      if (visible) {
        if (mounted)
          setState(() {
            _foreground = true;
            _homeForegroundRevision++;
          });
        player.reconcile();
        unawaited(_hydrateHistory());
        if (tab == 2) unawaited(library?.refresh());
      } else {
        if (mounted) setState(() => _foreground = false);
        player.save();
      }
    }).toJS;
    web.window.addEventListener('pagehide', _lifecycle);
    web.window.addEventListener('pageshow', _lifecycle);
    web.document.addEventListener('visibilitychange', _lifecycle);
    _network = ((web.Event event) {
      audio.record('network-state', {
        'kind': event.type,
        'online': web.window.navigator.onLine,
      });
      if (event.type == 'online' && mounted) player.networkRestored();
      if (event.type == 'online' && mounted && _foreground) {
        setState(() => _homeForegroundRevision++);
        unawaited(_hydrateHistory(force: true));
      }
    }).toJS;
    web.window.addEventListener('online', _network);
    web.window.addEventListener('offline', _network);
    widget.auth.addListener(_accountChanged);
    if (widget.auth.passwordRecovery) tab = 2;
    _openLibrary();
    unawaited(_hydrateHistory());
  }

  void _openLibrary() {
    final accountId = widget.auth.userId;
    library?.removeListener(_libraryChanged);
    library?.dispose();
    library = accountId == null || widget.auth.client == null
        ? null
        : WebLibrary(
            widget.auth.client!,
            accountId,
            accessToken: api.accessToken,
            scopeIsCurrent: () => widget.auth.userId == accountId,
            playlistWritesEnabled: const bool.fromEnvironment(
              'WEB_PLAYLIST_WRITES',
            ),
          );
    library?.addListener(_libraryChanged);
    _likesRevision.value++;
    unawaited(library?.refresh());
  }

  void _libraryChanged() {
    _likesRevision.value++;
    api.preloadCachedMedia(library?.likes ?? const []);
    if (mounted) setState(() => _guestHomeRevision++);
  }

  Future<void> _addToPlaylist(Map<String, dynamic> track) async {
    if (track['offline_local'] == true) return;
    await showSongPlaylistPicker(context, library, player, track,
        onSignIn: _showAccount);
  }

  Future<void> _saveDownload(Map<String, dynamic> track) async {
    if (_downloads.busy || track['offline_local'] == true) return;
    final owner = scope;
    if (!WebDownloads.canDownload(track)) {
      await showDialog<void>(context: context, builder: (dialog) => AlertDialog(
        title: const Text('Save for offline'),
        content: const Text(
            'This stream has no download. Choose an audio file you own to save a copy in Library → Downloads.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialog),
              child: const Text('Cancel')),
          FilledButton(
            onPressed: () {
              if (scope == owner) _downloads.pickFiles(track: track);
              Navigator.pop(dialog);
            },
            child: const Text('Choose audio file'),
          ),
        ],
      ));
      return;
    }
    await _downloads.download(track);
    if (!mounted || scope != owner) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(_downloads.error ?? 'Saved to Downloads'),
    ));
  }

  void _openDownloads() {
    unawaited(_downloads.refresh());
    unawaited(showDialog<void>(
      context: context,
      builder: (_) => DownloadsPanel(downloads: _downloads, player: player),
    ));
  }

  void _accountChanged() {
    final next = widget.auth.userId ?? 'guest';
    api.homeScopeId = widget.auth.userId ?? _guestHome.scopeId;
    if (next != scope) {
      scope = next;
      _homeHypotheses = const {};
      _loadFollowedArtists();
      _loadSavedAlbums();
      _catalogShortcut = null;
      _playlistShortcut = null;
      _roomOpen = false;
      _roomVisited = false;
      api.userScopeId = next;
      player.changeAccount(BrowserSessionStore(storageNamespace, scope: next));
      _downloads.changeScope(next);
      unawaited(_downloads.refresh());
      audio.setDiagnosticScope(storageNamespace, next);
      _historyTracker.reset();
      _listeningHistory = _loadListeningHistory();
      _historyRetry?.cancel();
      _lastHistoryRefreshAt = null;
      _historyFailures = 0;
      _historyAgain = false;
      _guestHomeRevision++;
      _openLibrary();
      unawaited(_hydrateHistory());
    }
    if (widget.auth.passwordRecovery) {
      tab = 2;
      _roomOpen = false;
    }
    if (mounted) setState(() {});
  }

  void _navigate(int value) {
    if (value == 4) {
      _navigate(2);
      _showAccount();
      return;
    }
    final refocusSearch = value == 1 && tab == 1;
    setState(() {
      tab = value;
      _roomOpen = false;
      if (refocusSearch) _searchFocusRevision++;
    });
    if (value != 1) _searchInputFocus.unfocus();
    if (value == 0) unawaited(_hydrateHistory());
    if (value == 2) unawaited(library?.refresh());
  }

  BrowserSessionStore get _artistStore =>
      BrowserSessionStore('$storageNamespace::followed-artists', scope: scope);

  void _loadFollowedArtists() {
    try {
      _followedArtists = scope == 'guest'
          ? const []
          : (jsonDecode(_artistStore.read() ?? '[]') as List)
              .whereType<Map<String, dynamic>>().take(100).toList();
    } catch (_) {
      _followedArtists = const [];
    }
  }

  void _toggleArtistFollow(Map<String, dynamic> artist) {
    if (scope == 'guest' || artist['id'] is! String) return;
    final id = artist['id'];
    final exists = _followedArtists.any((item) => item['id'] == id);
    setState(() => _followedArtists = [
      if (!exists) artist,
      ..._followedArtists.where((item) => item['id'] != id).take(exists ? 100 : 99),
    ]);
    try {
      _artistStore.write(jsonEncode(_followedArtists));
    } catch (_) {/* Keep the current view usable if browser storage is blocked. */}
  }

  BrowserSessionStore get _albumStore =>
      BrowserSessionStore('$storageNamespace::saved-albums', scope: scope);

  void _loadSavedAlbums() {
    try {
      _savedAlbums = scope == 'guest' ? const [] :
          (jsonDecode(_albumStore.read() ?? '[]') as List)
              .whereType<Map<String, dynamic>>().toList();
    } catch (_) {
      _savedAlbums = const [];
    }
  }

  void _toggleSavedAlbum(Map<String, dynamic> album) {
    if (scope == 'guest') {
      _showAccount();
      return;
    }
    final id = catalogAlbumId(album);
    if (id.isEmpty) return;
    final saved = _savedAlbums.any((item) => catalogAlbumId(item) == id);
    final next = [
      if (!saved) {
        'id': id,
        'title': album['title'] ?? album['name'] ?? 'Album',
        'artist': album['artist'] ?? album['channel'] ?? album['author'],
        'thumbnail': api.artworkUrls(album, 'album').firstOrNull,
      },
      ..._savedAlbums.where((item) => catalogAlbumId(item) != id),
    ];
    try {
      _albumStore.write(jsonEncode(next));
      setState(() => _savedAlbums = next);
    } catch (_) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Could not save this album on this device.')),
      );
    }
  }

  void _openCatalogShortcut(String kind, Map<String, dynamic> item) {
    final fromTab = tab;
    final fromRoom = _roomOpen;
    setState(() {
      tab = 1;
      _roomOpen = false;
      _catalogShortcut = (
        kind: kind, item: item, revision: ++_shortcutRevision,
        onBack: () => setState(() {
          tab = fromTab;
          _roomOpen = fromRoom && player.current != null;
        }),
      );
    });
  }

  void _showAccount() {
    showDialog<void>(
      context: context,
      builder: (context) => Dialog(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 520, maxHeight: 660),
          child: Stack(
            children: [
              AccountScreen(auth: widget.auth),
              Positioned(
                right: 8,
                top: 8,
                child: IconButton(
                  tooltip: 'Close',
                  onPressed: () => Navigator.pop(context),
                  icon: const Icon(Icons.close),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  void showDiagnostics() async {
    audio.record('user-report-open', {'build': webBuild});
    var report = await audio.refreshDiagnosticReport(current: false);
    if (!mounted) return;
    var reportLoading = false;
    showDialog<void>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, update) => AlertDialog(
          title: const Text('Diagnostics'),
          content: SizedBox(
            width: 460,
            child: SingleChildScrollView(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  SelectableText(PlaybackDiagnostics.summary(report)),
                  if (_homeHypotheses.isNotEmpty)
                    ExpansionTile(
                      title: const Text('Home hypotheses'),
                      subtitle: Text(
                        '${_homeHypotheses['qualified'] ?? 0} qualified · '
                        '${_homeHypotheses['published'] ?? 0} selected',
                      ),
                      children: [
                        if (_homeHypotheses['feed_outcome'] case final String outcome)
                          Text('Refresh outcome · ${outcome.replaceAll('_', ' ')}'),
                        for (final row in
                            (_homeHypotheses['decisions'] as List? ?? const []).whereType<Map>())
                          ListTile(
                            dense: true,
                            title: Text('${row['concept']} · ${row['decision']}'),
                            subtitle: Text([
                              '${row['stage']} · ${row['reason']}'.replaceAll('_', ' '),
                              if (row['matched_concept'] case final String name) 'Matched $name',
                              if (row['qualified'] case final num count) '$count eligible tracks',
                              if (row['theme_matches'] case final num count) '$count theme matches',
                              if (row['playback_verified'] case final num count) '$count verified to play',
                              if (row['minimum'] case final num count) '$count required',
                              if (row['fresh'] case final num count) '$count fresh',
                              if (row['evidence'] case final Map proof)
                                '${proof['recordings']} supporting tracks · '
                                '${proof['artists']} artists · ${proof['repeated']} repeated',
                            ].join('\n')),
                          ),
                      ],
                    ),
                  const SizedBox(height: 14),
                  const Text(
                    'The session file contains every event in the latest listening run, including reloads and failures. Older runs remain available through Full history. Account IDs and tokens are excluded.',
                  ),
                  Text(
                    'Archived events: ${(report['archive'] as Map?)?['records'] ?? 0}',
                  ),
                  if ((report['archive'] as Map?)?['complete'] == false)
                    const Text(
                      'Some archive data could not be saved or read. Keep this page open and export now.',
                    ),
                  TextButton.icon(
                    onPressed: () {
                      player.pause();
                      web.window.open(
                        '/_media-comparison/',
                        '_blank',
                        'noopener',
                      );
                    },
                    icon: const Icon(Icons.compare_arrows),
                    label: const Text('PC / iPhone comparison'),
                  ),
                  TextButton.icon(
                    onPressed: reportLoading
                        ? null
                        : () async {
                            update(() => reportLoading = true);
                            final next = await audio.refreshDiagnosticReport();
                            if (context.mounted)
                              update(() {
                                report = next;
                                reportLoading = false;
                              });
                          },
                    icon: const Icon(Icons.refresh),
                    label: const Text('Capture current state'),
                  ),
                  TextButton.icon(
                    onPressed: reportLoading
                        ? null
                        : () async {
                            update(() => reportLoading = true);
                            audio.markUnexpectedSilence();
                            final next = await audio.refreshDiagnosticReport();
                            if (context.mounted)
                              update(() {
                                report = next;
                                reportLoading = false;
                              });
                          },
                    icon: const Icon(Icons.volume_off_outlined),
                    label: const Text('Mark unexpected silence'),
                  ),
                  ExpansionTile(
                    title: const Text('Event details'),
                    children: [
                      SelectableText(
                        const JsonEncoder.withIndent('  ').convert({
                          for (final entry in report.entries)
                            if (entry.key != 'archive') entry.key: entry.value,
                        }),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
          actions: [
            if (audio.canShareReport(report))
              TextButton.icon(
                onPressed: reportLoading
                    ? null
                    : () async {
                        try {
                          await audio.shareReport(report);
                        } catch (_) {
                          if (context.mounted)
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(
                                content: Text(
                                  'Report was not shared. You can use Download instead.',
                                ),
                              ),
                            );
                        }
                      },
                icon: const Icon(Icons.ios_share),
                label: const Text('Share report'),
              ),
            TextButton.icon(
              onPressed:
                  reportLoading ? null : () => audio.downloadReport(report),
              icon: const Icon(Icons.download),
              label: const Text('Download session report'),
            ),
            TextButton(
              onPressed: reportLoading
                  ? null
                  : () async {
                      update(() => reportLoading = true);
                      final history = await audio.refreshDiagnosticReport(
                          fullHistory: true);
                      if (!context.mounted) return;
                      audio.downloadReport(history);
                      update(() => reportLoading = false);
                    },
              child: const Text('Download full history'),
            ),
            TextButton(
              onPressed: () =>
                  audio.downloadReport(audio.diagnosticReport(full: false)),
              child: const Text('Download compact report'),
            ),
            TextButton(
              onPressed: () => Clipboard.setData(
                ClipboardData(text: PlaybackDiagnostics.summary(report)),
              ),
              child: const Text('Copy summary'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Close'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _excludeRecommendation(
      Map<String, dynamic> track, bool artist) async {
    final owner = scope;
    if (owner == 'guest') return;
    String message;
    try {
      await _catalog.excludeRecommendation(track, artist: artist);
      if (!mounted || scope != owner) return;
      setState(() => _recommendationRevision++);
      message = artist
          ? '${CatalogApi.recommendationArtist(track)} hidden from recommendations'
          : 'Song hidden from recommendations';
    } catch (_) {
      if (!mounted || scope != owner) return;
      message = 'Could not save your recommendation preference. Try again.';
    }
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _like(Map<String, dynamic> track) async {
    final repo = library;
    if (repo == null) {
      _navigate(4);
      return;
    }
    final liked = repo.likes.any(
      (t) => extractTrackId(t) == extractTrackId(track),
    );
    try {
      await repo.setLiked(track, !liked);
    } catch (_) {
      if (mounted && identical(library, repo))
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Could not update liked songs. Retry.')),
        );
    }
  }

  Map<String, dynamic> _homeSignals() => {
        ...buildWebHomeSignals(
          likedTracks: library?.likes ?? const [],
          playlists: library?.playlists ?? const [],
          libraryKnown:
              library == null || (!library!.loading && library!.error == null),
          allowColdStart: widget.auth.userId == null,
          playedSnapshots: _listeningHistory.snapshots,
          frequentSnapshots: _listeningHistory.frequentSnapshots,
        ),
        'listening_history_available':
            scope == 'guest' || _listeningHistory.hasHistorySnapshot,
      };

  String get _listeningStorageKey => scope == 'guest'
      ? 'neatie:guest-home:${Uri.parse(storageNamespace).origin}'
      : 'neatie:$scope:home-history:${Uri.parse(storageNamespace).origin}';

  GuestHomeState _loadListeningHistory() {
    if (scope == 'guest') return _guestHome;
    try {
      final saved = web.window.localStorage.getItem(_listeningStorageKey);
      if (saved != null)
        return GuestHomeState.decode(saved, expectedScope: scope);
    } catch (_) {
      /* The account still has an isolated in-memory history. */
    }
    return GuestHomeState(scopeId: scope);
  }

  Future<void> _hydrateHistory({bool force = false}) async {
    if (scope == 'guest') return;
    final expectedScope = scope;
    final history = _listeningHistory;
    if (identical(_historySyncing, history)) {
      if (force) _historyAgain = true;
      return;
    }
    if (!force &&
        history.pendingPlays.isEmpty &&
        _lastHistoryRefreshAt != null &&
        DateTime.now().difference(_lastHistoryRefreshAt!) <
            const Duration(seconds: 15)) return;
    _historyRetry?.cancel();
    _historySyncing = history;
    var failed = false;
    bool current() =>
        mounted &&
        scope == expectedScope &&
        identical(history, _listeningHistory);
    try {
      final catalog = CatalogApi(api);
      // Retry unconfirmed events with the same keys and timestamps. Retire
      // them only when the matching committed history snapshot confirms them.
      final payload = await catalog.history(
        pendingPlays: history.pendingPlays,
        pendingPlayKeys: history.pendingPlayKeys,
      );
      if (!current() || payload['user_scope_id'] != expectedScope) return;
      if (payload['status'] != 'success')
        throw StateError('History is unavailable.');
      history.reconcileAccount(
        older: MusicApi.tracks(payload['older_plays']),
        recent: MusicApi.tracks(payload['recent_track_snapshots']),
        frequent: MusicApi.tracks(payload['frequent_track_snapshots']),
        acknowledgedPlayKeys: (payload['acknowledged_play_keys'] as List? ?? [])
            .whereType<String>(),
      );
      _lastHistoryRefreshAt = DateTime.now();
      _historyFailures = 0;
      _saveGuestHomeState();
      setState(() => _guestHomeRevision++);
    } catch (_) {
      failed = true;
    } finally {
      if (identical(_historySyncing, history)) _historySyncing = null;
      if (current()) {
        if (failed) _historyFailures++;
        final again = _historyAgain;
        _historyAgain = false;
        if (failed || history.pendingPlays.isNotEmpty || again) {
          audio.record('history-sync', {
            'failed': failed,
            'kind': history.pendingPlays.isEmpty ? 'refresh' : 'pending',
          });
          _historyRetry = Timer(
            Duration(seconds: min(30, 2 << min(_historyFailures, 4))),
            () {
              if (current() && _foreground)
                unawaited(_hydrateHistory(force: true));
            },
          );
        }
      }
    }
  }

  GuestHomeState _loadGuestHomeState(String backend) {
    final key = 'neatie:guest-home:${Uri.parse(backend).origin}';
    try {
      final saved = web.window.localStorage.getItem(key);
      if (saved != null) return GuestHomeState.decode(saved);
    } catch (_) {
      // Private browsing may deny storage; this session still gets an isolated scope.
    }
    final fresh = GuestHomeState(
      scopeId: GuestHomeState.newScopeId(Random.secure()),
    );
    try {
      web.window.localStorage.setItem(key, fresh.encode());
    } catch (_) {}
    return fresh;
  }

  void _saveGuestHomeState() {
    try {
      web.window.localStorage.setItem(
        _listeningStorageKey,
        _listeningHistory.encode(),
      );
    } catch (_) {}
  }

  void _guestPlaybackEvent(String event) {
    if (player.current?['offline_local'] == true) return;
    if (!_historyTracker.observe(
      event,
      operation: player.listeningEpoch,
      trackId: extractTrackId(player.current),
      loadedTrackId: audio.loadedTrackId,
      position: audio.position,
      paused: audio.paused,
    )) return;
    final track = player.current;
    if (track == null) return;
    final now = DateTime.now();
    if (scope == 'guest') {
      _listeningHistory.recordPlayedSnapshot(track, at: now);
    } else {
      try {
        _listeningHistory.queueAccountPlay(track, at: now);
      } catch (_) {
        audio.record('history-sync', {'failed': true, 'kind': 'backlog_full'});
        if (mounted)
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(
              content: Text('Listening history needs to reconnect and sync.'),
            ),
          );
      }
    }
    _guestHomeRevision++;
    _saveGuestHomeState();
    if (scope != 'guest') {
      unawaited(_hydrateHistory(force: true));
    }
    if (mounted) setState(() {});
  }

  PlaybackDock _playbackDock(bool wide) => PlaybackDock(
        player: player,
        onAddToPlaylist: _addToPlaylist,
        audio: audio,
        wide: wide,
        onOpen: _openListeningRoom,
        liked: player.current != null && _isLiked(player.current!),
        onLike: () {
          if (player.current case final track?) unawaited(_like(track));
        },
        onRepeat: () => setState(player.toggleRepeatOne),
      );

  void _openListeningRoom({ListeningRoomPane? pane}) {
    if (player.current == null) return;
    _searchInputFocus.unfocus();
    setState(() {
      _roomOpen = true;
      _roomVisited = true;

      _roomDestination = (pane: pane, revision: _roomDestination.revision + 1);
    });
  }

  Widget _listeningRoom({required bool active}) => ListeningRoom(
        player: player,
        active: active,
        catalog: _catalog,
        destination: _roomDestination,
        onExit: () => setState(() => _roomOpen = false),
        returnLabel: names[tab],
        initials: (widget.auth.displayName ?? '').trim().isEmpty ? widget.auth.initial :
            widget.auth.displayName!.trim().split(RegExp(r'\s+')).take(2).map((part) => part.characters.first).join().toUpperCase(),
        onLike: _like,
        onAddToPlaylist: _addToPlaylist,
        onDownload: _saveDownload,
        onExcludeRecommendation:
            scope == 'guest' ? null : _excludeRecommendation,
        isLiked: _isLiked,
        likesListenable: _likesRevision,
        conversationStore: (scope) => BrowserSessionStore(
            '${api.base}::song-conversations-v1',
            scope: scope),
        onOpenArtist: (artist) => _openCatalogShortcut('artist', artist),
      );

  bool _isLiked(Map<String, dynamic> track) =>
      library?.likes
          .any((item) => extractTrackId(item) == extractTrackId(track)) ??
      false;

  void _openSearch() => setState(() {
        tab = 1;
        _roomOpen = false;
        _searchFocusRevision++;
      });

  Widget _homeHeader() {
    final width = MediaQuery.sizeOf(context).width;
    final name = (widget.auth.displayName ?? '').trim();
    final initials = name.isEmpty ? widget.auth.initial :
        name.split(RegExp(r'\s+')).take(2).map((part) => part.characters.first).join().toUpperCase();
    if (!NeatieDesign.desktopHome(context)) {
      return MobileHomeHeader(
        initials: initials,
        onSearch: _openSearch,
        onAccount: () => _navigate(2),
      );
    }
    return SizedBox(
      height: width <= 940 ? 76 : 94,
      child: Padding(
        padding: EdgeInsets.symmetric(horizontal: NeatieDesign.homePadding(context)),
        child: Row(children: [
          Expanded(child: Text('Home', style: NeatieDesign.display(29).copyWith(fontWeight: FontWeight.w800))),
          SizedBox(
            width: width <= 655 ? 175 : width <= 940 ? 204 : 282,
            child: OutlinedButton.icon(
              onPressed: _openSearch,
              style: OutlinedButton.styleFrom(
                alignment: Alignment.centerLeft,
                minimumSize: const Size(0, 42),
                visualDensity: VisualDensity.standard,
                side: const BorderSide(color: NeatieDesign.line),
                foregroundColor: NeatieDesign.muted,
                backgroundColor: const Color(0xff20211e),
                shape: const StadiumBorder(),
              ),
              icon: const DesktopNavigationIcon(DesktopGlyph.search),
              label: const Text('Search music', maxLines: 1, overflow: TextOverflow.ellipsis),
            ),
          ),
          const SizedBox(width: 13),
          IconButton(
            tooltip: widget.auth.email ?? 'Account',
            onPressed: () => _navigate(2),
            style: IconButton.styleFrom(backgroundColor: NeatieDesign.accent,
                foregroundColor: NeatieDesign.background, minimumSize: const Size.square(40)),
            icon: Text(initials, style: const TextStyle(color: NeatieDesign.background, fontSize: 14, fontWeight: FontWeight.w800)),
          ),
        ]),
      ),
    );
  }

  Widget _desktopSidebar() {
    final width = MediaQuery.sizeOf(context).width;
    final slim = width <= 940;
    final narrow = width <= 1190;
    Widget entry(String label, DesktopGlyph icon, VoidCallback? tap, {bool selected = false}) =>
        Padding(padding: const EdgeInsets.only(bottom: 4), child: Tooltip(
          message: slim ? label : '',
          child: Semantics(selected: selected, child: TextButton(
            onPressed: tap,
            style: TextButton.styleFrom(
              minimumSize: const Size(0, 45),
              visualDensity: VisualDensity.standard,
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              foregroundColor: selected ? const Color(0xffffc18c) : const Color(0xffd1d1c9),
              backgroundColor: selected ? const Color(0xff393229) : null,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9)),
              padding: EdgeInsets.symmetric(horizontal: slim ? 0 : narrow ? 9 : 15),
            ),
            child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
              DesktopNavigationIcon(icon),
              if (!slim) ...[
                SizedBox(width: narrow ? 10 : 14),
                Expanded(child: Text(label, maxLines: 1, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontFamily: 'NeatieSans', fontSize: 14,
                      letterSpacing: 0, fontVariations: [FontVariation.weight(650)]))),
              ],
            ]),
          )),
        ));
    return Container(
      width: slim ? 68 : width <= 1190 ? 174 : 214,
      decoration: const BoxDecoration(color: Color(0xff1c1d1a),
          border: Border(right: BorderSide(color: NeatieDesign.line))),
      padding: EdgeInsets.fromLTRB(slim ? 9 : 16, slim ? 22 : 25, slim ? 9 : 16, 12),
      child: CustomScrollView(slivers: [
        SliverToBoxAdapter(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Padding(
            padding: EdgeInsets.only(left: slim ? 0 : narrow ? 5.5 : 12.5, bottom: slim ? 26 : 34),
            child: Row(mainAxisAlignment: slim ? MainAxisAlignment.center : MainAxisAlignment.start, children: [
              for (final h in [11.0, 25.0, 18.0, 11.0])
                Container(height: h, width: 4, margin: EdgeInsets.fromLTRB(1.5, slim ? 0 : 8, 1.5, 0),
                  decoration: BoxDecoration(color: const Color(0xffffc18c), borderRadius: BorderRadius.circular(4))),
              if (!slim) ...[
                const SizedBox(width: 9),
                Flexible(child: FittedBox(fit: BoxFit.scaleDown, child: Text('neatie',
                    style: NeatieDesign.display(narrow ? 22 : 25).copyWith(height: 1.4,
                        letterSpacing: -1.3, fontWeight: FontWeight.w800)))),
              ],
            ]),
          ),
          for (var i = 0; i < names.length; i++)
            entry(names[i], DesktopGlyph.values[i], () => _navigate(i), selected: !_roomOpen && tab == i),
          const Divider(height: 39, indent: 6, endIndent: 6, thickness: 1),
          AnimatedBuilder(animation: player, builder: (context, _) => Column(children: [
            entry('Now Playing', DesktopGlyph.playing,
                player.current == null ? null : _openListeningRoom, selected: _roomOpen),
          ])),
          if (scope != 'guest') ...[
            const Divider(height: 35, indent: 6, endIndent: 6),
            TextButton(
              style: TextButton.styleFrom(padding: const EdgeInsets.symmetric(horizontal: 6),
                  alignment: Alignment.centerLeft, foregroundColor: NeatieDesign.muted),
              onPressed: () => setState(() => _sidebarArtists = !_sidebarArtists),
              child: Tooltip(message: _sidebarArtists ? 'Show playlists' : 'Show artists',
                child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                  if (!slim) Expanded(child: Text(_sidebarArtists ? 'ARTISTS' : 'PLAYLISTS',
                      maxLines: 1, overflow: TextOverflow.ellipsis, style: NeatieDesign.eyebrow.copyWith(
                        fontSize: 11, letterSpacing: 2, fontWeight: FontWeight.w800))),
                  if (slim) const Icon(Icons.swap_horiz_rounded, size: 15),
                ])),
            ),
          ],
        ])),
        if (scope != 'guest') _sidebarCollection(slim: slim, desktop: true),
        SliverFillRemaining(hasScrollBody: false, child: Align(alignment: Alignment.bottomLeft,
            child: IconButton(tooltip: 'Diagnostics · Build $webBuild', onPressed: showDiagnostics,
                icon: const Icon(Icons.tune_rounded, size: 16, color: NeatieDesign.muted)))),
      ]),
    );
  }

  Widget _sidebar({required bool desktop, VoidCallback? closeDrawer}) => Container(
        width: closeDrawer == null ? 182 : 232,
        decoration: const BoxDecoration(
          color: NeatieDesign.surface,
          border: Border(right: BorderSide(color: NeatieDesign.line)),
        ),
        padding: const EdgeInsets.fromLTRB(12, 22, 12, 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: CustomScrollView(
                slivers: [
                  SliverToBoxAdapter(
                    child: NeatieNavigation(
                      labels: names,
                      icons: icons,
                      selected: !_roomOpen ? tab : -1,
                      onSelect: (index) {
                        closeDrawer?.call();
                        _navigate(index);
                      },
                      vertical: true,
                    ),
                  ),
                  const SliverToBoxAdapter(child: Divider(height: 24)),
                  SliverToBoxAdapter(
                    child: AnimatedBuilder(
                      animation: player,
                      builder: (context, _) => Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          _roomShortcut(closeDrawer),
                        ],
                      ),
                    ),
                  ),
                  if (scope != 'guest' && (desktop || closeDrawer != null)) ...[
                    SliverToBoxAdapter(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Divider(height: 24),
                          Wrap(spacing: 6, children: [
                            ChoiceChip(
                              label: const Text('Playlists'),
                              selected: !_sidebarArtists,
                              onSelected: (_) => setState(() => _sidebarArtists = false),
                            ),
                            ChoiceChip(
                              label: const Text('Artists'),
                              selected: _sidebarArtists,
                              onSelected: (_) => setState(() => _sidebarArtists = true),
                            ),
                          ]),
                          const SizedBox(height: 8),
                        ],
                      ),
                    ),
                    _sidebarCollection(closeDrawer: closeDrawer),
                  ],
                ],
              ),
            ),
            const Divider(),
            TextButton.icon(
              onPressed: () {
                closeDrawer?.call();
                showDiagnostics();
              },
              icon: const Icon(Icons.tune_rounded, size: 16),
              label: const Text('Diagnostics'),
            ),
            if (closeDrawer == null)
              const Text('Build $webBuild',
                  style: TextStyle(fontSize: 9, color: NeatieDesign.muted)),
          ],
        ),
      );

  Widget _roomShortcut(VoidCallback? closeDrawer) {
    const label = 'Now Playing';
    const icon = Icons.graphic_eq;
    final selected = _roomOpen;
    return Semantics(
      selected: selected,
      child: TextButton(
        style: TextButton.styleFrom(
          alignment: Alignment.centerLeft,
          foregroundColor: selected ? NeatieDesign.accent : NeatieDesign.muted,
          backgroundColor: selected ? NeatieDesign.accent.withValues(alpha: .12) : null,
          minimumSize: const Size(0, 40),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
        ),
        onPressed: player.current == null ? null : () {
          closeDrawer?.call();
          _openListeningRoom();
        },
        child: Row(children: [
          Icon(icon, size: 17),
          const SizedBox(width: 10),
          Expanded(child: Text(label)),
        ]),
      ),
    );
  }

  Widget _sidebarCollection({VoidCallback? closeDrawer, bool slim = false, bool desktop = false}) {
    final artists = _sidebarArtists;
    final rows = artists ? _followedArtists : library?.playlists ?? const [];
    if (rows.isEmpty) {
      if (slim) return const SliverToBoxAdapter(child: SizedBox.shrink());
      return SliverToBoxAdapter(child: Padding(
        padding: const EdgeInsets.only(top: 10),
        child: Text(_sidebarArtists ? 'Follow artists to see them here.' : 'Your playlists will appear here.',
            style: const TextStyle(fontSize: 11, color: NeatieDesign.muted)),
      ));
    }
    return SliverList.builder(
      itemCount: rows.length,
      itemBuilder: (_, index) {
        final row = rows[index];
        final id = '${row['id']}';
        final name = '${row['name'] ?? row['title'] ?? ''}';
        final tracks = row['tracks'] as List? ?? const [];
        final art = artists ? row : tracks.firstOrNull;
        final cover = ClipRRect(
            borderRadius: artists ? BorderRadius.circular(18) : NeatieDesign.thumbnailFrame,
            child: ArtworkImage(
              width: desktop ? 34 : 32, height: desktop ? 34 : 32,
              urls: art is Map<String, dynamic>
                ? api.artworkUrls(art, artists ? 'artist' : 'track') : const [],
              icon: artists ? Icons.person_outline : Icons.playlist_play,
            ),
          );
        void openShortcut() {
            closeDrawer?.call();
            if (artists) {
              _openCatalogShortcut('artist', row);
            } else {
              final fromTab = tab;
              final fromRoom = _roomOpen;
              setState(() {
                tab = 2;
                _roomOpen = false;
                _playlistShortcut = (
                  id: id, revision: ++_shortcutRevision,
                  onBack: () => setState(() {
                    tab = fromTab;
                    _roomOpen = fromRoom && player.current != null;
                  }),
                );
              });
            }
        }
        if (slim) return IconButton(tooltip: name, onPressed: openShortcut, icon: cover);
        return ListTile(
          dense: true,
          minTileHeight: desktop ? 52 : null,
          contentPadding: EdgeInsets.symmetric(horizontal: desktop ? 5 : 0),
          minLeadingWidth: desktop ? 34 : 32,
          horizontalTitleGap: desktop ? 14 : 8,
          leading: cover,
          title: Text(name, maxLines: 1, overflow: TextOverflow.ellipsis,
              style: desktop ? const TextStyle(fontFamily: 'NeatieSans',
                  fontSize: 13, letterSpacing: 0, fontVariations: [FontVariation.weight(650)]) : null),
          onTap: openShortcut,
        );
      },
    );
  }

  Widget _header(bool wide) {

    return Padding(
        padding: EdgeInsets.symmetric(
            horizontal: wide ? 24 : 6, vertical: wide ? 7 : 3),
        child: Row(
          children: [
            if (!wide)
              Builder(builder: (context) => IconButton(
                tooltip: 'Open navigation',
                onPressed: Scaffold.of(context).openDrawer,
                icon: const Icon(Icons.menu_rounded, size: 19),
              )),
            Expanded(
              child: Text(names[tab],
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(context).textTheme.titleSmall),
            ),
            if (wide)
              TweenAnimationBuilder<double>(
                tween: Tween<double>(end: tab == 1 && !_roomOpen ? 0 : 1),
                duration: MediaQuery.disableAnimationsOf(context)
                    ? Duration.zero : const Duration(milliseconds: 200),
                curve: Curves.easeOutCubic,
                builder: (context, width, child) {
                  if (width == 0) return const SizedBox.shrink();
                  return ClipRect(
                    child: Align(
                      widthFactor: width,
                      alignment: Alignment.centerRight,
                      child: Opacity(opacity: width, child: child),
                    ),
                  );
                },
                child: Padding(
                        padding: const EdgeInsets.only(right: 10),
                        child: OutlinedButton.icon(
                          onPressed: tab == 1 && !_roomOpen ? null : _openSearch,
                          icon: const Icon(Icons.search, size: 17),
                          label: const Text('Search music'),
                        ),
                      ),
              ),
            if (!wide)
              IconButton(
                tooltip: 'Search',
                onPressed: _openSearch,
                icon: const Icon(Icons.search, size: 19),
              ),
            IconButton(
              tooltip: widget.auth.email ?? 'Account',
              onPressed: () => _navigate(2),
              style: IconButton.styleFrom(backgroundColor: NeatieDesign.raised),
              icon: widget.auth.avatarUrl == null
                  ? const Icon(Icons.person_outline_rounded, size: 20)
                  : CircleAvatar(
                      radius: 14,
                      foregroundImage: NetworkImage(widget.auth.avatarUrl!),
                      onForegroundImageError: (_, __) {},
                      child: const Icon(Icons.person_outline_rounded, size: 18),
                    ),
            ),
          ],
        ),
      );
  }

  @override
  Widget build(BuildContext context) {
    final room = _roomOpen;
    final desktopShell = NeatieDesign.desktopHome(context) && (!room || !NeatieDesign.isMobile(context));
    final wide = desktopShell || !NeatieDesign.isMobile(context);
    final desktop = defaultTargetPlatform != TargetPlatform.iOS &&
        defaultTargetPlatform != TargetPlatform.android;
    final homeScope = scope;
    final pageChildren = <Widget>[
      if (scope == 'guest')
        GuestHome(
          key: ValueKey(_guestHome.scopeId),
          api: api,
          load: _catalog.homePublicCollections,
          history: [..._guestHome.snapshots.reversed, ..._guestHome.frequentSnapshots],
          recent: GuestHomeState.jumpBackIn(
            _guestHome.snapshots, _guestHome.frequentSnapshots,
          ),
          onPlay: (track) {
            api.clearSearchContext();
            unawaited(player.start(track));
          },
          onSignIn: _showAccount,
          onSearch: () => _navigate(1),
        )
      else
        CatalogScreen(
          key: ValueKey('home:$scope'),
          api: api,
          catalogApi: _catalog,
          home: true,
          homeStore:
              BrowserSessionStore('$storageNamespace::home-feed', scope: scope),
          motionActive: !room,
          active: !room && tab == 0,
          player: player,
          onLike: _like,
          onAddToPlaylist: _addToPlaylist,
          onDownload: _saveDownload,
          homeSignals: _homeSignals,
          listeningHistory: () => [
            ..._listeningHistory.olderPlays,
            ..._listeningHistory.snapshots,
            ..._listeningHistory.frequentSnapshots,
          ],
          onHomePainted: () => web.window.performance.mark('neatie:home-painted'),
          onHomeHypotheses: (report) {
            if (scope == homeScope) _homeHypotheses = report;
          },
          homeSignalRevision: _guestHomeRevision,
          foreground: _foreground,
          foregroundRevision: _homeForegroundRevision,
          recommendationRevision: _recommendationRevision,
          onExcludeRecommendation: _excludeRecommendation,
          likedTracks: library?.likes ?? const [],
          followedArtists: _followedArtists,
          onFollowArtist: _toggleArtistFollow,
          savedAlbums: _savedAlbums,
          onSaveAlbum: _toggleSavedAlbum,
          homeSignalsReady: library == null || !library!.loading,
          likesReady: library == null ||
              (!library!.loading && library!.error == null),
        ),
      CatalogScreen(
        key: ValueKey('search:$scope'),
        searchFocus: _searchInputFocus,
        searchFocusRevision: _searchFocusRevision,
        api: api,
        catalogApi: _catalog,
        home: false,
        active: !room && tab == 1,
        historyStore: BrowserSessionStore(
          '$storageNamespace::search-history',
          scope: scope == 'guest' ? _guestHome.scopeId : scope,
        ),
        recentQueries: library?.recentSearchQueries,
        homeSignals: _homeSignals,
        player: player,
        likedTracks: library?.likes ?? const [],
        shortcut: _catalogShortcut,
        followedArtists: _followedArtists,
        onFollowArtist: scope == 'guest' ? null : _toggleArtistFollow,
        savedAlbums: _savedAlbums,
        onSaveAlbum: _toggleSavedAlbum,
        onExcludeRecommendation: scope == 'guest' ? null : _excludeRecommendation,
        onLike: _like,
        onAddToPlaylist: _addToPlaylist,
        onDownload: _saveDownload,
      ),
      LibraryScreen(
        auth: widget.auth,
        active: !room && tab == 2,
        library: library,
        player: player,
        onSignIn: _showAccount,
        onOpenDownloads: _openDownloads,
        savedAlbums: _savedAlbums,
        onOpenAlbum: (album) => _openCatalogShortcut('album', album),
        onSaveAlbum: _toggleSavedAlbum,
        playlistShortcut: _playlistShortcut,
        listeningHistory: _listeningHistory.snapshots.reversed.toList(),
      ),
      ExploreScreen(
        key: ValueKey('explore:$scope'),
        api: _catalog,
        player: player,
        active: !room && tab == 3 && _foreground,
        region: chartRegion,
        affinityArtists: {
          for (final artist in _followedArtists)
            if (artist['name'] case final String name) name.trim().toLowerCase(),
          for (final track in _listeningHistory.frequentSnapshots)
            if ((track['channel'] ?? track['artist']) case final String name)
              name.trim().toLowerCase(),
        },
        onLike: _like,
        onAddToPlaylist: _addToPlaylist,
        onDownload: _saveDownload,
        savedAlbums: _savedAlbums,
        onSaveAlbum: _toggleSavedAlbum,
        isLiked: (track) => library?.likes.any(
          (item) => extractTrackId(item) == extractTrackId(track)) ?? false,
      ),
    ];
    final pages = IndexedStack(
      index: tab,
      children: [
        for (var i = 0; i < pageChildren.length; i++)
          PageEntrance(
            key: ValueKey('page:$scope:$i'),
            active: !room && tab == i,
            child: pageChildren[i],
          ),
      ],
    );
    final motion = MediaQuery.disableAnimationsOf(context) ? Duration.zero : const Duration(milliseconds: 380);
    final roomLayer = _roomVisited && player.current != null
        ? TweenAnimationBuilder<double>(
            key: ValueKey('room:$scope'),
            tween: Tween(begin: 0, end: room ? 1 : 0),
            duration: motion,
            curve: Curves.easeOutCubic,
            child: IgnorePointer(
              ignoring: !room,
              child: ExcludeFocus(excluding: !room, child: TickerMode(
                enabled: room, child: _listeningRoom(active: room),
              )),
            ),
            builder: (context, value, child) => Offstage(
              offstage: value == 0,
              child: Transform.translate(
                offset: Offset(0, (1 - value) * 52),
                child: Stack(fit: StackFit.expand, children: [
                  RepaintBoundary(child: child),
                  if (value < 1) IgnorePointer(child: ColoredBox(
                    color: NeatieDesign.background.withValues(alpha: 1 - value),
                  )),
                ]),
              ),
            ),
          )
        : null;

    return UiPerformanceProbe(
        key: _frameDiagnostics,
        surface: room ? 'player' : names[tab].toLowerCase(),
        enabled: _foreground,
        onSummary: (summary) => audio.record('ui-frame-summary', summary),
        child: ArtworkDiagnosticsScope(
            key: _imageDiagnostics,
            dataSaver: api.preparationPolicy() == PreparationPolicy.dataSaver,
            playback: player,
            deferHd: () => player.busy,
            onSummary: (summary) => audio.record('image-load-summary', summary),
            child: Scaffold(
              drawerEnableOpenDragGesture: false,
              drawer: wide ? null : Drawer(
                width: 232,
                child: SafeArea(child: Builder(builder: (context) =>
                  _sidebar(desktop: false, closeDrawer: Scaffold.of(context).closeDrawer),
                )),
              ),
              body: SafeArea(
                bottom: false,
                child: Stack(fit: StackFit.expand, children: [
                  Offstage(offstage: room, child: TickerMode(enabled: !room,
                    child: Row(children: [
                      if (desktopShell) _desktopSidebar()
                      else if (wide) _sidebar(desktop: desktop),
                      Expanded(child: Column(children: [
                        if (tab == 0 && (desktopShell || !wide)) _homeHeader() else _header(wide),
                        Expanded(child: pages),
                      ])),
                    ]),
                  )),
                  if (roomLayer != null) roomLayer,
                ]),
              ),
              bottomNavigationBar: room ? null : SafeArea(
                top: false,
                child: AnimatedBuilder(
                  animation: player,
                  builder: (context, _) => Column(mainAxisSize: MainAxisSize.min, children: [if (player.current != null) _playbackDock(wide)]),
                ),
              ),
            )));
  }

  @override
  void dispose() {
    _downloads.dispose();
    _searchInputFocus.dispose();
    _likesRevision.dispose();
    _historyRetry?.cancel();
    web.window.removeEventListener('online', _network);
    web.window.removeEventListener('offline', _network);
    widget.auth.removeListener(_accountChanged);
    library?.removeListener(_libraryChanged);
    library?.dispose();
    web.window.removeEventListener('pagehide', _lifecycle);
    web.window.removeEventListener('pageshow', _lifecycle);
    web.document.removeEventListener('visibilitychange', _lifecycle);
    _guestPlaybackEvents.cancel();
    player.dispose();
    chartRegion.dispose();
    api.client.close();
    super.dispose();
  }
}
