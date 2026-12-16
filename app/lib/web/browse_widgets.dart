import 'package:flutter/material.dart';
import 'design_system.dart';

const songPlaylistIcon = Icons.playlist_add_rounded;
const songNextIcon = Icons.playlist_play;
const songPlaylistLabel = 'Add to playlist';
const songNextLabel = 'Play next';

String songDownloadLabel(Map<String, dynamic> track) =>
    track['offline_download_allowed'] == true
        ? 'Download song'
        : 'Save for offline…';

String songLikeLabel(bool liked) => liked ? 'Remove from likes' : 'Add to likes';

PopupMenuItem<VoidCallback> songMenuItem(
  String label,
  VoidCallback action, {
  bool enabled = true,
}) =>
    PopupMenuItem(value: action, enabled: enabled, child: Text(label));

abstract final class BrowsePalette {
  static const paper = NeatieDesign.background;
  static const ink = NeatieDesign.ink;
  static const muted = NeatieDesign.muted;
  static const signal = NeatieDesign.accent;
}

/// Reuses the displayed cover, without palette decoding or a live blur layer.
class ArtworkSurface extends StatelessWidget {
  const ArtworkSurface({super.key, required this.child, this.artwork});
  final Widget child;
  final Widget Function(double)? artwork;
  @override
  Widget build(BuildContext context) => ClipRRect(
      borderRadius: BorderRadius.circular(16),
      child: ColoredBox(
          color: BrowsePalette.paper,
          child: Stack(children: [
            if (artwork != null)
              Positioned.fill(
                  child: ExcludeSemantics(
                      child: IgnorePointer(
                          child: RepaintBoundary(
                              child: Opacity(
                                  opacity: .6,
                                  child: FittedBox(
                                      fit: BoxFit.cover,
                                      clipBehavior: Clip.hardEdge,
                                      child: SizedBox(
                                          width: 240,
                                          height: 240,
                                          child: artwork!(240)))))))),
            const Positioned.fill(
                child: IgnorePointer(
                    child: DecoratedBox(
                        decoration: BoxDecoration(
                            gradient: LinearGradient(
                                colors: [Color(0xf2161715), Color(0x8f161715)],
                                begin: Alignment.centerLeft,
                                end: Alignment.bottomRight))))),
            child,
          ])));
}

String catalogReleaseYear(Map<String, dynamic> item) {
  final date = catalogReleaseDate(item);
  return RegExp(r'\d{4}$').firstMatch(date)?.group(0) ?? '';
}

/// Keep the precision of the supplied release metadata; never invent a day.
String catalogReleaseDate(Map<String, dynamic> item) {
  const months = [
    'Jan',
    'Feb',
    'Mar',
    'Apr',
    'May',
    'Jun',
    'Jul',
    'Aug',
    'Sep',
    'Oct',
    'Nov',
    'Dec'
  ];
  for (final key in [
    'release_date',
    'releaseDate',
    'first_release_date',
    'release_year',
    'year'
  ]) {
    final value = '${item[key] ?? ''}'.trim();
    final match = RegExp(r'^(\d{4})(?:-(\d{2})(?:-(\d{2})(?:T.*)?)?)?$')
        .firstMatch(value);
    if (match == null) continue;
    final year = int.parse(match[1]!);
    if (year < 1000) continue;
    if (match[2] == null) return '$year';
    final month = int.parse(match[2]!);
    if (month < 1 || month > 12) continue;
    if (match[3] == null) return '${months[month - 1]} $year';
    final day = int.parse(match[3]!);
    final date = DateTime.utc(year, month, day);
    if (date.year != year || date.month != month || date.day != day) continue;
    return '$day ${months[month - 1]} $year';
  }
  return '';
}

/// Shared presentation for catalog and saved music; no fetching or playback state.
class BrowseHero extends StatelessWidget {
  const BrowseHero(
      {super.key,
      required this.title,
      required this.eyebrow,
      required this.artwork,
      required this.actions,
      this.backgroundArtwork,
      this.subtitle,
      this.metadata = '',
      this.artist = false,
      this.compact = false,
      this.spotlight = false});
  final String title, eyebrow, metadata;
  final Widget? subtitle;
  final Widget Function(double size) artwork;
  final Widget Function(double size)? backgroundArtwork;
  final List<Widget> actions;
  final bool artist, compact, spotlight;

  @override
  Widget build(BuildContext context) =>
      LayoutBuilder(builder: (context, bounds) {
        final narrow = bounds.maxWidth < 640;
        final compactRow = compact && bounds.maxWidth >= 270;
        final size = spotlight && !artist
            ? (narrow ? 88.0 : 120.0)
            : artist
            ? (narrow ? bounds.maxWidth : 420.0)
            : narrow
                ? (compact ? (bounds.maxWidth < 400 ? 76.0 : 106.0) : 190.0)
                : (compact ? 148.0 : 216.0);
        final ink = artist ? NeatieDesign.ink : BrowsePalette.ink;
        final muted = artist ? NeatieDesign.muted : BrowsePalette.muted;
        final copy =
            Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Container(
                width: 18,
                height: 2,
                color: BrowsePalette.signal),
            const SizedBox(width: 10),
            Flexible(
                child: Text(eyebrow,
                    style: NeatieDesign.eyebrow
                        .copyWith(color: muted, fontSize: 9)))
          ]),
          SizedBox(height: spotlight ? 8 : 12),
          Text(title,
              maxLines: artist ? 2 : 3,
              overflow: TextOverflow.ellipsis,
              style: NeatieDesign.display(narrow
                      ? (NeatieDesign.isMobile(context)
                          ? (compact ? 23 : 30)
                          : (compact ? 30 : 44))
                      : (artist
                          ? (spotlight ? 42 : 82)
                          : compact
                              ? 46
                              : 64))
                  .copyWith(color: ink)),
          if (subtitle != null) ...[SizedBox(height: spotlight ? 4 : 12), subtitle!],
          if (metadata.isNotEmpty) ...[
            SizedBox(height: spotlight ? 4 : 12),
            Text(metadata,
                style: TextStyle(fontSize: 12, color: muted, height: 1.6))
          ],
          if (actions.isNotEmpty) ...[
            SizedBox(height: spotlight ? 10 : 24),
            Wrap(
                spacing: 12,
                runSpacing: 10,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: actions)
          ],
        ]);
        final art = Container(
            width: size,
            height: size,
            decoration: BoxDecoration(boxShadow: [
              BoxShadow(
                  color: Colors.black.withValues(alpha: artist ? .25 : .18),
                  blurRadius: artist ? 32 : 0,
                  offset: artist ? const Offset(0, 16) : const Offset(10, 10))
            ]),
            child: ClipRRect(
                borderRadius: BorderRadius.circular(artist ? 8 : 2),
                child: artwork(size)));
        final base = Theme.of(context);
        return Theme(
          data: base.copyWith(
            colorScheme:
                base.colorScheme.copyWith(primary: ink, onSurface: ink),
            iconTheme: IconThemeData(color: ink),
            iconButtonTheme: IconButtonThemeData(
                style: IconButton.styleFrom(foregroundColor: ink)),
            textButtonTheme: TextButtonThemeData(
                style: TextButton.styleFrom(foregroundColor: ink)),
            filledButtonTheme: FilledButtonThemeData(
                style: FilledButton.styleFrom(
                    backgroundColor: BrowsePalette.signal,
                    foregroundColor:
                        BrowsePalette.paper,
                    padding: EdgeInsets.symmetric(
                        horizontal: spotlight ? 18 : 24,
                        vertical: spotlight ? 10 : 12))),
          ),
          child: ArtworkSurface(
              artwork: artist ? null : backgroundArtwork ?? artwork,
              child: Container(
                key: const ValueKey('browse-hero'),
                decoration: BoxDecoration(
                    color:
                        artist ? NeatieDesign.surface : Colors.transparent,
                    borderRadius: BorderRadius.circular(12)),
                clipBehavior: Clip.antiAlias,
                child: artist
                    ? Stack(children: [
                        if (narrow)
                          Positioned(top: 0, right: 0, child: art)
                        else
                          Positioned(
                            right: 0,
                            top: 0,
                            bottom: 0,
                            width: bounds.maxWidth * .56,
                            child: FittedBox(
                              fit: BoxFit.cover,
                              clipBehavior: Clip.hardEdge,
                              child: SizedBox.square(
                                  dimension: size, child: artwork(size)),
                            ),
                          ),
                        Positioned.fill(
                            child: IgnorePointer(
                                child: DecoratedBox(
                                    decoration: BoxDecoration(
                                        gradient: LinearGradient(
                                            begin: Alignment.centerLeft,
                                            end: Alignment.centerRight,
                                            colors: [
                              NeatieDesign.background,
                              NeatieDesign.background
                                  .withValues(alpha: narrow ? .25 : .85),
                              Colors.transparent
                            ],
                                            stops: const [
                              0,
                              .5,
                              1
                            ]))))),
                        Positioned.fill(
                            child: IgnorePointer(
                                child: DecoratedBox(
                                    decoration: BoxDecoration(
                                        gradient: LinearGradient(
                                            begin: Alignment.topCenter,
                                            end: Alignment.bottomCenter,
                                            colors: [
                              Colors.transparent,
                              NeatieDesign.background.withValues(alpha: .98)
                            ],
                                            stops: const [
                              .3,
                              1
                            ]))))),
                        Padding(
                            padding: EdgeInsets.all(spotlight ? 16 : narrow ? 24 : 40),
                            child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  SizedBox(height: spotlight ? 20 : narrow ? size * .27 : 55),
                                  SizedBox(
                                      width: narrow
                                          ? double.infinity
                                          : bounds.maxWidth * .67,
                                      child: copy),
                                ])),
                      ])
                    : Padding(
                        padding: EdgeInsets.all(spotlight || narrow ? 14 : 24),
                        child: compactRow
                            ? Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                    art,
                                    const SizedBox(width: 20),
                                    Expanded(child: copy)
                                  ])
                            : narrow
                                ? Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                        Align(
                                            alignment: Alignment.centerLeft,
                                            child: art),
                                        SizedBox(height: spotlight ? 12 : 38),
                                        copy,
                                      ])
                                : Row(children: [
                                    art,
                                    const SizedBox(width: 48),
                                    Expanded(child: copy)
                                  ])),
              )),
        );
      });
}

/// Pointer, keyboard and touch use the same action. Hover is supplementary.
class BrowseTrackRow extends StatelessWidget {
  const BrowseTrackRow(
      {super.key,
      required this.title,
      required this.artist,
      required this.artwork,
      required this.onTap,
      required this.actions,
      this.duration = '',
      this.album,
      this.albumTitle = '',
      this.number,
      this.selected = false});
  final String title, artist, duration, albumTitle;
  final Widget artwork;
  final VoidCallback? onTap;
  final List<Widget> actions;
  final Widget? album;
  final int? number;
  final bool selected;
  @override
  Widget build(BuildContext context) =>
      LayoutBuilder(builder: (context, bounds) {
        final wide = bounds.maxWidth >= 620;
        return Material(
            color: selected ? NeatieDesign.raised : Colors.transparent,
            borderRadius: BorderRadius.circular(12),
            child: InkWell(
                onTap: onTap,
                borderRadius: BorderRadius.circular(12),
                hoverColor: NeatieDesign.accent.withValues(alpha: .055),
                child: Padding(
                    padding: const EdgeInsets.symmetric(
                        horizontal: 10, vertical: 10),
                    child: Row(children: [
                      if (number != null && wide) ...[
                        SizedBox(
                            width: 25,
                            child: Text(number.toString().padLeft(2, '0'),
                                style: const TextStyle(
                                    fontSize: 11, color: NeatieDesign.muted))),
                        const SizedBox(width: 12)
                      ],
                      artwork,
                      const SizedBox(width: 14),
                      Expanded(
                          flex: 4,
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(title,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: TextStyle(
                                        fontSize: 13,
                                        fontWeight: FontWeight.w600,
                                        color: selected
                                            ? NeatieDesign.accent
                                            : NeatieDesign.ink)),
                                const SizedBox(height: 3),
                                Text(artist,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(
                                        fontSize: 11,
                                        color: NeatieDesign.muted)),
                                if (!wide && albumTitle.isNotEmpty)
                                  Text(albumTitle,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(
                                          fontSize: 10,
                                          color: NeatieDesign.muted)),
                              ])),
                      if (wide && album != null)
                        Expanded(flex: 3, child: album!),
                      if (duration.isNotEmpty &&
                          (wide || bounds.maxWidth > 370)) ...[
                        const SizedBox(width: 8),
                        SizedBox(
                            width: 38,
                            child: Text(duration,
                                textAlign: TextAlign.end,
                                style: const TextStyle(
                                    fontSize: 11, color: NeatieDesign.muted)))
                      ],
                      ...actions,
                    ]))));
      });
}

class BrowseSectionHeading extends StatelessWidget {
  const BrowseSectionHeading(
      {super.key, required this.title, this.caption, this.action});
  final String title;
  final String? caption;
  final Widget? action;
  @override
  Widget build(BuildContext context) {
    final mobile = NeatieDesign.isMobile(context);
    return Padding(
      padding: mobile
          ? const EdgeInsets.only(top: 22, bottom: 12)
          : const EdgeInsets.only(top: 36, bottom: 18),
      child: Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
        Expanded(
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: NeatieDesign.display(mobile ? 20 : 28)),
          if (caption != null) ...[
            const SizedBox(height: 6),
            Text(caption!,
                style: const TextStyle(fontSize: 12, color: NeatieDesign.muted))
          ],
        ])),
        if (action != null) action!,
      ]));
  }
}

class BrowsePageStack extends StatelessWidget {
  const BrowsePageStack({super.key, required this.children});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Stack(
        fit: StackFit.expand,
        children: [
          for (final (index, child) in children.indexed)
            Offstage(
              offstage: index != children.length - 1,
              child: ExcludeFocus(
                excluding: index != children.length - 1,
                child: PageEntrance(
                  active: index == children.length - 1,
                  animateInitial: index != 0,
                  duration: const Duration(milliseconds: 220),
                  child: child,
                ),
              ),
            ),
        ],
      );
}

class BrowseFact extends StatelessWidget {
  const BrowseFact({super.key, required this.label, required this.value});
  final String label, value;
  @override
  Widget build(BuildContext context) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label.toUpperCase(),
            style: NeatieDesign.eyebrow.copyWith(fontSize: 9)),
        const SizedBox(height: 8),
        Text(value,
            style: const TextStyle(
                fontSize: 14, color: NeatieDesign.ink, height: 1.5)),
      ]));
}
