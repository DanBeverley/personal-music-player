import 'dart:async';
import 'dart:ui' as ui;
import '../logic/track_metadata.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'artwork_image.dart';
import 'music_api.dart';
import 'design_system.dart';
import 'browse_widgets.dart';
import 'editorial_placeholder.dart';
import 'mix_cover.dart';

class GuestHome extends StatelessWidget {
  const GuestHome({super.key, required this.onSignIn, required this.onSearch});
  final VoidCallback onSignIn, onSearch;
  @override
  Widget build(BuildContext context) =>
      ListView(padding: const EdgeInsets.fromLTRB(24, 48, 24, 40), children: [
        const Text('NEATIE / YOUR MUSIC', style: NeatieDesign.eyebrow),
        const SizedBox(height: 28),
        Text('Make yourself at home.', style: NeatieDesign.display(48)),
        const SizedBox(height: 18),
        const Text(
            'Search and listen freely. Sign in for a Home shaped by your music, saved likes and playlists.',
            style: TextStyle(color: NeatieDesign.muted, height: 1.7)),
        const SizedBox(height: 28),
        Wrap(spacing: 12, runSpacing: 12, children: [
          FilledButton(onPressed: onSignIn, child: const Text('Sign in')),
          TextButton.icon(
              onPressed: onSearch,
              icon: const Icon(Icons.search),
              label: const Text('Explore music')),
        ]),
      ]);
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
    final generated = kind == 'mix' ? api.artworkUri(item['mix_cover_url']) : null;
    final design = item['mix_cover'];
    if (generated == null && kind == 'mix' && design is Map) {
      final (shadow, highlight) = switch (design['palette']) {
        'indigo' => (const Color(0xff252247), const Color(0xff9899ef)),
        'ember' => (const Color(0xff482622), const Color(0xffe6a071)),
        _ => (const Color(0xff1b3831), const Color(0xffa7c39b)),
      };
      return Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(10),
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
    if (generated == null && collage && images.length >= 2) {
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
            if (generated != null) generated.toString(),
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
                BorderRadius.circular(kind == 'artist' ? size / 2 : 14),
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
    required this.api,
    required this.albums,
    required this.active,
    required this.onOpen,
    required this.onPlay,
    this.onArtworkOpen,
  });
  final MusicApi api;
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
        interacting ||
        hovering ||
        moving ||
        widget.albums.length < 2) return;
    timer = Timer(const Duration(seconds: 7), () {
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
    return LayoutBuilder(
      builder: (context, constraints) {
        final compact = constraints.maxWidth < 520;
        final size = compact ? (constraints.maxWidth < 360 ? 72.0 : 98.0) : 148.0;
        final extraScale = (MediaQuery.textScalerOf(context).scale(16) / 16 - 1)
            .clamp(0.0, double.infinity);
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            SizedBox(
              height:
                  (compact ? 264 : 320) + extraScale * (compact ? 260 : 150),
              child: MouseRegion(
                onEnter: (_) {
                  hovering = true;
                  timer?.cancel();
                },
                onExit: (_) {
                  hovering = false;
                  _schedule();
                },
                child: Listener(
                  onPointerDown: (_) {
                    interacting = true;
                    timer?.cancel();
                  },
                  onPointerUp: (_) {
                    interacting = false;
                    _schedule();
                  },
                  onPointerCancel: (_) {
                    interacting = false;
                    _schedule();
                  },
                  child: NotificationListener<ScrollNotification>(
                    onNotification: (notice) {
                      if (notice.depth != 0) return false;
                      if (notice is ScrollStartNotification) timer?.cancel();
                      if (notice is ScrollEndNotification && !moving) {
                        WidgetsBinding.instance.addPostFrameCallback(
                          (_) => _settleLoop(),
                        );
                      }
                      return false;
                    },
                    child: PageView.builder(
                      controller: controller,
                      itemCount: widget.albums.length +
                          (widget.albums.length > 1 ? 1 : 0),
                      onPageChanged: (value) {
                        setState(() => index = value % widget.albums.length);
                      },
                      itemBuilder: (context, page) {
                        final album =
                            widget.albums[page % widget.albums.length];
                        final title =
                            '${album['title'] ?? album['name'] ?? ''}';
                        final coverKey = GlobalKey();
                        void openAlbum() {
                          final box = coverKey.currentContext
                              ?.findRenderObject() as RenderBox?;
                          if (box != null &&
                              box.hasSize &&
                              widget.onArtworkOpen != null) {
                            widget.onArtworkOpen!(
                              album,
                              box.localToGlobal(Offset.zero) & box.size,
                            );
                          } else {
                            widget.onOpen(album);
                          }
                        }

                        return ClipRRect(
                          borderRadius: BorderRadius.circular(13),
                          child: Stack(
                            fit: StackFit.expand,
                            children: [
                              const ColoredBox(color: NeatieDesign.raised),
                              IgnorePointer(
                                  child: RepaintBoundary(
                                      child: ImageFiltered(
                                imageFilter:
                                    ui.ImageFilter.blur(sigmaX: 8, sigmaY: 8),
                                child: Transform.flip(
                                    flipX: true,
                                    child: ArtworkImage(
                                        urls: widget.api
                                            .artworkUrls(album, 'album'),
                                        width: constraints.maxWidth,
                                        height: compact ? 264 : 320)),
                              ))),
                              const DecoratedBox(
                                decoration: BoxDecoration(
                                  gradient: LinearGradient(
                                    begin: Alignment.centerLeft,
                                    end: Alignment.centerRight,
                                    colors: [
                                      Color(0xf2161715),
                                      Color(0xd9161715),
                                      Color(0x70161715),
                                    ],
                                  ),
                                ),
                              ),
                              InkWell(
                                onTap: openAlbum,
                                child: Padding(
                                  padding: EdgeInsets.all(compact ? 20 : 32),
                                  child: Row(
                                    children: [
                                      HomeArtwork(
                                        key: coverKey,
                                        api: widget.api,
                                        item: album,
                                        kind: 'album',
                                        size: size,
                                      ),
                                      const SizedBox(width: 18),
                                      Expanded(
                                        child: Column(
                                          mainAxisAlignment:
                                              MainAxisAlignment.center,
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                            const Text('FEATURED ALBUM', style: NeatieDesign.eyebrow),
                                            const SizedBox(height: 8),
                                            Text(
                                              title,
                                              maxLines: compact ? 2 : 3,
                                              overflow: TextOverflow.ellipsis,
                                              style: NeatieDesign.display(
                                                compact ? 28 : 55,
                                              ),
                                            ),
                                            const SizedBox(height: 6),
                                            Text(
                                              [
                                                '${album['artist'] ?? album['artist_name'] ?? album['channel'] ?? ''}',
                                                catalogReleaseYear(album)
                                              ]
                                                  .where((v) => v.isNotEmpty)
                                                  .join(' · '),
                                              maxLines: 2,
                                              overflow: TextOverflow.ellipsis,
                                            ),
                                            const SizedBox(height: 14),
                                            Row(
                                              crossAxisAlignment:
                                                  CrossAxisAlignment.center,
                                              children: [
                                                NeatiePlayButton(
                                                  label:
                                                      'Play featured album',
                                                  onPressed: () =>
                                                      widget.onPlay(album),
                                                ),
                                                const SizedBox(width: 8),
                                                Flexible(
                                                    child: TextButton(
                                                  onPressed: openAlbum,
                                                  child: const Text(
                                                    'Open album',
                                                  ),
                                                )),
                                              ],
                                            ),
                                          ],
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                            ],
                          ),
                        );
                      },
                    ),
                  ),
                ),
              ),
            ),
            if (widget.albums.length > 1)
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  for (var dot = 0; dot < widget.albums.length; dot++)
                    Semantics(
                        button: true,
                        selected: dot == index,
                        label:
                            'Featured album ${dot + 1} of ${widget.albums.length}',
                        child: InkResponse(
                            onTap: () => _go(dot),
                            radius: 18,
                            child: SizedBox(
                                width: 28,
                                height: 36,
                                child: Center(
                                    child: AnimatedContainer(
                                        duration: reducedMotion
                                            ? Duration.zero
                                            : const Duration(milliseconds: 220),
                                        width: dot == index ? 18 : 5,
                                        height: 5,
                                        decoration: BoxDecoration(
                                            color: dot == index
                                                ? NeatieDesign.accent
                                                : NeatieDesign.muted
                                                    .withValues(alpha: .35),
                                            borderRadius:
                                                BorderRadius.circular(4))))))),
                ],
              ),
          ],
        );
      },
    );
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

  Widget _cover() {
    final width = widget.width;
    final kind = widget.kind;
    final artwork = ArtworkOpen(
      onOpen: (rect) => widget.onArtworkOpen != null
          ? widget.onArtworkOpen!(rect)
          : widget.onOpen?.call(),
      child: HomeArtwork(
        api: widget.api, item: widget.item, kind: kind,
        size: width == null ? (kind == 'radio' ? 160 : 144) : width - 38,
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
                  padding: const EdgeInsets.all(12),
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
List<Map<String, dynamic>> groupRotationRows(List<Map<String, dynamic>> rows,
    {List<Map<String, dynamic>> publicCards = const []}) {
  bool isRotationTheme(Map<String, dynamic> row) =>
      '${row['kind']}'.startsWith('adaptive_discovery_') &&
      ((row['items'] is List && (row['items'] as List).length == 1) ||
          const {'soundtrack', 'electronic'}
              .contains('${row['title']}'.trim().toLowerCase()));

  final themes = rows.where(isRotationTheme).toList();
  final rotation = rows.where((row) => row['kind'] == 'made_for_you').firstOrNull;
  if (themes.isEmpty && publicCards.isEmpty && rotation == null) return rows;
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
          cards[key] = item;
        }
      }
    }
  }
  final anchor = rotation ?? themes.firstOrNull;
  final shelf = <String, dynamic>{
    ...?rotation,
    'id': 'home-rotation',
    'kind': 'made_for_you',
    'item_type': 'mix',
    'title': 'Your rotation',
    'items': [...cards.values, ...publicCards],
    'has_more': false,
  };
  return [
    for (final row in rows)
      if (identical(row, anchor))
        shelf
      else if (!isRotationTheme(row))
        row,
    if (anchor == null) shelf,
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
    const title = 'Trending';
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
                  Text('Moving up the charts',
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
                borderRadius: BorderRadius.circular(6),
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
    required this.api,
    required this.tracks,
    required this.onPlay,
    required this.onMenu,
    this.initialPage = 0,
    this.onPageChanged,
  });

  final MusicApi api;
  final List<Map<String, dynamic>> tracks;
  final ValueChanged<Map<String, dynamic>> onPlay, onMenu;
  final int initialPage;
  final ValueChanged<int>? onPageChanged;

  @override
  State<QuickPlayShelf> createState() => _QuickPlayShelfState();
}

class _QuickPlayShelfState extends State<QuickPlayShelf> {
  late final _controller = PageController(initialPage: _page, keepPage: false);
  late int _page = widget.initialPage.clamp(0, _count > 0 ? _count - 1 : 0);
  int get _count => widget.tracks.length ~/ 4;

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
            action: _count < 2 ? null : Row(mainAxisSize: MainAxisSize.min, children: [
              IconButton.outlined(
                tooltip: 'Previous Quick Play page',
                onPressed: _page > 0 ? () => _move(-1) : null,
                icon: const Icon(Icons.chevron_left),
              ),
              const SizedBox(width: 6),
              IconButton.outlined(
                tooltip: 'Next Quick Play page',
                onPressed: _page + 1 < _count ? () => _move(1) : null,
                icon: const Icon(Icons.chevron_right),
              ),
            ]),
          ),
          SizedBox(
            height: 304 + 120 * (fontScale - 1).clamp(0, 4).toDouble(),
            child: PageView.builder(
              controller: _controller,
              itemCount: _count,
              onPageChanged: (page) {
                if (page == _page) return;
                setState(() => _page = page);
                widget.onPageChanged?.call(page);
              },
              itemBuilder: (context, page) {
                final tracks = widget.tracks.sublist(page * 4, page * 4 + 4);
                return HomeTrackStrip(
                  api: widget.api, tracks: tracks,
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
    required this.api,
    required this.title,
    required this.tracks,
    required this.onPlay,
    required this.onMenu,
    required this.caption,
  });

  final MusicApi api;
  final String title;
  final List<Map<String, dynamic>> tracks;
  final ValueChanged<int> onPlay;
  final ValueChanged<Map<String, dynamic>> onMenu;
  final String? Function(Map<String, dynamic>) caption;

  @override
  State<ListeningMixShelf> createState() => _ListeningMixShelfState();
}

class _ListeningMixShelfState extends State<ListeningMixShelf> {
  static const _pageSize = 8;
  int _page = 0;
  int _direction = 1;
  int get _pageCount => (widget.tracks.length + _pageSize - 1) ~/ _pageSize;

  @override
  void didUpdateWidget(covariant ListeningMixShelf oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_page >= _pageCount) _page = _pageCount == 0 ? 0 : _pageCount - 1;
  }

  void _move(int direction) {
    setState(() {
      _direction = direction;
      _page += direction;
    });
  }

  @override
  Widget build(BuildContext context) {
    if (_pageCount == 0) return const SizedBox.shrink();
    final duration = MediaQuery.disableAnimationsOf(context)
        ? Duration.zero
        : const Duration(milliseconds: 240);
    final first = _page * _pageSize;
    final pageKey = ValueKey(_page);
    return EditorialSurface(
      child: Material(
        type: MaterialType.transparency,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(widget.title, style: NeatieDesign.display(24)),
              const SizedBox(height: 12),
              ClipRect(
                child: AnimatedSize(
                  duration: duration,
                  alignment: Alignment.topCenter,
                  child: AnimatedSwitcher(
                    duration: duration,
                    switchInCurve: Curves.easeOutCubic,
                    switchOutCurve: Curves.easeInCubic,
                    layoutBuilder: (current, previous) => Stack(
                      alignment: Alignment.topCenter,
                      children: [
                        if (previous.lastOrNull case final outgoing?)
                          IgnorePointer(
                            child: ExcludeSemantics(
                              child: ExcludeFocus(
                                child: outgoing,
                              ),
                            ),
                          ),
                        if (current != null) current,
                      ],
                    ),
                    transitionBuilder: (child, animation) => FadeTransition(
                      opacity: animation,
                      child: SlideTransition(
                        position: Tween(
                          begin: Offset(
                              child.key == pageKey
                                  ? .075 * _direction
                                  : -.075 * _direction,
                              0),
                          end: Offset.zero,
                        ).animate(animation),
                        child: child,
                      ),
                    ),
                    child: HomeTrackStrip(
                      key: pageKey,
                      api: widget.api,
                      tracks:
                          widget.tracks.skip(first).take(_pageSize).toList(),
                      onPlay: (index) => widget.onPlay(first + index),
                      onMenu: widget.onMenu,
                      caption: widget.caption,
                      twoColumns: true,
                    ),
                  ),
                ),
              ),
              if (_pageCount > 1)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      IconButton(
                        tooltip: 'Previous songs page',
                        onPressed: _page == 0 ? null : () => _move(-1),
                        icon: const Icon(Icons.chevron_left_rounded),
                      ),
                      Semantics(
                        label: 'Page ${_page + 1} of $_pageCount',
                        liveRegion: true,
                        child: Row(
                          children: [
                            for (var i = 0; i < _pageCount; i++)
                              AnimatedContainer(
                                duration: duration,
                                width: 6,
                                height: 6,
                                margin:
                                    const EdgeInsets.symmetric(horizontal: 3),
                                decoration: BoxDecoration(
                                  shape: BoxShape.circle,
                                  color: i == _page
                                      ? NeatieDesign.accent
                                      : NeatieDesign.muted
                                          .withValues(alpha: .4),
                                ),
                              ),
                          ],
                        ),
                      ),
                      IconButton(
                        tooltip: 'Next songs page',
                        onPressed:
                            _page == _pageCount - 1 ? null : () => _move(1),
                        icon: const Icon(Icons.chevron_right_rounded),
                      ),
                    ],
                  ),
                ),
            ],
          ),
        ),
      ),
    );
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
  });
  final MusicApi api;
  final List<Map<String, dynamic>> tracks;
  final ValueChanged<int> onPlay;
  final ValueChanged<Map<String, dynamic>> onMenu;
  final bool sliver;
  final bool twoColumns;
  final String? Function(Map<String, dynamic>)? caption;
  @override
  Widget build(BuildContext context) {
    Widget buildTrack(BuildContext context, int index,
        {bool compact = false, bool threeLines = false}) {
      final track = tracks[index];
      final title = '${track['title'] ?? ''}';
      final seconds = trackDurationSeconds(track);
      final note = caption?.call(track);
      final tile = ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
        horizontalTitleGap: compact ? 6 : null,
        minLeadingWidth: compact ? 0 : null,
        leading: HomeArtwork(
            api: api, item: track, kind: 'track', size: compact ? 30 : 44),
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
                catalogReleaseYear(track),
              ].where((v) => v.isNotEmpty).join(' · ') +
              (note == null ? '' : '\n$note'),
          maxLines: note == null ? 1 : 2,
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
                      minimumSize: const Size.square(40),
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
      return tile;
    }

    if (sliver) {
      return SliverList.builder(
          itemCount: tracks.length, itemBuilder: buildTrack);
    }
    if (twoColumns) {
      return LayoutBuilder(builder: (context, bounds) {
        final compact = bounds.maxWidth < 520;
        return Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            for (var i = 0; i < tracks.length; i += 2) ...[
              Row(
                children: [
                  Expanded(
                      child: buildTrack(context, i,
                          compact: compact, threeLines: true)),
                  SizedBox(width: compact ? 6 : 14),
                  Expanded(
                    child: i + 1 < tracks.length
                        ? buildTrack(context, i + 1,
                            compact: compact, threeLines: true)
                        : const SizedBox.shrink(),
                  ),
                ],
              ),
              const Divider(height: 1),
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
      if (!mounted || !TickerMode.of(context)) return;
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
                      borderRadius: BorderRadius.circular(14),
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
