part of 'home_widgets.dart';

typedef _Item = Map<String, dynamic>;

String _name(_Item item) =>
    "${item['radio_title'] ?? item['title'] ?? item['name'] ?? item['artist_name'] ?? ''}";
String _artist(_Item item) =>
    "${item['artist_name'] ?? item['artist'] ?? item['channel'] ?? ''}";
double _scale(BuildContext context) =>
    math.max(1, MediaQuery.textScalerOf(context).scale(14) / 14);
double _window(BuildContext context) => MediaQuery.sizeOf(context).width;
Widget _line(String text, {double size = 14, bool muted = false}) => Text(
      text,
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
      style: TextStyle(
        fontSize: size,
        fontWeight: muted ? FontWeight.w400 : FontWeight.w700,
        color: muted ? NeatieDesign.muted : NeatieDesign.ink,
      ),
    );

Widget _art(
  MusicApi api,
  _Item item,
  double size, {
  String kind = 'track',
  bool circle = false,
}) =>
    ClipRRect(
      borderRadius: BorderRadius.circular(
        circle
            ? size
            : size > 96
                ? 9
                : 6,
      ),
      child: HomeArtwork(api: api, item: item, kind: kind, size: size),
    );

Widget _head(
  BuildContext context,
  String text, {
  Widget? action,
  VoidCallback? onOpen,
  double bottom = 12,
}) {
  final title = Text(
    text,
    style: NeatieDesign.display(
      _window(context) <= 655
          ? 17
          : _window(context) <= 1190
              ? 19
              : 22,
    ).copyWith(fontWeight: FontWeight.w700, letterSpacing: -.8),
  );
  return Padding(
    padding: EdgeInsets.only(bottom: bottom),
    child: ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 34),
      child: Row(
        children: [
          Expanded(
            child:
                onOpen == null ? title : InkWell(onTap: onOpen, child: title),
          ),
          if (action != null) action,
        ],
      ),
    ),
  );
}

Widget _pill(
  String text,
  IconData icon,
  VoidCallback? onTap, {
  bool primary = true,
}) {
  final label = Text(
    text,
    style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700),
  );
  final glyph = Icon(icon, size: 17);
  return primary
      ? FilledButton.icon(
          onPressed: onTap,
          style: FilledButton.styleFrom(
            visualDensity: VisualDensity.standard,
            shape: const StadiumBorder(),
            padding: const EdgeInsets.symmetric(horizontal: 15),
            tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            minimumSize: const Size(0, 38),
          ),
          icon: glyph,
          label: label,
        )
      : TextButton.icon(
          onPressed: onTap,
          style: TextButton.styleFrom(
            foregroundColor: NeatieDesign.muted,
            tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            minimumSize: const Size(0, 34),
          ),
          icon: glyph,
          label: label,
        );
}

class _Lift extends StatefulWidget {
  const _Lift(this.child);
  final Widget child;
  @override
  State<_Lift> createState() => _LiftState();
}

class _LiftState extends State<_Lift> {
  bool over = false;
  @override
  Widget build(BuildContext context) => MouseRegion(
        onEnter: (_) => setState(() => over = true),
        onExit: (_) => setState(() => over = false),
        child: TweenAnimationBuilder<double>(
          tween: Tween(end: over ? 1 : 0),
          curve: const Cubic(.18, .72, .23, 1.35),
          duration: MediaQuery.disableAnimationsOf(context)
              ? Duration.zero
              : const Duration(milliseconds: 260),
          builder: (_, v, child) => Transform.translate(
            offset: Offset(0, -5 * v),
            child: Transform.scale(scale: 1 + .024 * v, child: child),
          ),
          child: widget.child,
        ),
      );
}

// Reserve real, hit-testable space on both sides so moving the pointer
// between a card and its arrow never shifts the page or hides the control.
double _railGutter(BuildContext context) => _window(context) < 600
    ? 0
    : _window(context) < 1190
        ? 32
        : 38;

// The arrows share the row's hover and keyboard focus region. Keep the
// controls out of hit testing when hidden so each visible tile stays usable.
class _Arrows extends StatefulWidget {
  const _Arrows({
    required this.name,
    required this.child,
    required this.move,
    this.onHover,
  });
  final String name;
  final Widget child;
  final ValueChanged<int>? move;
  final ValueChanged<bool>? onHover;
  @override
  State<_Arrows> createState() => _ArrowsState();
}

class _ArrowsState extends State<_Arrows> {
  bool over = false, focused = false;
  void update({bool? hover, bool? focus}) {
    setState(() {
      over = hover ?? over;
      focused = focus ?? focused;
    });
    widget.onHover?.call(over || focused);
  }

  @override
  Widget build(BuildContext context) {
    final visible = over || focused;
    final gutter = widget.move == null ? 0.0 : _railGutter(context);
    final buttonSize = gutter == 0 ? 30.0 : gutter - 6;
    return MouseRegion(
      onEnter: (_) => update(hover: true),
      onExit: (_) => update(hover: false),
      child: Focus(
        canRequestFocus: false,
        onFocusChange: (v) => update(focus: v),
        child: Stack(
          alignment: Alignment.center,
          clipBehavior: Clip.none,
          children: [
            Padding(
              padding: EdgeInsets.symmetric(horizontal: gutter),
              child: widget.child,
            ),
            if (widget.move != null)
              for (final direction in [-1, 1])
                Positioned(
                  left: direction < 0 ? 2 : null,
                  right: direction > 0 ? 2 : null,
                  child: IgnorePointer(
                    ignoring: !visible,
                    child: AnimatedOpacity(
                      opacity: visible ? 1 : 0,
                      duration: MediaQuery.disableAnimationsOf(context)
                          ? Duration.zero
                          : const Duration(milliseconds: 165),
                      child: Material(
                        color: const Color(0xff242521),
                        shape: const CircleBorder(
                          side: BorderSide(color: Color(0x33ffffff)),
                        ),
                        child: IconButton(
                          tooltip:
                              '${direction < 0 ? "Previous" : "Next"} ${widget.name}',
                          padding: EdgeInsets.zero,
                          style: IconButton.styleFrom(
                            tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                            minimumSize: Size.square(buttonSize),
                            maximumSize: Size.square(buttonSize),
                            visualDensity: VisualDensity.standard,
                          ),
                          onPressed: () => widget.move!(direction),
                          icon: Icon(
                            direction < 0
                                ? Icons.chevron_left_rounded
                                : Icons.chevron_right_rounded,
                            size: 20,
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
          ],
        ),
      ),
    );
  }
}

// Build only the current page and neighbours. Long shelves should not
// decode dozens of offscreen covers before playback starts.
class _Rail extends StatefulWidget {
  const _Rail({
    super.key,
    required this.name,
    required this.count,
    required this.columns,
    required this.height,
    required this.item,
    this.rows = 1,
    this.gap = 16,
    this.rowGap = 0,
    this.squareCover = false,
    this.initialPage = 0,
    this.onPage,
  });
  final String name;
  final int count, columns, rows, initialPage;
  final double height, gap, rowGap;
  final bool squareCover;
  final Widget Function(int, double) item;
  final ValueChanged<int>? onPage;
  @override
  State<_Rail> createState() => _RailState();
}

class _RailState extends State<_Rail> {
  int get size => widget.columns * widget.rows;
  int get pages => math.max(1, (widget.count + size - 1) ~/ size);
  late int page = widget.initialPage.clamp(0, pages - 1);
  late final controller = PageController(initialPage: page, keepPage: false);
  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant _Rail old) {
    super.didUpdateWidget(old);
    if (page >= pages) {
      page = pages - 1;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && controller.hasClients) controller.jumpToPage(page);
      });
    }
  }

  void move(int delta) {
    if (!controller.hasClients) return;
    final target = (page + delta) % pages;
    if (MediaQuery.disableAnimationsOf(context)) {
      controller.jumpToPage(target);
      return;
    }
    controller.animateToPage(
      target,
      duration: const Duration(milliseconds: 340),
      curve: Curves.easeOutCubic,
    );
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
        builder: (context, bounds) {
          final gutter = pages > 1 ? _railGutter(context) : 0.0;
          final width = (bounds.maxWidth -
                  2 * gutter -
                  widget.gap * (widget.columns - 1)) /
              widget.columns;
          final rowHeight = widget.height + (widget.squareCover ? width : 0);
          return _Arrows(
            name: widget.name,
            move: pages > 1 ? move : null,
            child: SizedBox(
              height: widget.rows * rowHeight +
                  (widget.rows - 1) * widget.rowGap +
                  14,
              child: PageView.builder(
                controller: controller,
                itemCount: pages,
                onPageChanged: (p) {
                  page = p;
                  widget.onPage?.call(p);
                },
                itemBuilder: (context, p) => Padding(
                  padding: const EdgeInsets.only(top: 8, bottom: 6),
                  child: Column(
                    children: [
                      for (int r = 0; r < widget.rows; r++) ...[
                        if (r > 0) SizedBox(height: widget.rowGap),
                        SizedBox(
                          height: rowHeight,
                          child: Row(
                            children: [
                              for (int c = 0; c < widget.columns; c++) ...[
                                if (c > 0) SizedBox(width: widget.gap),
                                SizedBox(
                                  width: width,
                                  child: p * size + r * widget.columns + c <
                                          widget.count
                                      ? widget.item(
                                          p * size + r * widget.columns + c,
                                          width,
                                        )
                                      : null,
                                ),
                              ],
                            ],
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            ),
          );
        },
      );
}

Widget _heart(_Item item, bool liked, VoidCallback onTap) => IconButton(
      style: IconButton.styleFrom(
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
        minimumSize: const Size(30, 32),
      ),
      constraints: const BoxConstraints.tightFor(width: 30, height: 32),
      padding: EdgeInsets.zero,
      tooltip: '${liked ? "Unlike" : "Like"} ${_name(item)}',
      onPressed: onTap,
      icon: Icon(
        liked ? Icons.favorite_rounded : Icons.favorite_outline_rounded,
        size: 17,
        color: liked ? NeatieDesign.accent : NeatieDesign.muted,
      ),
    );

Widget _song(
  MusicApi api,
  _Item track,
  VoidCallback onPlay, {
  VoidCallback? menu,
  Widget? end,
  bool filled = false,
}) {
  final seconds = trackDurationSeconds(track);
  final time = '${seconds ~/ 60}:${(seconds % 60).toString().padLeft(2, "0")}';
  return Material(
    color: filled ? const Color(0xff20211e) : Colors.transparent,
    borderRadius: BorderRadius.circular(9),
    child: InkWell(
      borderRadius: BorderRadius.circular(9),
      onTap: track['playable'] == false ? null : onPlay,
      onSecondaryTap: menu,
      onLongPress: menu,
      child: LayoutBuilder(
        builder: (context, bounds) {
          final small = bounds.maxWidth < 300;
          return Padding(
            padding: EdgeInsets.all(filled ? 8 : 0),
            child: Row(
              children: [
                _Lift(_art(api, track, small ? 36 : 44)),
                SizedBox(width: small ? 9 : 13),
                Expanded(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _line(_name(track), size: small ? 13 : 14),
                      const SizedBox(height: 3),
                      _line(
                        _artist(track),
                        size: small ? 11.5 : 12.5,
                        muted: true,
                      ),
                    ],
                  ),
                ),
                if (seconds > 0 && !small)
                  Padding(
                    padding: const EdgeInsets.only(left: 8),
                    child: _line(time, size: 12, muted: true),
                  ),
                if (end != null)
                  end
                else if (menu != null)
                  IconButton(
                    tooltip: 'Options for ${_name(track)}',
                    onPressed: menu,
                    icon: const Icon(Icons.more_horiz, size: 18),
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints.tightFor(
                      width: 32,
                      height: 40,
                    ),
                  ),
              ],
            ),
          );
        },
      ),
    ),
  );
}

Widget _pair(
  Widget left,
  Widget right, {
  int a = 1,
  int b = 1,
  double gap = 22,
}) =>
    Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(flex: a, child: left),
        SizedBox(width: gap),
        Expanded(
          flex: b,
          child: Container(
            padding: EdgeInsets.only(left: gap),
            decoration: const BoxDecoration(
              border: Border(left: BorderSide(color: NeatieDesign.line)),
            ),
            child: right,
          ),
        ),
      ],
    );

class _Featured extends StatelessWidget {
  const _Featured(this.state);
  final _HomeAlbumHeroState state;
  @override
  Widget build(BuildContext context) {
    final widget = state.widget;
    final albums = widget.albums;
    final wide = _window(context) > 1190;
    final scale = _scale(context);
    final multiple = albums.length > 1;
    return _Arrows(
      name: 'featured albums',
      onHover: (v) {
        state.hovering = v;
        state._schedule();
      },
      move: multiple
          ? (d) => state._go(
                state.index + d < 0 ? albums.length - 1 : state.index + d,
              )
          : null,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(16),
        child: ColoredBox(
          color: NeatieDesign.raised,
          child: SizedBox(
            height: (wide
                    ? 284.0
                    : _window(context) <= 740
                        ? 214.0
                        : 230.0) *
                scale,
            child: Stack(
              children: [
                Positioned.fill(
                  child: PageView.builder(
                    controller: state.controller,
                    itemCount: albums.length + (multiple ? 1 : 0),
                    onPageChanged: state.changed,
                    itemBuilder: (context, i) {
                      final item = albums[i % albums.length];
                      final title = _name(item);
                      return LayoutBuilder(
                        builder: (context, bounds) {
                          final size = wide
                              ? math.min(170.0, bounds.maxWidth * .38)
                              : _window(context) <= 740
                                  ? 136.0
                                  : 155.0;
                          final art = _Lift(
                            ArtworkOpen(
                              onOpen: (r) => widget.onArtworkOpen != null
                                  ? widget.onArtworkOpen!(item, r)
                                  : widget.onOpen(item),
                              child: _art(
                                widget.api,
                                item,
                                size,
                                kind: 'album',
                              ),
                            ),
                          );
                          final details = Expanded(
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                InkWell(
                                  onTap: () => widget.onOpen(item),
                                  child: Text(
                                    title,
                                    maxLines: 2,
                                    overflow: TextOverflow.ellipsis,
                                    style: NeatieDesign.display(
                                      wide
                                          ? (bounds.maxWidth * .065)
                                              .clamp(22, 34)
                                              .toDouble()
                                          : 26,
                                    ).copyWith(fontWeight: FontWeight.w800),
                                  ),
                                ),
                                const SizedBox(height: 6),
                                Text(_artist(item),
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(
                                        fontSize: 14,
                                        fontWeight: FontWeight.w400)),
                                const SizedBox(height: 14),
                                _pill(
                                  'Play album',
                                  Icons.play_arrow_rounded,
                                  () => widget.onPlay(item),
                                ),
                              ],
                            ),
                          );
                          return Stack(
                            fit: StackFit.expand,
                            children: [
                              Positioned.fill(
                                child: ImageFiltered(
                                  imageFilter: ui.ImageFilter.blur(
                                    sigmaX: 23,
                                    sigmaY: 23,
                                  ),
                                  child: Opacity(
                                    opacity: .58,
                                    child: ArtworkImage(
                                      urls: widget.api.artworkUrls(
                                        item,
                                        'album',
                                      ),
                                      backdrop: true,
                                      width: bounds.maxWidth,
                                      height: bounds.maxHeight,
                                    ),
                                  ),
                                ),
                              ),
                              const Positioned.fill(
                                child: DecoratedBox(
                                  decoration: BoxDecoration(
                                    gradient: LinearGradient(
                                      colors: [
                                        Color(0xd5191817),
                                        Color(0x27191817),
                                      ],
                                    ),
                                  ),
                                ),
                              ),
                              Padding(
                                padding: EdgeInsets.symmetric(
                                  horizontal: bounds.maxWidth < 400 ? 16 : 24,
                                ),
                                child: Row(
                                  children: [
                                    if (wide) details else art,
                                    SizedBox(
                                      width: bounds.maxWidth < 400 ? 12 : 20,
                                    ),
                                    if (wide) art else details,
                                  ],
                                ),
                              ),
                            ],
                          );
                        },
                      );
                    },
                  ),
                ),
                Positioned(
                  top: 20,
                  left: wide
                      ? 24
                      : _window(context) <= 740
                          ? 180
                          : 199,
                  child: const Text(
                    'FEATURED ALBUMS',
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w800,
                      letterSpacing: 2,
                      color: NeatieDesign.accent,
                    ),
                  ),
                ),
                if (multiple) ...[
                  Positioned(
                    left: wide
                        ? 18
                        : _window(context) <= 740
                            ? 180
                            : 199,
                    right: 60,
                    bottom: 5,
                    child: Row(
                      children: [
                        for (int k = 0; k < math.min(albums.length, 7); k++)
                          Flexible(
                            child: Tooltip(
                              message: 'Show album ${k + 1}',
                              child: InkWell(
                                onTap: () => state._go(k),
                                child: SizedBox(
                                  height: 30,
                                  width: 22,
                                  child: Center(
                                    child: Container(
                                      width: state.index == k ? 16 : 6,
                                      height: 6,
                                      decoration: BoxDecoration(
                                        color: state.index == k
                                            ? NeatieDesign.accent
                                            : Colors.white54,
                                        borderRadius: BorderRadius.circular(6),
                                      ),
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ),
                  Positioned(
                    right: 10,
                    bottom: 4,
                    child: IconButton(
                      tooltip: state.paused
                          ? 'Start album rotation'
                          : 'Pause album rotation',
                      onPressed: state.toggleRotation,
                      icon: Icon(
                        state.paused
                            ? Icons.play_arrow_rounded
                            : Icons.pause_rounded,
                        size: 16,
                      ),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

Widget _desktopMix(
  BuildContext context,
  _ListeningMixShelfState state,
  List<_Item> matches,
  List<_Item> playable,
  List<String> filters,
  String? active,
  ValueChanged<String?> select,
  bool loading,
) {
  final count = matches.length + (loading ? 1 : 0);
  final widget = state.widget;
  final compact = state._compact;
  final scale = _scale(context);
  return LayoutBuilder(
    builder: (context, bounds) {
      final columns = compact
          ? (bounds.maxWidth < 850 ? 2 : 3)
          : math.max(2, ((bounds.maxWidth + 16) / 176).round());
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _head(
            context,
            widget.title,
            action: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Tooltip(
                  message: compact ? 'Cover grid' : 'Compact list',
                  child: OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(
                      visualDensity: VisualDensity.standard,
                      shape: const StadiumBorder(),
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                      minimumSize: const Size(0, 36),
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    ),
                    onPressed: state.toggleView,
                    icon: Icon(
                      compact
                          ? Icons.grid_view_rounded
                          : Icons.format_list_bulleted_rounded,
                      size: 17,
                    ),
                    label: Text(compact ? 'Grid' : 'List'),
                  ),
                ),
                const SizedBox(width: 10),
                _pill(
                  'Surprise me',
                  Icons.shuffle_rounded,
                  playable.isEmpty ? null : () => state._surprise(playable),
                ),
              ],
            ),
          ),
          if (filters.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: Wrap(
                spacing: _window(context) <= 940 ? 6 : 8,
                runSpacing: 6,
                children: [
                  for (final f in <String?>[null, ...filters])
                    ChoiceChip(
                      visualDensity: VisualDensity.standard,
                      label: Text(
                        f == null ? 'All' : state._label(f),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      labelStyle: TextStyle(
                        color: active == f
                            ? NeatieDesign.background
                            : NeatieDesign.ink,
                      ),
                      showCheckmark: false,
                      selectedColor: NeatieDesign.ink,
                      selected: active == f,
                      backgroundColor: NeatieDesign.surface,
                      materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      onSelected: (v) => select(v ? f : null),
                    ),
                ],
              ),
            ),
          _Rail(
            key: ValueKey((active, compact)),
            name: 'recommendations',
            count: count,
            columns: columns,
            rows: compact
                ? math.min(4, (count + columns - 1) ~/ columns)
                : 1,
            height: 60 * scale,
            squareCover: !compact,
            item: (i, width) {
              if (i == matches.length) return const _MixLoadingTile();
              final item = matches[i];
              if (compact)
                return _song(
                  widget.api,
                  item,
                  () => widget.onPlay(item),
                  menu: () => widget.onMenu(item),
                  end: _heart(
                    item,
                    widget.isLiked(item),
                    () => widget.onLike(item),
                  ),
                );
              final seconds = trackDurationSeconds(item);
              final reason = widget.caption(item);
              final cover = _Lift(
                Stack(
                  children: [
                    _art(widget.api, item, width),
                    if (seconds > 0)
                      Positioned(
                        right: 7,
                        bottom: 8,
                        child: Container(
                          decoration: BoxDecoration(
                            color: Colors.black87,
                            borderRadius: BorderRadius.circular(4),
                          ),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 6,
                            vertical: 3,
                          ),
                          child: _line(
                            '${seconds ~/ 60}:${(seconds % 60).toString().padLeft(2, "0")}',
                            size: 11,
                          ),
                        ),
                      ),
                  ],
                ),
              );
              return InkWell(
                onTap: item['playable'] == false
                    ? null
                    : () => widget.onPlay(item),
                onSecondaryTap: () => widget.onMenu(item),
                onLongPress: () => widget.onMenu(item),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Tooltip(
                      message: [
                        _name(item),
                        if (reason != null) reason,
                      ].join(' · '),
                      child: cover,
                    ),
                    const SizedBox(height: 4),
                    Row(
                      children: [
                        Expanded(child: _line(_name(item))),
                        _heart(
                          item,
                          widget.isLiked(item),
                          () => widget.onLike(item),
                        ),
                      ],
                    ),
                    _line(_artist(item), size: 12.5, muted: true),
                  ],
                ),
              );
            },
          ),
        ],
      );
    },
  );
}

Widget _desktopQuick(BuildContext context, _QuickPlayShelfState state) {
  final widget = state.widget;
  return Column(
    children: [
      _head(
        context,
        'Quick Play',
        action: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            _pill(
              'Play all',
              Icons.play_arrow_rounded,
              widget.onPlayAll,
              primary: false,
            ),
            if (state._count > 1)
              _line(
                '${state._page + 1} / ${state._count}',
                size: 12,
                muted: true,
              ),
          ],
        ),
      ),
      _Rail(
        name: 'Quick Play page',
        count: widget.tracks.length,
        columns: 2,
        rows: 4,
        gap: 12,
        rowGap: 8,
        height: 60 * _scale(context),
        initialPage: state._page,
        onPage: state.changePage,
        item: (i, w) => _song(
          widget.api,
          widget.tracks[i],
          () => widget.onPlay(widget.tracks[i]),
          menu: () => widget.onMenu(widget.tracks[i]),
          filled: true,
        ),
      ),
    ],
  );
}

class DesktopHome extends StatelessWidget {
  const DesktopHome({
    super.key,
    this.mobile = false,
    required this.api,
    required this.rows,
    required this.featured,
    required this.quick,
    required this.likes,
    required this.community,
    required this.onMenu,
    required this.onPlay,
    required this.onLike,
    required this.isLiked,
    required this.open,
    required this.playLikes,
    required this.openLikes,
    required this.shuffleLikes,
    required this.renderRow,
    required this.openShelf,
    required this.communityFallback,
  });
  List<_Item> maps(dynamic data) =>
      data is List ? data.whereType<_Item>().toList() : const [];
  final MusicApi api;
  final List<_Item> rows, likes, community;
  final Widget? featured, quick, communityFallback;
  final ValueChanged<_Item> onMenu, onLike, openShelf;
  final bool Function(_Item) isLiked;
  final void Function(_Item, List<_Item>, int) onPlay;
  final void Function(String, _Item) open;
  final ValueChanged<int> playLikes;
  final VoidCallback openLikes, shuffleLikes;
  final Widget Function(_Item) renderRow;
  final bool mobile;
  @override
  Widget build(BuildContext context) {
    if (mobile) return _MobileHome(this);
    final win = _window(context), scale = _scale(context);
    final gap = win > 1450
        ? win * .022
        : win < 740
            ? 14.0
            : 20.0;
    final byKind = {
      for (final r in rows)
        if (maps(r['items']).isNotEmpty) r['kind']: r,
    };
    List<_Item> items(String k) => maps(byKind[k]?['items']);
    final parts = <Widget>[];
    Widget stacked(List<Widget> blocks) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final (i, block) in blocks.indexed) ...[
              if (i > 0) const SizedBox(height: 24),
              block,
            ],
          ],
        );
    Widget join(List<Widget> blocks, {int a = 1, int b = 1}) =>
        blocks.length < 2
            ? stacked(blocks)
            : _pair(blocks.first, blocks.last, a: a, b: b, gap: gap);
    Widget section(
      String title,
      Widget body, {
      VoidCallback? tap,
      Widget? action,
      double headingGap = 12,
    }) =>
        Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _head(context, title,
                onOpen: tap, action: action, bottom: headingGap),
            body,
          ],
        );
    final history = <Widget>[
      for (final k in ['jump_back_in', 'rediscover'])
        if (MusicApi.tracks(byKind[k]?['items']) case final tracks
            when tracks.isNotEmpty)
          section(
            k == 'jump_back_in' ? 'Recently played' : 'Rediscover',
            _Rail(
              name: k == 'jump_back_in' ? 'recently played' : 'rediscover',
              count: tracks.length,
              columns: 1,
              rows: 4,
              height: (win <= 940 ? 54 : 60) * scale,
              item: (i, w) {
                return _song(
                  api,
                  tracks[i],
                  () => onPlay(byKind[k]!, tracks, i),
                  menu: () => onMenu(tracks[i]),
                );
              },
            ),
            tap: () => openShelf(byKind[k]!),
            headingGap: 0,
          ),
    ];
    if (featured != null && win > 1190 && history.isNotEmpty) {
      parts.add(
        _pair(
          featured!,
          join(history),
          a: 11,
          b: history.length == 2 ? 21 : 11,
          gap: gap,
        ),
      );
    } else {
      if (featured != null) parts.add(featured!);
      if (history.isNotEmpty) parts.add(join(history));
    }
    if (byKind['because_you_played'] case final row?) parts.add(renderRow(row));
    Widget collections(String title, List<_Item> data, String kind) {
      final community = kind == 'community';
      final columns = win <= 740
          ? 2
          : win <= 1190
              ? 3
              : win <= 1450 || community
                  ? 4
                  : 5;
      final artSize = win <= 940
          ? 48.0
          : win <= 1450
              ? 54.0
              : community
                  ? 68.0
                  : 76.0;
      return section(
        title,
        _Rail(
          name: title,
          count: data.length,
          columns: columns,
          height: math.max(artSize + 18, 60 * scale),
          gap: win <= 940 ? 10 : 16,
          item: (i, w) {
            final item = data[i];
            final sub = community
                ? "${item['author'] ?? ''}"
                : "${item['subtitle'] ?? item['description'] ?? item['artist'] ?? ''}";
            final count = maps(item['tracks'] ?? item['items']).length;
            return _Lift(
              Material(
                color: const Color(0xff20211e),
                borderRadius: BorderRadius.circular(11),
                child: InkWell(
                  onTap: () => open(kind, item),
                  child: Padding(
                    padding: EdgeInsets.all(win <= 940 ? 7 : 9),
                    child: Row(
                      children: [
                        if ((kind == 'mix'
                                ? MixCoverDesign.fromItem(item)
                                : null)
                            case final design?)
                          ClipRRect(
                            borderRadius: BorderRadius.circular(6),
                            child: Image.asset(
                              'assets/mix_covers/${design.asset}.webp',
                              width: artSize,
                              height: artSize,
                              fit: BoxFit.cover,
                            ),
                          )
                        else
                          _art(api, item, artSize, kind: kind),
                        SizedBox(width: win < 1190 ? 8 : 14),
                        Expanded(
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              _line(_name(item), size: win < 1190 ? 13 : 14),
                              const SizedBox(height: 4),
                              _line(
                                sub.isNotEmpty
                                    ? sub
                                    : count > 0
                                        ? '$count songs'
                                        : '',
                                size: 12,
                                muted: true,
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            );
          },
        ),
      );
    }

    if (items('made_for_you').isNotEmpty)
      parts.add(collections('Mixes for you', items('made_for_you'), 'mix'));
    final listening = [
      if (quick != null) quick!,
      if (likes.isNotEmpty)
        section(
          'Your likes',
          _Rail(
            name: 'likes',
            count: likes.length,
            columns: win <= 940 ? 2 : 1,
            rows: win <= 940 ? 2 : 4,
            height: 64 * scale,
            item: (i, w) => _song(
              api,
              likes[i],
              () => playLikes(i),
              end: _heart(likes[i], true, () => onLike(likes[i])),
            ),
          ),
          tap: openLikes,
          action: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (win > 940 && win < 1360 || scale > 1.15)
                IconButton(
                  tooltip: 'Shuffle your likes',
                  onPressed: shuffleLikes,
                  icon: const Icon(Icons.shuffle_rounded, size: 18),
                )
              else ...[
                _line('${likes.length} songs', size: 12, muted: true),
                _pill(
                  'Shuffle',
                  Icons.shuffle_rounded,
                  shuffleLikes,
                  primary: false,
                ),
              ],
            ],
          ),
        ),
    ];
    if (listening.isNotEmpty)
      parts.add(
        win <= 940 ? stacked(listening) : join(listening, a: 21, b: 10),
      );
    final pick = MusicApi.tracks(byKind['todays_pick']?['items']).firstOrNull;
    final albums = items('recommended_albums');
    final paired = win > 1190 && pick != null && albums.isNotEmpty;
    final pickSize = (win * .1).clamp(112.0, 174.0).toDouble();
    final pickHeight = math.max(pickSize, 164 * scale) + 36;
    final library = [
      if (pick != null)
        section(
          'Today’s Pick',
          Padding(
            padding: paired
                ? const EdgeInsets.only(top: 8, bottom: 6)
                : EdgeInsets.zero,
            child: ConstrainedBox(
              constraints: BoxConstraints(minHeight: paired ? pickHeight : 0),
              child: _pick(context, pick, pickSize),
            ),
          ),
        ),
      if (albums.isNotEmpty)
        section(
          'Recommended albums',
          LayoutBuilder(
            builder: (context, b) {
              // Add columns on wide screens instead of enlarging the covers.
              final cover = pickHeight - 58 * scale;
              final available = b.maxWidth - 2 * _railGutter(context);
              final columns =
                  math.max(2, ((available + 16) / (cover + 16)).floor());
              return _Rail(
                name: 'recommended albums',
                count: albums.length,
                columns: columns,
                height: pickHeight,
                item: (i, w) {
                  final item = albums[i];
                  return InkWell(
                    key: ValueKey('home-album-$i'),
                    onTap: () => open('album', item),
                    child: Align(
                      alignment: Alignment.topCenter,
                      child: SizedBox(
                        width: math.min(w, cover),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            _Lift(_art(api, item, math.min(w, cover),
                                kind: 'album')),
                            const SizedBox(height: 10),
                            _line(_name(item)),
                            const SizedBox(height: 4),
                            _line(_artist(item), size: 12, muted: true),
                          ],
                        ),
                      ),
                    ),
                  );
                },
              );
            },
          ),
          tap: () => openShelf(byKind['recommended_albums']!),
        ),
    ];
    if (library.isNotEmpty)
      parts.add(win > 1190 ? join(library, a: 12, b: 17) : stacked(library));
    final artists = items('recommended_artists');
    final rising = MusicApi.tracks(items('trending'));
    final viral = MusicApi.tracks(items('tiktok_trending'));
    final charts = join([
      if (rising.isNotEmpty)
        section(
          byKind['trending']?['id'] == 'global-daily' ? 'Trending Now · Global' : _trendTitle(rising),
          _Rail(
            name: 'rising',
            count: rising.length,
            columns: 1,
            rows: 5,
            height: 56 * scale,
            item: (i, w) => Tooltip(
              message: '${rising[i]['rise']?['reason'] ?? 'Daily music chart'}',
              child: _song(api, rising[i], () => onPlay(byKind['trending']!, rising, i),
                  end: _heart(rising[i], isLiked(rising[i]), () => onLike(rising[i]))),
            ),
          ),
          tap: () => openShelf(byKind['trending']!),
        ),
      if (viral.isNotEmpty)
        section('Viral on TikTok', _Rail(
          name: 'viral', count: viral.length, columns: 1, rows: 5, height: 56 * scale,
          item: (i, w) => _song(api, viral[i], () => onPlay(byKind['tiktok_trending']!, viral, i),
              end: _heart(viral[i], isLiked(viral[i]), () => onLike(viral[i]))),
        ), tap: () => openShelf(byKind['tiktok_trending']!))
      else
        _viralPreview(context),
    ]);
    if (artists.isNotEmpty) {
      final artistSection = section(
        'Artists to explore',
        _Rail(
          name: 'artists',
          count: artists.length,
          columns: win > 1190
              ? 3
              : win <= 655
                  ? 3
                  : win <= 740
                      ? 4
                      : win <= 940
                          ? 5
                          : 6,
          rows: win > 1190 ? 2 : 1,
          height: 102 + 32 * scale,
          item: (i, w) => InkWell(
            onTap: () => open('artist', artists[i]),
            child: Column(
              children: [
                _Lift(
                  _art(
                    api,
                    artists[i],
                    math.min(w * .85, win <= 1450 ? 74.0 : 85.0),
                    kind: 'artist',
                    circle: true,
                  ),
                ),
                const SizedBox(height: 10),
                _line(_name(artists[i]), size: 13),
              ],
            ),
          ),
        ),
        tap: () => openShelf(byKind['recommended_artists']!),
      );
      parts.add(
        win > 1190
            ? _pair(charts, artistSection, a: 20, b: 11, gap: gap)
            : stacked([charts, artistSection]),
      );
    } else {
      parts.add(charts);
    }
    for (final row in rows) {
      if ('${row['kind']}'.startsWith('adaptive_discovery_') &&
          maps(row['items']).isNotEmpty) parts.add(renderRow(row));
    }
    if (items('public_charts').isNotEmpty) {
      parts.add(collections('Charts', items('public_charts'), 'mix'));
    }
    if (community.isNotEmpty) {
      parts.add(collections('Community playlists', community, 'community'));
    } else if (communityFallback != null) {
      parts.add(communityFallback!);
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final (i, part) in parts.indexed) ...[
          if (i > 0) SizedBox(height: win <= 940 ? 22 : 27),
          part,
        ],
      ],
    );
  }

  Widget _pick(BuildContext context, _Item raw, double size) {
    final item = normalizeTrack(raw);
    final row = rows.firstWhere((r) => r['kind'] == 'todays_pick');
    return ClipRRect(
      key: const ValueKey('home-pick'),
      borderRadius: BorderRadius.circular(14),
      child: Stack(
        alignment: Alignment.centerLeft,
        children: [
          Positioned.fill(
            child: ImageFiltered(
              imageFilter: ui.ImageFilter.blur(sigmaX: 26, sigmaY: 26),
              child: Opacity(
                opacity: .56,
                child: ArtworkImage(
                  urls: api.artworkUrls(item, 'track'),
                  backdrop: true,
                  width: 560,
                  height: 220,
                ),
              ),
            ),
          ),
          const Positioned.fill(
            child: DecoratedBox(
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  colors: [Color(0x11151614), Color(0xc4151614)],
                ),
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(18),
            child: Row(
              children: [
                _Lift(_art(api, item, size)),
                const SizedBox(width: 18),
                Expanded(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      if (item['related_to_artist'] case final String artist)
                        Text(
                          'BECAUSE YOU PLAYED ${artist.toUpperCase()}',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: NeatieDesign.eyebrow.copyWith(
                            color: NeatieDesign.accent,
                          ),
                        ),
                      const SizedBox(height: 8),
                      Text(
                        _name(item),
                        style: NeatieDesign.display(
                          _window(context) > 1450 ? 32 : 23,
                        ),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                      const SizedBox(height: 5),
                      _line(_artist(item)),
                      const SizedBox(height: 14),
                      Wrap(
                        crossAxisAlignment: WrapCrossAlignment.center,
                        spacing: 10,
                        children: [
                          _pill(
                            'Play',
                            Icons.play_arrow_rounded,
                            item['playable'] == false
                                ? null
                                : () => onPlay(
                                      row,
                                      MusicApi.tracks(row['items']),
                                      0,
                                    ),
                          ),
                          _heart(item, isLiked(item), () => onLike(item)),
                        ],
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  // Temporary illustrative charts, deliberately detached from every playback source.
  Widget _viralPreview(BuildContext context) {
    const title = 'Viral on TikTok';
    const samples = [
      ('Take Me Back', 'The Wilds'),
      ('Good Days', 'Aster'),
      ('Northern Lights', 'Blue Cinema'),
      ('All Night', 'Bloom'),
      ('Wide Awake', 'Haze'),
    ];
    const covers = [
      'rock',
      'trending',
      'alternative-rock',
      'rnb',
      'weekly-global',
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _head(context, title),
        _line('TEMPORARY PLACEHOLDERS', size: 10, muted: true),
        for (int n = 0; n < 5; n++)
          Builder(
            builder: (context) {
              final i = n;
              return SizedBox(
                height: 56 * _scale(context),
                child: Row(
                  children: [
                    _line('0${n + 1}', size: 12, muted: true),
                    const SizedBox(width: 10),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(6),
                      child: Image.asset(
                        'assets/mix_covers/${covers[i]}.webp',
                        width: 40,
                        height: 40,
                        fit: BoxFit.cover,
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          _line(samples[i].$1),
                          _line(samples[i].$2, size: 12, muted: true),
                        ],
                      ),
                    ),
                  ],
                ),
              );
            },
          ),
      ],
    );
  }
}
