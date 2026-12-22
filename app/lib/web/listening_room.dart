import 'dart:async';
import 'dart:math' as math;
import '../logic/track_metadata.dart';
import 'package:flutter/material.dart';
import 'artwork_image.dart';
import 'catalog_api.dart';
import 'design_system.dart';
import 'queue_screen.dart';
import 'queue_facets.dart';
import 'collection_search.dart';
import 'lyrics_panel.dart';
import 'song_discussion.dart';
import 'web_player.dart';
import 'playback_port.dart';
import 'music_api.dart';

/// A drag previews locally; only its final position reaches the audio element.
/// Both player surfaces share this contract, including track-change fencing.
class PlaybackSeekSlider extends StatefulWidget {
  const PlaybackSeekSlider({
    super.key,
    required this.player,
    this.semanticFormatterCallback,
  });
  final WebPlayer player;
  final String Function(double)? semanticFormatterCallback;
  @override
  State<PlaybackSeekSlider> createState() => _PlaybackSeekSliderState();
}

class _PlaybackSeekSliderState extends State<PlaybackSeekSlider> {
  double? _preview;
  Object? _dragIdentity;
  Object get _identity =>
      (widget.player.listeningEpoch, extractTrackId(widget.player.current));

  @override
  void didUpdateWidget(covariant PlaybackSeekSlider oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.player != widget.player ||
        _dragIdentity != null && _dragIdentity != _identity) {
      _preview = null;
      _dragIdentity = null;
    }
  }

  @override
  Widget build(BuildContext context) {
    final player = widget.player;
    final maximum = player.duration > 0 ? player.duration : 1.0;
    return Slider(
      semanticFormatterCallback: widget.semanticFormatterCallback,
      value: (_preview ?? player.position).clamp(0, maximum),
      max: maximum,
      onChangeStart: (_) => _dragIdentity = _identity,
      onChanged: player.duration > 0
          ? (value) => setState(() => _preview = value)
          : null,
      onChangeEnd: (value) {
        final valid = _dragIdentity == _identity;
        setState(() {
          _preview = null;
          _dragIdentity = null;
        });
        if (valid) player.seek(value);
      },
    );
  }
}

enum ListeningRoomPane { playing, lyrics, list, artist }

typedef OpenListeningRoom = void Function({ListeningRoomPane? pane});

String playbackTime(double seconds) =>
    '${seconds.toInt() ~/ 60}:${(seconds.toInt() % 60).toString().padLeft(2, '0')}';

class PlaybackProgressBar extends StatelessWidget {
  const PlaybackProgressBar({
    super.key,
    required this.player,
    this.compact = false,
  });
  final WebPlayer player;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final style =
        TextStyle(fontSize: compact ? 11 : 12, color: NeatieDesign.muted);
    return AnimatedBuilder(
      animation: player.progress,
      builder: (context, _) {
        final elapsed = Text(playbackTime(player.position), style: style);
        final total = Text(playbackTime(player.duration), style: style);
        final slider = SizedBox(
          height: compact ? 20 : 26,
          child: SliderTheme(
            data: SliderTheme.of(context).copyWith(
              padding: const EdgeInsets.symmetric(horizontal: 4),
              trackHeight: compact ? 3 : 4,
              activeTrackColor: NeatieDesign.accent,
              inactiveTrackColor: const Color(0xff484943),
              thumbColor: NeatieDesign.accent,
              thumbShape:
                  RoundSliderThumbShape(enabledThumbRadius: compact ? 6 : 7),
              overlayShape: const RoundSliderOverlayShape(overlayRadius: 12),
            ),
            child: PlaybackSeekSlider(
                player: player, semanticFormatterCallback: playbackTime),
          ),
        );
        if (compact)
          return Row(
              spacing: 12, children: [elapsed, Expanded(child: slider), total]);
        return Column(mainAxisSize: MainAxisSize.min, children: [
          slider,
          Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [elapsed, total])
        ]);
      },
    );
  }
}

class PlaybackTransport extends StatelessWidget {
  const PlaybackTransport({
    super.key,
    required this.player,
    this.compact = false,
    this.phoneDock = false,
    this.dockRepeat,
  });
  final WebPlayer player;
  final bool compact, phoneDock;
  final Widget? dockRepeat;

  void _jump(double amount) =>
      player.seek((player.position + amount).clamp(0, player.duration));

  Widget _step(String label, IconData icon, VoidCallback? action) => IconButton(
        tooltip: label,
        icon: Icon(icon, size: phoneDock ? 20 : 17),
        onPressed: action,
        padding: EdgeInsets.zero,
        constraints: BoxConstraints.tightFor(
          width: phoneDock ? 40 : 36,
          height: phoneDock ? 44 : 36,
        ),
      );

  @override
  Widget build(BuildContext context) {
    final size = phoneDock
        ? (compact ? 34.0 : 44.0)
        : compact
            ? 34.0
            : 56.0;
    return Row(
      mainAxisSize: compact || phoneDock ? MainAxisSize.min : MainAxisSize.max,
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      spacing:
          dockRepeat != null && MediaQuery.sizeOf(context).width >= 850 ? 8 : 0,
      children: [
        if (dockRepeat != null)
          _step(
            'Shuffle upcoming tracks',
            Icons.shuffle_rounded,
            player.canShuffleUpcoming ? player.shuffleUpcoming : null,
          )
        else if (!phoneDock)
          _step(
            'Back 10 seconds',
            Icons.replay_10_rounded,
            player.duration > 0 ? () => _jump(-10) : null,
          ),
        _step(
          'Previous',
          Icons.skip_previous_rounded,
          player.index > 0 ? () => unawaited(player.previous()) : null,
        ),
        NeatiePlayButton(
          label: player.canPause ? 'Pause' : 'Play',
          onPressed: () =>
              player.canPause ? player.pause() : unawaited(player.play()),
          size: size,
          accent: dockRepeat != null || (phoneDock && compact),
          iconSize: compact ? 19 : 24,
          playing: player.playing,
          loading: player.busy,
        ),
        _step(
          'Next',
          Icons.skip_next_rounded,
          player.index + 1 < player.queue.length
              ? () => unawaited(player.next())
              : null,
        ),
        if (dockRepeat != null)
          dockRepeat!
        else if (!phoneDock)
          _step(
            'Forward 10 seconds',
            Icons.forward_10_rounded,
            player.duration > 0 ? () => _jump(10) : null,
          ),
      ],
    );
  }
}

/// The Listening Room occupies the same content area as the browse screens.
class ListeningRoom extends StatefulWidget {
  const ListeningRoom({
    super.key,
    required this.player,
    required this.destination,
    this.onPaneChanged,
    required this.onLike,
    required this.isLiked,
    this.active = true,
    this.onExit,
    this.returnLabel = "Home",
    this.initials = "",
    this.catalog,
    this.conversationStore,
    this.onAddToPlaylist,
    this.onDownload,
    this.onExcludeRecommendation,
    this.onOpenArtist,
    this.likesListenable,
  });
  final WebPlayer player;
  final bool active;
  final VoidCallback? onExit;
  final String returnLabel, initials;
  final CatalogApi? catalog;
  final ({ListeningRoomPane? pane, int revision}) destination;
  final ValueChanged<ListeningRoomPane>? onPaneChanged;
  final ValueChanged<Map<String, dynamic>>? onOpenArtist;
  final SessionStore? Function(String scope)? conversationStore;
  final Future<void> Function(Map<String, dynamic>) onLike;
  final Future<void> Function(Map<String, dynamic>)? onAddToPlaylist;
  final Future<void> Function(Map<String, dynamic>)? onDownload;
  final void Function(Map<String, dynamic>, bool)? onExcludeRecommendation;
  final bool Function(Map<String, dynamic>) isLiked;
  final Listenable? likesListenable;

  @override
  State<ListeningRoom> createState() => _ListeningRoomState();
}

class _ListeningRoomState extends State<ListeningRoom> {
  final _roomScroll = ScrollController();
  final _anchors = {
    for (final pane in ListeningRoomPane.values) pane: GlobalKey(),
  };
  late final _localCatalog = CatalogApi(widget.player.api);
  ListeningRoomPane _pane = ListeningRoomPane.playing;
  int _navigation = 0;
  bool _moving = false;
  WebPlayer get _player => widget.player;

  String _title(Map<String, dynamic> track) => '${track['title'] ?? ''}';
  String _artist(Map<String, dynamic> track) =>
      '${track['artist'] ?? track['channel'] ?? ''}';

  @override
  void initState() {
    super.initState();
    _roomScroll.addListener(_trackSection);
    _player.addListener(_resolvePlayingArtist);
    _resolvePlayingArtist();
    _destination();
  }

  @override
  void didUpdateWidget(covariant ListeningRoom oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.player != _player) {
      _facetRevision = null;
      _facet = null;
      oldWidget.player.removeListener(_resolvePlayingArtist);
      _player.addListener(_resolvePlayingArtist);
    }
    if (widget.active && (!oldWidget.active || oldWidget.player != _player))
      _resolvePlayingArtist();
    if (widget.destination != oldWidget.destination) _destination();
  }

  void _destination() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && widget.active)
        _go(
          widget.destination.pane ?? ListeningRoomPane.playing,
          animate: false,
        );
    });
  }

  @override
  void dispose() {
    _player.removeListener(_resolvePlayingArtist);
    _roomScroll.dispose();
    super.dispose();
  }

  void _resolvePlayingArtist() {
    if (!widget.active) return;
    unawaited(_player.resolveCurrentArtist(widget.catalog ?? _localCatalog));
    unawaited(_player.warmQueueModes());
  }

  void _select(ListeningRoomPane pane) {
    if (pane == _pane) return;
    setState(() => _pane = pane);
    widget.onPaneChanged?.call(pane);
  }

  void _trackSection() {
    if (_moving || !widget.active || !_roomScroll.hasClients) return;
    final position = _roomScroll.position;
    final origin = _anchors[ListeningRoomPane.playing]!
        .currentContext
        ?.findRenderObject() as RenderBox?;
    if (origin == null || !origin.hasSize) return;
    final limit = origin.localToGlobal(Offset.zero).dy +
        position.pixels +
        position.viewportDimension * .32;
    for (final pane in ListeningRoomPane.values.reversed) {
      final box =
          _anchors[pane]!.currentContext?.findRenderObject() as RenderBox?;
      if (box != null &&
          box.hasSize &&
          box.localToGlobal(Offset.zero).dy <= limit) {
        _select(pane);
        return;
      }
    }
  }

  Future<void> _go(ListeningRoomPane pane, {bool animate = true}) async {
    final target = _anchors[pane]!.currentContext?.findRenderObject();
    if (target == null || !_roomScroll.hasClients) return;
    final request = ++_navigation;
    _moving = true;
    _select(pane);
    // Resolve anchors after the pane selection has been laid out.
    await WidgetsBinding.instance.endOfFrame;
    if (!mounted ||
        request != _navigation ||
        !_roomScroll.hasClients ||
        !target.attached) return;
    await _roomScroll.position.ensureVisible(
      target,
      duration: animate && !MediaQuery.disableAnimationsOf(context)
          ? const Duration(milliseconds: 560)
          : Duration.zero,
      curve: Curves.easeOutCubic,
    );
    if (mounted && request == _navigation) {
      _moving = false;
      _trackSection();
    }
  }

  void _ask(String? line) {
    final id = extractTrackId(_player.current);
    if (id == null) return;
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      constraints: const BoxConstraints(maxWidth: 720),
      builder: (sheet) => Padding(
        padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(sheet).bottom),
        child: FractionallySizedBox(
          heightFactor: .88,
          child: SongDiscussion(
            player: _player,
            storeForScope: widget.conversationStore,
            lyricAnchor: line == null || line.trim().isEmpty
                ? null
                : (trackId: id, text: line),
            onClose: () => Navigator.pop(sheet),
          ),
        ),
      ),
    );
  }

  Widget _navigationBar(bool phone) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            for (final (pane, label, icon) in const [
              (ListeningRoomPane.playing, 'Playing', Icons.graphic_eq_rounded),
              (ListeningRoomPane.lyrics, 'Lyrics', Icons.lyrics_outlined),
              (ListeningRoomPane.list, 'List', Icons.queue_music_rounded),
              (
                ListeningRoomPane.artist,
                'Artist',
                Icons.person_outline_rounded
              ),
            ])
              Flexible(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 135),
                  child: Semantics(
                    selected: pane == _pane,
                    child: TextButton(
                      onPressed: () => _go(pane),
                      style: TextButton.styleFrom(
                        foregroundColor: pane == _pane
                            ? NeatieDesign.accent
                            : NeatieDesign.muted,
                        backgroundColor: pane == _pane
                            ? NeatieDesign.accent.withValues(alpha: .07)
                            : null,
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(phone ? 12 : 26),
                        ),
                        padding: const EdgeInsets.symmetric(vertical: 5),
                        minimumSize: Size.fromHeight(phone ? 50 : 44),
                      ),
                      child: FittedBox(
                          fit: BoxFit.scaleDown,
                          child: Flex(
                            direction: phone ? Axis.vertical : Axis.horizontal,
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(icon, size: 18),
                              SizedBox(
                                  height: phone ? 4 : 0, width: phone ? 0 : 8),
                              Text(
                                !phone && pane == ListeningRoomPane.playing
                                    ? 'Now Playing'
                                    : label,
                                style: TextStyle(
                                  fontSize: phone ? 11 : 14,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ],
                          )),
                    ),
                  ),
                ),
              ),
          ],
        ),
      );
  Widget _artistCredit(Map<String, dynamic> track, {required bool mobile}) {
    final credit = _player.queueArtist;
    final artist = credit?.name ?? _artist(track);
    final label = Text(
      artist,
      maxLines: 2,
      overflow: TextOverflow.ellipsis,
      style: TextStyle(fontWeight: FontWeight.w700, fontSize: mobile ? 13 : 16),
    );
    if (artist.isEmpty) return label;
    return TextButton.icon(
      style: TextButton.styleFrom(
        padding: EdgeInsets.zero,
        alignment: Alignment.centerLeft,
        foregroundColor: NeatieDesign.ink,
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
      ),
      iconAlignment: IconAlignment.end,
      icon: const Icon(Icons.arrow_outward, size: 13),
      onPressed: () => _go(ListeningRoomPane.artist),
      label: label,
    );
  }

  Widget _songActions(Map<String, dynamic> track) {
    final liked = widget.isLiked(track);
    Widget action(
      String label,
      String tooltip,
      IconData icon,
      VoidCallback onTap, {
      bool? selected,
    }) {
      final color = selected == true ? NeatieDesign.accent : NeatieDesign.muted;
      return Expanded(
        child: Semantics(
          selected: selected,
          child: Tooltip(
            message: tooltip,
            child: TextButton(
              style: TextButton.styleFrom(
                foregroundColor: color,
                minimumSize: const Size(44, 48),
                padding: const EdgeInsets.symmetric(vertical: 7),
              ),
              onPressed: onTap,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(icon, size: 17),
                  const SizedBox(height: 5),
                  Text(label, style: const TextStyle(fontSize: 11)),
                ],
              ),
            ),
          ),
        ),
      );
    }

    final like = action(
      'Like',
      liked ? 'Remove from likes' : 'Like current song',
      liked ? Icons.favorite : Icons.favorite_border,
      () => unawaited(widget.onLike(track)),
      selected: liked,
    );

    return Row(
      children: [
        like,
        if (widget.onAddToPlaylist != null)
          action(
            'Add to',
            'Add current song to playlist',
            Icons.playlist_add_rounded,
            () => unawaited(widget.onAddToPlaylist!(track)),
          ),
        action(
          'Lyrics',
          'Open lyrics',
          Icons.lyrics_outlined,
          () => _go(ListeningRoomPane.lyrics),
        ),
        action(
          'List',
          'Open queue',
          Icons.queue_music,
          () => _go(ListeningRoomPane.list),
        ),
      ],
    );
  }

  Widget _playingInfo(
    Map<String, dynamic> track,
    bool narrow, {
    required bool desktop,
    required bool mobile,
  }) {
    final album = '${track['album'] ?? track['album_title'] ?? ''}'.trim();
    final source = _player.title.trim();
    final context = [
      album,
      if (source != album &&
          source != _title(track) &&
          source != 'Inspired by ${_title(track)}')
        source,
    ].where((value) => value.isNotEmpty).join(' · ');
    final pending = _player.pendingSelection;
    final message = _player.selectionError ??
        _player.error ??
        (pending == null
            ? null
            : 'Preparing ${pending['title'] ?? 'next song'}');
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (!mobile) ...[
          const Row(children: [
            Icon(Icons.circle, size: 6, color: NeatieDesign.accent),
            SizedBox(width: 9),
            Text(
              'NOW PLAYING',
              style: TextStyle(
                color: NeatieDesign.accent,
                fontSize: 11,
                fontWeight: FontWeight.w700,
                letterSpacing: 1.55,
              ),
            )
          ]),
          const SizedBox(height: 18),
        ],
        Text(
          _title(track),
          maxLines: 3,
          overflow: TextOverflow.ellipsis,
          style: NeatieDesign.display(
            mobile
                ? 30
                : narrow
                    ? 38
                    : 57,
          ).copyWith(
              fontWeight: FontWeight.w800, letterSpacing: mobile ? -1.2 : -2.5),
        ),
        _artistCredit(track, mobile: mobile),
        if (context.isNotEmpty)
          Text(
            context,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(fontSize: 12, color: NeatieDesign.muted),
          ),
        if (message != null)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: Text(
              message,
              style: const TextStyle(fontSize: 12, color: Colors.orangeAccent),
            ),
          ),
        SizedBox(height: desktop ? 54 : 16),
        PlaybackProgressBar(player: _player),
        SizedBox(height: desktop ? 14 : 6),
        Center(
          child: PlaybackTransport(
            player: _player,
            dockRepeat: IconButton(
              tooltip: _player.audio.repeatOne
                  ? 'Turn off repeat'
                  : 'Repeat this song',
              onPressed: () => setState(_player.toggleRepeatOne),
              icon: Icon(
                _player.audio.repeatOne ? Icons.repeat_one : Icons.repeat,
                size: 19,
                color: _player.audio.repeatOne ? NeatieDesign.accent : null,
              ),
            ),
          ),
        ),
        SizedBox(height: desktop ? 18 : 10),
        _songActions(track),
      ],
    );
  }

  Widget _dock(bool phone, Map<String, dynamic> track) {
    final mobile = phone || MediaQuery.sizeOf(context).width < 900;
    return Material(
        color: const Color(0xff1c1d1a),
        child: SafeArea(
            top: false,
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              if (mobile)
                ValueListenableBuilder(
                    valueListenable: _player.progress,
                    builder: (_, __, ___) => LinearProgressIndicator(
                        minHeight: 3,
                        value: _player.duration > 0
                            ? (_player.position / _player.duration)
                                .clamp(0.0, 1.0)
                            : 0,
                        color: NeatieDesign.accent,
                        backgroundColor: NeatieDesign.line)),
              SizedBox(
                  height: mobile ? 56 : 90,
                  child: Padding(
                      padding:
                          EdgeInsets.symmetric(horizontal: mobile ? 10 : 50),
                      child: Row(children: [
                        Expanded(
                            child: InkWell(
                                onTap: () => _go(ListeningRoomPane.playing),
                                child: Row(children: [
                                  if (mobile)
                                    SizedBox(
                                        width: 55,
                                        child: Stack(
                                            alignment: Alignment.centerLeft,
                                            children: [
                                              Align(
                                                  alignment:
                                                      Alignment.centerRight,
                                                  child: _Record(
                                                      player: _player,
                                                      diameter: 40,
                                                      playing:
                                                          _player.playing)),
                                              Transform.rotate(
                                                  angle: -.08,
                                                  child: ClipRRect(
                                                      borderRadius:
                                                          BorderRadius.circular(
                                                              4),
                                                      child: ArtworkImage(
                                                          width: 35,
                                                          height: 35,
                                                          urls: _player.api
                                                              .artworkUrls(
                                                                  track,
                                                                  'track')))),
                                            ]))
                                  else
                                    ClipRRect(
                                        borderRadius: BorderRadius.circular(6),
                                        child: ArtworkImage(
                                            width: 52,
                                            height: 52,
                                            urls: _player.api
                                                .artworkUrls(track, 'track'))),
                                  const SizedBox(width: 10),
                                  Expanded(
                                      child: Column(
                                          mainAxisSize: MainAxisSize.min,
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                        Text(_title(track),
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: TextStyle(
                                                fontSize: mobile ? 12 : 14,
                                                fontWeight: FontWeight.w800)),
                                        Text(_artist(track),
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: const TextStyle(
                                                fontSize: 12,
                                                color: NeatieDesign.muted)),
                                      ])),
                                ]))),
                        if (mobile)
                          PlaybackTransport(player: _player, phoneDock: true)
                        else ...[
                          SizedBox(
                              width: 282,
                              child: PlaybackTransport(
                                  player: _player,
                                  dockRepeat: IconButton(
                                      icon: Icon(_player.audio.repeatOne
                                          ? Icons.repeat_one
                                          : Icons.repeat),
                                      onPressed: () =>
                                          setState(_player.toggleRepeatOne),
                                      tooltip: 'Repeat'))),
                          Expanded(
                              child: Padding(
                                  padding: const EdgeInsets.only(left: 28),
                                  child: PlaybackProgressBar(
                                      player: _player, compact: true))),
                        ],
                      ])))
            ])));
  }

  Widget _header(bool phone, double width) {
    final back = IconButton(
        tooltip: 'Back to ${widget.returnLabel}',
        onPressed: widget.onExit,
        icon: const Icon(Icons.arrow_back_rounded, size: 20));
    const title = Text('Listening Room',
        style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700));
    return Container(
        padding: EdgeInsets.symmetric(horizontal: phone ? 10 : width * .035),
        height: phone
            ? 114
            : width <= 900
                ? 78
                : 94,
        decoration: const BoxDecoration(
            color: Color(0xff171816),
            border: Border(bottom: BorderSide(color: NeatieDesign.line))),
        child: phone
            ? Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                Row(children: [
                  back,
                  const Expanded(
                      child: FittedBox(
                          fit: BoxFit.scaleDown,
                          child: Row(mainAxisSize: MainAxisSize.min, children: [
                            Icon(Icons.circle,
                                size: 6, color: NeatieDesign.accent),
                            SizedBox(width: 8),
                            title
                          ]))),
                  const SizedBox(width: 48)
                ]),
                Flexible(child: _navigationBar(true))
              ])
            : Row(children: [
                Expanded(
                    child: Row(children: [
                  back,
                  if (width > 900)
                    for (final h in [11.0, 25.0, 18.0, 11.0])
                      Container(
                          height: h,
                          width: 4,
                          margin: const EdgeInsets.symmetric(horizontal: 1.5),
                          decoration: BoxDecoration(
                              color: NeatieDesign.accent,
                              borderRadius: BorderRadius.circular(4))),
                  if (width > 1090) ...[
                    const SizedBox(width: 8),
                    Text('neatie',
                        style: NeatieDesign.display(25)
                            .copyWith(letterSpacing: -1.3))
                  ],
                  if (width > 1360) ...[
                    const SizedBox(width: 16),
                    const VerticalDivider(indent: 36, endIndent: 36),
                    const SizedBox(width: 14),
                    Flexible(
                        child: FittedBox(fit: BoxFit.scaleDown, child: title))
                  ]
                ])),
                SizedBox(
                    width: math.min(486.0, width * .60),
                    child: _navigationBar(false)),
                Expanded(
                    child: Align(
                        alignment: Alignment.centerRight,
                        child: CircleAvatar(
                            radius: 19,
                            backgroundColor: NeatieDesign.accent,
                            foregroundColor: NeatieDesign.background,
                            child: Text(widget.initials,
                                style: const TextStyle(
                                    fontWeight: FontWeight.w800,
                                    fontSize: 13)))))
              ]));
  }

  Widget _deck(double width, double height, bool phone) {
    final w = math.min(width * .97, height * (phone ? .45 : .80));
    final upcoming = _player.queue.skip(_player.index + 1).take(4).toList();
    final side = phone ? 39.0 : (width * .097).clamp(44.0, 70.0);
    return RepaintBoundary(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
      _Turntable(player: _player, width: w),
      SizedBox(height: phone ? 12 : 26),
      _TrackChange(
          trackId: extractTrackId(upcoming.firstOrNull),
          child: SizedBox(
              width: width * (phone ? .94 : .84),
              child: Row(children: [
                if (upcoming.isNotEmpty) ...[
                  SizedBox(
                      height: side + 10,
                      width: side * (1 + .66 * (upcoming.length - 1)),
                      child: Stack(clipBehavior: Clip.none, children: [
                        for (final (i, track) in upcoming.indexed)
                          Positioned(
                              left: i * side * .66,
                              top: 5,
                              child: _Sleeve(
                                  key: ObjectKey(track),
                                  index: i,
                                  side: side,
                                  title: _title(track),
                                  urls: _player.api.artworkUrls(track, 'track'),
                                  onTap: () {
                                    final at = _player.queue.indexOf(track);
                                    if (at >= 0)
                                      unawaited(_player.playIndex(at));
                                  })),
                      ])),
                  const SizedBox(width: 16),
                ],
                Expanded(
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        mainAxisSize: MainAxisSize.min,
                        children: [
                      const Text('UP NEXT',
                          style: TextStyle(
                              color: NeatieDesign.accent,
                              letterSpacing: 1.6,
                              fontSize: 10,
                              fontWeight: FontWeight.w800)),
                      const SizedBox(height: 4),
                      Text(
                          upcoming.isEmpty
                              ? 'End of queue'
                              : _title(upcoming.first),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                              fontWeight: FontWeight.w800,
                              fontSize: phone ? 12 : 14)),
                      if (upcoming.isNotEmpty)
                        Text(_artist(upcoming.first),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                                color: NeatieDesign.muted, fontSize: 12)),
                    ])),
                if (!phone)
                  IconButton(
                      tooltip: 'Go to queue',
                      onPressed: () => _go(ListeningRoomPane.list),
                      icon: const Icon(Icons.queue_music, size: 20))
              ])))
    ]));
  }

  String? _facet;
  int? _facetRevision;
  List<Map<String, dynamic>>? _facetQueue;
  Map<String, List<int>> _facets = const {};

  Widget _queue(double width) {
    if (_facetRevision != _player.queueRevision || !identical(_facetQueue, _player.queue)) {
      _facetQueue = _player.queue;
      _facetRevision = _player.queueRevision;
      _facets = queueFacets(_player.queue);
      if (!_facets.containsKey(_facet)) _facet = null;
    }
    final indices = _facets[_facet];
    final tracks = indices?.map((i) => _player.queue[i]).toList() ?? _player.queue;
    final duration =
        tracks.fold<int>(0, (total, t) => total + trackDurationSeconds(t));
    final search = SizedBox(
        width: width < 490 ? width : 163,
        height: 40,
        child: OutlinedButton.icon(
          style: OutlinedButton.styleFrom(
            side: const BorderSide(color: NeatieDesign.line),
            foregroundColor: NeatieDesign.muted,
            backgroundColor: Colors.white.withValues(alpha: .035),
          ),
          icon: const Icon(Icons.search, size: 17),
          label: const Text('Search songs', style: TextStyle(fontSize: 13)),
          onPressed: () => showModalBottomSheet<void>(
            context: context,
            isScrollControlled: true,
            useSafeArea: true,
            builder: (sheet) => FractionallySizedBox(
              heightFactor: .8,
              child: Padding(
                padding: EdgeInsets.fromLTRB(
                  16,
                  16,
                  16,
                  MediaQuery.viewInsetsOf(sheet).bottom,
                ),
                child: SingleChildScrollView(
                  child: CatalogTrackSearch(
                    api: _player.api,
                    autofocus: true,
                    label: 'Search songs',
                    isAdded: (track) => _player.queue.any(
                      (item) => extractTrackId(item) == extractTrackId(track),
                    ),
                    onAdd: (track) async => _player.addToQueue(track),
                    onPlay: (track) {
                      Navigator.pop(sheet);
                      return playQueueSearchResult(_player, track);
                    },
                  ),
                ),
              ),
            ),
          ),
        ));
    final modes = SingleChildScrollView(scrollDirection: Axis.horizontal, child: Row(spacing: 6, children: [
      if (_player.canChooseQueueMode)
        for (final mode in QueueMode.values)
          if (mode != QueueMode.artist ||
              _player.queueArtist != null ||
              _player.queueMode == mode)
            ChoiceChip(
              label: Text(
                  switch (mode) {
                    QueueMode.all => 'All',
                    QueueMode.familiar => 'Familiar',
                    QueueMode.artist => _player.queueArtist?.name ?? 'Artist'
                  },
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis),
              selected: indices == null && mode == _player.queueMode,
              showCheckmark: false,
              shape: const StadiumBorder(),
              materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
              selectedColor: NeatieDesign.ink,
              backgroundColor: const Color(0xff1c1d19),
              side: const BorderSide(color: NeatieDesign.line),
              labelStyle: TextStyle(
                  fontSize: 13,
                  fontWeight: FontWeight.w700,
                  color: indices == null && mode == _player.queueMode
                      ? NeatieDesign.background
                      : NeatieDesign.muted),
              onSelected: _player.preparingSelection
                  ? null
                  : (selected) {
                      if (selected) {
                        setState(() => _facet = null);
                        if (mode != _player.queueMode) unawaited(_player.selectQueueMode(mode));
                      }
                    },
            ),
      for (final name in _facets.keys)
        ChoiceChip(label: Text(name), selected: name == _facet,
          showCheckmark: false, shape: const StadiumBorder(),
          selectedColor: NeatieDesign.ink,
          labelStyle: TextStyle(fontSize: 13, color: name == _facet ? NeatieDesign.background : NeatieDesign.muted),
          onSelected: (value) => setState(() => _facet = value ? name : null))
    ]));
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('Play queue',
          style: NeatieDesign.display(width < 420 ? 24 : 33)
              .copyWith(color: NeatieDesign.ink)),
      const SizedBox(height: 8),
      Text(
          [
            '${tracks.length} ${tracks.length == 1 ? 'song' : 'songs'}',
            if (duration > 0) '${(duration / 60).round()} min'
          ].join(' · '),
          style: const TextStyle(color: NeatieDesign.muted, fontSize: 14)),
      const SizedBox(height: 17),
      if (width < 490) ...[search, const SizedBox(height: 10), modes] else
        Row(children: [Expanded(child: modes), search]),
      const SizedBox(height: 16),
      Expanded(
          child: QueueScreen(
        key: ValueKey(_facet),
        indices: indices,
        player: _player,
        active: widget.active && _pane == ListeningRoomPane.list,
        onLike: widget.onLike,
        onAddToPlaylist: widget.onAddToPlaylist,
        onDownload: widget.onDownload,
        onExcludeRecommendation: widget.onExcludeRecommendation,
        likesListenable: widget.likesListenable,
        isLiked: widget.isLiked,
      ))
    ]);
  }

  Widget _artistView(Map<String, dynamic> track) {
    final artist = _player.queueArtist;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'About ${artist?.name ?? _artist(track)}',
          style: NeatieDesign.display(26),
        ),
        const SizedBox(height: 20),
        if (artist != null)
          _PlayingArtistPreview(
            key: ValueKey((_player.api.userScopeId, artist.id)),
            catalog: widget.catalog ?? _localCatalog,
            player: _player,
            artist: artist,
            onOpen: widget.onOpenArtist,
          )
        else
          const Text('Artist profile unavailable for this recording.'),
      ],
    );
  }

  // Keep the turntable in its own layer. Its artwork never rebuilds just
  // because the user moved the right column. At the end both slide away.
  Widget _booth(
      {required Widget panels,
      required Widget deck,
      required double left,
      required double right,
      required double height,
      required double reserve}) {
    final record = Align(
      alignment: Alignment.topCenter,
      child: SizedBox(
        height: height,
        child: Padding(
          padding: EdgeInsets.only(bottom: math.min(reserve, height * .065)),
          child: Center(
              child: FittedBox(
            fit: BoxFit.scaleDown,
            child: SizedBox(width: left, child: deck),
          )),
        ),
      ),
    );
    return Stack(children: [
      Align(
          alignment: Alignment.centerRight,
          child: SizedBox(width: right, child: panels)),
      Positioned(
          top: 0,
          bottom: 0,
          left: 0,
          width: left,
          child: LayoutBuilder(
            builder: (_, box) {
              final limit = math.max(0.0, box.maxHeight - height);
              return AnimatedBuilder(
                animation: _roomScroll,
                child: record,
                builder: (_, child) {
                  final offset = _roomScroll.hasClients
                      ? _roomScroll.offset.clamp(0.0, limit)
                      : 0.0;
                  return Transform.translate(
                      offset: Offset(0, offset), child: child);
                },
              );
            },
          )),
    ]);
  }

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
        animation: Listenable.merge([_player, widget.likesListenable]),
        builder: (context, _) {
          final track = _player.current;
          if (track == null)
            return const Center(
                child: Text('Choose a song to start listening.'));
          final screen = MediaQuery.sizeOf(context);
          final phone = screen.width <= 740;
          return ColoredBox(
              color: const Color(0xff151614),
              child: Stack(children: [
                Positioned.fill(
                    child: Column(children: [
                  _header(phone, screen.width),
                  Expanded(child: LayoutBuilder(builder: (context, bounds) {
                    final h = bounds.maxHeight;
                    final w = math.min(1470.0, bounds.maxWidth * .91);
                    final narrow = screen.width <= 1000;
                    final right = phone ? w : w * (narrow ? .51 : .45);
                    final left = w * (narrow ? .45 : .49);
                    // The mobile deck scrolls away. The desktop deck stays
                    // alongside lyrics and queue until the artist section.
                    final deck = TickerMode(
                        enabled: widget.active &&
                            (phone
                                ? _pane == ListeningRoomPane.playing
                                : _pane != ListeningRoomPane.artist),
                        child: _deck(phone ? w : left, h, phone));
                    final reserve = widget.onExit == null
                        ? 0.0
                        : phone
                            ? 68.0
                            : 92.0;
                    final panelHeight = math.max(520.0, h);
                    Widget section(ListeningRoomPane pane, Widget body) =>
                        Container(
                            key: _anchors[pane],
                            alignment:
                                phone && pane == ListeningRoomPane.playing
                                    ? Alignment.topCenter
                                    : Alignment.center,
                            padding: EdgeInsets.only(
                                top: phone
                                    ? (pane == ListeningRoomPane.playing
                                        ? 14
                                        : 26)
                                    : 24,
                                bottom:
                                    phone && pane == ListeningRoomPane.playing
                                        ? 40
                                        : reserve +
                                            (pane == ListeningRoomPane.lyrics
                                                ? (phone ? 26 : 24)
                                                : 16)),
                            constraints: BoxConstraints(
                                minHeight: phone &&
                                        pane == ListeningRoomPane.playing
                                    ? 0
                                    : pane == ListeningRoomPane.artist || phone
                                        ? h
                                        : panelHeight),
                            child: RepaintBoundary(child: body));
                    final content = Column(children: [
                      section(
                          ListeningRoomPane.playing,
                          Column(mainAxisSize: MainAxisSize.min, children: [
                            if (phone) ...[deck, const SizedBox(height: 22)],
                            _playingInfo(track, w < 980,
                                desktop: !phone, mobile: phone),
                          ])),
                      section(
                          ListeningRoomPane.lyrics,
                          SizedBox(
                              height: math.max(330.0, h - reserve - 110),
                              child: LyricsPanel(
                                  player: _player,
                                  active: widget.active &&
                                      _pane == ListeningRoomPane.lyrics,
                                  onAskLine: _ask))),
                      section(
                          ListeningRoomPane.list,
                          SizedBox(
                              height: math.max(
                                  400.0, math.min(740.0, h - reserve - 52)),
                              child: _queue(right))),
                    ]);
                    return ScrollConfiguration(
                        behavior: ScrollConfiguration.of(context)
                            .copyWith(scrollbars: false),
                        child: CustomScrollView(
                            key: const PageStorageKey('now-playing-scroll'),
                            controller: _roomScroll,
                            slivers: [
                              SliverToBoxAdapter(
                                  child: Center(
                                      child: SizedBox(
                                          width: w,
                                          child: phone
                                              ? content
                                              : _booth(
                                                  panels: content,
                                                  deck: deck,
                                                  left: left,
                                                  right: right,
                                                  height: h,
                                                  reserve: reserve)))),
                              SliverToBoxAdapter(
                                  child: section(
                                      ListeningRoomPane.artist,
                                      SizedBox(
                                          width: math.min(w, 1100),
                                          child: _artistView(track)))),
                            ]));
                  })),
                ])),
                if (widget.onExit != null)
                  Positioned(
                      left: 0,
                      right: 0,
                      bottom: 0,
                      child: IgnorePointer(
                          ignoring: _pane == ListeningRoomPane.playing,
                          child: AnimatedSlide(
                              offset: _pane == ListeningRoomPane.playing
                                  ? const Offset(0, 1.2)
                                  : Offset.zero,
                              duration: MediaQuery.disableAnimationsOf(context)
                                  ? Duration.zero
                                  : const Duration(milliseconds: 360),
                              curve: Curves.easeOutCubic,
                              child: ExcludeFocus(
                                  excluding: _pane == ListeningRoomPane.playing,
                                  child: TickerMode(
                                      enabled:
                                          _pane != ListeningRoomPane.playing,
                                      child: _dock(phone, track)))))),
              ]));
        },
      );
}

class _Sleeve extends StatefulWidget {
  const _Sleeve(
      {super.key,
      required this.index,
      required this.side,
      required this.title,
      required this.urls,
      required this.onTap});
  final int index;
  final double side;
  final String title;
  final List<String> urls;
  final VoidCallback onTap;
  @override
  State<_Sleeve> createState() => _SleeveState();
}

class _SleeveState extends State<_Sleeve> {
  bool hovered = false;
  @override
  Widget build(BuildContext context) {
    final duration = MediaQuery.disableAnimationsOf(context)
        ? Duration.zero
        : const Duration(milliseconds: 240);
    return Tooltip(
        message: 'Play ${widget.title}',
        child: InkWell(
            onTap: widget.onTap,
            onHover: (v) => setState(() => hovered = v),
            child: AnimatedSlide(
                offset: hovered ? const Offset(0, -.22) : Offset.zero,
                duration: duration,
                curve: Curves.easeOutCubic,
                child: AnimatedRotation(
                    turns: hovered ? 0 : (widget.index * 5 - 8) / 360,
                    duration: duration,
                    child: Container(
                      decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(5),
                          boxShadow: const [
                            BoxShadow(blurRadius: 8, color: Colors.black87)
                          ]),
                      clipBehavior: Clip.antiAlias,
                      child: ArtworkImage(
                          width: widget.side,
                          height: widget.side,
                          urls: widget.urls),
                    )))));
  }
}

class _PlayingArtistPreview extends StatefulWidget {
  const _PlayingArtistPreview({
    super.key,
    required this.catalog,
    required this.player,
    required this.artist,
    this.onOpen,
  });
  final CatalogApi catalog;
  final WebPlayer player;
  final QueueArtist artist;
  final ValueChanged<Map<String, dynamic>>? onOpen;

  @override
  State<_PlayingArtistPreview> createState() => _PlayingArtistPreviewState();
}

class _PlayingArtistPreviewState extends State<_PlayingArtistPreview> {
  late final _overview = _load();

  Future<({Map<String, dynamic> detail, List<Map<String, dynamic>> tracks})>
      _load() async {
    final detail = await widget.catalog.artist(widget.artist.id);
    var tracks = MusicApi.tracks(detail['top_songs']);
    if (tracks.isEmpty && mounted && detail['name'] != 'Unknown Artist') {
      try {
        tracks = MusicApi.tracks(
          await widget.catalog.artistWorks(widget.artist.id, 'songs'),
        );
      } catch (_) {
        // The artist biography and releases can still be shown.
      }
    }
    return (detail: detail, tracks: tracks);
  }

  Widget _sectionTitle(String title) => Padding(
        padding: const EdgeInsets.only(top: 19, bottom: 8),
        child: Text(
          title,
          style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
        ),
      );

  @override
  Widget build(BuildContext context) => FutureBuilder(
        future: _overview,
        builder: (context, snapshot) {
          final detail = snapshot.data?.detail ?? const <String, dynamic>{};
          final tracks =
              snapshot.data?.tracks ?? const <Map<String, dynamic>>[];
          final artist = {
            ...detail,
            'id': widget.artist.id,
            'name': widget.artist.name,
          };
          final fullBio = '${detail['full_description'] ?? ''}'.trim();
          final bio = fullBio.isNotEmpty
              ? fullBio
              : '${detail['description'] ?? ''}'.trim();
          final albums = (detail['albums'] as List? ?? const [])
              .whereType<Map>()
              .take(6)
              .map(Map<String, dynamic>.from);
          final motion = MediaQuery.disableAnimationsOf(context)
              ? Duration.zero
              : const Duration(milliseconds: 230);
          return Material(
            color: NeatieDesign.surface,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(12),
              side: const BorderSide(color: NeatieDesign.line),
            ),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      ClipOval(
                        child: ArtworkImage(
                          urls: widget.player.api.artworkUrls(artist, 'artist'),
                          width: 66,
                          height: 66,
                        ),
                      ),
                      const SizedBox(width: 13),
                      Expanded(
                        child: Text(
                          widget.artist.name,
                          style: NeatieDesign.display(26),
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      if (widget.onOpen != null)
                        IconButton(
                          tooltip: 'Open artist profile',
                          onPressed: () => widget.onOpen!(artist),
                          icon: const Icon(Icons.arrow_outward_rounded),
                        ),
                    ],
                  ),
                  AnimatedSwitcher(
                    duration: motion,
                    layoutBuilder: (current, previous) => Stack(
                      alignment: Alignment.topLeft,
                      children: [...previous, if (current != null) current],
                    ),
                    child: snapshot.connectionState == ConnectionState.waiting
                        ? const Padding(
                            key: ValueKey('loading-artist'),
                            padding: EdgeInsets.only(top: 16),
                            child: NeatieLoading(
                                label: 'Loading artist', size: 18),
                          )
                        : Column(
                            key: const ValueKey('artist-overview'),
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              if (bio.isNotEmpty)
                                Padding(
                                  padding: const EdgeInsets.only(top: 13),
                                  child: Text(
                                    bio,
                                    maxLines: 5,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(
                                      color: NeatieDesign.muted,
                                      height: 1.55,
                                    ),
                                  ),
                                ),
                              if (tracks.isNotEmpty) _sectionTitle('Top songs'),
                              for (final song in tracks.take(4))
                                ListTile(
                                  contentPadding: EdgeInsets.zero,
                                  visualDensity: VisualDensity.compact,
                                  leading: ClipRRect(
                                    borderRadius: NeatieDesign.thumbnailFrame,
                                    child: ArtworkImage(
                                      urls: widget.player.api.artworkUrls(
                                        song,
                                        'track',
                                      ),
                                      width: 36,
                                      height: 36,
                                    ),
                                  ),
                                  title: Text(
                                    '${song['title'] ?? ''}',
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                  trailing: const NeatiePlayGlyph(size: 18),
                                  onTap: () => unawaited(
                                    widget.player.startArtistQueue(
                                      song,
                                      tracks,
                                      widget.artist.name,
                                      artistContext: widget.artist,
                                      loadSongs: () =>
                                          widget.catalog.artistWorks(
                                        widget.artist.id,
                                        'songs',
                                      ),
                                    ),
                                  ),
                                ),
                              if (albums.isNotEmpty) _sectionTitle('Albums'),
                              if (albums.isNotEmpty)
                                Wrap(
                                  spacing: 14,
                                  runSpacing: 12,
                                  children: [
                                    for (final album in albums)
                                      SizedBox(
                                        width: 104,
                                        child: Column(
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                            ClipRRect(
                                              borderRadius:
                                                  NeatieDesign.thumbnailFrame,
                                              child: ArtworkImage(
                                                urls: widget.player.api
                                                    .artworkUrls(
                                                  album,
                                                  'album',
                                                ),
                                                width: 104,
                                                height: 104,
                                              ),
                                            ),
                                            const SizedBox(height: 6),
                                            Text(
                                              '${album['title'] ?? album['name'] ?? ''}',
                                              maxLines: 2,
                                              overflow: TextOverflow.ellipsis,
                                              style:
                                                  const TextStyle(fontSize: 12),
                                            ),
                                          ],
                                        ),
                                      ),
                                  ],
                                ),
                              if (snapshot.hasError)
                                const Padding(
                                  padding: EdgeInsets.only(top: 12),
                                  child: Text(
                                      'The artist overview couldn’t load.'),
                                ),
                            ],
                          ),
                  ),
                ],
              ),
            ),
          );
        },
      );
}

/// Key motion to the recording, not transient buffering or metadata updates.
class _TrackChange extends StatelessWidget {
  const _TrackChange({required this.trackId, required this.child});
  final String? trackId;
  final Widget child;

  static Widget _transition(Widget child, Animation<double> animation) =>
      FadeTransition(
        opacity: animation,
        child: SlideTransition(
          position:
              Tween<Offset>(begin: const Offset(.06, .025), end: Offset.zero)
                  .animate(animation),
          child: child,
        ),
      );

  static Widget _layout(Widget? current, List<Widget> previous) => Stack(
        alignment: Alignment.center,
        clipBehavior: Clip.none,
        children: [
          for (final outgoing in previous)
            Positioned.fill(
              child: IgnorePointer(
                child: ExcludeSemantics(child: ExcludeFocus(child: outgoing)),
              ),
            ),
          if (current != null) current,
        ],
      );

  @override
  Widget build(BuildContext context) {
    final animate = TickerMode.valuesOf(context).enabled &&
        !MediaQuery.disableAnimationsOf(context);
    return AnimatedSwitcher(
      duration: animate ? const Duration(milliseconds: 320) : Duration.zero,
      reverseDuration:
          animate ? const Duration(milliseconds: 180) : Duration.zero,
      switchInCurve: Curves.easeOutCubic,
      switchOutCurve: Curves.easeInCubic,
      transitionBuilder: _transition,
      layoutBuilder: _layout,
      child: KeyedSubtree(key: ValueKey(trackId), child: child),
    );
  }
}

class _Turntable extends StatelessWidget {
  const _Turntable({required this.player, required this.width});
  final WebPlayer player;
  final double width;
  @override
  Widget build(BuildContext context) {
    final w = width;
    final moving = player.playing;
    return SizedBox(
      width: w,
      height: w * .76,
      child: TweenAnimationBuilder<double>(
        tween: Tween(end: moving ? 1 : 0),
        duration: MediaQuery.disableAnimationsOf(context)
            ? Duration.zero
            : const Duration(milliseconds: 850),
        curve: Curves.easeInOutCubic,
        child: GestureDetector(
          onTap: () =>
              player.canPause ? player.pause() : unawaited(player.play()),
          child: _TrackChange(
              trackId: extractTrackId(player.current),
              child: Container(
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(11),
                  boxShadow: const [
                    BoxShadow(
                      color: Colors.black54,
                      blurRadius: 34,
                      offset: Offset(0, 14),
                    ),
                  ],
                ),
                clipBehavior: Clip.antiAlias,
                child: ArtworkImage(
                  urls: player.api.artworkUrls(player.current!, 'track'),
                  width: w * .76,
                  height: w * .76,
                ),
              )),
        ),
        builder: (context, t, cover) => Stack(
          clipBehavior: Clip.none,
          children: [
            Positioned(
              top: w * .025,
              right: w * (.03 - .01 * t),
              child: _Record(
                player: player,
                diameter: w * .71,
                playing: moving,
              ),
            ),
            Align(
              alignment: Alignment.centerLeft,
              child: Transform.rotate(
                angle: -.075 - .01 * t,
                alignment: Alignment.centerLeft,
                child: Transform.scale(
                  scale: .69 - .02 * t,
                  alignment: Alignment.centerLeft,
                  child: Transform.translate(
                      offset: Offset(-w * .054, 0), child: cover),
                ),
              ),
            ),
            Positioned(
              right: 0,
              top: w * .04,
              width: w * .08,
              height: w * .44,
              child: CustomPaint(painter: _Arm(t)),
            ),
          ],
        ),
      ),
    );
  }
}

class _Arm extends CustomPainter {
  const _Arm(this.t);
  final double t;
  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width;
    final hub = Offset(w / 2, w / 2);
    final paint = Paint();
    canvas.drawCircle(hub, w * .48, paint..color = const Color(0xff63645d));
    canvas.drawCircle(hub, w * .32, paint..color = const Color(0xff191b18));
    canvas.translate(hub.dx, hub.dy);
    canvas.rotate(.035 + .46 * t);
    final end = Offset(0, size.height * .76);
    canvas.drawLine(
      Offset.zero,
      end,
      paint
        ..strokeWidth = w * .16
        ..color = Colors.black54,
    );
    canvas.drawLine(
      Offset.zero,
      end,
      paint
        ..strokeWidth = w * .095
        ..color = const Color(0xffd4d3c6),
    );
    canvas.drawRect(
      Rect.fromCenter(center: end, width: w * .34, height: w * .74),
      paint..color = const Color(0xff24251f),
    );
    canvas.drawRect(
      Rect.fromLTWH(-w * .17, end.dy + w * .32, w * .34, w * .09),
      paint..color = NeatieDesign.accent,
    );
  }

  @override
  bool shouldRepaint(_Arm old) => old.t != t;
}

class _Record extends StatefulWidget {
  const _Record({
    required this.player,
    required this.diameter,
    required this.playing,
  });
  final WebPlayer player;
  final double diameter;
  final bool playing;
  @override
  State<_Record> createState() => _RecordState();
}

class _RecordState extends State<_Record>
    with SingleTickerProviderStateMixin, WidgetsBindingObserver {
  late final _rotation = AnimationController(
    vsync: this,
    duration: const Duration(seconds: 14),
  );
  bool _visible = true;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  void _sync() {
    if (widget.playing &&
        _visible &&
        !MediaQuery.disableAnimationsOf(context) &&
        TickerMode.valuesOf(context).enabled) {
      if (!_rotation.isAnimating) _rotation.repeat();
    } else {
      _rotation.stop();
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  @override
  void didUpdateWidget(covariant _Record old) {
    super.didUpdateWidget(old);
    _sync();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _visible = state == AppLifecycleState.resumed;
    _sync();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _rotation.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final labelSize = widget.diameter * .34;
    // The grooves are concentric, and reflected light is stationary.
    // Animate just the label instead of compositing the entire platter.
    return ExcludeSemantics(
      child: SizedBox.square(
        dimension: widget.diameter,
        child: Stack(alignment: Alignment.center, children: [
          const Positioned.fill(
            child:
                RepaintBoundary(child: CustomPaint(painter: _RecordPainter())),
          ),
          RepaintBoundary(
            child: RotationTransition(
              turns: _rotation,
              child: ClipOval(
                child: _TrackChange(
                  trackId: extractTrackId(widget.player.current),
                  child: ArtworkImage(
                    urls: widget.player.api
                        .artworkUrls(widget.player.current!, 'track'),
                    width: labelSize,
                    height: labelSize,
                  ),
                ),
              ),
            ),
          ),
          const SizedBox.square(
            dimension: 9,
            child: DecoratedBox(
              decoration: BoxDecoration(
                  color: Color(0xff151714), shape: BoxShape.circle),
            ),
          ),
        ]),
      ),
    );
  }
}

class _RecordPainter extends CustomPainter {
  const _RecordPainter();
  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero), r = size.width / 2;
    final rect = Offset.zero & size;
    canvas.drawCircle(
      center,
      r,
      Paint()
        ..shader = const SweepGradient(
          colors: [
            Color(0xff101110),
            Color(0xff393935),
            Color(0xff101211),
            Color(0xff393935),
            Color(0xff101110),
          ],
          stops: [0, .08, .19, .57, .70],
        ).createShader(rect),
    );
    final groove = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = .55
      ..color = const Color(0x406b6966);
    for (double radius = r * .3; radius < r * .96; radius += 2.7)
      canvas.drawCircle(center, radius, groove);
    canvas.drawArc(
      rect.deflate(5),
      -.8,
      1.2,
      false,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2
        ..color = const Color(0x228a938b),
    );
    canvas.drawCircle(
      center,
      r * .27,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1
        ..color = const Color(0x22979d83),
    );
  }

  @override
  bool shouldRepaint(covariant _RecordPainter oldDelegate) => false;
}
