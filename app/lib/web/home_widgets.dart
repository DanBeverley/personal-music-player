import 'dart:async';
import 'dart:math' as math;
import 'dart:ui' as ui;
import '../logic/track_metadata.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show OverflowBoxFit;
import 'package:flutter/services.dart';
import 'artwork_image.dart';
import 'music_api.dart';
import 'design_system.dart';
import 'browse_widgets.dart';
import 'editorial_placeholder.dart';
import 'mix_cover.dart';
import 'guest_home_state.dart';

part 'desktop_home.dart';
part 'mobile_home.dart';

class GuestHome extends StatefulWidget {
  const GuestHome({
    super.key,
    required this.api,
    required this.load,
    required this.recent,
    this.history = const [],
    required this.onPlay,
    required this.onSignIn,
    required this.onSearch,
  });

  final MusicApi api;
  final Future<Map<String, dynamic>> Function() load;
  final List<Map<String, dynamic>> recent;
  final List<Map<String, dynamic>> history;
  final ValueChanged<Map<String, dynamic>> onPlay;
  final VoidCallback onSignIn, onSearch;

  @override
  State<GuestHome> createState() => _GuestHomeState();
}

class _GuestHomeState extends State<GuestHome> {
  List<Map<String, dynamic>> charts = const [];
  bool loading = false;
  bool unavailable = false;

  @override
  void initState() {
    super.initState();
    unawaited(_refresh());
  }

  Future<void> _refresh() async {
    if (loading) return;
    setState(() => loading = true);
    try {
      final result = await widget.load();
      if (!mounted) return;
      final rows = <Map<String, dynamic>>[];
      for (final card in (result['cards'] as List? ?? const []).whereType<Map>()) {
        final tracks = MusicApi.tracks(card['tracks']);
        if (tracks.isEmpty) continue;
        rows.add({'title': card['title'] ?? 'Popular now', 'items': tracks});
      }
      unavailable = rows.isEmpty;
      if (rows.isNotEmpty) charts = rows;
    } catch (_) {
      unavailable = true;
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final mobile = NeatieDesign.isMobile(context);
    final recent = widget.recent;
    // Derive guest shelves locally. No history leaves the browser.
    final seen = recent.map(GuestHomeState.recordingIdentity).toSet();
    bool takeTrack(Map<String, dynamic> t) => extractTrackId(t) != null &&
        t['playable'] != false && seen.add(GuestHomeState.recordingIdentity(t));
    final older = widget.history.where(takeTrack).take(10).toList();
    final artists = widget.history.map((t) => '${t['artist'] ?? ''}'.trim().toLowerCase())
        .where((a) => a.isNotEmpty && a != 'unknown artist').toSet();
    final related = charts.expand((row) => MusicApi.tracks(row['items']))
        .where((t) => artists.contains('${t['artist'] ?? ''}'.trim().toLowerCase()))
        .where(takeTrack).take(10).toList();
    final sections = <(String, List<Map<String, dynamic>>)>[
      if (recent.isNotEmpty) ('Jump back in', recent),
      if (related.isNotEmpty) ('From artists you play', related),
      if (older.isNotEmpty) ('Rediscover', older),
      for (final row in charts)
        ('${row['title']}', MusicApi.tracks(row['items'])
            .where(takeTrack).take(10).toList()),
    ];
    return RefreshIndicator(
      onRefresh: _refresh,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: EdgeInsets.fromLTRB(mobile ? 16 : 36, 16, mobile ? 16 : 36, 36),
        children: [
          Row(children: [
            Expanded(child: Text('Explore music',
                style: NeatieDesign.display(mobile ? 22 : 30))),
            TextButton(onPressed: widget.onSignIn, child: const Text('Sign in')),
          ]),
          if (loading) const LinearProgressIndicator(),
          if (unavailable && !loading)
            Wrap(crossAxisAlignment: WrapCrossAlignment.center, children: [
              const Text('Couldn’t update charts.'),
              TextButton(onPressed: _refresh, child: const Text('Retry')),
              TextButton(onPressed: widget.onSearch, child: const Text('Search music')),
            ]),
          for (final (title, tracks) in sections)
            if (tracks.isNotEmpty) ...[
              const SizedBox(height: 18),
              Text(title, style: NeatieDesign.display(mobile ? 19 : 22)),
              LayoutBuilder(builder: (context, bounds) {
                final columns = (bounds.maxWidth / (mobile ? 136 : 168)).floor().clamp(1, 12);
                const gap = 6.0;
                return _Rail(
                  key: ValueKey(title),
                  name: title,
                  count: tracks.length,
                  columns: columns,
                  height: MediaQuery.textScalerOf(context).scale(72),
                  squareCover: true,
                  gap: gap,
                  item: (index, width) {
                    final track = tracks[index];
                    return HomeCollectionCard(
                      api: widget.api, width: width, kind: 'track', item: track,
                      title: '${track['title']}', subtitle: '${track['artist'] ?? ''}',
                      onOpen: () => widget.onPlay(track), onPlay: null,
                    );
                  },
                );
              }),
            ],
        ],
      ),
    );
  }
}

class HomeLikesSection extends StatelessWidget {
  const HomeLikesSection(
      {super.key,
      required this.api,
      required this.tracks,
      required this.onOpen,
      required this.onPlay,
      required this.onShuffle});
  final MusicApi api;
  final List<Map<String, dynamic>> tracks;
  final VoidCallback onOpen, onShuffle;
  final ValueChanged<int> onPlay;
  @override
  Widget build(BuildContext context) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 24),
      child: Column(children: [
        ArtworkSurface(
            artwork: tracks.isEmpty
                ? null
                : (size) => HomeArtwork(
                    api: api, item: tracks.first, kind: 'track', size: size),
            child: Material(
                color: Colors.transparent,
                child: InkWell(
                    onTap: onOpen,
                    child: Padding(
                        padding: const EdgeInsets.all(22),
                        child: Row(children: [
                          ExcludeSemantics(
                              child: SizedBox(
                                  width: 62,
                                  height: 66,
                                  child: Stack(
                                      alignment: Alignment.center,
                                      children: [
                                        for (var i = 2; i >= 0; i--)
                                          Transform.translate(
                                              offset: Offset(-i * 3.0, i * 6.0),
                                              child: Icon(
                                                  Icons.favorite_border_rounded,
                                                  size: 52,
                                                  color: Color.lerp(
                                                      const Color(0xffe69e87),
                                                      NeatieDesign.accent,
                                                      i / 3))),
                                      ]))),
                          const SizedBox(width: 20),
                          Expanded(
                              child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                Text('Your likes',
                                    style: NeatieDesign.display(32)),
                                const SizedBox(height: 6),
                                Text(
                                    '${tracks.length} ${tracks.length == 1 ? 'song' : 'songs'}',
                                    style: const TextStyle(
                                        color: NeatieDesign.muted,
                                        fontSize: 12)),
                              ])),
                          IconButton.filled(
                              tooltip: 'Shuffle your likes',
                              onPressed: tracks.isEmpty ? null : onShuffle,
                              icon: const Icon(Icons.shuffle_rounded)),
                        ]))))),
        if (tracks.isNotEmpty) ...[
          const SizedBox(height: 12),
          LayoutBuilder(builder: (context, bounds) {
            final columns = bounds.maxWidth >= 900 ? 4 : 2;
            final width = (bounds.maxWidth - (columns - 1) * 10) / columns;
            return Wrap(spacing: 10, runSpacing: 10, children: [
              for (var i = 0; i < tracks.length.clamp(0, 4); i++)
                SizedBox(
                    width: width,
                    child: Material(
                        color: NeatieDesign.surface,
                        borderRadius: BorderRadius.circular(12),
                        child: InkWell(
                            borderRadius: BorderRadius.circular(12),
                            onTap: () => onPlay(i),
                            child: Padding(
                                padding: const EdgeInsets.all(10),
                                child: Row(children: [
                                  HomeArtwork(
                                      api: api,
                                      item: tracks[i],
                                      kind: 'track',
                                      size: 38),
                                  const SizedBox(width: 10),
                                  Expanded(
                                      child: Column(
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                        Text('${tracks[i]['title'] ?? ''}',
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: const TextStyle(
                                                fontSize: 12,
                                                fontWeight: FontWeight.w600)),
                                        const SizedBox(height: 4),
                                        Text(
                                            [
                                              '${tracks[i]['artist'] ?? tracks[i]['channel'] ?? ''}',
                                              catalogReleaseYear(tracks[i])
                                            ]
                                                .where((v) => v.isNotEmpty)
                                                .join(' · '),
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: const TextStyle(
                                                fontSize: 10,
                                                color: NeatieDesign.muted)),
                                      ])),
                                ]))))),
            ]);
          }),
        ],
      ]));
}

/// Presentation only: the backend owns recommendations, lanes and readiness.
class HomeArtwork extends StatelessWidget {
  const HomeArtwork(
      {super.key,
      required this.api,
      required this.item,
      required this.kind,
      required this.size,
      this.diagnosticKey,
      this.collage = true});
  final MusicApi api;
  final Map<String, dynamic> item;
  final String kind;
  final double size;
  final bool collage;
  final String? diagnosticKey;

  @override
  Widget build(BuildContext context) {
    final editorial = kind == 'mix' ? MixCoverDesign.fromItem(item) : null;
    final url = kind == 'mix' ? api.artworkUri(item['mix_cover_url'] ?? MixCoverDesign.sharedUrl(item)) : null;
    if (url != null) {
      return ClipRRect(
        borderRadius: NeatieDesign.thumbnailFrame,
        child: ArtworkImage(
          urls: [url.toString()],
          width: size,
          height: size,
          cardKey: 'mix:$url',
          placeholder: editorial == null ? null : EditorialMixCover(
            design: editorial, size: size, fallback: _existingArtwork,
          ),
        ),
      );
    }
    if (editorial != null) {
      return EditorialMixCover(
        design: editorial,
        size: size,
        fallback: _existingArtwork,
      );
    }
    return _existingArtwork(context);
  }

  Widget _existingArtwork(BuildContext context) {
    final design = item['mix_cover'];
    if (kind == 'mix' && design is Map) {
      final (shadow, highlight) = switch (design['palette']) {
        'indigo' => (const Color(0xff252247), const Color(0xff9899ef)),
        'ember' => (const Color(0xff482622), const Color(0xffe6a071)),
        _ => (const Color(0xff1b3831), const Color(0xffa7c39b)),
      };
      return Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          borderRadius: NeatieDesign.thumbnailFrame,
          gradient: LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [shadow, Color.lerp(shadow, highlight, .3)!],
          ),
        ),
        alignment: Alignment.center,
        child: Icon(
          design['pattern'] == 'waves' ? Icons.waves : Icons.album_outlined,
          size: size * .58,
          color: highlight,
        ),
      );
    }
    final images = <String>{};
    final id = item['id'] ?? item['video_id'] ?? item['browse_id'];
    final cardKey = id == null ? null : '$kind:$id';
    if (!collage && kind == 'mix') {
      final tracks = MusicApi.tracks(item['tracks'] ?? item['items']);
      if (tracks.isNotEmpty)
        images.addAll(api.artworkUrls(tracks.first, 'track'));
    }
    if (collage && (kind == 'mix' || kind == 'radio')) {
      for (final value in item['collage_images'] is List
          ? item['collage_images'] as List
          : const []) {
        final uri = api.artworkUri(value);
        if (uri != null) images.add(uri.toString());
        if (images.length == 4) break;
      }
      // A mix may use its exact track covers. Artist radios retain portraits.
      if (kind == 'mix' && images.length < 2) {
        for (final track in MusicApi.tracks(item['tracks'] ?? item['items'])) {
          images.addAll(api.artworkUrls(track, 'track').take(1));
          if (images.length >= 4) break;
        }
      }
    }
    Widget cover;
    if (collage && images.length >= 2) {
      final urls = images.take(4).toList();
      cover = Column(children: [
        for (var row = 0; row < (urls.length <= 2 ? 1 : 2); row++)
          Expanded(
              child: Row(children: [
            for (var column = 0; column < 2; column++)
              Expanded(
                  child: row * 2 + column < urls.length
                      ? ArtworkImage(
                          urls: [urls[row * 2 + column]],
                          cardKey: cardKey,
                          width: size / 2,
                          height: size / 2)
                      : const Center(child: Icon(Icons.music_note))),
          ])),
      ]);
    } else {
      cover = ArtworkImage(
          urls: [
            ...images,
            ...api.artworkUrls(item, kind),
          ],
          diagnosticKey: diagnosticKey,
          cardKey: cardKey,
          width: size,
          height: size,
          placeholder: EditorialPlaceholder(
              label: '${item['title'] ?? item['name'] ?? ''}',
              artist: kind == 'artist' || kind == 'radio'),
          icon: kind == 'artist' || kind == 'radio'
              ? Icons.person_outline
              : Icons.music_note);
    }
    return SizedBox(
        width: size,
        height: size,
        child: ClipRRect(
            borderRadius:
                kind == 'artist' ? BorderRadius.circular(size / 2) : NeatieDesign.thumbnailFrame,
            child: ColoredBox(
                color: Theme.of(context).colorScheme.surfaceContainerHighest,
                child: cover)));
  }
}

class HomePickCard extends StatelessWidget {
  const HomePickCard(
      {super.key,
      required this.api,
      required this.track,
      required this.onPlay});
  final MusicApi api;
  final Map<String, dynamic> track;
  final VoidCallback? onPlay;
  @override
  Widget build(BuildContext context) =>
      LayoutBuilder(builder: (context, bounds) {
        final compact = bounds.maxWidth < 580;
        final cover = HomeArtwork(
            api: api, item: track, kind: 'track', size: compact ? 72 : 96);
        final copy =
            Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text("Today's Pick", style: Theme.of(context).textTheme.titleSmall),
          const SizedBox(height: 8),
          Text('${track['title'] ?? ''}',
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: NeatieDesign.display(compact ? 22 : 30)),
          const SizedBox(height: 6),
          Text(
              [
                '${track['artist'] ?? track['channel'] ?? ''}',
                catalogReleaseYear(track)
              ].where((v) => v.isNotEmpty).join(' · '),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(color: NeatieDesign.muted, fontSize: 14)),
        ]);
        final play = NeatiePlayButton(
            label: "Play Today's Pick", onPressed: onPlay);
        return Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: EditorialSurface(
                child: Padding(
                    padding: EdgeInsets.all(compact ? 18 : 24),
                    child: Row(children: [
                      cover,
                      SizedBox(width: compact ? 16 : 22),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [copy, const SizedBox(height: 10), play],
                        ),
                      ),
                    ]))));
      });
}

class HomeAlbumHero extends StatefulWidget {
  const HomeAlbumHero({
    super.key,
    this.desktop = false,
    required this.api,
    required this.albums,
    required this.active,
    required this.onOpen,
    required this.onPlay,
    this.onArtworkOpen,
  });
  final MusicApi api;
  final bool desktop;
  final List<Map<String, dynamic>> albums;
  final bool active;
  final ValueChanged<Map<String, dynamic>> onOpen, onPlay;
  final void Function(Map<String, dynamic>, Rect)? onArtworkOpen;
  @override
  State<HomeAlbumHero> createState() => _HomeAlbumHeroState();
}

class _HomeAlbumHeroState extends State<HomeAlbumHero> {
  final controller = PageController(keepPage: false);
  Timer? timer;
  int index = 0;
  bool reducedMotion = false;
  bool interacting = false, hovering = false;
  bool moving = false;
  bool paused = false;
  void toggleRotation() {
    setState(() => paused = !paused);
    _schedule();
  }
  void changed(int page) {
    setState(() => index = page % widget.albums.length);
    if (!moving) WidgetsBinding.instance.addPostFrameCallback((_) => _settleLoop());
  }
  String _ids(List<Map<String, dynamic>> albums) => albums
      .map((a) => a['id'] ?? a['album_id'] ?? a['browseId'] ?? a['title'])
      .join('|');
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    reducedMotion = MediaQuery.disableAnimationsOf(context);
    _schedule();
  }

  @override
  void didUpdateWidget(covariant HomeAlbumHero old) {
    super.didUpdateWidget(old);
    if (_ids(old.albums) != _ids(widget.albums)) {
      index = 0;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && controller.hasClients) controller.jumpToPage(0);
      });
    }
    if (old.active != widget.active || _ids(old.albums) != _ids(widget.albums))
      _schedule();
  }

  void _schedule() {
    timer?.cancel();
    if (!mounted ||
        !widget.active ||
        reducedMotion ||
        paused ||
        interacting ||
        hovering ||
        moving ||
        widget.albums.length < 2) return;
    timer = Timer(Duration(milliseconds: widget.desktop ? 5500 : 7000), () {
      if (mounted && controller.hasClients && widget.active) _go(index + 1);
    });
  }

  void _go(int target) {
    timer?.cancel();
    if (!controller.hasClients || moving) return;
    if (reducedMotion) {
      controller.jumpToPage(target);
      _settleLoop();
    } else {
      moving = true;
      unawaited(
        controller
            .animateToPage(
          target,
          duration: const Duration(milliseconds: 450),
          curve: Curves.easeInOutCubic,
        )
            .whenComplete(() {
          if (!mounted) return;
          moving = false;
          _settleLoop();
        }),
      );
    }
  }

  void _settleLoop() {
    if (!mounted || !controller.hasClients) return;
    // A duplicate first card makes last -> first one forward swipe. Reset only
    // after it settles, so the jump is visually identical and never traverses
    // the intervening cards backwards.
    if (controller.page == widget.albums.length.toDouble())
      controller.jumpToPage(0);
    _schedule();
  }

  @override
  void dispose() {
    timer?.cancel();
    controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (widget.albums.isEmpty) return const SizedBox.shrink();
    return widget.desktop ? _Featured(this) : _mobileFeatured(context, this);
  }
}

class HomeArtistCard extends StatelessWidget {
  const HomeArtistCard(
      {super.key, required this.api, required this.item, required this.onOpen});
  final MusicApi api;
  final Map<String, dynamic> item;
  final VoidCallback? onOpen;
  @override
  Widget build(BuildContext context) => SizedBox(
      width: 154,
      child: InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: onOpen,
          child: Padding(
              padding: const EdgeInsets.all(8),
              child: Column(children: [
                Container(
                    padding: const EdgeInsets.all(5),
                    decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        border: Border.all(color: NeatieDesign.line)),
                    child: HomeArtwork(
                        api: api, item: item, kind: 'artist', size: 116)),
                const SizedBox(height: 14),
                Text(
                    '${item['name'] ?? item['artist_name'] ?? item['title'] ?? ''}',
                    textAlign: TextAlign.center,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: Theme.of(context).textTheme.titleSmall),
              ]))));
}

class HomeCollectionCard extends StatefulWidget {
  const HomeCollectionCard({
    super.key,
    required this.api,
    required this.item,
    required this.kind,
    required this.title,
    required this.subtitle,
    required this.onOpen,
    required this.onPlay,
    this.width,
    this.onArtworkOpen,
  });
  final MusicApi api;
  final Map<String, dynamic> item;
  final String kind, title, subtitle;
  final VoidCallback? onOpen, onPlay;
  final double? width;
  final ValueChanged<Rect>? onArtworkOpen;

  @override
  State<HomeCollectionCard> createState() => _HomeCollectionCardState();
}

class _HomeCollectionCardState extends State<HomeCollectionCard> {
  bool _hovering = false;
  bool _focused = false;

  bool get _compactCard => widget.width != null && NeatieDesign.isMobile(context);

  Widget _cover() {
    final width = widget.width;
    final kind = widget.kind;
    final artwork = ArtworkOpen(
      onOpen: (rect) => widget.onArtworkOpen != null
          ? widget.onArtworkOpen!(rect)
          : widget.onOpen?.call(),
      child: HomeArtwork(
        api: widget.api, item: widget.item, kind: kind,
        size: width == null ? (kind == 'radio' ? 160 : 144) : width - (_compactCard ? 14 : 38),
      ),
    );
    return Center(
      child: Stack(children: [
        artwork,
        if ((_hovering || _focused) && widget.onPlay != null)
          Positioned(
            right: 4,
            bottom: 4,
            child: NeatiePlayButton(
              label: 'Play ${widget.title}',
              onPressed: widget.onPlay,
              onArtwork: true,
            ),
          ),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) => SizedBox(
        width: widget.width ?? (widget.kind == 'radio' ? 202 : 186),
        child: Padding(
          padding: const EdgeInsets.only(right: 14, bottom: 4),
          child: EditorialSurface(
            outlined: false,
            color: Colors.transparent,
            child: Focus(
              canRequestFocus: false,
              onFocusChange: (focused) => setState(() =>
                  _focused = focused &&
                      FocusManager.instance.highlightMode ==
                          FocusHighlightMode.traditional),
              child: InkWell(
                onTap: widget.onOpen,
                onHover: widget.onPlay == null
                    ? null
                    : (hovering) => setState(() => _hovering = hovering),
                child: Padding(
                  padding: _compactCard ? EdgeInsets.zero : const EdgeInsets.all(12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _cover(),
                      const SizedBox(height: 10),
                      Text(
                        widget.title,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(context).textTheme.titleSmall,
                      ),
                      const SizedBox(height: 4),
                      Text(
                        widget.subtitle,
                        maxLines: widget.kind == 'mix' ? 2 : 1,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(context).textTheme.bodySmall,
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      );
}

/// Merge the genre mixes into the visible Rotation shelf. Server row IDs and
/// saved feed data stay available for their normal playback and cache paths.
// Build local playlists only from this account's already ranked tracks.
// Public charts are separate and never backfill a personal collection.
List<_Item> _personalMixes(List<_Item> rows, List<_Item> familiar) {
  final seen = <String>{};
  List<_Item> unique(Iterable<_Item> source) => [
    for (final song in source)
      if (song['playable'] != false && song['isHidden'] != true &&
          _artist(song).trim().isNotEmpty && extractTrackId(song) != null &&
          seen.add(extractTrackId(song)!)) song,
  ];
  List<_Item> tracks(String kind) => MusicApi.tracks(
      rows.where((row) => row['kind'] == kind).firstOrNull?['items']);
  final known = unique([...tracks('jump_back_in'), ...familiar]);
  final related = unique(tracks('because_you_played'));
  final quiet = unique(tracks('quiet_picks'));
  final cards = <_Item>[];
  void add(String id, String title, Iterable<_Item> pool) {
    final artists = <String, int>{};
    final songs = <_Item>[];
    for (final song in pool) {
      final key = _artist(song).trim().toLowerCase();
      if ((artists[key] ?? 0) >= 2) continue;
      artists[key] = (artists[key] ?? 0) + 1;
      songs.add(song);
      if (songs.length == 20) break;
    }
    if (songs.length < 8 || artists.length < 5) return;
    cards.add({
      'id': 'listening-$id', 'title': title, 'tracks': songs,
      'track_count': songs.length, 'thumbnail': songs.first['thumbnail'],
      'subtitle': songs.take(3).map(_artist).toSet().join(', '),
    });
  }

  // Interleave familiar recordings with related discoveries, without reusing
  // those discoveries in the next playlist.
  final blend = <_Item>[];
  for (final song in known.take(10)) {
    final artist = _artist(song).trim().toLowerCase();
    final linked = related.indexWhere((t) =>
        t['related_to_track'] == extractTrackId(song) ||
        '${t['related_to_artist']}'.trim().toLowerCase() == artist);
    blend.add(song);
    if (linked >= 0) blend.add(related.removeAt(linked));
  }
  add('rotation', 'In rotation', blend);
  if (cards.isEmpty) related.insertAll(0, blend.where((t) => !known.contains(t)));
  add('discovery', 'Discovery mix', related);
  add('quiet', 'Quiet picks', quiet);
  return cards;
}

List<Map<String, dynamic>> groupRotationRows(List<Map<String, dynamic>> rows,
    {List<_Item> publicCards = const [], List<_Item> familiar = const []}) {
  bool isRotationTheme(Map<String, dynamic> row) =>
      '${row['kind']}'.startsWith('adaptive_discovery_') &&
      ((row['items'] is List && (row['items'] as List).length == 1) ||
          const {'soundtrack', 'electronic'}
              .contains('${row['title']}'.trim().toLowerCase()));

  final themes = rows.where(isRotationTheme).toList();
  final rotation = rows.where((row) => row['kind'] == 'made_for_you').firstOrNull;

  final cards = <String, Map>{};
  for (final row in [if (rotation != null) rotation, ...themes]) {
    if (row['items'] case final List items) {
      for (final item in items.whereType<Map>()) {
        final theme = item['mix_theme'] ??
            (isRotationTheme(row) ? row['title'] : null);
        final key = theme == null ? 'card:${item['id']}' : 'theme:$theme'.toLowerCase();
        final previous = cards[key];
        if (previous == null ||
            (item['track_count'] as num? ?? 0) >
                (previous['track_count'] as num? ?? 0)) {
          cards[key] = theme == null ? item : {...item, 'mix_theme': theme};
        }
      }
    }
  }
  // Keep the server's themed sets first. Only fill unused slots with
  // personal selections that add enough different recordings.
  if (cards.length < 6) {
    final occupied = cards.values.expand((card) =>
        MusicApi.tracks(card['tracks'] ?? card['items'])).map(extractTrackId).toSet();
    for (final mix in _personalMixes(rows, familiar)) {
      if (cards.length >= 6) break;
      final songs = MusicApi.tracks(mix['tracks']);
      if (songs.where((t) => !occupied.contains(extractTrackId(t))).length < 5) continue;
      occupied.addAll(songs.map(extractTrackId));
      cards[mix['id'] as String] = mix;
    }
  }
  final anchor = rotation ?? themes.firstOrNull;
  final shelf = <String, dynamic>{
    ...?rotation,
    'id': 'home-rotation',
    'kind': 'made_for_you',
    'item_type': 'mix',
    'title': 'Your rotation',
    'items': cards.values.toList(),
    'has_more': false,
  };
  return [
    for (final row in rows)
      if (identical(row, anchor))
        shelf
      else if (!isRotationTheme(row))
        row,
    if (anchor == null && cards.isNotEmpty) shelf,
    if (publicCards.isNotEmpty)
      {'kind': 'public_charts', 'id': 'public_charts', 'items': publicCards},
  ];
}

class HomeChartShelf extends StatelessWidget {
  const HomeChartShelf({
    super.key,
    required this.api,
    required this.tracks,
    required this.onPlay,
    this.onOpen,
  });

  static const _wideBreakpoint = 860.0;
  static double artworkSize(double width) => width >= _wideBreakpoint ? 108 : 76;
  final MusicApi api;
  final List<Map<String, dynamic>> tracks;
  final ValueChanged<int> onPlay;
  final VoidCallback? onOpen;

  @override
  Widget build(BuildContext context) {
    final title = _trendTitle(tracks);
    final entries = tracks.take(3).toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 18, bottom: 14),
          child: Row(children: [
            Expanded(
              child: Wrap(
                spacing: 22,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Text(title, style: NeatieDesign.display(24)),
                  Text('Gaining listeners or chart positions',
                      style: Theme.of(context).textTheme.bodySmall),
                ],
              ),
            ),
            if (onOpen != null)
              BrowseMoreButton(label: 'View all $title', onPressed: onOpen),
          ]),
        ),
        LayoutBuilder(builder: (context, bounds) {
          final horizontal = bounds.maxWidth >= _wideBreakpoint;
          final coverSize = artworkSize(bounds.maxWidth);
          final divider = SizedBox(width: horizontal ? 16 : 0, height: horizontal ? 0 : 8);
          final children = [
            for (var i = 0; i < entries.length; i++) ...[
              if (i > 0) divider,
              if (horizontal)
                Expanded(child: _entry(context, entries[i], i, coverSize))
              else
                _entry(context, entries[i], i, coverSize),
            ],
          ];
          return horizontal
              ? IntrinsicHeight(child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: children))
              : Column(crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: children);
        }),
      ],
    );
  }

  Widget _entry(BuildContext context, Map<String, dynamic> track, int index,
      double coverSize) {
    final rank = (index + 1).toString().padLeft(2, '0');
    final title = '${track['title'] ?? ''}';
    final artist = '${track['artist'] ?? track['channel'] ?? ''}';
    final gain = track['recommendation_chart_rank_gain'];
    final content = InkWell(
      onTap: () => onPlay(index),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
          children: [
            ClipRRect(
                borderRadius: NeatieDesign.thumbnailFrame,
                child: ArtworkImage(
                  urls: api.artworkUrls(track, 'track'),
                  width: coverSize,
                  height: coverSize,
                ),
              ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('$rank. $title',
                      maxLines: 2, overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.titleMedium),
                  if (artist.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text(artist, maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: Theme.of(context).textTheme.bodySmall),
                    ),
                  if (gain is int && gain > 0)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Align(
                        alignment: AlignmentDirectional.centerEnd,
                        child: Semantics(
                          label: 'Up $gain chart positions on average',
                          excludeSemantics: true,
                          child: Row(mainAxisSize: MainAxisSize.min, children: [
                            const Icon(Icons.show_chart, size: 17, color: NeatieDesign.accent),
                            const SizedBox(width: 8),
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                              decoration: BoxDecoration(
                                border: Border.all(color: NeatieDesign.line),
                                borderRadius: BorderRadius.circular(7),
                              ),
                              child: Text('+$gain', style: const TextStyle(
                                  fontSize: 12, color: NeatieDesign.accent)),
                            ),
                          ]),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
    return Material(
      color: NeatieDesign.surface,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: const BorderSide(color: NeatieDesign.line),
      ),
      clipBehavior: Clip.antiAlias,
      child: content,
    );
  }
}

class QuickPlayShelf extends StatefulWidget {
  const QuickPlayShelf({
    super.key,
    this.desktop = false,
    this.mobile = false,
    required this.api,
    required this.tracks,
    required this.onPlay,
    required this.onMenu,
    this.onExpand,
    this.onPlayAll,
    this.initialPage = 0,
    this.onPageChanged,
  });

  final MusicApi api;
  final List<Map<String, dynamic>> tracks;
  final ValueChanged<Map<String, dynamic>> onPlay, onMenu;
  final VoidCallback? onPlayAll, onExpand;
  final bool desktop, mobile;
  final int initialPage;
  final ValueChanged<int>? onPageChanged;

  @override
  State<QuickPlayShelf> createState() => _QuickPlayShelfState();
}

class _QuickPlayShelfState extends State<QuickPlayShelf> {
  int get _pageSize => widget.mobile ? 4 : 8;
  late final _controller = PageController(initialPage: _page, keepPage: false);
  late int _page = widget.initialPage.clamp(0, _count > 0 ? _count - 1 : 0);
  int get _count => (widget.tracks.length + _pageSize - 1) ~/ _pageSize;

  void changePage(int page) {
    if (page == _page) return;
    setState(() => _page = page);
    widget.onPageChanged?.call(page);
  }

  void _move(int direction) {
    final target = _page + direction;
    if (!_controller.hasClients || target < 0 || target >= _count) return;
    if (MediaQuery.disableAnimationsOf(context)) {
      _controller.jumpToPage(target);
    } else {
      _controller.animateToPage(target, duration: const Duration(milliseconds: 220),
          curve: Curves.easeOutCubic);
    }
  }

  @override
  void didUpdateWidget(covariant QuickPlayShelf oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_count == 0 || _page < _count) return;
    _page = _count - 1;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _controller.hasClients) _controller.jumpToPage(_page);
    });
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_count == 0) return const SizedBox.shrink();
    if (widget.desktop) return _desktopQuick(context, this);
    if (widget.mobile) return _mobileQuick(context, this);
    final fontScale = MediaQuery.textScalerOf(context).scale(16) / 16;
    return CallbackShortcuts(
      bindings: {
        const SingleActivator(LogicalKeyboardKey.arrowLeft): () => _move(-1),
        const SingleActivator(LogicalKeyboardKey.arrowRight): () => _move(1),
      },
      child: Column(
        children: [
          SectionHeading(
            title: 'Quick Play',
            action: Row(mainAxisSize: MainAxisSize.min, children: [
              if (widget.onExpand != null && _count > 1)
                IconButton(tooltip: 'View all Quick Play', onPressed: widget.onExpand,
                  icon: const Icon(Icons.arrow_forward_rounded, size: 18)),
              IconButton(
                tooltip: 'Play all Quick Play songs',
                onPressed: widget.onPlayAll,
                icon: const NeatiePlayGlyph(),
              ),
              IconButton(
                tooltip: 'Previous Quick Play page',
                onPressed: _page > 0 ? () => _move(-1) : null,
                icon: const Icon(Icons.chevron_left),
              ),
              IconButton(
                tooltip: 'Next Quick Play page',
                onPressed: _page + 1 < _count ? () => _move(1) : null,
                icon: const Icon(Icons.chevron_right),
              ),
            ]),
          ),
          SizedBox(
            height: (NeatieDesign.isMobile(context) ? 244 : 272) +
                144 * (fontScale - 1).clamp(0, 4).toDouble(),
            child: PageView.builder(
              controller: _controller,
              itemCount: _count,
              onPageChanged: changePage,
              itemBuilder: (context, page) {
                final tracks = widget.tracks.skip(page * _pageSize).take(_pageSize).toList();
                return HomeTrackStrip(
                  api: widget.api, tracks: tracks,
                  twoColumns: true, showAlbum: true,
                  onPlay: (index) => widget.onPlay(tracks[index]),
                  onMenu: widget.onMenu,
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}

class ListeningMixShelf extends StatefulWidget {
  const ListeningMixShelf({
    super.key,
    this.desktop = false,
    this.onExpand,
    this.anchors = const [],
    required this.api,
    required this.title,
    required this.tracks,
    required this.onPlay,
    required this.onMenu,
    required this.caption,
    required this.isLiked,
    required this.onLike,
  });

  final MusicApi api;
  final String title;
  final List<Map<String, dynamic>> tracks;
  final bool desktop;
  final ValueChanged<List<Map<String, dynamic>>>? onExpand;
  final List<Map<String, dynamic>> anchors;
  final ValueChanged<Map<String, dynamic>> onPlay;
  final ValueChanged<Map<String, dynamic>> onMenu;
  final String? Function(Map<String, dynamic>) caption;
  final bool Function(Map<String, dynamic>) isLiked;
  final ValueChanged<Map<String, dynamic>> onLike;

  @override
  State<ListeningMixShelf> createState() => _ListeningMixShelfState();
}

String _trendTitle(List<_Item> tracks) =>
    tracks.isNotEmpty && tracks.every((track) => track['rise'] is Map)
        ? 'Rising for You'
        : 'Trending Now';

class _MixLoadingTile extends StatelessWidget {
  const _MixLoadingTile();

  @override
  Widget build(BuildContext context) => Center(
    child: Semantics(
      liveRegion: true,
      label: 'Loading recommendations',
      excludeSemantics: true,
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        SizedBox.square(
          dimension: 16,
          child: CircularProgressIndicator(
            strokeWidth: 2,
            value: MediaQuery.disableAnimationsOf(context) ? .75 : null,
          ),
        ),
        const SizedBox(width: 8),
        const Flexible(child: Text('Loading...', style: TextStyle(fontSize: 12))),
      ]),
    ),
  );
}

class _ListeningMixShelfState extends State<ListeningMixShelf> {
  String? _filter;
  bool _compact = false;

  void toggleView() => setState(() {
    _compact = !_compact;
  });
  String? _lastSurprise;
  final _random = math.Random();
  final _pagesBySeed = <String, List<Map<String, dynamic>>>{};
  final _loading = <String>{};
  final _failed = <String>{};

  Future<void> _load(Map<String, dynamic> seed) async {
    final id = extractTrackId(seed)!;
    if (_pagesBySeed.containsKey(id) || !_loading.add(id)) return;
    setState(() => _failed.remove(id));
    try {
      final page = await widget.api.browseRelated(seed, widget.tracks,
          limit: 24, discoverySession: 'home-mix-${identityHashCode(this)}',
          recentIds: widget.anchors.map(extractTrackId).whereType<String>().take(40).toList());
      if (!mounted) return;
      final ids = <String>{};
      final names = <String>{};
      bool accept(Map<String, dynamic> track) {
        final key = extractTrackId(track);
        final title = '${track['title'] ?? ''}'.trim().toLowerCase();
        if (key == null || title.isEmpty || track['playable'] == false) return false;
        final source = extractPlaybackSourceId(track);
        final name = "${track['artist'] ?? track['channel'] ?? ''}".trim().toLowerCase();
        if (!ids.add(key) || (source != null && source != key && !ids.add(source))) return false;
        return names.add('$name|$title');
      }
      [seed, ...widget.tracks].forEach(accept);
      final extra = page.tracks.where(accept).take(24).toList();
      if (extra.isEmpty) {
        // A temporary HTTP 200 or an all-duplicate page must not pin a singleton.
        _failed.add(id);
      } else {
        _pagesBySeed[id] = extra;
      }
    } catch (_) {
      _failed.add(id);
    } finally {
      if (mounted) setState(() => _loading.remove(id));
    }
  }

  String _label(String reason) => reason.replaceFirst(
      RegExp(r'^(Similar to |Related to )'), '');

  void _surprise(List<Map<String, dynamic>> choices) {
    final pool = choices.length > 1
        ? choices.where((t) => extractTrackId(t) != _lastSurprise).toList()
        : choices;
    final options = pool.isEmpty ? choices : pool;
    final track = options[_random.nextInt(options.length)];
    _lastSurprise = extractTrackId(track);
    widget.onPlay(track);
  }

  @override
  Widget build(BuildContext context) {
    if (widget.tracks.isEmpty) return const SizedBox.shrink();
    String normalized(Object? value) => '${value ?? ''}'.toLowerCase()
        .replaceAll(RegExp(r'[^\p{L}\p{N}]+', unicode: true), ' ').trim();
    final reasons = <String?>[];
    final recordings = <String, _Item>{};
    final seeds = <String, Map<String, dynamic>>{};
    final counts = <String, int>{};
    final byArtist = <String, Map<String, dynamic>>{};
    final byId = <String, Map<String, dynamic>>{};
    for (final t in widget.anchors) {
      final id = extractTrackId(t);
      if (id == null || t['playable'] == false) continue;
      byId.putIfAbsent(id, () => t);
      final title = normalized(t['title']);
      final artist = normalized(t['artist'] ?? t['channel']);
      if (title.isNotEmpty && artist.isNotEmpty) {
        recordings.putIfAbsent('$title|$artist', () => t);
      }
      final source = extractPlaybackSourceId(t);
      if (source != null) byId.putIfAbsent(source, () => t);
      byArtist.putIfAbsent('${t['artist'] ?? t['channel']}'.trim().toLowerCase(), () => t);
    }
    for (final song in widget.tracks) {
      final linked = song['related_to_track'];
      var anchor = byId[linked];
      if (linked is String && linked.startsWith('recording:')) {
        final parts = linked.substring('recording:'.length).split('|');
        if (parts.length == 2) {
          anchor ??= recordings['${normalized(parts.first)}|${normalized(parts.last)}'];
        }
      }
      final title = anchor?['title']?.toString().trim() ?? '';
      final reason = title.isNotEmpty ? 'Similar to $title' : widget.caption(song);
      reasons.add(reason);
      if (reason == null || reason.isEmpty) continue;
      counts.update(reason, (n) => n + 1, ifAbsent: () => 1);
      final seed = reason.startsWith('Similar to ')
          ? anchor ?? (linked is String && RegExp(r'^[A-Za-z0-9_-]{11}$').hasMatch(linked)
              ? <String, dynamic>{'track_key': linked, 'title': _label(reason)} : null)
          : byArtist[_label(reason).trim().toLowerCase()];
      if (seed != null) seeds[reason] = seed;
    }
    final ranked = counts.keys.where((r) => seeds.containsKey(r) || counts[r]! >= 4).toList()
      ..sort((a, b) => counts[b]!.compareTo(counts[a]!));
    final filters = <String>{
      ...ranked.where((s) => s.startsWith('Similar to ')).take(4),
      ...ranked.where((s) => s.startsWith('Related to ')).take(4),
      ...ranked,
    }.take(8).toList();
    final active = filters.contains(_filter) ? _filter : null;
    final selected = seeds[active];
    final seedId = extractTrackId(selected);
    final matches = <Map<String, dynamic>>[
      for (var i = 0; i < reasons.length; i++)
        if (active == null || reasons[i] == active) widget.tracks[i],
      ...?_pagesBySeed[seedId],
    ];
    if (active != null && matches.length > 24) matches.length = 24;
    final playable = matches.where((track) => track['playable'] != false).toList();
    // Expand on demand. Public radio data may already be available from Home.
    void select(String? value) {
      setState(() {
        _filter = value;
      });
      final seed = seeds[value];
      if (seed != null && (counts[value] ?? 0) < 24) unawaited(_load(seed));
    }
    return Column(children: [
      (widget.desktop ? _desktopMix : _mobileMix)(
        context, this, matches, playable, filters, active, select,
        _loading.contains(seedId),
      ),
      if (selected != null && _failed.contains(seedId))
        TextButton(onPressed: () => _load(selected), child: const Text('Retry recommendations')),
    ]);
  }
}

class HomeTrackStrip extends StatelessWidget {
  const HomeTrackStrip({
    super.key,
    required this.api,
    required this.tracks,
    required this.onPlay,
    required this.onMenu,
    this.sliver = false,
    this.caption,
    this.twoColumns = false,
    this.showAlbum = false,
  });
  final MusicApi api;
  final List<Map<String, dynamic>> tracks;
  final ValueChanged<int> onPlay;
  final ValueChanged<Map<String, dynamic>> onMenu;
  final bool sliver;
  final bool twoColumns, showAlbum;
  final String? Function(Map<String, dynamic>)? caption;
  @override
  Widget build(BuildContext context) {
    Widget buildTrack(BuildContext context, int index,
        {bool compact = false, bool threeLines = false}) {
      final track = tracks[index];
      final title = '${track['title'] ?? ''}';
      final seconds = trackDurationSeconds(track);
      final note = caption?.call(track);
      final album = track['album'] ?? track['album_title'];
      final release = showAlbum
          ? '${album is Map ? album['name'] ?? album['title'] ?? '' : album ?? ''}'.trim()
          : catalogReleaseYear(track);
      final quickPlay = showAlbum && NeatieDesign.isMobile(context);
      final tile = ListTile(
        dense: showAlbum,
        minVerticalPadding: quickPlay ? 0 : null,
        minTileHeight: quickPlay ? 54 : null,
        tileColor: quickPlay ? NeatieDesign.raised : null,
        shape: quickPlay
            ? RoundedRectangleBorder(borderRadius: BorderRadius.circular(9))
            : null,
        contentPadding: quickPlay
            ? const EdgeInsets.only(left: 6)
            : const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
        horizontalTitleGap: compact ? 6 : null,
        minLeadingWidth: compact ? 0 : null,
        leading: HomeArtwork(
            api: api, item: track, kind: 'track', size: quickPlay ? 36 : compact ? 32 : 44),
        title: Text(
          title,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: Theme.of(context).textTheme.titleSmall,
        ),
        isThreeLine: threeLines || note != null,
        subtitle: Text(
          [
                '${track['artist'] ?? track['channel'] ?? ''}',
                release,
              ].where((v) => v.isNotEmpty).join(' · ') +
              (note == null ? '' : '\n$note'),
          maxLines: note == null ? 1 : 2,
          style: quickPlay ? Theme.of(context).textTheme.bodySmall : null,
          overflow: TextOverflow.ellipsis,
        ),
        onTap: track['playable'] == false ? null : () => onPlay(index),
        trailing: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (seconds > 0 && !compact)
              Text(
                '${seconds ~/ 60}:${(seconds % 60).toString().padLeft(2, '0')}',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            IconButton(
              tooltip: 'Options for $title',
              style: compact
                  ? IconButton.styleFrom(
                      minimumSize: Size.square(quickPlay ? 44 : 40),
                      padding: EdgeInsets.zero,
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    )
                  : null,
              icon: const Icon(Icons.more_horiz, size: 19),
              onPressed: () => onMenu(track),
            ),
          ],
        ),
      );
      if (quickPlay) {
        return Padding(
          padding: const EdgeInsets.only(bottom: 7),
          child: Material(type: MaterialType.transparency, child: tile),
        );
      }
      return tile;
    }

    if (sliver) {
      return SliverList.builder(
          itemCount: tracks.length, itemBuilder: buildTrack);
    }
    if (twoColumns) {
      return LayoutBuilder(builder: (context, bounds) {
        final compact = bounds.maxWidth < 520;
        final leftCount = (tracks.length + 1) ~/ 2;
        return Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            for (var i = 0; i < leftCount; i++) ...[
              Row(
                children: [
                  Expanded(
                      child: buildTrack(context, showAlbum ? i : i * 2,
                          compact: compact, threeLines: !showAlbum)),
                  SizedBox(width: compact ? 6 : 14),
                  Expanded(
                    child: (showAlbum ? i + leftCount : i * 2 + 1) < tracks.length
                        ? buildTrack(context, showAlbum ? i + leftCount : i * 2 + 1,
                            compact: compact, threeLines: !showAlbum)
                        : const SizedBox.shrink(),
                  ),
                ],
              ),
              if (!showAlbum) const Divider(height: 1),
            ],
          ],
        );
      });
    }
    return Column(children: [
      for (var index = 0; index < tracks.length; index++)
        buildTrack(context, index),
    ]);
  }
}

/// Captures the real cover bounds; keyboard activation uses the same path.
class ArtworkOpen extends StatelessWidget {
  const ArtworkOpen({super.key, required this.child, required this.onOpen});
  final Widget child;
  final ValueChanged<Rect> onOpen;
  @override
  Widget build(BuildContext context) => Builder(
        builder: (coverContext) => InkWell(
          onTap: () {
            final box = coverContext.findRenderObject() as RenderBox?;
            if (box != null && box.hasSize)
              onOpen(box.localToGlobal(Offset.zero) & box.size);
          },
          borderRadius: BorderRadius.circular(14),
          child: child,
        ),
      );
}

/// A short, repaint-isolated cover flight, independent of metadata loading.
class ArtworkFlight extends StatefulWidget {
  const ArtworkFlight({
    super.key,
    required this.child,
    required this.urls,
    this.origin,
  });
  final Widget child;
  final List<String> urls;
  final Rect? origin;
  @override
  State<ArtworkFlight> createState() => _ArtworkFlightState();
}

class _ArtworkFlightState extends State<ArtworkFlight> {
  OverlayEntry? entry;
  bool started = false, flying = false;
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (started) return;
    started = true;
    if (widget.origin == null || MediaQuery.disableAnimationsOf(context))
      return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !TickerMode.valuesOf(context).enabled) return;
      final box = context.findRenderObject() as RenderBox?;
      final overlay = Overlay.maybeOf(context, rootOverlay: true);
      final overlayBox = overlay?.context.findRenderObject() as RenderBox?;
      if (box == null || !box.hasSize || overlay == null || overlayBox == null)
        return;
      final shift = overlayBox.localToGlobal(Offset.zero);
      final target = (box.localToGlobal(Offset.zero) - shift) & box.size;
      final origin = widget.origin!.shift(-shift);
      setState(() => flying = true);
      entry = OverlayEntry(
        builder: (_) => IgnorePointer(
          child: TweenAnimationBuilder<Rect?>(
            tween: RectTween(begin: origin, end: target),
            duration: const Duration(milliseconds: 420),
            curve: Curves.easeInOutCubic,
            onEnd: _finish,
            builder: (_, rect, __) => Stack(
              children: [
                Positioned.fromRect(
                  rect: rect!,
                  child: RepaintBoundary(
                    child: ClipRRect(
                      borderRadius: NeatieDesign.thumbnailFrame,
                      child: ArtworkImage(
                        urls: widget.urls,
                        width: rect.width,
                        height: rect.height,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      );
      overlay.insert(entry!);
    });
  }

  void _finish() {
    entry?.remove();
    entry = null;
    if (mounted) setState(() => flying = false);
  }

  @override
  void dispose() {
    entry?.remove();
    entry = null;
    super.dispose();
  }

  @override
  Widget build(BuildContext context) =>
      Opacity(opacity: flying ? 0 : 1, child: widget.child);
}
