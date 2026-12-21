import 'dart:async';
import 'dart:math' as math;
import 'catalog_api.dart';
import 'package:flutter/material.dart';

import 'browse_widgets.dart';
import '../logic/track_metadata.dart';
import 'artwork_image.dart';
import 'design_system.dart';
import 'web_player.dart';

Future<void> playQueueSearchResult(
  WebPlayer player,
  Map<String, dynamic> track,
) async {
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
    this.indices,
    this.active = true,
  });
  final WebPlayer player;
  final Future<void> Function(Map<String, dynamic>) onLike;
  final Future<void> Function(Map<String, dynamic>)? onAddToPlaylist;
  final Future<void> Function(Map<String, dynamic>)? onDownload;
  final void Function(Map<String, dynamic>, bool)? onExcludeRecommendation;
  final bool Function(Map<String, dynamic>)? isLiked;
  final Listenable? likesListenable;
  final List<int>? indices;
  final bool active;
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
    if (widget.active && (!old.active || old.player != widget.player)) {
      _focusCurrent();
    }
  }

  double _rowHeight(BuildContext context) {
    final text = MediaQuery.textScalerOf(context).scale(16);
    return 59 + math.max(0.0, (text - 16) * 2.4);
  }

  void _focusCurrent() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted ||
          !widget.active ||
          !_scroll.hasClients ||
          widget.player.queue.isEmpty) return;
      final position = _scroll.position;
      final offset = (widget.indices?.indexOf(widget.player.index) ?? widget.player.index) * _rowHeight(context);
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
    if (widget.indices == null && widget.active &&
        !_positioning &&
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
                padding: EdgeInsets.zero,
                sliver: SliverReorderableList(
                  proxyDecorator: (child, _, __) =>
                      Material(elevation: 4, child: child),
                  itemCount: widget.indices?.length ?? player.queue.length,
                  itemExtent: _rowHeight(context),
                  onReorderStart: (_) => _dragRevision = player.queueRevision,
                  onReorderItem: (from, to) {
                    if (from != to)
                      _edited(
                        player.moveQueueItem(
                          widget.indices?[from] ?? from,
                          widget.indices?[to] ?? to,
                          revision: _dragRevision ?? revision,
                        ),
                      );
                    _dragRevision = null;
                  },
                  itemBuilder: (context, at) => _tile(widget.indices?[at] ?? at, revision, at),
                ),
              ),
            SliverToBoxAdapter(
              child: Column(
                children: [
                  if (widget.indices == null) _QueueSupplyStatus(player: player),
                  if (player.storageError != null)
                    Padding(
                      padding: const EdgeInsets.all(8),
                      child: Text(player.storageError!),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _tile(int at, int revision, int visibleIndex) {
    final player = widget.player, track = widget.player.queue[at];
    final active = at == player.index;
    final title = '${track['title'] ?? 'Untitled song'}';
    final liked = widget.isLiked?.call(track) == true;
    final seconds = trackDurationSeconds(track);
    final compact = MediaQuery.sizeOf(context).width <= 1000;
    final cover = ClipRRect(
        borderRadius: BorderRadius.circular(5),
        child: ArtworkImage(
            urls: player.api.artworkUrls(track, 'track'),
            width: 43,
            height: 43));
    return QueueRemoveGesture(
      key: ObjectKey(track),
      player: player,
      index: at,
      revision: revision,
      child: SizedBox(
          height: _rowHeight(context),
          child: Padding(
              padding: const EdgeInsets.only(bottom: 2, right: 6),
              child: Material(
                color: active ? const Color(0xff221f1a) : Colors.transparent,
                borderRadius: BorderRadius.circular(10),
                clipBehavior: Clip.antiAlias,
                child: InkWell(
                  onTap: () {
                    if (revision != player.queueRevision) return;
                    if (!active) {
                      unawaited(player.playIndex(at));
                    } else if (!player.playing && !player.busy) {
                      unawaited(player.play());
                    }
                  },
                  child: Row(children: [
                    if (!compact)
                      SizedBox(
                          width: 36,
                          child: Center(
                              child: active
                                  ? const Icon(Icons.graphic_eq_rounded,
                                      size: 20, color: NeatieDesign.accent)
                                  : Text('${at + 1}'.padLeft(2, '0'),
                                      style: const TextStyle(
                                          fontSize: 13,
                                          color: NeatieDesign.muted)))),
                    if (compact) const SizedBox(width: 6),
                    cover,
                    const SizedBox(width: 10),
                    Expanded(
                        child: Column(
                            mainAxisSize: MainAxisSize.min,
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                          Text(title,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                  fontWeight: FontWeight.w800,
                                  fontSize: 14,
                                  color: active
                                      ? NeatieDesign.accent
                                      : NeatieDesign.ink)),
                          Text('${track['artist'] ?? track['channel'] ?? ''}',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                  fontSize: 13, color: NeatieDesign.muted)),
                        ])),
                    if (!compact && seconds > 0)
                      Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 10),
                          child: Text(
                              '${seconds ~/ 60}:${(seconds % 60).toString().padLeft(2, '0')}',
                              style: const TextStyle(
                                  fontSize: 13, color: NeatieDesign.muted))),
                    if (!compact) const SizedBox(width: 9),
                    IconButton(
                      tooltip: '${liked ? 'Unlike' : 'Like'} $title',
                      icon: Icon(liked ? Icons.favorite : Icons.favorite_border,
                          size: 19,
                          color:
                              liked ? NeatieDesign.accent : NeatieDesign.muted),
                      onPressed: () => unawaited(widget.onLike(track)),
                    ),
                    if (!compact) const SizedBox(width: 8),
                    SizedBox.square(
                        dimension: 44,
                        child: active
                            ? (compact
                                ? const Icon(Icons.graphic_eq_rounded,
                                    size: 20, color: NeatieDesign.accent)
                                : null)
                            : Tooltip(
                                message: 'Drag to reorder $title',
                                child: MouseRegion(
                                    cursor: SystemMouseCursors.grab,
                                    child: ReorderableDragStartListener(
                                        index: visibleIndex,
                                        child: const ColoredBox(
                                            color: Colors.transparent,
                                            child: Icon(
                                                Icons.drag_handle_rounded,
                                                color: NeatieDesign.muted,
                                                size: 21)))))),
                    PopupMenuButton<VoidCallback>(
                      tooltip: 'Queue options for $title',
                      icon: const Icon(Icons.more_horiz,
                          size: 20, color: NeatieDesign.muted),
                      onSelected: (run) {
                        if (revision == player.queueRevision && widget.active)
                          run();
                      },
                      itemBuilder: (_) => [
                        if (widget.onAddToPlaylist case final add?)
                          songMenuItem(
                            songPlaylistLabel,
                            () => unawaited(add(track)),
                          ),
                        if (widget.onDownload case final download?
                            when track['offline_local'] != true)
                          songMenuItem(
                            songDownloadLabel(track),
                            () => unawaited(download(track)),
                          ),
                        songMenuItem(
                          songNextLabel,
                          () => _edited(
                            player.playNext(track,
                                fromIndex: at, revision: revision),
                          ),
                          enabled: !active,
                        ),
                        songMenuItem(
                          'Move up',
                          () => _edited(
                            player.moveQueueItem(at, at - 1,
                                revision: revision),
                          ),
                          enabled: !active && at > 0,
                        ),
                        songMenuItem(
                          'Move down',
                          () => _edited(
                            player.moveQueueItem(at, at + 1,
                                revision: revision),
                          ),
                          enabled: !active && at + 1 < player.queue.length,
                        ),
                        songMenuItem(
                          'Remove from queue',
                          () => _edited(
                              player.removeQueueItem(at, revision: revision)),
                          enabled: !active,
                        ),
                        if (widget.onExcludeRecommendation case final exclude?
                            when extractTrackId(track) != null) ...[
                          songMenuItem(
                            'Hide song from recommendations',
                            () => exclude(track, false),
                          ),
                          if (CatalogApi.recommendationArtist(track)
                              case final artist when artist.isNotEmpty)
                            songMenuItem(
                              'Hide $artist from recommendations',
                              () => exclude(track, true),
                            ),
                        ],
                      ],
                    ),
                  ]),
                ),
              ))),
    );
  }
}

/// A deliberate left swipe uses the same revision-checked queue edit as menus.
class QueueRemoveGesture extends StatefulWidget {
  const QueueRemoveGesture({
    super.key,
    required this.player,
    required this.index,
    required this.revision,
    this.collapseSpace = true,
    required this.child,
  });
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
    vsync: this,
    value: 1,
    duration: const Duration(milliseconds: 220),
  );
  @override
  void dispose() {
    _collapse.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
        builder: (context, bounds) {
          final player = widget.player, index = widget.index;
          final revision = widget.revision;
          final track =
              index < player.queue.length ? player.queue[index] : null;
          double start = 0, distance = 0;
          return SizeTransition(
            sizeFactor: CurvedAnimation(
              parent: _collapse,
              curve: Curves.easeInOutCubic,
            ),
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
                  if (revision != player.queueRevision || index == player.index)
                    return false;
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
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: const Icon(
                    Icons.remove_circle_outline,
                    color: Colors.redAccent,
                  ),
                ),
                child: widget.child,
              ),
            ),
          );
        },
      );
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
    return Wrap(
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text(player.relatedError!),
        TextButton(
          onPressed: () => unawaited(player.retrySuggestions()),
          child: const Text('Retry'),
        ),
      ],
    );
  }
}
