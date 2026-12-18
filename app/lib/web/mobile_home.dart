part of 'home_widgets.dart';

double mobileHomePadding(BuildContext context) =>
    (_window(context) * .046).clamp(14.0, 23.0).toDouble();

const _peach = NeatieDesign.accent;

class MobileHomeHeader extends StatelessWidget {
  const MobileHomeHeader({
    super.key,
    required this.initials,
    required this.onSearch,
    required this.onAccount,
  });
  final String initials;
  final VoidCallback onSearch, onAccount;

  @override
  Widget build(BuildContext context) {
    final inset = mobileHomePadding(context);
    return SizedBox(
        height: 62,
        child: Padding(
          padding: EdgeInsets.symmetric(horizontal: inset - 7),
          child: Row(children: [
            IconButton(
                tooltip: 'Open navigation',
                icon: const Icon(Icons.menu_rounded, size: 20),
                onPressed: Scaffold.of(context).openDrawer),
            const SizedBox(width: 5),
            for (final h in [9.0, 21.0, 15.0, 9.0])
              Container(
                  width: 3,
                  height: h,
                  margin: const EdgeInsets.only(right: 2),
                  decoration: BoxDecoration(
                      color: _peach, borderRadius: BorderRadius.circular(3))),
            const SizedBox(width: 6),
            Expanded(
                child: Align(
                    alignment: Alignment.centerLeft,
                    child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text('neatie',
                            style: NeatieDesign.display(22).copyWith(
                                fontWeight: FontWeight.w800,
                                letterSpacing: -1.2))))),
            IconButton(
                tooltip: 'Search',
                icon: const Icon(Icons.search_rounded, size: 21),
                onPressed: onSearch),
            IconButton(
                tooltip: 'Account',
                onPressed: onAccount,
                icon: CircleAvatar(
                    radius: 15,
                    backgroundColor: _peach,
                    foregroundColor: NeatieDesign.background,
                    child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text(initials,
                            style: const TextStyle(
                                fontSize: 11, fontWeight: FontWeight.w800))))),
          ]),
        ));
  }
}

Widget _phoneText(String text, double size,
        {bool muted = false,
        bool bold = true,
        Color? color,
        double? spacing}) =>
    Text(text,
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: TextStyle(
            fontSize: size,
            height: 1.25,
            color:
                color ?? (muted ? const Color(0xffb5b4ac) : NeatieDesign.ink),
            letterSpacing: spacing ?? (size >= 18 ? -.7 : -.25),
            fontWeight: !bold
                ? FontWeight.w500
                : size >= 18
                    ? const FontWeight(750)
                    : FontWeight.w700));

Widget _identityText(_Item item, {String? subtitle, double size = 13}) =>
    Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _phoneText(_name(item), size),
          const SizedBox(height: 4),
          _phoneText(subtitle ?? _artist(item), size - 1.2,
              muted: true, bold: false)
        ]);

Widget _mobileAction(String label, IconData icon, VoidCallback? onTap,
        {bool filled = false}) =>
    TextButton.icon(
        onPressed: onTap,
        style: TextButton.styleFrom(
          backgroundColor: filled ? _peach : null,
          foregroundColor: filled ? NeatieDesign.background : _peach,
          padding: EdgeInsets.symmetric(horizontal: filled ? 12 : 0),
          minimumSize: const Size(0, 32),
          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
          visualDensity: VisualDensity.standard,
          iconAlignment: IconAlignment.start,
        ),
        icon: Icon(icon, size: 16),
        label: Text(label,
            style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12)));

Widget _mobilePanel(MusicApi api, _Item item, String kind, Widget child) =>
    ClipRRect(
        borderRadius: BorderRadius.circular(15),
        child: Stack(children: [
          Positioned.fill(
              child: ImageFiltered(
                  imageFilter: ui.ImageFilter.blur(sigmaX: 26, sigmaY: 26),
                  child: ArtworkImage(
                      width: 200,
                      height: 200,
                      urls: api.artworkUrls(item, kind),
                      backdrop: true))),
          Positioned.fill(
              child: DecoratedBox(
                  decoration: BoxDecoration(
                      gradient: LinearGradient(
                          colors: kind == 'album'
                              ? const [
                                  Color(0xe620211e),
                                  Color(0xad242420),
                                  Color(0x3b564b42)
                                ]
                              : const [
                                  Color(0x77161715),
                                  Color(0xf0151614),
                                  Color(0xa5161715)
                                ])))),
          child,
        ]));

Widget _mobileFeatured(BuildContext context, _HomeAlbumHeroState state) {
  final widget = state.widget;
  final albums = widget.albums;
  final multi = albums.length > 1;
  final scale = _scale(context);
  final h = (_window(context) * .46).clamp(165.0, 215.0).toDouble() +
      130 * (scale - 1);
  return LayoutBuilder(builder: (context, bounds) {
    final size = math.min(bounds.maxWidth * .36, h - 36);
    final inset = math.min(bounds.maxWidth * .05, 22.0);
    return SizedBox(
        height: h,
        child: Stack(children: [
          Positioned.fill(
              child: NotificationListener<ScrollNotification>(
                  onNotification: (event) {
                    if (event is ScrollStartNotification &&
                        event.dragDetails != null) {
                      state.interacting = true;
                      state._schedule();
                    } else if (event is ScrollEndNotification &&
                        state.interacting) {
                      state.interacting = false;
                      state._settleLoop();
                    }
                    return false;
                  },
                  child: PageView.builder(
                      controller: state.controller,
                      onPageChanged: state.changed,
                      itemCount: albums.length + (multi ? 1 : 0),
                      itemBuilder: (context, i) {
                        final album = albums[i % albums.length];
                        return _mobilePanel(
                            widget.api,
                            album,
                            'album',
                            InkWell(
                                onTap: () => widget.onOpen(album),
                                child: Padding(
                                    padding:
                                        EdgeInsets.symmetric(horizontal: inset),
                                    child: Row(children: [
                                      Expanded(
                                          child: Column(
                                              crossAxisAlignment:
                                                  CrossAxisAlignment.start,
                                              children: [
                                            SizedBox(height: h * .10),
                                            _phoneText('FEATURED ALBUMS', 9,
                                                color: _peach, spacing: 1.4),
                                            SizedBox(height: h * .07),
                                            _phoneText(_name(album), 26,
                                                spacing: -1.2),
                                            const SizedBox(height: 2),
                                            _phoneText(_artist(album), 12,
                                                bold: false),
                                            SizedBox(height: h * .07),
                                            Align(
                                                alignment: Alignment.centerLeft,
                                                child: FittedBox(
                                                    fit: BoxFit.scaleDown,
                                                    child: Tooltip(
                                                        message: 'Play album',
                                                        child: _mobileAction(
                                                            'Play album',
                                                            Icons.play_arrow,
                                                            () => widget
                                                                .onPlay(album),
                                                            filled: true)))),
                                          ])),
                                      const SizedBox(width: 12),
                                      ArtworkOpen(
                                          onOpen: (rect) =>
                                              widget.onArtworkOpen != null
                                                  ? widget.onArtworkOpen!(
                                                      album, rect)
                                                  : widget.onOpen(album),
                                          child: _art(widget.api, album, size,
                                              kind: 'album')),
                                    ]))));
                      }))),
          if (multi)
            Positioned(
                left: inset - 3,
                right: size + inset,
                bottom: 0,
                child: Row(children: [
                  Expanded(
                      child: Align(
                          alignment: Alignment.centerLeft,
                          child: FittedBox(
                              fit: BoxFit.scaleDown,
                              child: Row(children: [
                                for (int i = 0; i < albums.length; i++)
                                  InkWell(
                                      onTap: () => state._go(i),
                                      child: Semantics(
                                          button: true,
                                          selected: i == state.index,
                                          label: 'Album ${i + 1}',
                                          child: Padding(
                                              padding:
                                                  const EdgeInsets.symmetric(
                                                      horizontal: 5,
                                                      vertical: 12),
                                              child: Container(
                                                  height: 5,
                                                  width:
                                                      i == state.index ? 17 : 5,
                                                  decoration: BoxDecoration(
                                                      borderRadius:
                                                          BorderRadius.circular(
                                                              3),
                                                      color: i == state.index
                                                          ? _peach
                                                          : Colors.white38))))),
                              ])))),
                  if (!state.reducedMotion)
                    IconButton(
                        onPressed: state.toggleRotation,
                        icon: Icon(
                            state.paused
                                ? Icons.play_arrow_rounded
                                : Icons.pause_rounded,
                            size: 16),
                        tooltip:
                            state.paused ? 'Resume rotation' : 'Pause rotation')
                ])),
        ]));
  });
}

Widget _mobileSection(String title, Widget body,
        {VoidCallback? open, Widget? action, double gap = 10}) =>
    Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 34),
          child: Row(children: [
            Expanded(
                child: Semantics(
                    header: true,
                    child: InkWell(
                        onTap: open,
                        child: Align(
                            alignment: Alignment.centerLeft,
                            child: FittedBox(
                                fit: BoxFit.scaleDown,
                                child: _phoneText(title, 18.1)))))),
            if (action != null) action,
          ])),
      SizedBox(height: gap),
      body,
    ]);

// A page is built on demand. Only its visible covers need to be decoded.
Widget _mobilePages(BuildContext context,
    {required int count,
    required IndexedWidgetBuilder tile,
    int rows = 4,
    int columns = 1,
    double height = 54,
    double rowGap = 0,
    double gap = 8,
    Key? key,
    PageController? controller,
    ValueChanged<int>? onPage}) {
  final perPage = rows * columns;
  final currentRows = math.min(rows, (count + columns - 1) ~/ columns);
  height = math.max(height, 44 * _scale(context));
  if (count == 0) return const SizedBox.shrink();
  return SizedBox(
      height: currentRows * height + (currentRows - 1) * rowGap,
      child: PageView.builder(
          key: key,
          controller: controller,
          onPageChanged: onPage,
          itemCount: (count + perPage - 1) ~/ perPage,
          itemBuilder: (context, page) => Column(spacing: rowGap, children: [
                for (int r = 0; r < currentRows; r++)
                  SizedBox(
                      height: height,
                      child: Row(spacing: gap, children: [
                        for (int c = 0; c < columns; c++)
                          Expanded(
                              child: page * perPage + r * columns + c < count
                                  ? tile(
                                      context, page * perPage + r * columns + c)
                                  : const SizedBox.shrink())
                      ]))
              ])));
}

String _phoneDuration(_Item item) {
  final seconds = trackDurationSeconds(item);
  return seconds <= 0
      ? ''
      : '${seconds ~/ 60}:${(seconds % 60).toString().padLeft(2, "0")}';
}

Widget _phoneTrack(
        MusicApi api, _Item item, VoidCallback play, VoidCallback menu,
        {bool dense = false, Widget? trailing, int? rank}) =>
    InkWell(
        onTap: item['playable'] == false ? null : play,
        onLongPress: menu,
        child: Row(children: [
          if (rank != null)
            SizedBox(
                width: 30,
                child: _phoneText(rank.toString().padLeft(2, '0'), 12,
                    color: _peach)),
          _art(api, item, dense ? 40 : 41),
          const SizedBox(width: 10),
          Expanded(child: _identityText(item)),
          if (!dense) ...[
            const SizedBox(width: 4),
            _phoneText(_phoneDuration(item), 11, bold: false, muted: true),
            const SizedBox(width: 8),
            trailing ??
                IconButton(
                    tooltip: 'Options for ${_name(item)}',
                    icon: const Icon(Icons.more_horiz, size: 18),
                    onPressed: menu),
          ]
        ]));

Widget _mobileQuick(BuildContext context, _QuickPlayShelfState state) {
  final w = state.widget;
  return _mobileSection(
      'Quick Play',
      _mobilePages(context,
          count: w.tracks.length,
          controller: state._controller,
          onPage: state.changePage,
          tile: (_, i) => _phoneTrack(w.api, w.tracks[i],
              () => w.onPlay(w.tracks[i]), () => w.onMenu(w.tracks[i]))),
      gap: 4,
      action: Tooltip(
          message: 'Play all Quick Play songs',
          child: _mobileAction('Play all', Icons.play_arrow, w.onPlayAll)));
}

// Let the next cover peek into the outer margin. A standalone shelf can
// also fill the screen already, in which case there is no margin to reclaim.
Widget _edgeRail(Widget child) => LayoutBuilder(builder: (context, bounds) {
      final width = math.min(
          _window(context), bounds.maxWidth + mobileHomePadding(context));
      return OverflowBox(
        alignment: Alignment.centerLeft,
        fit: OverflowBoxFit.deferToChild,
        minWidth: width,
        maxWidth: width,
        child: child,
      );
    });

Widget _mobileRail(
        {required double width,
        required double height,
        required int count,
        required IndexedWidgetBuilder tile,
        Key? key}) =>
    _edgeRail(SizedBox(
        height: height,
        child: ListView.separated(
            key: key,
            itemBuilder: (context, i) =>
                SizedBox(width: width, child: tile(context, i)),
            separatorBuilder: (_, __) => const SizedBox(width: 12),
            scrollDirection: Axis.horizontal,
            itemCount: count)));

Widget _mobileMix(
    BuildContext context,
    _ListeningMixShelfState state,
    List<_Item> matches,
    List<_Item> playable,
    List<String> filters,
    String? active,
    ValueChanged<String?> select,
    bool loading) {
  final count = matches.length + (loading ? 1 : 0);
  final w = state.widget;
  final list = state._compact;
  final width = (_window(context) * .345).clamp(112.0, 162.0).toDouble();
  final scale = _scale(context);
  final actions = Row(mainAxisSize: MainAxisSize.min, children: [
    Tooltip(
        message: list ? 'Cover grid' : 'Compact list',
        child: OutlinedButton(
            onPressed: state.toggleView,
            style: OutlinedButton.styleFrom(
                shape: const StadiumBorder(),
                padding: const EdgeInsets.symmetric(horizontal: 10),
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                minimumSize: const Size(0, 32),
                visualDensity: VisualDensity.standard,
                foregroundColor: NeatieDesign.ink),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Icon(list ? Icons.grid_view_rounded : Icons.playlist_play_rounded,
                  size: 16),
              if (_window(context) >= 360 * scale) ...[
                const SizedBox(width: 5),
                _phoneText(list ? 'Grid' : 'List', 11.5, bold: false)
              ]
            ]))),
    const SizedBox(width: 7),
    IconButton.filled(
        tooltip: 'Surprise me',
        icon: const Icon(Icons.shuffle_rounded, size: 17),
        style: IconButton.styleFrom(
            fixedSize: const Size.square(34),
            minimumSize: Size.zero,
            tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            backgroundColor: _peach,
            foregroundColor: NeatieDesign.background),
        onPressed: playable.isEmpty ? null : () => state._surprise(playable)),
  ]);
  return _mobileSection(
      w.title,
      action: actions,
      Column(children: [
        if (filters.isNotEmpty) ...[
          _edgeRail(SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(spacing: 7, children: [
                for (final f in <String?>[null, ...filters])
                  ChoiceChip(
                      showCheckmark: false,
                      padding: const EdgeInsets.symmetric(
                          horizontal: 5, vertical: 3),
                      selected: f == active,
                      selectedColor: NeatieDesign.ink,
                      backgroundColor: NeatieDesign.surface,
                      materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      visualDensity: VisualDensity.standard,
                      shape: const StadiumBorder(),
                      side: BorderSide(
                          color: f == active
                              ? NeatieDesign.ink
                              : NeatieDesign.line),
                      label: _phoneText(
                          f == null ? 'All' : state._label(f), 11.7,
                          color: f == active
                              ? NeatieDesign.background
                              : NeatieDesign.muted),
                      onSelected: (_) => select(f)),
              ]))),
          const SizedBox(height: 13),
        ],
        if (list)
          _mobilePages(context, key: ValueKey(active), count: count,
              tile: (_, i) {
            if (i == matches.length) return const _MixLoadingTile();
            final item = matches[i];
            return _phoneTrack(
                w.api, item, () => w.onPlay(item), () => w.onMenu(item));
          })
        else
          _mobileRail(
              key: ValueKey(active),
              width: width,
              height: width + 46 * scale,
              count: count,
              tile: (context, i) {
                if (i == matches.length) return const _MixLoadingTile();
                final item = matches[i];
                final time = _phoneDuration(item);
                return InkWell(
                    onTap:
                        item['playable'] == false ? null : () => w.onPlay(item),
                    onLongPress: () => w.onMenu(item),
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Stack(children: [
                            _art(w.api, item, width),
                            if (time.isNotEmpty)
                              Positioned(
                                  right: 6,
                                  bottom: 6,
                                  child: Container(
                                      padding: const EdgeInsets.symmetric(
                                          horizontal: 4, vertical: 2),
                                      decoration: BoxDecoration(
                                          color: Colors.black
                                              .withValues(alpha: .72),
                                          borderRadius:
                                              BorderRadius.circular(4)),
                                      child: _phoneText(time, 10))),
                          ]),
                          Stack(children: [
                            Padding(
                                padding: const EdgeInsets.only(top: 8),
                                child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Padding(
                                          padding:
                                              const EdgeInsets.only(right: 21),
                                          child: _phoneText(_name(item), 12.6,
                                              spacing: -.33)),
                                      const SizedBox(height: 4),
                                      _phoneText(_artist(item), 11.5,
                                          muted: true, bold: false),
                                    ])),
                            Positioned(
                                right: 0,
                                top: 0,
                                child: Tooltip(
                                    message:
                                        '${w.isLiked(item) ? "Unlike" : "Like"} ${_name(item)}',
                                    child: InkWell(
                                        onTap: () => w.onLike(item),
                                        child: SizedBox(
                                            width: 25,
                                            height: 32,
                                            child: Align(
                                                alignment:
                                                    Alignment.centerRight,
                                                child: Icon(
                                                    w.isLiked(item)
                                                        ? Icons.favorite_rounded
                                                        : Icons
                                                            .favorite_outline_rounded,
                                                    size: 16,
                                                    color: w.isLiked(item)
                                                        ? _peach
                                                        : NeatieDesign
                                                            .muted)))))),
                          ]),
                        ]));
              }),
      ]));
}

class _MobileHome extends StatefulWidget {
  const _MobileHome(this.home);
  final DesktopHome home;
  @override
  State<_MobileHome> createState() => _MobileHomeState();
}

class _MobileHomeState extends State<_MobileHome> {
  DesktopHome get home => widget.home;
  String? _historyKind;

  Widget _history(Map<String, _Item> rows) {
    final current =
        rows.containsKey(_historyKind) ? _historyKind! : rows.keys.first;
    final row = rows[current]!;
    final tracks = MusicApi.tracks(row['items']);
    return Column(children: [
      Row(children: [
        Expanded(
            child: Align(
                alignment: Alignment.centerLeft,
                child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Row(spacing: 17, children: [
                      for (final kind in rows.keys)
                        Semantics(
                            selected: current == kind,
                            button: true,
                            child: InkWell(
                                onTap: () =>
                                    setState(() => _historyKind = kind),
                                child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      _phoneText(
                                          kind == 'jump_back_in'
                                              ? 'Recently played'
                                              : 'Rediscover',
                                          18.1,
                                          muted: kind != current),
                                      const SizedBox(height: 4),
                                      Container(
                                          width: 26,
                                          height: 2,
                                          color: kind == current
                                              ? _peach
                                              : Colors.transparent),
                                    ]))),
                    ])))),
        IconButton(
            tooltip: 'View history selection',
            onPressed: () => home.openShelf(row),
            icon: const Icon(Icons.chevron_right_rounded, size: 19))
      ]),
      const SizedBox(height: 2),
      _mobilePages(context,
          key: ValueKey(current),
          count: tracks.length,
          height: 48,
          rows: 2,
          columns: 2,
          gap: 12,
          rowGap: 4,
          tile: (_, i) => _phoneTrack(home.api, tracks[i],
              () => home.onPlay(row, tracks, i), () => home.onMenu(tracks[i]),
              dense: true))
    ]);
  }

  Widget _collections(String title, List<_Item> items, String kind) =>
      _mobileSection(
          title,
          _mobilePages(context,
              count: items.length,
              rows: 2,
              columns: _window(context) < 355 * _scale(context) ? 1 : 2,
              height: 62,
              rowGap: 8, tile: (_, i) {
            final item = items[i];
            final count = item['track_count'] ??
                home.maps(item['tracks'] ?? item['items']).length;
            final subtitle = kind == 'community'
                ? [item['author'], if (count != 0) '$count tracks']
                    .whereType<String>()
                    .where((s) => s.isNotEmpty)
                    .join(' · ')
                : "${item['subtitle'] ?? item['description'] ?? item['artist'] ?? ''}";
            return Material(
                color: const Color(0xff21221f),
                borderRadius: BorderRadius.circular(8),
                child: InkWell(
                    onTap: () => home.open(kind, item),
                    child: Padding(
                        padding: const EdgeInsets.all(7),
                        child: Row(children: [
                          if ((kind == 'mix'
                                  ? MixCoverDesign.fromItem(item)
                                  : null)
                              case final design?)
                            ClipRRect(
                                borderRadius: BorderRadius.circular(6),
                                child: Image.asset(
                                    'assets/mix_covers/${design.asset}.webp',
                                    width: 47,
                                    height: 47,
                                    fit: BoxFit.cover))
                          else
                            _art(home.api, item, 47, kind: kind),
                          const SizedBox(width: 9),
                          Expanded(
                              child: _identityText(item,
                                  subtitle: subtitle, size: 12.4)),
                        ]))));
          }));

  Widget _pick(_Item row, _Item item) {
    final size = (_window(context) * .292).clamp(88.0, 142.0).toDouble();
    return _mobileSection(
        'Today’s Pick',
        _mobilePanel(
            home.api,
            item,
            'track',
            InkWell(
                onTap: () => home.onPlay(row, [item], 0),
                onLongPress: () => home.onMenu(item),
                child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Row(children: [
                      _art(home.api, item, size),
                      const SizedBox(width: 15),
                      Expanded(
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                            if (item['related_to_artist']
                                case final String artist
                                when artist.isNotEmpty) ...[
                              _phoneText(
                                  'BECAUSE YOU PLAYED ${artist.toUpperCase()}',
                                  8.5,
                                  color: _peach,
                                  spacing: .65),
                              const SizedBox(height: 9),
                            ],
                            _phoneText(_name(item), 18),
                            const SizedBox(height: 4),
                            _phoneText(_artist(item), 12,
                                bold: false, muted: true),
                            const SizedBox(height: 12),
                            Wrap(spacing: 9, children: [
                              _mobileAction('Play', Icons.play_arrow,
                                  () => home.onPlay(row, [item], 0),
                                  filled: true),
                              _heart(item, home.isLiked(item),
                                  () => home.onLike(item))
                            ]),
                          ])),
                    ])))));
  }

  Widget _catalog(_Item row, {bool artists = false}) {
    final items = home.maps(row['items']);
    final width = artists
        ? 104.0
        : (_window(context) * .324).clamp(110.0, 155.0).toDouble();
    final kind = artists ? 'artist' : 'album';
    return _mobileSection(
        artists ? 'Artists to explore' : 'Recommended albums',
        open: () => home.openShelf(row),
        _mobileRail(
            width: width,
            height: width + (artists ? 29 : 46) * _scale(context),
            count: items.length,
            tile: (_, i) {
              final item = items[i];
              return InkWell(
                  onTap: () => home.open(kind, item),
                  child: Column(
                      crossAxisAlignment: artists
                          ? CrossAxisAlignment.center
                          : CrossAxisAlignment.start,
                      children: [
                        _art(home.api, item, width,
                            kind: kind, circle: artists),
                        const SizedBox(height: 8),
                        if (artists)
                          _phoneText(_name(item), 12.6)
                        else
                          _identityText(item, size: 12.6),
                      ]));
            }));
  }

  @override
  Widget build(BuildContext context) {
    final rows = <String, _Item>{
      for (final row in home.rows)
        if (home.maps(row['items']).isNotEmpty) "${row['kind']}": row,
    };
    final history = {
      for (final kind in ['jump_back_in', 'rediscover'])
        if (rows[kind] case final row?
            when MusicApi.tracks(row['items']).isNotEmpty)
          kind: row
    };
    final parts = <Widget>[
      if (home.featured != null) home.featured!,
      if (history.isNotEmpty) _history(history),
      if (rows['because_you_played'] case final row?) home.renderRow(row),
      if (rows['made_for_you'] case final row?)
        _collections('Mixes for you', home.maps(row['items']), 'mix'),
      if (home.quick != null) home.quick!,
      if (home.likes.isNotEmpty)
        _mobileSection(
            'Your likes',
            open: home.openLikes,
            action: _mobileAction(
                'Shuffle', Icons.shuffle_rounded, home.shuffleLikes),
            gap: 4,
            _mobilePages(context, count: home.likes.length, tile: (_, i) {
              final item = home.likes[i];
              return _phoneTrack(home.api, item, () => home.playLikes(i),
                  () => home.onMenu(item),
                  trailing: _heart(item, true, () => home.onLike(item)));
            })),
      if (MusicApi.tracks(rows['todays_pick']?['items']).firstOrNull
          case final pick?)
        _pick(rows['todays_pick']!, pick),
      if (rows['recommended_albums'] case final row?) _catalog(row),
      for (final kind in ['trending', 'tiktok_trending'])
        if (rows[kind] case final row?)
          if (MusicApi.tracks(row['items']) case final tracks
              when tracks.isNotEmpty)
            _mobileSection(
                kind == 'trending'
                    ? (row['id'] == 'global-daily' ? 'Trending Now · Global' : _trendTitle(tracks))
                    : 'Viral on TikTok',
                gap: 4,
                open: () => home.openShelf(row),
                _mobilePages(context,
                    count: tracks.length,
                    rows: 3,
                    tile: (_, i) => _phoneTrack(
                        home.api,
                        tracks[i],
                        () => home.onPlay(row, tracks, i),
                        () => home.onMenu(tracks[i]),
                        rank: i + 1))),
      if (MusicApi.tracks(rows['tiktok_trending']?['items']).isEmpty)
        home._viralPreview(context),
      if (rows['recommended_artists'] case final row?)
        _catalog(row, artists: true),
      for (final row in home.rows)
        if ('${row['kind']}'.startsWith('adaptive_discovery_') &&
            home.maps(row['items']).isNotEmpty)
          home.renderRow(row),
      if (rows['public_charts'] case final charts?)
        _collections('Charts', home.maps(charts['items']), 'mix'),
      if (home.community.isNotEmpty)
        _collections('Community playlists', home.community, 'community')
      else if (home.communityFallback != null)
        home.communityFallback!,
    ];
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      for (final (i, part) in parts.indexed) ...[
        if (i > 0)
          SizedBox(height: i == 1 && home.featured != null ? 15.0 : 18.0),
        part
      ]
    ]);
  }
}
