import 'dart:async';
import 'dart:math' as math;
import 'dart:ui' as ui;
import '../logic/track_metadata.dart';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'vinyl_surface_stub.dart'
    if (dart.library.js_interop) 'vinyl_surface_web.dart' as native;
import 'artwork_image.dart';
import 'catalog_api.dart';
import 'design_system.dart';
import 'queue_screen.dart';
import 'collection_search.dart';
import 'lyrics_panel.dart';
import 'song_discussion.dart';
import 'web_player.dart';
import 'playback_port.dart';
import 'music_api.dart';

/// A drag previews locally; only its final position reaches the audio element.
/// Both player surfaces share this contract, including track-change fencing.
class PlaybackSeekSlider extends StatefulWidget {
  const PlaybackSeekSlider(
      {super.key, required this.player, this.semanticFormatterCallback});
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

enum ListeningRoomPane { sleeves, list, find, lyrics, story }

typedef OpenListeningRoom = void Function({ListeningRoomPane? pane});

String playbackTime(double seconds) =>
    '${seconds.toInt() ~/ 60}:${(seconds.toInt() % 60).toString().padLeft(2, '0')}';

class PlaybackProgressBar extends StatelessWidget {
  const PlaybackProgressBar(
      {super.key, required this.player, this.compact = false});
  final WebPlayer player;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final labelStyle =
        TextStyle(fontSize: compact ? 10 : 11, color: NeatieDesign.muted);
    return AnimatedBuilder(
      animation: player.progress,
      builder: (context, _) => Row(children: [
        SizedBox(
            width: 38,
            child: Text(playbackTime(player.position), style: labelStyle)),
        Expanded(
          child: SizedBox(
            height: compact ? 20 : 28,
            child: SliderTheme(
              data: SliderTheme.of(context).copyWith(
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
          ),
        ),
        SizedBox(
            width: 38,
            child: Text(playbackTime(player.duration),
                textAlign: TextAlign.end, style: labelStyle)),
      ]),
    );
  }
}

class PlaybackTransport extends StatelessWidget {
  const PlaybackTransport(
      {super.key,
      required this.player,
      this.compact = false,
      this.phoneDock = false});
  final WebPlayer player;
  final bool compact, phoneDock;

  void _jump(double amount) =>
      player.seek((player.position + amount).clamp(0, player.duration));

  Widget _step(String label, IconData icon, VoidCallback? action) => IconButton(
        tooltip: label,
        icon: Icon(icon, size: phoneDock ? 20 : 17),
        onPressed: action,
        padding: EdgeInsets.zero,
        constraints: BoxConstraints.tightFor(
            width: phoneDock ? 40 : 36, height: phoneDock ? 44 : 36),
      );

  @override
  Widget build(BuildContext context) {
    final size = phoneDock
        ? 44.0
        : compact
            ? 34.0
            : 48.0;
    return Row(mainAxisSize: MainAxisSize.min, children: [
      if (!phoneDock)
        _step('Back 10 seconds', Icons.replay_10_rounded,
            player.duration > 0 ? () => _jump(-10) : null),
      _step('Previous', Icons.skip_previous_rounded,
          player.index > 0 ? () => unawaited(player.previous()) : null),
      NeatiePlayButton(
        label: player.canPause ? 'Pause' : 'Play',
        onPressed: () =>
            player.canPause ? player.pause() : unawaited(player.play()),
        size: size,
        iconSize: compact ? 19 : 24,
        playing: player.playing,
        loading: player.busy,
      ),
      _step(
          'Next',
          Icons.skip_next_rounded,
          player.index + 1 < player.queue.length
              ? () => unawaited(player.next())
              : null),
      if (!phoneDock)
        _step('Forward 10 seconds', Icons.forward_10_rounded,
            player.duration > 0 ? () => _jump(10) : null),
    ]);
  }
}

class QueuePageButton extends StatelessWidget {
  const QueuePageButton(
      {super.key,
      required this.onPressed,
      this.iconOnly = false,
      this.bare = false,
      this.selected = false});
  final VoidCallback onPressed;
  final bool iconOnly, bare, selected;

  @override
  Widget build(BuildContext context) {
    const icon = Icon(Icons.format_list_numbered_rounded, size: 18);
    if (bare) {
      return IconButton(
          tooltip: 'Open queue',
          onPressed: onPressed,
          constraints: const BoxConstraints.tightFor(width: 40, height: 44),
          padding: EdgeInsets.zero,
          icon: icon);
    }
    final style = OutlinedButton.styleFrom(
      foregroundColor: selected ? NeatieDesign.accent : NeatieDesign.ink,
      backgroundColor: selected
          ? NeatieDesign.accent.withValues(alpha: .12)
          : NeatieDesign.raised,
      side: const BorderSide(color: NeatieDesign.line),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(7)),
      minimumSize: Size(iconOnly ? 34 : 76, 34),
      padding: EdgeInsets.symmetric(horizontal: iconOnly ? 7 : 10),
      visualDensity: VisualDensity.standard,
      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
      textStyle: const TextStyle(
          fontFamily: 'NeatieSans', fontSize: 12, fontWeight: FontWeight.w600),
    );
    return Tooltip(
        message: 'Open queue',
        child: OutlinedButton(
          onPressed: onPressed,
          style: style,
          child: iconOnly
              ? const Icon(Icons.format_list_numbered_rounded,
                  size: 18, semanticLabel: 'Open queue')
              : const Row(mainAxisSize: MainAxisSize.min, children: [
                  icon,
                  SizedBox(width: 7),
                  Text('Queue'),
                ]),
        ));
  }
}

/// The Listening Room occupies the same content area as the browse screens.
class ListeningRoom extends StatefulWidget {
  const ListeningRoom({
    super.key,
    required this.player,
    required this.destination,
    required this.onPaneChanged,
    required this.onLike,
    required this.isLiked,
    this.active = true,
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
  final CatalogApi? catalog;
  final ({ListeningRoomPane? pane, int revision}) destination;
  final ValueChanged<ListeningRoomPane> onPaneChanged;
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

class _ListeningRoomState extends State<ListeningRoom>
    with SingleTickerProviderStateMixin {
  ListeningRoomPane _returnFromStory = ListeningRoomPane.sleeves;
  ({String trackId, String text})? _lyricAnchor;
  final _visitedPanes = <ListeningRoomPane>{};
  final _vinylKey = GlobalKey();
  final _lyricsPaneKey = GlobalKey();
  final _roomScroll = ScrollController();
  late ListeningRoomPane _pane;
  int _listEntry = 0;
  late final _localCatalog = CatalogApi(widget.player.api);
  late final AnimationController _paneMotion;

  WebPlayer get _player => widget.player;

  String _title(Map<String, dynamic> track) => '${track['title'] ?? ''}';
  String _artist(Map<String, dynamic> track) =>
      '${track['artist'] ?? track['channel'] ?? ''}';

  @override
  void initState() {
    super.initState();
    _pane = widget.destination.pane ?? ListeningRoomPane.sleeves;
    _paneMotion = AnimationController(
      vsync: this, duration: const Duration(milliseconds: 210), value: 1,
    );
    if (widget.destination.pane != null) _scrollToDestination();
    _player.addListener(_resolvePlayingArtist);
    _resolvePlayingArtist();
  }

  @override
  void didUpdateWidget(covariant ListeningRoom oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.player != widget.player) {
      oldWidget.player.removeListener(_resolvePlayingArtist);
      _player.addListener(_resolvePlayingArtist);
    }
    _resolvePlayingArtist();
    if (widget.destination != oldWidget.destination) {
      if (widget.destination.pane case final pane?) _selectPane(pane);
      _scrollToDestination();
    }
  }

  @override
  void dispose() {
    _player.removeListener(_resolvePlayingArtist);
    _paneMotion.dispose();
    _roomScroll.dispose();
    super.dispose();
  }

  void _resolvePlayingArtist() {
    if (!widget.active) return;
    unawaited(_player.resolveCurrentArtist(widget.catalog ?? _localCatalog));
    _warmQueueModes();
  }

  void _warmQueueModes() {
    if (widget.active &&
        (_pane == ListeningRoomPane.sleeves || _pane == ListeningRoomPane.list)) {
      unawaited(_player.warmQueueModes());
    }
  }

  void _selectPane(ListeningRoomPane pane, {bool focusList = true}) {
    if (focusList && pane == ListeningRoomPane.list) _listEntry++;
    if (pane == _pane) return;
    if (pane == ListeningRoomPane.story) _returnFromStory = _pane;
    _pane = pane;
    _warmQueueModes();
    if (MediaQuery.disableAnimationsOf(context)) {
      _paneMotion.value = 1;
    } else {
      _paneMotion.forward(from: 0);
    }
  }

  void _scrollToDestination() {
    final requested = widget.destination;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || requested != widget.destination) return;
      if (requested.pane == ListeningRoomPane.lyrics) {
        _revealLyrics();
      } else if (requested.pane != null) {
        _revealVinyl();
      } else if (_roomScroll.hasClients) {
        _roomScroll.jumpTo(0);
      }
    });
  }

  void _revealVinyl() {
    final target = _vinylKey.currentContext;
    if (target == null) return;
    unawaited(Scrollable.ensureVisible(target,
      duration: MediaQuery.disableAnimationsOf(context)
          ? Duration.zero : const Duration(milliseconds: 330),
      curve: Curves.easeOutCubic));
  }

  void _revealLyrics() {
    if (!widget.active || _pane != ListeningRoomPane.lyrics) return;
    final panel = _lyricsPaneKey.currentContext?.findRenderObject();
    if (panel == null || !panel.attached || !_roomScroll.hasClients) return;
    unawaited(_roomScroll.position.ensureVisible(panel,
      alignment: .5,
      duration: MediaQuery.disableAnimationsOf(context)
          ? Duration.zero : const Duration(milliseconds: 330),
      curve: Curves.easeOutCubic));
  }

  void _openPane(ListeningRoomPane pane, {bool reveal = false, bool focusList = true}) {
    setState(() => _selectPane(pane, focusList: focusList));
    widget.onPaneChanged(pane);
    if (pane == ListeningRoomPane.lyrics) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _revealLyrics();
      });
    } else if (reveal) {
      _revealVinyl();
    }
  }

  Widget _artistCredit(Map<String, dynamic> track) {
    final credit = _player.queueArtist;
    final artist = credit?.name ?? _artist(track);
    final label = Text(artist,
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
        style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16));
    if (credit == null || widget.onOpenArtist == null || artist.isEmpty)
      return label;
    return TextButton.icon(
      style: TextButton.styleFrom(
        padding: EdgeInsets.zero,
        alignment: Alignment.centerLeft,
        foregroundColor: NeatieDesign.ink,
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
      ),
      iconAlignment: IconAlignment.end,
      icon: const Icon(Icons.arrow_outward, size: 13),
      onPressed: () => widget.onOpenArtist!({'id': credit.id, 'name': artist}),
      label: label,
    );
  }

  Widget _record(Map<String, dynamic> track, double width) {
    final diameter = math.min(width, 430.0);
    final cover = diameter * .77;
    return SizedBox(
      width: diameter,
      height: cover,
      child: Stack(children: [
        Align(
            alignment: Alignment.centerRight,
            child: VinylRecord(
                player: _player, diameter: cover, playing: _player.playing)),
        DecoratedBox(
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(8),
            boxShadow: const [
              BoxShadow(
                  color: Color(0x99000000),
                  blurRadius: 26,
                  offset: Offset(0, 12))
            ],
          ),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(8),
            child: ArtworkImage(
                width: cover,
                height: cover,
                urls: _player.api.artworkUrls(track, 'track')),
          ),
        ),
      ]),
    );
  }

  Widget _playingInfo(Map<String, dynamic> track, bool narrow) {
    final album = '${track['album'] ?? track['album_title'] ?? ''}'.trim();
    final source = _player.title.trim();
    final context = [
      album,
      if (source != album && source != _title(track)) source
    ].where((value) => value.isNotEmpty).join(' · ');
    final pending = _player.pendingSelection;
    final message = _player.selectionError ??
        _player.error ??
        (pending == null
            ? null
            : 'Preparing ${pending['title'] ?? 'next song'}');
    final liked = widget.isLiked(track);
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('NOW PLAYING',
            style: TextStyle(
                color: NeatieDesign.accent,
                fontSize: 11,
                fontWeight: FontWeight.w700,
                letterSpacing: 1.55)),
        const SizedBox(height: 8),
        Text(_title(track),
            maxLines: 3,
            overflow: TextOverflow.ellipsis,
            style: NeatieDesign.display(narrow ? 38 : 54)),
        _artistCredit(track),
        if (context.isNotEmpty)
          Text(context,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 12, color: NeatieDesign.muted)),
        if (message != null)
          Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Text(message,
                  style: const TextStyle(
                      fontSize: 12, color: Colors.orangeAccent))),
        const SizedBox(height: 15),
        PlaybackProgressBar(player: _player),
        const SizedBox(height: 5),
        Center(child: PlaybackTransport(player: _player)),
        const SizedBox(height: 4),
        Align(
          alignment: Alignment.centerRight,
          child: Wrap(children: [
            IconButton(
              tooltip: _player.audio.repeatOne ? 'Turn off repeat' : 'Repeat this song',
              isSelected: _player.audio.repeatOne,
              color: _player.audio.repeatOne ? NeatieDesign.accent : NeatieDesign.muted,
              onPressed: () => setState(_player.toggleRepeatOne),
              icon: const Icon(Icons.repeat_one, size: 18),
            ),
            IconButton(
              tooltip: 'Open lyrics',
              onPressed: () => _openPane(ListeningRoomPane.lyrics, reveal: true),
              icon: const Icon(Icons.lyrics_outlined, size: 18),
            ),
            if (widget.onAddToPlaylist != null)
              IconButton(
                  tooltip: 'Add current song to playlist',
                  onPressed: () => unawaited(widget.onAddToPlaylist!(track)),
                  icon: const Icon(Icons.playlist_add_rounded, size: 18)),
            IconButton(
                tooltip: liked ? 'Remove from likes' : 'Like current song',
                color: liked ? NeatieDesign.accent : NeatieDesign.muted,
                onPressed: () => unawaited(widget.onLike(track)),
                icon: Icon(liked ? Icons.favorite : Icons.favorite_border,
                    size: 18)),
          ]),
        ),
      ],
    );
  }

  Widget _nowPlayingHero(Map<String, dynamic> track) =>
      LayoutBuilder(builder: (context, bounds) {
        final narrow = bounds.maxWidth < 520;
        final inset = narrow ? 18.0 : 26.0;
        final recordWidth = narrow
            ? math.min(300.0, bounds.maxWidth - 2 * inset)
            : (bounds.maxWidth - 2 * inset - 26) * .53;
        final art = _record(track, recordWidth);
        final info = _playingInfo(track, narrow);
        final nextIndex = _player.index + 1;
        final next =
            nextIndex < _player.queue.length ? _player.queue[nextIndex] : null;
        return Column(children: [
          Container(
            clipBehavior: Clip.antiAlias,
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: NeatieDesign.line),
            ),
            child: Stack(children: [
              Positioned.fill(
                  child: DecoratedBox(
                decoration: const BoxDecoration(color: Color(0xff1d211d)),
                child: IgnorePointer(
                    child: Opacity(
                        opacity: .34,
                        child: ImageFiltered(
                          imageFilter:
                              ui.ImageFilter.blur(sigmaX: 25, sigmaY: 25),
                          child: ArtworkImage(
                              urls: _player.api.artworkUrls(track, 'track'),
                              width: bounds.maxWidth,
                              height: 420),
                        ))),
              )),
              Positioned.fill(
                  child: const DecoratedBox(
                      decoration: BoxDecoration(
                gradient: LinearGradient(
                    colors: [Color(0x20181a17), Color(0xff181a17)],
                    stops: [.15, 1]),
              ))),
              Padding(
                padding: EdgeInsets.all(inset),
                child: ConstrainedBox(
                  constraints: BoxConstraints(minHeight: narrow ? 0 : 346),
                  child: narrow
                      ? Column(
                          children: [art, const SizedBox(height: 22), info])
                      : Row(children: [
                          art,
                          const SizedBox(width: 26),
                          Expanded(child: info)
                        ]),
                ),
              ),
            ]),
          ),
          const SizedBox(height: 12),
          Row(children: [
            const Text('UP NEXT', style: NeatieDesign.eyebrow),
            const SizedBox(width: 10),
            Expanded(
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                  Text(next == null ? 'End of queue' : _title(next),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                          fontSize: 13, fontWeight: FontWeight.w700)),
                  if (next != null)
                    Text(_artist(next),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                            fontSize: 12, color: NeatieDesign.muted)),
                ])),
            IconButton(
                tooltip: 'Open Vinyl',
                onPressed: () => _openPane(ListeningRoomPane.sleeves, reveal: true),
                icon: const Icon(Icons.album_outlined, size: 18)),
            QueuePageButton(onPressed: () => _openPane(ListeningRoomPane.list, reveal: true)),
          ]),
        ]);
      });

  Widget _sectionPreview(String label, Map<String, dynamic> artwork) =>
      Builder(builder: (context) {
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 18),
          child: Material(
            clipBehavior: Clip.antiAlias,
            color: NeatieDesign.surface,
            shape: RoundedRectangleBorder(
              side: const BorderSide(color: NeatieDesign.line),
              borderRadius: BorderRadius.circular(12),
            ),
            child: InkWell(
              onTap: () => unawaited(Scrollable.ensureVisible(
                context,
                alignment: 0,
                duration: MediaQuery.disableAnimationsOf(context)
                    ? Duration.zero
                    : const Duration(milliseconds: 420),
                curve: Curves.easeInOutCubic,
              )),
              child: SizedBox(
                height: 64,
                child: Stack(alignment: Alignment.centerRight, children: [
                  Positioned(
                    right: 2,
                    top: -26,
                    width: 184,
                    height: 122,
                    child: IgnorePointer(
                      child: Opacity(
                        opacity: .34,
                        child: ImageFiltered(
                          imageFilter:
                              ui.ImageFilter.blur(sigmaX: 16, sigmaY: 16),
                          child: ArtworkImage(
                            urls: _player.api.artworkUrls(artwork, 'track'),
                            width: 184,
                            height: 122,
                          ),
                        ),
                      ),
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 16),
                    child: Row(children: [
                      Expanded(
                          child: Text(label,
                              style: NeatieDesign.display(22),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis)),
                      const Icon(Icons.keyboard_arrow_down_rounded, size: 23),
                    ]),
                  ),
                ]),
              ),
            ),
          ),
        );
      });

  Widget _nowPlaying(Map<String, dynamic> track, double height) {
    final artist = _player.queueArtist;
    final nextIndex = _player.index + 1;
    final upcoming =
        nextIndex < _player.queue.length ? _player.queue[nextIndex] : null;
    return CustomScrollView(
      key: const PageStorageKey('now-playing-scroll'),
      controller: _roomScroll,
      cacheExtent: 180,
      slivers: [
        SliverToBoxAdapter(child: _nowPlayingHero(track)),
        SliverToBoxAdapter(child: Column(
          key: _vinylKey,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _sectionPreview('Vinyl', upcoming ?? track),
            _toolsBar(),
            const Divider(height: 16),
            _vinylTools((height * .83).clamp(390.0, 650.0)),
          ],
        )),
        SliverList(
          delegate: SliverChildListDelegate([
            if (artist != null) ...[
              _sectionPreview('About ${artist.name}', track),
              _PlayingArtistPreview(
                key: ValueKey((_player.api.userScopeId, artist.id)),
                catalog: widget.catalog ?? _localCatalog,
                player: _player,
                artist: artist,
                onOpen: widget.onOpenArtist,
              ),
            ],
            const SizedBox(height: 32),
          ]),
        ),
      ],
    );
  }

  Widget _toolsBar() => Wrap(spacing: 4, runSpacing: 4, children: [
        for (final (pane, label, icon) in const [
          (ListeningRoomPane.sleeves, 'Sleeves', Icons.album_outlined),
          (ListeningRoomPane.list, 'List', Icons.format_list_numbered_rounded),
          (ListeningRoomPane.find, 'Find', Icons.search),
          (ListeningRoomPane.lyrics, 'Lyrics', Icons.lyrics_outlined),
          (
            ListeningRoomPane.story,
            'Behind the lyrics',
            Icons.chat_bubble_outline_rounded
          ),
        ])
          Semantics(
            selected: _pane == pane,
            child: TextButton.icon(
              onPressed: () {
                if (pane == ListeningRoomPane.story &&
                    _pane != ListeningRoomPane.story) {
                  _lyricAnchor = null;
                }
                _openPane(pane);
              },
              style: TextButton.styleFrom(
                foregroundColor: _pane == pane
                    ? NeatieDesign.accent
                    : NeatieDesign.muted,
                backgroundColor: _pane == pane
                    ? NeatieDesign.accent.withValues(alpha: .12)
                    : Colors.transparent,
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(7)),
                minimumSize: const Size(0, 38),
                padding: const EdgeInsets.symmetric(horizontal: 10),
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                textStyle:
                    const TextStyle(fontFamily: 'NeatieSans', fontSize: 13),
              ),
              icon: Icon(icon, size: 16),
              label: Text(label),
            ),
          ),
      ]);

  Widget _modes() =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (_player.canChooseQueueMode)
          Wrap(spacing: 7, runSpacing: 4, children: [
            for (final mode in QueueMode.values)
              if (mode != QueueMode.artist ||
                  _player.queueArtist != null ||
                  _player.queueMode == mode)
                ChoiceChip(
                  tooltip: switch (mode) {
                    QueueMode.all => 'Mix related songs',
                    QueueMode.familiar =>
                      'Songs you know and favourites by familiar artists',
                    QueueMode.artist => _player.queueArtist?.name ??
                        'Artist unavailable for this song',
                  },
                  label: Text(switch (mode) {
                    QueueMode.all => 'All',
                    QueueMode.familiar => 'Familiar',
                    QueueMode.artist => 'Artist',
                  }),
                  showCheckmark: false,
                  selectedColor: NeatieDesign.accent.withValues(alpha: .17),
                  side: BorderSide(color: _player.queueMode == mode
                      ? NeatieDesign.accent.withValues(alpha: .65)
                      : NeatieDesign.line),
                  labelStyle: TextStyle(
                    color: _player.queueMode == mode
                        ? NeatieDesign.accent : NeatieDesign.muted,
                    fontWeight: _player.queueMode == mode
                        ? FontWeight.w700 : FontWeight.w500,
                  ),
                  selected: _player.queueMode == mode,
                  onSelected: _player.preparingSelection
                      ? null
                      : (selected) {
                          if (selected)
                            unawaited(_player.selectQueueMode(mode));
                        },
                ),
          ]),
        if (_player.queueMode == QueueMode.artist)
          Text(_player.queueArtist?.name ?? 'Artist unavailable for this song',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.bodySmall),
      ]);

  Widget _findSongs() => SingleChildScrollView(
        child: CatalogTrackSearch(
          key: ValueKey('vinyl-search:${_player.api.userScopeId}'),
          api: _player.api,
          label: 'Search songs',
          isAdded: (track) => _player.queue
              .any((item) => extractTrackId(item) == extractTrackId(track)),
          onAdd: (track) async => _player.addToQueue(track),
          onPlay: (track) => playQueueSearchResult(_player, track),
        ),
      );

  Widget _list({required bool active}) => QueueScreen(
        player: _player,
        active: active,
        entry: _listEntry,
        onLike: widget.onLike,
        onAddToPlaylist: widget.onAddToPlaylist,
        onDownload: widget.onDownload,
        onExcludeRecommendation: widget.onExcludeRecommendation,
        likesListenable: widget.likesListenable,
        isLiked: widget.isLiked,
      );

  Widget _vinylPane(ListeningRoomPane pane, {required bool active}) =>
      switch (pane) {
        ListeningRoomPane.sleeves => QueueCoverBrowser(player: _player),
        ListeningRoomPane.list => _list(active: active),
        ListeningRoomPane.find => _findSongs(),
        ListeningRoomPane.lyrics => LyricsPanel(
            key: _lyricsPaneKey,
            player: _player,
            minimalHeader: false,
            active: active && widget.active,
            onAskLine: (line) {
              final id = extractTrackId(_player.current);
              _lyricAnchor =
                  line == null || id == null ? null : (trackId: id, text: line);
              _openPane(ListeningRoomPane.story);
            },
            onClose: () => _openPane(ListeningRoomPane.sleeves),
          ),
        ListeningRoomPane.story => SongDiscussion(
            player: _player,
            active: active,
            storeForScope: widget.conversationStore,
            lyricAnchor: _lyricAnchor,
            onClose: () {
              _lyricAnchor = null;
              _openPane(_returnFromStory, focusList: false);
            },
          ),
      };

  Widget _vinylTools(double panelHeight) {
    _visitedPanes.add(_pane);
    return SizedBox(
      width: double.infinity,
      child: Stack(fit: StackFit.passthrough, children: [
        for (final pane in _visitedPanes)
          if (pane != ListeningRoomPane.story || pane == _pane)
            _paneLayer(pane, active: pane == _pane, panelHeight: panelHeight),
      ]),
    );
  }

  Widget _paneLayer(ListeningRoomPane pane,
      {required bool active, required double panelHeight}) {
    final sleeves = pane == ListeningRoomPane.sleeves;
    final content = _vinylPane(pane, active: active);
    final body = Column(
      mainAxisSize: sleeves ? MainAxisSize.min : MainAxisSize.max,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (sleeves || pane == ListeningRoomPane.list) ...[
          _modes(),
          const SizedBox(height: 10),
        ],
        if (sleeves) content else Expanded(child: content),
      ],
    );
    final motion = _paneMotion.drive(CurveTween(curve: Curves.easeOutCubic));
    return Offstage(
      key: ValueKey(pane),
      offstage: !active,
      child: ExcludeFocus(
        excluding: !active,
        child: TickerMode(
          enabled: active,
          child: FadeTransition(
            opacity: motion,
            child: SlideTransition(
              position: motion.drive(Tween(
                begin: const Offset(.018, 0),
                end: Offset.zero,
              )),
              child: sleeves ? body : SizedBox(height: panelHeight, child: body),
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
        animation: Listenable.merge([_player, widget.likesListenable]),
        builder: (context, _) => LayoutBuilder(builder: (context, bounds) {
          final track = _player.current;
          final compact = bounds.maxWidth < 520 || bounds.maxHeight < 520;
          return Padding(
            padding: EdgeInsets.fromLTRB(
                compact ? 16 : 24, compact ? 12 : 22, compact ? 16 : 24, 12),
            child: track == null
                ? const Center(child: Text('Choose a song to start listening.'))
                : _nowPlaying(track, bounds.maxHeight),
          );
        }),
      );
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
        child: Text(title,
            style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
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
                    Row(children: [
                      ClipOval(
                        child: ArtworkImage(
                          urls: widget.player.api.artworkUrls(artist, 'artist'),
                          width: 66,
                          height: 66,
                        ),
                      ),
                      const SizedBox(width: 13),
                      Expanded(
                          child: Text(widget.artist.name,
                              style: NeatieDesign.display(26),
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis)),
                      if (widget.onOpen != null)
                        IconButton(
                          tooltip: 'Open artist profile',
                          onPressed: () => widget.onOpen!(artist),
                          icon: const Icon(Icons.arrow_outward_rounded),
                        ),
                    ]),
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
                                    child: Text(bio,
                                        maxLines: 5,
                                        overflow: TextOverflow.ellipsis,
                                        style: const TextStyle(
                                            color: NeatieDesign.muted,
                                            height: 1.55)),
                                  ),
                                if (tracks.isNotEmpty)
                                  _sectionTitle('Top songs'),
                                for (final song in tracks.take(4))
                                  ListTile(
                                    contentPadding: EdgeInsets.zero,
                                    visualDensity: VisualDensity.compact,
                                    leading: ClipRRect(
                                      borderRadius: BorderRadius.circular(5),
                                      child: ArtworkImage(
                                        urls: widget.player.api
                                            .artworkUrls(song, 'track'),
                                        width: 36,
                                        height: 36,
                                      ),
                                    ),
                                    title: Text('${song['title'] ?? ''}',
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis),
                                    trailing: const NeatiePlayGlyph(size: 18),
                                    onTap: () => unawaited(
                                        widget.player.startArtistQueue(
                                      song,
                                      tracks,
                                      widget.artist.name,
                                      artistContext: widget.artist,
                                      loadSongs: () => widget.catalog
                                          .artistWorks(
                                              widget.artist.id, 'songs'),
                                    )),
                                  ),
                                if (albums.isNotEmpty) _sectionTitle('Albums'),
                                if (albums.isNotEmpty)
                                  Wrap(spacing: 14, runSpacing: 12, children: [
                                    for (final album in albums)
                                      SizedBox(
                                        width: 104,
                                        child: Column(
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                            ClipRRect(
                                              borderRadius:
                                                  BorderRadius.circular(6),
                                              child: ArtworkImage(
                                                urls: widget.player.api
                                                    .artworkUrls(
                                                        album, 'album'),
                                                width: 104,
                                                height: 104,
                                              ),
                                            ),
                                            const SizedBox(height: 6),
                                            Text(
                                                '${album['title'] ?? album['name'] ?? ''}',
                                                maxLines: 2,
                                                overflow: TextOverflow.ellipsis,
                                                style: const TextStyle(
                                                    fontSize: 12)),
                                          ],
                                        ),
                                      ),
                                  ]),
                                if (snapshot.hasError)
                                  const Padding(
                                    padding: EdgeInsets.only(top: 12),
                                    child: Text(
                                        'The artist overview couldn’t load.'),
                                  ),
                              ],
                            ),
                    ),
                  ]),
            ),
          );
        },
      );
}

class VinylRecord extends StatefulWidget {
  const VinylRecord(
      {super.key,
      required this.player,
      required this.diameter,
      required this.playing});
  final WebPlayer player;
  final double diameter;
  final bool playing;
  @override
  State<VinylRecord> createState() => _VinylRecordState();
}

class _VinylRecordState extends State<VinylRecord>
    with SingleTickerProviderStateMixin, WidgetsBindingObserver {
  late final _rotation =
      AnimationController(vsync: this, duration: const Duration(seconds: 28));
  bool _visible = true;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  void _sync() {
    if (!kIsWeb &&
        widget.playing &&
        _visible &&
        !MediaQuery.disableAnimationsOf(context) &&
        TickerMode.of(context)) {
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
  void didUpdateWidget(covariant VinylRecord old) {
    super.didUpdateWidget(old);
    _sync();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _visible = state == AppLifecycleState.resumed;
    _sync();
    if (kIsWeb && mounted) setState(() {});
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _rotation.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (kIsWeb) {
      return ExcludeSemantics(
          child: native.vinylSurface(
              diameter: widget.diameter,
              retryKey: widget.player.diagnostics['operation'],
              urls: ArtworkImage.sources(
                  widget.player.api
                      .artworkUrls(widget.player.current!, 'track'),
                  widget.diameter * .22,
                  MediaQuery.devicePixelRatioOf(context)),
              playing: widget.playing &&
                  _visible &&
                  TickerMode.of(context) &&
                  !MediaQuery.disableAnimationsOf(context)));
    }
    return ExcludeSemantics(
        child: RotationTransition(
            turns: _rotation,
            child: RepaintBoundary(
                child: SizedBox(
                    width: widget.diameter,
                    height: widget.diameter,
                    child: CustomPaint(
                        painter: const _RecordPainter(),
                        child: Center(
                            child: ClipOval(
                                child: SizedBox(
                                    width: widget.diameter * .22,
                                    height: widget.diameter * .22,
                                    child: Stack(
                                        alignment: Alignment.center,
                                        children: [
                                          ArtworkImage(
                                              urls: widget.player.api
                                                  .artworkUrls(
                                                      widget.player.current!,
                                                      'track'),
                                              width: widget.diameter * .22,
                                              height: widget.diameter * .22),
                                          Container(
                                              width: 9,
                                              height: 9,
                                              decoration: const BoxDecoration(
                                                  color: Color(0xff151714),
                                                  shape: BoxShape.circle)),
                                        ])))))))));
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
          ..shader = const SweepGradient(colors: [
            Color(0xff101110),
            Color(0xff363a39),
            Color(0xff101211),
            Color(0xff323733),
            Color(0xff101110)
          ], stops: [
            0,
            .09,
            .5,
            .58,
            1
          ]).createShader(rect));
    final groove = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = .55
      ..color = const Color(0x3379817a);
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
          ..color = const Color(0x228a938b));
    canvas.drawCircle(
        center,
        r * .27,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1
          ..color = const Color(0x22979d83));
  }

  @override
  bool shouldRepaint(covariant _RecordPainter oldDelegate) => false;
}
