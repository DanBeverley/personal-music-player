import 'dart:async';
import 'dart:math' as math;
import 'catalog_api.dart';
import 'dart:ui' as ui;
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/scheduler.dart' show TickerCanceled;
import '../logic/track_metadata.dart';
import 'artwork_image.dart';
import 'design_system.dart';
import 'web_player.dart';

Future<void> playQueueSearchResult(
    WebPlayer player, Map<String, dynamic> track) async {
  final id = extractTrackId(track);
  var at = player.queue.indexWhere((item) => extractTrackId(item) == id);
  if (at < 0) {
    if (!player.addToQueue(track)) return;
    at = player.queue.length - 1;
  }
  await player.playIndex(at);
}

class QueueScreen extends StatefulWidget {
  const QueueScreen({
    super.key,
    required this.player,
    required this.onLike,
    this.onAddToPlaylist,
    this.onDownload,
    this.onExcludeRecommendation,
    this.isLiked,
    this.likesListenable,
    this.active = true,
    this.entry = 0,
  });
  final WebPlayer player;
  final Future<void> Function(Map<String, dynamic>) onLike;
  final Future<void> Function(Map<String, dynamic>)? onAddToPlaylist;
  final Future<void> Function(Map<String, dynamic>)? onDownload;
  final void Function(Map<String, dynamic>, bool)? onExcludeRecommendation;
  final bool Function(Map<String, dynamic>)? isLiked;
  final Listenable? likesListenable;
  final bool active;
  final int entry;
  @override
  State<QueueScreen> createState() => _QueueScreenState();
}

class _QueueScreenState extends State<QueueScreen> {
  final _scroll = ScrollController();
  int? _dragRevision;
  bool _positioning = false;
  String _queueState = '';
  String get _stamp =>
      '${widget.player.queueRevision}:${widget.player.queue.length}:${widget.player.index}:${widget.player.title}:${widget.player.loadingRelated}:${widget.player.relatedError}:${widget.player.storageError}';
  void _playerChanged() {
    if (!widget.active || _stamp == _queueState) return;
    _queueState = _stamp;
    if (mounted) setState(() {});
  }

  @override
  void initState() {
    super.initState();
    widget.likesListenable?.addListener(_viewChanged);
    _queueState = _stamp;
    widget.player.addListener(_playerChanged);
    if (widget.active) _focusCurrent();
  }

  void _viewChanged() {
    if (mounted) setState(() {});
  }

  @override
  void didUpdateWidget(covariant QueueScreen old) {
    super.didUpdateWidget(old);
    if (old.likesListenable != widget.likesListenable) {
      old.likesListenable?.removeListener(_viewChanged);
      widget.likesListenable?.addListener(_viewChanged);
    }
    if (old.player != widget.player) {
      old.player.removeListener(_playerChanged);
      widget.player.addListener(_playerChanged);
    }
    _queueState = _stamp;
    if (widget.active &&
        (old.entry != widget.entry || old.player != widget.player)) {
      _focusCurrent();
    }
  }

  double _rowHeight(BuildContext context) {
    final text = MediaQuery.textScalerOf(context).scale(16);
    return 72 + math.max(0.0, (text - 16) * 2.4);
  }

  void _focusCurrent() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !widget.active || !_scroll.hasClients ||
          widget.player.queue.isEmpty) return;
      final position = _scroll.position;
      final offset = widget.player.index * _rowHeight(context);
      _positioning = true;
      _scroll.jumpTo(offset.clamp(0.0, position.maxScrollExtent));
      _positioning = false;
    });
  }

  @override
  void dispose() {
    _scroll.dispose();
    widget.likesListenable?.removeListener(_viewChanged);
    widget.player.removeListener(_playerChanged);
    super.dispose();
  }

  void _edited(bool success) {
    if (!success && mounted)
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('The queue changed. Please try again.')),
      );
  }

  bool _browseTail(ScrollNotification notification) {
    final advance = switch (notification) {
      ScrollUpdateNotification(:final scrollDelta) => scrollDelta ?? 0,
      OverscrollNotification(:final overscroll) => overscroll,
      _ => 0.0,
    };
    if (widget.active && !_positioning &&
        notification.depth == 0 &&
        _dragRevision == null &&
        advance > 0 &&
        notification.metrics.extentAfter < 240) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && widget.active) widget.player.browseQueueTail();
      });
    }
    return false;
  }

  @override
  Widget build(BuildContext context) {
    final player = widget.player, revision = player.queueRevision;
    return ScrollConfiguration(
        behavior: ScrollConfiguration.of(context).copyWith(scrollbars: false),
        child: NotificationListener<ScrollNotification>(
            onNotification: _browseTail,
            child: CustomScrollView(
              controller: _scroll,
              slivers: [
                if (player.queue.isEmpty)
                  SliverToBoxAdapter(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: const Text(
                        'Choose a song to start a related-song queue.',
                      ),
                    ),
                  )
                else
                  SliverPadding(
                    padding: const EdgeInsets.symmetric(horizontal: 16),
                    sliver: SliverReorderableList(
                      proxyDecorator: (child, _, __) => Material(
                        elevation: 4,
                        child: child,
                      ),
                      itemCount: player.queue.length,
                      itemExtent: _rowHeight(context),
                      onReorderStart: (_) =>
                          _dragRevision = player.queueRevision,
                      onReorder: (from, drop) {
                        final to = drop > from ? drop - 1 : drop;
                        if (from != to)
                          _edited(
                            player.moveQueueItem(
                              from,
                              to,
                              revision: _dragRevision ?? revision,
                            ),
                          );
                        _dragRevision = null;
                      },
                      itemBuilder: (context, at) => QueueEdgeCard(
                          key: ObjectKey(player.queue[at]),
                          scroll: _scroll,
                          child: _tile(at, revision, drag: true)),
                    ),
                  ),
                SliverToBoxAdapter(
                  child: Column(
                    children: [
                      _QueueSupplyStatus(player: player),
                      if (player.storageError != null)
                        Padding(
                          padding: const EdgeInsets.all(8),
                          child: Text(player.storageError!),
                        ),
                    ],
                  ),
                ),
              ],
            )));
  }

  Widget _tile(int at, int revision, {required bool drag}) {
    final player = widget.player, track = widget.player.queue[at];
    final active = at == player.index;
    final title = '${track['title'] ?? 'Untitled song'}';
    final liked = widget.isLiked?.call(track) == true;
    return QueueRemoveGesture(
        key: ObjectKey(track),
        player: player,
        index: at,
        revision: revision,
        child: Material(
            type: MaterialType.transparency,
            borderRadius: BorderRadius.circular(12),
            clipBehavior: Clip.antiAlias,
            child: ListTile(
                selected: active,
                selectedTileColor: NeatieDesign.accent.withValues(alpha: .06),
                hoverColor: NeatieDesign.accent.withValues(alpha: .08),
                leading: ClipRRect(
                    borderRadius: BorderRadius.circular(8),
                    child: ArtworkImage(
                        urls: player.api.artworkUrls(track, 'track'),
                        width: 44,
                        height: 44)),
                title:
                    Text(title, maxLines: 1, overflow: TextOverflow.ellipsis),
                subtitle: Text('${track['artist'] ?? track['channel'] ?? ''}',
                    maxLines: 1, overflow: TextOverflow.ellipsis),
                onTap: () {
                  if (revision != player.queueRevision) return;
                  if (!active)
                    unawaited(player.playIndex(at));
                  else if (!player.playing && !player.busy)
                    unawaited(player.play());
                },
                trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                  IconButton(
                      tooltip: '${liked ? 'Unlike' : 'Like'} $title',
                      icon:
                          Icon(liked ? Icons.favorite : Icons.favorite_border),
                      onPressed: () => unawaited(widget.onLike(track))),
                  PopupMenuButton<String>(
                      tooltip: 'Queue options for $title',
                      icon: const Icon(Icons.more_horiz),
                      onSelected: (action) {
                        if (revision != player.queueRevision || !widget.active)
                          return;
                        if (action == 'playlist') {
                          unawaited(widget.onAddToPlaylist!(track));
                          return;
                        }
                        if (action == 'download') {
                          unawaited(widget.onDownload!(track));
                          return;
                        }
                        if (action == 'hide-song' || action == 'hide-artist') {
                          widget.onExcludeRecommendation!(track, action == 'hide-artist');
                          return;
                        }
                        _edited(switch (action) {
                          'next' => player.playNext(track,
                              fromIndex: at, revision: revision),
                          'up' => player.moveQueueItem(at, at - 1,
                              revision: revision),
                          'down' => player.moveQueueItem(at, at + 1,
                              revision: revision),
                          _ => player.removeQueueItem(at, revision: revision),
                        });
                      },
                      itemBuilder: (_) => [
                            if (widget.onAddToPlaylist != null)
                              const PopupMenuItem(
                                  value: 'playlist',
                                  child: Text('Add to playlist')),
                            if (widget.onDownload != null && track['offline_local'] != true)
                              PopupMenuItem(
                                  value: 'download',
                                  child: Text(track['offline_download_allowed'] == true
                                      ? 'Download song' : 'Save for offline…')),
                            PopupMenuItem(
                                value: 'next',
                                enabled: !active,
                                child: const Text('Play next')),
                            PopupMenuItem(
                                value: 'up',
                                enabled: !active && at > 0,
                                child: const Text('Move up')),
                            PopupMenuItem(
                                value: 'down',
                                enabled:
                                    !active && at + 1 < player.queue.length,
                                child: const Text('Move down')),
                            PopupMenuItem(
                                value: 'remove',
                                enabled: !active,
                                child: const Text('Remove from queue')),
                            if (widget.onExcludeRecommendation != null &&
                                extractTrackId(track) != null) ...[
                              const PopupMenuItem(
                                  value: 'hide-song',
                                  child: Text('Hide song from recommendations')),
                              if (CatalogApi.recommendationArtist(track) case final artist
                                  when artist.isNotEmpty)
                                PopupMenuItem(
                                    value: 'hide-artist',
                                    child: Text(
                                        'Hide $artist from recommendations')),
                            ],
                          ]),
                  if (drag)
                    active
                        ? const SizedBox(width: 44)
                        : _QueueDragHandle(index: at),
                ]))));
  }
}

class _QueueDragHandle extends StatelessWidget {
  const _QueueDragHandle({required this.index});
  final int index;

  @override
  Widget build(BuildContext context) => Tooltip(
      message: 'Drag to reorder',
      child: MouseRegion(
        cursor: SystemMouseCursors.grab,
        child: Listener(
          behavior: HitTestBehavior.opaque,
          onPointerDown: (event) {
            if (event.kind == PointerDeviceKind.mouse &&
                event.buttons != kPrimaryButton) return;
            final list = SliverReorderableList.maybeOf(context);
            if (list == null) return;
            final recognizer = event.kind == PointerDeviceKind.touch
                ? DelayedMultiDragGestureRecognizer(
                    delay: const Duration(milliseconds: 160), debugOwner: this)
                : ImmediateMultiDragGestureRecognizer(debugOwner: this);
            recognizer.gestureSettings =
                MediaQuery.maybeGestureSettingsOf(context);
            list.startItemDragReorder(
                index: index, event: event, recognizer: recognizer);
          },
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () {},
            child: const SizedBox.square(
              dimension: 44,
              child: Center(child: Icon(Icons.drag_handle, size: 22)),
            ),
          ),
        ),
      ));
}

/// A deliberate left swipe uses the same revision-checked queue edit as menus.
class QueueRemoveGesture extends StatefulWidget {
  const QueueRemoveGesture(
      {super.key,
      required this.player,
      required this.index,
      required this.revision,
      this.collapseSpace = true,
      required this.child});
  final WebPlayer player;
  final int index, revision;
  final bool collapseSpace;
  final Widget child;
  @override
  State<QueueRemoveGesture> createState() => _QueueRemoveGestureState();
}

class _QueueRemoveGestureState extends State<QueueRemoveGesture>
    with SingleTickerProviderStateMixin {
  late final _collapse = AnimationController(
      vsync: this, value: 1, duration: const Duration(milliseconds: 220));
  @override
  void dispose() {
    _collapse.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) =>
      LayoutBuilder(builder: (context, bounds) {
        final player = widget.player, index = widget.index;
        final revision = widget.revision;
        final track = index < player.queue.length ? player.queue[index] : null;
        double start = 0, distance = 0;
        return SizeTransition(
            sizeFactor: CurvedAnimation(
                parent: _collapse, curve: Curves.easeInOutCubic),
            child: Listener(
                onPointerDown: (event) {
                  start = event.position.dx;
                  distance = 0;
                },
                onPointerMove: (event) => distance = start - event.position.dx,
                onPointerUp: (event) => distance = start - event.position.dx,
                child: Dismissible(
                    key: ValueKey('queue-remove:$revision:$index'),
                    direction: index == player.index
                        ? DismissDirection.none
                        : DismissDirection.endToStart,
                    dismissThresholds: const {DismissDirection.endToStart: .65},
                    movementDuration: MediaQuery.disableAnimationsOf(context)
                        ? Duration.zero
                        : const Duration(milliseconds: 180),
                    confirmDismiss: (_) async {
                      if (distance < bounds.maxWidth * .5 || distance < 100)
                        return false;
                      if (revision != player.queueRevision ||
                          index == player.index) return false;
                      if (widget.collapseSpace &&
                          !MediaQuery.disableAnimationsOf(context)) {
                        try {
                          await _collapse.reverse().orCancel;
                        } on TickerCanceled {
                          return false;
                        }
                      }
                      if (!mounted) return false;
                      final retained = revision == player.queueRevision &&
                          index < player.queue.length &&
                          identical(player.queue[index], track);
                      if (!retained ||
                          !player.removeQueueItem(index, revision: revision))
                        _collapse.forward();
                      // Commit through the model after exit/collapse; stale edits undo visually.
                      return false;
                    },
                    background: Container(
                        alignment: Alignment.centerRight,
                        padding: const EdgeInsets.only(right: 24),
                        decoration: BoxDecoration(
                            color: Colors.redAccent.withValues(alpha: .12),
                            borderRadius: BorderRadius.circular(12)),
                        child: const Icon(Icons.remove_circle_outline,
                            color: Colors.redAccent)),
                    child: widget.child)));
      });
}

/// Filter each actual row as it crosses the viewport; no fixed glass overlay.
class QueueEdgeCard extends SingleChildRenderObjectWidget {
  const QueueEdgeCard({super.key, required this.scroll, required super.child});
  final ScrollController scroll;
  @override
  RenderObject createRenderObject(BuildContext context) =>
      _QueueEdgeRender(scroll);
  @override
  void updateRenderObject(
          BuildContext context, covariant _QueueEdgeRender renderObject) =>
      renderObject.scroll = scroll;
}

class _QueueEdgeRender extends RenderProxyBox {
  _QueueEdgeRender(this._scroll);
  ScrollController _scroll;
  double? _paintCenter, _paintOffset, _viewportHeight;
  bool _filtered = false;
  void _scrollChanged() {
    if (_paintCenter == null ||
        _paintOffset == null ||
        _viewportHeight == null ||
        !_scroll.hasClients) {
      markNeedsPaint();
      return;
    }
    final center = _paintCenter! - (_scroll.offset - _paintOffset!);
    if (_filtered || center < 56 || center > _viewportHeight! - 56)
      markNeedsPaint();
  }

  set scroll(ScrollController value) {
    if (identical(value, _scroll)) return;
    if (attached) _scroll.removeListener(_scrollChanged);
    _scroll = value;
    if (attached) _scroll.addListener(_scrollChanged);
    markNeedsPaint();
  }

  @override
  void attach(PipelineOwner owner) {
    super.attach(owner);
    _scroll.addListener(_scrollChanged);
  }

  @override
  void detach() {
    _scroll.removeListener(_scrollChanged);
    super.detach();
  }

  @override
  void paint(PaintingContext context, Offset offset) {
    final viewport = RenderAbstractViewport.maybeOf(this);
    if (viewport is! RenderBox) return super.paint(context, offset);
    final center = MatrixUtils.transformPoint(
            getTransformTo(viewport), size.center(Offset.zero))
        .dy;
    final height = (viewport as RenderBox).size.height;
    _paintCenter = center;
    _paintOffset = _scroll.hasClients ? _scroll.offset : 0;
    _viewportHeight = height;
    final nearTop = center < height / 2;
    final position = _scroll.hasClients ? _scroll.position : null;
    final clipped = position != null && position.hasContentDimensions &&
        (nearTop ? position.extentBefore > 0 : position.extentAfter > 0);
    final distance = nearTop ? center : height - center;
    final amount = clipped ? (1 - distance / 56).clamp(0.0, 1.0) : 0.0;
    _filtered = amount > 0;
    if (amount == 0) return super.paint(context, offset);
    context.pushOpacity(offset, (255 * (1 - amount * .6)).round(),
        (context, offset) {
      context.pushLayer(
          ImageFilterLayer(
              imageFilter:
                  ui.ImageFilter.blur(sigmaX: amount * 4, sigmaY: amount * 4)),
          super.paint,
          offset);
    });
  }
}

/// Browses upcoming sleeves without changing the currently playing track.
class QueueCoverBrowser extends StatefulWidget {
  const QueueCoverBrowser({super.key, required this.player});
  final WebPlayer player;

  @override
  State<QueueCoverBrowser> createState() => _QueueCoverBrowserState();
}

class _QueueCoverBrowserState extends State<QueueCoverBrowser>
    with SingleTickerProviderStateMixin {
  late int _selected = _upcoming;
  late final AnimationController _slide;
  Map<String, dynamic>? _selectedTrack;
  int? _revision, _playingIndex;
  String? _playingId;
  int _gesture = 0;
  bool _loading = false;
  String? _relatedError;

  WebPlayer get _player => widget.player;

  int get _upcoming => _player.queue.isEmpty
      ? 0
      : (_player.index + 1).clamp(0, _player.queue.length - 1);

  @override
  void initState() {
    super.initState();
    _slide = AnimationController.unbounded(vsync: this);
    _sync();
    _player.addListener(_changed);
  }

  @override
  void didUpdateWidget(covariant QueueCoverBrowser oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.player != _player) {
      oldWidget.player.removeListener(_changed);
      _selectedTrack = null;
      _sync();
      _player.addListener(_changed);
    }
  }

  void _sync() {
    final queue = _player.queue;
    final previous = _selectedTrack;
    final retained = queue.indexOf(previous ?? const {});
    final id = extractTrackId(previous);
    final fallback = id == null
        ? -1
        : queue.indexWhere((item) => extractTrackId(item) == id);
    final playingId = extractTrackId(_player.current);
    _selected = previous == null ||
            _playingIndex != _player.index ||
            _playingId != playingId
        ? _upcoming
        : retained >= 0
            ? retained
            : fallback >= 0
                ? fallback
                : _selected.clamp(0, queue.isEmpty ? 0 : queue.length - 1);
    _selectedTrack = queue.isEmpty ? null : queue[_selected];
    _revision = _player.queueRevision;
    _playingIndex = _player.index;
    _playingId = playingId;
    _loading = _player.loadingRelated;
    _relatedError = _player.relatedError;
  }

  void _changed() {
    if (_revision == _player.queueRevision &&
        _playingIndex == _player.index &&
        _playingId == extractTrackId(_player.current) &&
        _loading == _player.loadingRelated &&
        _relatedError == _player.relatedError) return;
    setState(() {
      _sync();
      _gesture++;
      _slide.value = 0;
    });
  }

  Future<void> _step(int direction) async {
    final index = _selected + direction;
    final canMove =
        direction != 0 && index >= 0 && index < _player.queue.length;
    final gesture = ++_gesture;
    if (MediaQuery.disableAnimationsOf(context)) {
      _slide.value = canMove ? -direction.toDouble() : 0;
    } else {
      try {
        await _slide
            .animateTo(canMove ? -direction.toDouble() : 0,
                duration: const Duration(milliseconds: 240),
                curve: Curves.easeOutCubic)
            .orCancel;
      } on TickerCanceled {
        return;
      }
    }
    if (!mounted || gesture != _gesture) return;
    setState(() {
      _slide.value = 0;
      if (canMove) {
        _selected = index;
        _selectedTrack = _player.queue[index];
      }
    });
    if (direction > 0 && _player.queue.length - _selected <= 3) {
      _player.browseQueueTail();
    }
  }

  void _play(int index, int revision) {
    if (revision != _player.queueRevision || index >= _player.queue.length)
      return;
    if (index != _player.index) {
      unawaited(_player.playIndex(index));
    } else if (!_player.playing && !_player.busy) {
      unawaited(_player.play());
    }
  }

  @override
  void dispose() {
    _player.removeListener(_changed);
    _slide.dispose();
    super.dispose();
  }

  Widget _artwork(Map<String, dynamic> track, double size) => ArtworkImage(
      urls: _player.api.artworkUrls(track, 'track'), width: size, height: size);

  Widget _coverStage(double width, double height, int revision) {
    final queue = _player.queue;
    final at = _selected;
    final size = math.min(270.0, math.min(width * .59, height * .68));
    final stride = size * .49;
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onHorizontalDragStart: (_) {
        _gesture++;
        _slide.stop();
      },
      onHorizontalDragUpdate: (details) {
        final lower = at + 1 < queue.length ? -1.0 : -.18;
        final upper = at > 0 ? 1.0 : .18;
        _slide.value = (_slide.value + (details.primaryDelta ?? 0) / stride)
            .clamp(lower, upper);
      },
      onHorizontalDragEnd: (details) {
        final velocity = details.primaryVelocity ?? 0;
        final travel = velocity.abs() > 390 ? velocity : _slide.value;
        unawaited(_step(travel.abs() < .22
            ? 0
            : travel > 0
                ? -1
                : 1));
      },
      onHorizontalDragCancel: () => unawaited(_step(0)),
      child: Container(
        width: width,
        height: height,
        clipBehavior: Clip.antiAlias,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: NeatieDesign.line),
          gradient: const RadialGradient(
            center: Alignment(-.08, -.1),
            radius: .82,
            colors: [Color(0xff363c32), NeatieDesign.surface],
          ),
        ),
        child: AnimatedBuilder(
          animation: _slide,
          builder: (context, center) {
            final covers = <({int position, double offset, Widget cover})>[
              (position: at, offset: _slide.value, cover: center!),
              for (final direction in const [-2, -1, 1, 2])
                if (at + direction >= 0 && at + direction < queue.length)
                  (
                    position: at + direction,
                    offset: direction + _slide.value,
                    cover: IgnorePointer(
                        child: ExcludeSemantics(
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(7),
                        child: _artwork(queue[at + direction], size),
                      ),
                    ))
                  ),
            ]..sort((a, b) => b.offset.abs().compareTo(a.offset.abs()));
            return Stack(alignment: Alignment.center, children: [
              for (final entry in covers)
                if (entry.offset.abs() < 1.6)
                  Transform.translate(
                    key: ValueKey(entry.position),
                    offset:
                        Offset(stride * entry.offset, 10 * entry.offset.abs()),
                    child: Transform.rotate(
                      angle: entry.offset * math.pi / 15,
                      child: Transform.scale(
                        scale: 1 - .07 * entry.offset.abs(),
                        child: Opacity(
                          opacity: (1 - .27 * entry.offset.abs()) *
                              ((1.6 - entry.offset.abs()) / .6).clamp(0.0, 1.0),
                          child: entry.cover,
                        ),
                      ),
                    ),
                  ),
            ]);
          },
          child: Dismissible(
            key: ValueKey((revision, at)),
            direction: at == _player.index
                ? DismissDirection.none
                : DismissDirection.up,
            dismissThresholds: const {DismissDirection.up: .4},
            resizeDuration: null,
            movementDuration: MediaQuery.disableAnimationsOf(context)
                ? Duration.zero
                : const Duration(milliseconds: 180),
            confirmDismiss: (_) async {
              _player.removeQueueItem(at, revision: revision);
              // The model updates the selected sleeve and queue together.
              return false;
            },
            child: DecoratedBox(
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(7),
                boxShadow: const [
                  BoxShadow(
                      color: Color(0xaa000000),
                      blurRadius: 28,
                      offset: Offset(0, 16))
                ],
              ),
              child: _QueueSleeve(
                urls: _player.api.artworkUrls(queue[at], 'track'),
                size: size,
                label: 'Play queued ${queue[at]['title'] ?? ''}',
                onTap: () => _play(at, revision),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _details(Map<String, dynamic> track) {
    final album = '${track['album'] ?? track['album_title'] ?? ''}'.trim();
    final source = _player.title.trim();
    final artist = '${track['artist'] ?? track['channel'] ?? ''}';
    final context = album.isNotEmpty ? album : source;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(_selected == _player.index ? 'NOW PLAYING' : 'UP NEXT',
            style: const TextStyle(
                color: NeatieDesign.accent,
                fontSize: 11,
                fontWeight: FontWeight.w700,
                letterSpacing: 1.6)),
        const SizedBox(height: 8),
        Text('${track['title'] ?? ''}',
            maxLines: 3,
            overflow: TextOverflow.ellipsis,
            style: NeatieDesign.display(40)),
        if (artist.isNotEmpty)
          Text(artist,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style:
                  const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
        if (context.isNotEmpty)
          Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(context,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                      color: NeatieDesign.muted, fontSize: 12))),
        const SizedBox(height: 8),
        Row(mainAxisSize: MainAxisSize.min, children: [
          IconButton(
              tooltip: 'Previous sleeve',
              icon: const Icon(Icons.chevron_left_rounded, size: 18),
              onPressed: _selected > 0 ? () => unawaited(_step(-1)) : null),
          Text('${_selected + 1} of ${_player.queue.length}',
              style: const TextStyle(fontSize: 12, color: NeatieDesign.muted)),
          IconButton(
              tooltip: 'Next sleeve',
              icon: const Icon(Icons.chevron_right_rounded, size: 18),
              onPressed: _selected + 1 < _player.queue.length
                  ? () => unawaited(_step(1))
                  : null),
        ]),
        _QueueSupplyStatus(player: _player),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final track = _selectedTrack;
    if (track == null) return const Center(child: Text('Your queue is empty.'));
    final revision = _player.queueRevision;
    return LayoutBuilder(builder: (context, bounds) {
      final narrow = bounds.maxWidth < 495;
      final width = narrow ? bounds.maxWidth : (bounds.maxWidth - 22) * .57;
      final height = narrow
          ? (width * .70).clamp(185.0, 245.0)
          : (width * 1.05).clamp(320.0, 420.0);
      final stage = _coverStage(width, height, revision);
      final details = _details(track);
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: narrow
            ? Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [stage, const SizedBox(height: 16), details])
            : Row(children: [
                stage,
                const SizedBox(width: 22),
                Expanded(child: details)
              ]),
      );
    });
  }
}

class _QueueSupplyStatus extends StatelessWidget {
  const _QueueSupplyStatus({required this.player});
  final WebPlayer player;

  @override
  Widget build(BuildContext context) {
    if (player.loadingRelated) {
      return const Padding(
        padding: EdgeInsets.all(8),
        child: NeatieLoading(label: 'Finding songs', size: 16, showLabel: true),
      );
    }
    if (player.relatedError == null) return const SizedBox.shrink();
    return Wrap(crossAxisAlignment: WrapCrossAlignment.center, children: [
      Text(player.relatedError!),
      TextButton(
        onPressed: () => unawaited(player.replenish(browsing: true)),
        child: const Text('Retry'),
      ),
    ]);
  }
}

class _QueueSleeve extends StatefulWidget {
  const _QueueSleeve(
      {super.key,
      required this.urls,
      required this.size,
      required this.label,
      required this.onTap});
  final List<String> urls;
  final double size;
  final String label;
  final VoidCallback onTap;
  @override
  State<_QueueSleeve> createState() => _QueueSleeveState();
}

class _QueueSleeveState extends State<_QueueSleeve> {
  bool hovered = false;
  @override
  Widget build(BuildContext context) => AnimatedScale(
      scale: hovered && !MediaQuery.disableAnimationsOf(context) ? 1.035 : 1,
      duration: MediaQuery.disableAnimationsOf(context)
          ? Duration.zero
          : const Duration(milliseconds: 200),
      child: Semantics(
          button: true,
          label: widget.label,
          onTap: widget.onTap,
          excludeSemantics: true,
          child: Material(
              type: MaterialType.transparency,
              borderRadius: BorderRadius.circular(6),
              clipBehavior: Clip.antiAlias,
              child: InkWell(
                  onTap: widget.onTap,
                  onHover: (value) => setState(() => hovered = value),
                  onFocusChange: (value) => setState(() => hovered = value),
                  child: ArtworkImage(
                      urls: widget.urls,
                      width: widget.size,
                      height: widget.size)))));
}
