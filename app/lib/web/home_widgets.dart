import 'dart:async';
import 'dart:math' as math;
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

part 'desktop_home.dart';

class GuestHome extends StatelessWidget {
  const GuestHome({super.key, required this.onSignIn, required this.onSearch});
  final VoidCallback onSignIn, onSearch;
  @override
  Widget build(BuildContext context) =>
      ListView(padding: NeatieDesign.isMobile(context)
          ? const EdgeInsets.fromLTRB(16, 24, 16, 28)
          : const EdgeInsets.fromLTRB(24, 48, 24, 40), children: [
        const Text('NEATIE / YOUR MUSIC', style: NeatieDesign.eyebrow),
        const SizedBox(height: 28),
        Text('Make yourself at home.',
            style: NeatieDesign.display(NeatieDesign.isMobile(context) ? 30 : 48)),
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
    if (widget.desktop) return _Featured(this);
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
    required this.api,
    required this.tracks,
    required this.onPlay,
    required this.onMenu,
    this.onPlayAll,
    this.initialPage = 0,
    this.onPageChanged,
  });

  final MusicApi api;
  final List<Map<String, dynamic>> tracks;
  final ValueChanged<Map<String, dynamic>> onPlay, onMenu;
  final VoidCallback? onPlayAll;
  final bool desktop;
  final int initialPage;
  final ValueChanged<int>? onPageChanged;

  @override
  State<QuickPlayShelf> createState() => _QuickPlayShelfState();
}

class _QuickPlayShelfState extends State<QuickPlayShelf> {
  static const _pageSize = 8;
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
  final List<Map<String, dynamic>> anchors;
  final ValueChanged<Map<String, dynamic>> onPlay;
  final ValueChanged<Map<String, dynamic>> onMenu;
  final String? Function(Map<String, dynamic>) caption;
  final bool Function(Map<String, dynamic>) isLiked;
  final ValueChanged<Map<String, dynamic>> onLike;

  @override
  State<ListeningMixShelf> createState() => _ListeningMixShelfState();
}

class _ListeningMixShelfState extends State<ListeningMixShelf> {
  String? _filter;
  bool _compact = false;

  void toggleView() => setState(() {
    _compact = !_compact;
    _pages = 1;
  });
  int _pages = 1;
  String? _lastSurprise;
  final _random = math.Random();
  final _pagesBySeed = <String, List<Map<String, dynamic>>>{};
  final _loading = <String>{};
  final _failed = <String>{};
  Timer? _warm;

  @override
  void dispose() {
    _warm?.cancel();
    super.dispose();
  }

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
      if (extra.isEmpty && page.hasMore) {
        // The related endpoint can return a temporary empty page with HTTP 200.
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
    final reasons = widget.tracks.map(widget.caption).toList();
    final seeds = <String, Map<String, dynamic>>{};
    final counts = <String, int>{};
    final byArtist = <String, Map<String, dynamic>>{};
    final byId = <String, Map<String, dynamic>>{};
    for (final t in widget.anchors) {
      final id = extractTrackId(t);
      if (id == null || t['playable'] == false) continue;
      byId[id] = t;
      byArtist.putIfAbsent('${t['artist'] ?? t['channel']}'.trim().toLowerCase(), () => t);
    }
    for (var i = 0; i < reasons.length; i++) {
      final reason = reasons[i];
      if (reason == null || reason.isEmpty) continue;
      counts.update(reason, (n) => n + 1, ifAbsent: () => 1);
      final linked = widget.tracks[i]['related_to_track'];
      final seed = reason.startsWith('Similar to ')
          ? byId[linked] ?? (linked is String && linked.isNotEmpty
              ? <String, dynamic>{'track_key': linked, 'title': _label(reason)} : null)
          : byArtist[_label(reason).trim().toLowerCase()];
      if (seed != null) seeds[reason] = seed;
    }
    final ranked = counts.keys.where((r) => seeds.containsKey(r) || counts[r]! >= 4).toList()
      ..sort((a, b) => counts[b]!.compareTo(counts[a]!));
    final filters = ranked.take(8).toList();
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
    if (_warm == null && seeds.isNotEmpty) {
      _warm = Timer(const Duration(seconds: 2), () async {
        for (final seed in filters.map((r) => seeds[r]).whereType<Map<String, dynamic>>().take(2)) {
          if (!mounted || widget.api.playbackStarting || _filter != null ||
              widget.api.preparationPolicy() != PreparationPolicy.balanced) return;
          await _load(seed);
        }
      });
    }
    void select(String? value) {
      setState(() {
        _filter = value;
        _pages = 1;
      });
      final seed = seeds[value];
      if (seed != null) unawaited(_load(seed));
    }
    if (widget.desktop) {
      return Column(children: [
        _desktopMix(context, this, matches, playable, filters, active, select),
        if (_loading.contains(seedId)) const LinearProgressIndicator(minHeight: 2),
        if (selected != null && _failed.contains(seedId))
          TextButton(onPressed: () => _load(selected), child: const Text('Retry recommendations')),
      ]);
    }
    return LayoutBuilder(builder: (context, constraints) {
      final width = constraints.maxWidth;
      final small = width < 660;
      final columns = _compact ? (width >= 840 ? 2 : 1)
          : (width / 186).floor().clamp(2, 5).toInt();
      final gap = small ? 12.0 : 20.0;
      final tile = (width - gap * (columns - 1)) / columns;
      final limit = _pages * columns * (_compact ? 6 : 2);
      final controls = Row(mainAxisSize: MainAxisSize.min, children: [
        DecoratedBox(
          decoration: BoxDecoration(
            color: NeatieDesign.surface, borderRadius: BorderRadius.circular(28),
            border: Border.all(color: NeatieDesign.line),
          ),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            for (final list in [false, true])
              IconButton(
                iconSize: 18,
                tooltip: list ? 'Compact list' : 'Cover grid',
                isSelected: list == _compact,
                style: IconButton.styleFrom(
                  backgroundColor: list == _compact ? NeatieDesign.line : null,
                  foregroundColor: list == _compact ? NeatieDesign.accent : NeatieDesign.muted,
                ),
                onPressed: () => setState(() { _compact = list; _pages = 1; }),
                icon: Icon(list ? Icons.format_list_bulleted_rounded : Icons.grid_view_rounded),
              ),
          ]),
        ),
        SizedBox(width: small ? 6 : 12),
        if (small)
          IconButton.filled(
            tooltip: 'Surprise me',
            onPressed: playable.isEmpty ? null : () => _surprise(playable),
            icon: const Icon(Icons.shuffle_rounded, size: 19),
          )
        else
          FilledButton.icon(
            onPressed: playable.isEmpty ? null : () => _surprise(playable),
            icon: const Icon(Icons.shuffle_rounded, size: 19),
            label: const Text('Surprise me'),
          ),
      ]);
      final heading = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(widget.title, style: NeatieDesign.display(small ? 20 : 32)),
        const SizedBox(height: 4),
        Text([
          '${matches.length} ${matches.length == 1 ? "track" : "tracks"}',
          if (filters.isNotEmpty) '${filters.length} listening inspiration${filters.length == 1 ? "" : "s"}',
        ].join(' · '), style: const TextStyle(color: NeatieDesign.muted, fontSize: 12)),
      ]);
      return Material(color: Colors.transparent, child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (width < 345 || MediaQuery.textScalerOf(context).scale(16) > 21)
            Wrap(spacing: 12, runSpacing: 8, alignment: WrapAlignment.spaceBetween,
              children: [heading, controls])
          else
            Row(children: [Expanded(child: heading), const SizedBox(width: 6), controls]),
          if (filters.isNotEmpty) ...[
            const SizedBox(height: 14),
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(children: [
                for (final value in <String?>[null, ...filters])
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      showCheckmark: false,
                      selected: active == value,
                      selectedColor: NeatieDesign.ink,
                      backgroundColor: NeatieDesign.surface,
                      side: const BorderSide(color: NeatieDesign.line),
                      shape: const StadiumBorder(),
                      labelStyle: TextStyle(fontWeight: FontWeight.w700, fontSize: 12,
                          color: active == value ? NeatieDesign.background : NeatieDesign.muted),
                      label: Text(value == null ? 'All' : _label(value)),
                      onSelected: (enabled) => select(enabled ? value : null),
                    ),
                  ),
              ]),
            ),
          ],
          const SizedBox(height: 16),
          Wrap(spacing: gap, runSpacing: _compact ? 6 : 22, children: [
            for (final track in matches.take(limit))
              SizedBox(width: tile, child: _track(track, tile, active ?? widget.caption(track))),
          ]),
          if (_loading.contains(seedId)) const LinearProgressIndicator(minHeight: 2),
          if (selected != null && _failed.contains(seedId))
            TextButton(onPressed: () => _load(selected), child: const Text('Retry recommendations')),
          if (matches.length > limit)
            Center(child: IconButton(
              tooltip: 'Show more recommendations',
              onPressed: () => setState(() => _pages++),
              icon: const Icon(Icons.keyboard_arrow_down_rounded, size: 28),
            )),
        ],
      ));
    });
  }

  Widget _track(Map<String, dynamic> track, double width, String? reason) {
    final title = '${track['title'] ?? ''}';
    final artist = '${track['artist'] ?? track['channel'] ?? ''}';
    final seconds = trackDurationSeconds(track);
    final liked = widget.isLiked(track);
    final duration = seconds <= 0 ? null :
        '${seconds ~/ 60}:${(seconds % 60).toString().padLeft(2, '0')}';
    final heart = IconButton(
      tooltip: liked ? 'Unlike $title' : 'Like $title',
      onPressed: () => widget.onLike(track),
      iconSize: 18,
      icon: Icon(liked ? Icons.favorite_rounded : Icons.favorite_border_rounded,
          color: liked ? NeatieDesign.accent : NeatieDesign.muted),
    );
    final art = ClipRRect(
      borderRadius: BorderRadius.circular(_compact ? 6 : 11),
      child: Stack(children: [
        HomeArtwork(api: widget.api, item: track, kind: 'track', size: _compact ? 54 : width),
        if (!_compact && duration != null)
          Positioned(left: 9, bottom: 9, child: DecoratedBox(
            decoration: BoxDecoration(color: Colors.black.withValues(alpha: .72),
              borderRadius: BorderRadius.circular(5)),
            child: Padding(padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
              child: Text(duration, style: const TextStyle(fontSize: 11, color: Colors.white))),
          )),
      ]),
    );
    final details = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(title, maxLines: 1, overflow: TextOverflow.ellipsis,
        style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
      const SizedBox(height: 3),
      Text(artist, maxLines: 1, overflow: TextOverflow.ellipsis,
        style: const TextStyle(fontSize: 13, color: NeatieDesign.muted)),
      if (reason != null && reason.isNotEmpty) ...[
        const SizedBox(height: 5),
        Text.rich(TextSpan(children: [
          TextSpan(text: reason.startsWith('Related to ') ? 'Related to ' : 'From '),
          TextSpan(text: _label(reason), style: const TextStyle(color: NeatieDesign.accent)),
        ]), maxLines: 1, overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontSize: 11, color: NeatieDesign.muted)),
      ],
    ]);
    return InkWell(
      borderRadius: BorderRadius.circular(11),
      onTap: track['playable'] == false ? null : () => widget.onPlay(track),
      onLongPress: () => widget.onMenu(track),
      onSecondaryTap: () => widget.onMenu(track),
      child: _compact
          ? Padding(padding: const EdgeInsets.symmetric(vertical: 6), child: Row(children: [
              art, const SizedBox(width: 10), Expanded(child: details),
              if (duration != null && width >= 350) Text(duration),
              heart,
              IconButton(tooltip: 'Options for $title',
                  onPressed: () => widget.onMenu(track), icon: const Icon(Icons.more_horiz)),
            ]))
          : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              art, const SizedBox(height: 10),
              Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(child: details), heart,
              ]),
            ]),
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
