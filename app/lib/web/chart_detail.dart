import 'dart:async';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import '../logic/charts_provider.dart';
import 'catalog_api.dart';
import 'design_system.dart';
import 'home_widgets.dart';
import 'web_player.dart';
import '../widgets/chart_rank_history.dart';

/// Ranks and movement always come from the selected server-owned chart.
class ChartDetail extends StatefulWidget {
  const ChartDetail(
      {super.key,
      required this.api,
      required this.player,
      required this.query,
      required this.title,
      this.initial,
      this.embedded = false,
      required this.onLike,
      this.onAddToPlaylist,
      this.onDownload,
      required this.isLiked,
      required this.isActive});
  final CatalogApi api;
  final WebPlayer player;
  final ChartQuery query;
  final String title;
  final ChartsSnapshot? initial;
  final bool embedded;
  final Future<void> Function(Map<String, dynamic>) onLike;
  final Future<void> Function(Map<String, dynamic>)? onAddToPlaylist;
  final Future<void> Function(Map<String, dynamic>)? onDownload;
  final bool Function(Map<String, dynamic>) isLiked;
  final bool Function() isActive;
  @override
  State<ChartDetail> createState() => _ChartDetailState();
}

class _ChartDetailState extends State<ChartDetail> {
  late ChartQuery query = widget.query;
  ChartsSnapshot? data;
  bool busy = false;
  String? error;
  int version = 0, polls = 0;
  Timer? poll;
  DateTime? selectedEdition;
  int editionLimit = 4;
  String filter = 'entered';
  late final scope = widget.api.api.userScopeId;
  bool get canAct => widget.isActive() && scope == widget.api.api.userScopeId;
  @override
  void initState() {
    super.initState();
    data = widget.initial;
    unawaited(load());
  }

  Future<void> load() async {
    if (!canAct) return;
    poll?.cancel();
    final request = ++version;
    final scope = widget.api.api.userScopeId;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final value = await widget.api.charts(query, includeHistory: true);
      if (!mounted || request != version || scope != widget.api.api.userScopeId)
        return;
      setState(() {
        if (value.entries.isNotEmpty || data?.entries.isNotEmpty != true) {
          data = value;
        }
        busy = false;
      });
      if ((value.refreshing || value.isWarming) && polls++ < 12) {
        poll = Timer(const Duration(seconds: 5), () => unawaited(load()));
      }
    } catch (_) {
      if (mounted && request == version) {
        setState(() {
          busy = false;
          error = 'This chart could not update.';
        });
      }
    }
  }

  void change(String range) {
    polls = 0;
    setState(() {
      query = ChartQuery(
          country: query.country, source: query.source, range: range);
      data = null;
      selectedEdition = null;
    });
    unawaited(load());
  }

  @override
  Widget build(BuildContext context) {
    final entries = data?.entries ?? const <ChartEntry>[];
    final history = (data?.chartHistory ?? const <ChartEdition>[])
        .where((edition) => edition.entries.isNotEmpty).toList();
    final window = history.skip(math.max(0, history.length - editionLimit)).toList();
    final edition = window.where((value) => value.at == selectedEdition).firstOrNull
        ?? window.lastOrNull;
    final previousAt = edition?.previousAt;
    final selectedLatest = edition != null && edition == history.last;
    final currentByKey = {
      for (final entry in entries) entry.raw['entity_key']: entry,
    };
    ChartEntry mergeCurrent(ChartEntry item) {
      final current = currentByKey[item.raw['entity_key']];
      return !selectedLatest || current == null ? item :
          ChartEntry.fromJson({...current.raw, ...item.raw});
    }
    final rankedEntries = edition?.entries.map(mergeCurrent).toList() ?? entries;
    final entered = rankedEntries.where((entry) =>
        const {'first', 'returned'}.contains(entry.raw['movement'])).toList();
    final dropped = edition?.dropped ?? const <ChartEntry>[];
    final activeFilter = previousAt == null ? 'full' : filter;
    final shown = switch (activeFilter) {
      'entered' => entered,
      'first' || 'returned' =>
        entered.where((entry) => entry.raw['movement'] == activeFilter).toList(),
      'dropped' => dropped,
      _ => rankedEntries,
    };
    final tiktok = query.source == 'tiktok';
    final ranked = rankedEntries.where((entry) => entry.isPlayable).toList();
    final tracks = ranked.map((entry) => entry.track).toList();
    final vietnam = tiktok && query.country == 'VN';
    final longRanges =
        query.country == 'GLOBAL' && query.source == 'listenbrainz';
    return SafeArea(
        child: Column(children: [
      Padding(
          padding: const EdgeInsets.fromLTRB(24, 18, 12, 8),
          child: Row(children: [
            Expanded(
                child: Text(widget.title, style: NeatieDesign.display(30))),
            if (!widget.embedded) IconButton(
                tooltip: 'Close chart',
                onPressed: () => Navigator.pop(context),
                icon: const Icon(Icons.close_rounded)),
          ])),
      Padding(
          padding: const EdgeInsets.symmetric(horizontal: 24),
          child: Row(children: [
            Expanded(
                child: Text(
                    error ??
                        (tiktok
                            ? vietnam
                                ? 'Sounds used in sampled Explore videos'
                                : 'TikTok Viral chart · dates show when Neatie checked it'
                            : '${entries.length} songs · ${data?.status == 'preview' ? 'Saved preview' : query.range == 'week' ? 'Weekly ranking' : query.range}'),
                    style: const TextStyle(
                        color: NeatieDesign.muted, fontSize: 12))),
            IconButton(
                tooltip: 'Check for chart updates',
                onPressed: busy
                    ? null
                    : () {
                        polls = 0;
                        unawaited(load());
                      },
                icon: const Icon(Icons.refresh_rounded)),
            if (tracks.isNotEmpty || !tiktok) NeatiePlayButton(
                label: 'Play chart',
                onPressed: tracks.isEmpty
                    ? null
                    : () {
                        if (canAct)
                          widget.player.startQueue(tracks, 0, widget.title);
                      }),
          ])),
      if (longRanges)
        Padding(
            padding: const EdgeInsets.symmetric(horizontal: 24),
            child: Wrap(spacing: 6, children: [
              for (final range in const {
                'week': 'Week',
                'month': 'Month',
                'quarter': 'Quarter',
                'year': 'Year',
                'all_time': 'All time'
              }.entries)
                ChoiceChip(
                    label: Text(range.value),
                    selected: query.range == range.key,
                    onSelected: (_) => change(range.key)),
            ])),
      if (busy && entries.isEmpty)
        const Padding(
            padding: EdgeInsets.all(24),
            child: NeatieLoading(label: 'Loading chart', showLabel: true)),
      if (!busy && entries.isEmpty && error == null)
        Padding(
            padding: const EdgeInsets.all(24),
            child: Text(data?.isWarming == true
                ? 'Preparing this edition…'
                : tiktok ? 'No TikTok chart has been published for this region yet.'
                    : 'This edition has no tracks yet.')),
      Expanded(
          child: ListView.builder(
              padding: const EdgeInsets.fromLTRB(8, 8, 8, 24),
              itemCount: entries.isEmpty ? 0 : math.max(1, shown.length) + 1,
              itemBuilder: (context, index) {
                if (index == 0) {
                  return _chartHistory(window, edition, activeFilter, rankedEntries.length,
                      entered.length, tiktok);
                }
                index--;
                if (shown.isEmpty) {
                  return const Padding(
                    padding: EdgeInsets.all(16),
                    child: Text('No changes in this group.'),
                  );
                }
                final entry = shown[index];
                final counts = [
                  if (entry.raw['videos_in_sample'] case final int count)
                    'Used in $count sampled videos',
                  if (entry.raw['video_creations'] case final int count)
                    '$count new videos',
                  if (entry.viewCount > 0) '${entry.viewCount} YouTube views',
                  if (entry.listenCount > 0) '${entry.listenCount} reported listens',
                  if (entry.listenerCount > 0) '${entry.listenerCount} reported listeners',
                ];
                final description = [
                  entry.artist,
                  if (entry.raw['original_sound'] == true) 'Original sound',
                  if (counts.isNotEmpty) counts.first,
                ].where((value) => value.isNotEmpty).join(' · ');
                final isDropped = activeFilter == 'dropped';
                final visibleRank = isDropped ? entry.previousRank : entry.rank;
                final movement = _movement(entry);
                return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  const Divider(height: 1, color: NeatieDesign.line),
                  ListTile(
                    contentPadding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                    leading: Row(mainAxisSize: MainAxisSize.min, children: [
                      SizedBox(
                          width: 34,
                          child: Text(visibleRank == null ? '—' : '#$visibleRank',
                              style:
                                  const TextStyle(color: NeatieDesign.accent))),
                      if (entry.isTikTokSound ||
                          MediaQuery.sizeOf(context).width >= 420 && !isDropped)
                        HomeArtwork(
                          api: widget.api.api,
                        item: entry.isTikTokSound ? entry.raw : entry.track,
                          kind: 'track',
                          size: MediaQuery.sizeOf(context).width < 420 ? 32 : 44),
                    ]),
                    title: Text(entry.title, maxLines: 2, overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w600)),
                    subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      if (description.isNotEmpty)
                        Text(description, maxLines: 2, overflow: TextOverflow.ellipsis),
                      if (movement != null && MediaQuery.sizeOf(context).width < 650)
                        Text(movement, style: _movementStyle(entry)),
                    ]),
                    onTap: entry.isTikTokSound
                        ? () => _openSound(entry)
                        : !entry.isPlayable || isDropped ? null : () {
                            if (canAct) widget.player.startQueue(tracks, ranked.indexOf(entry), widget.title);
                          },
                    trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                      if (movement != null && MediaQuery.sizeOf(context).width >= 650)
                        Text(movement, textAlign: TextAlign.end, style: _movementStyle(entry)),
                      if (entry.isTikTokSound)
                        IconButton(
                          tooltip: 'Open sound on TikTok',
                          onPressed: () => _openSound(entry),
                          icon: const Icon(Icons.open_in_new_rounded, size: 19),
                        )
                      else if (entry.isPlayable && !isDropped) PopupMenuButton<String>(
                          tooltip: 'Actions for ${entry.title}',
                          onSelected: (action) {
                            if (!canAct) return;
                            if (action == 'next')
                              widget.player.playNext(entry.track);
                            if (action == 'like')
                              unawaited(widget.onLike(entry.track));
                            if (action == 'playlist')
                              unawaited(widget.onAddToPlaylist!(entry.track));
                            if (action == 'download')
                              unawaited(widget.onDownload!(entry.track));
                            if (action == 'history')
                              unawaited(showDialog<void>(context: context,
                                  builder: (_) => AlertDialog(
                                    content: SizedBox(width: 440,
                                      child: _ChartHistory(entries: [entry])),
                                  )));
                          },
                          itemBuilder: (_) => [
                                const PopupMenuItem(
                                    value: 'next', child: Text('Play next')),
                                if (widget.onAddToPlaylist != null)
                                  const PopupMenuItem(
                                      value: 'playlist',
                                      child: Text('Add to playlist')),
                                if (widget.onDownload != null)
                                  PopupMenuItem(value: 'download',
                                      child: Text(entry.track['offline_download_allowed'] == true
                                          ? 'Download song' : 'Save for offline…')),
                                if (entry.history.length > 1)
                                  const PopupMenuItem(value: 'history',
                                      child: Text('Song ranking history')),
                                PopupMenuItem(
                                    value: 'like',
                                    child: Text(widget.isLiked(entry.track)
                                        ? 'Remove from likes'
                                        : 'Add to likes')),
                              ]),
                    ]))
                ]);
              })),
    ]));
  }

  String _date(DateTime at) => MaterialLocalizations.of(context).formatShortMonthDay(at);

  String _datedEdition(DateTime at) => '${_date(at)} · ${TimeOfDay.fromDateTime(at).format(context)}';

  String? _movement(ChartEntry entry) {
    final last = entry.raw['last_at'];
    final lastRank = entry.raw['last_rank'];
    final previous = entry.previousRank;
    return switch (entry.raw['movement']) {
      'first' => 'First seen · #${entry.rank}',
      'returned' when last is num && lastRank is int =>
        'Back at #${entry.rank}\nLast #$lastRank · ${_date(DateTime.fromMillisecondsSinceEpoch((last * 1000).round()))}',
      'dropped' => '#${entry.previousRank} → Out',
      _ when previous != null => '#$previous → #${entry.rank}',
      _ => null,
    };
  }

  TextStyle _movementStyle(ChartEntry entry) => TextStyle(
    fontSize: 12,
    color: switch (entry.raw['movement']) {
      'first' => NeatieDesign.accent,
      'returned' => _returnColor,
      _ => NeatieDesign.muted,
    },
  );

  void _openSound(ChartEntry entry) {
    if (canAct) {
      unawaited(launchUrl(Uri.parse(entry.raw['sound_url'] as String),
          webOnlyWindowName: '_blank'));
    }
  }

  static const _returnColor = Color(0xff95b9a3);

  Widget _chartHistory(List<ChartEdition> window, ChartEdition? edition,
      String activeFilter, int ranked, int entered, bool tiktok) {
    final previous = edition?.previousAt;
    final span = (data?.chartHistory ?? const <ChartEdition>[])
        .where((point) => point.entries.isNotEmpty).length;
    final noun = tiktok ? 'sounds' : 'songs';
    final counts = {
      if (previous != null) ...{
        'entered': 'Entered · $entered',
        'first': 'First appearance · ${edition?.first ?? 0}',
        'returned': 'Returned · ${edition?.returned ?? 0}',
        'dropped': 'Dropped out · ${edition?.dropped.length ?? 0}',
      },
      'full': 'Full ranking · $ranked',
    };
    final canChart = window.any((value) => value.previousAt != null);
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        EditorialSurface(child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Wrap(spacing: 14, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text(tiktok ? 'Sounds entering the chart' : 'Songs entering the chart',
                  style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
                if (previous != null)
                  Text('$entered entered · ${edition?.retained ?? 0} stayed in the top 10',
                      style: const TextStyle(fontSize: 12)),
              ]),
            const SizedBox(height: 5),
            Text(canChart ? 'Compared with the preceding saved edition'
                : 'Chart changes appear after the next comparable edition.',
                style: const TextStyle(color: NeatieDesign.muted, fontSize: 12)),
            if (span > 4)
              Wrap(spacing: 6, children: [
                for (final size in [4, 8])
                  ChoiceChip(
                    label: Text('$size editions'), selected: editionLimit == size,
                    onSelected: (_) => setState(() => editionLimit = size),
                  ),
              ]),
            if (canChart) ...[
              const SizedBox(height: 8),
              _EditionBars(window: window, selected: edition, formatDate: _date,
                  onSelect: (value) => setState(() => selectedEdition = value.at)),
              const SizedBox(height: 8),
              const Wrap(spacing: 16, runSpacing: 6, children: [
                _HistoryKey(color: NeatieDesign.accent, label: 'First appearance in saved history'),
                _HistoryKey(color: _returnColor, label: 'Back after an absence'),
              ]),
            ],
          ]),
        )),
        const SizedBox(height: 16),
        Wrap(spacing: 16, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(previous == null ? 'Ranking' : 'What changed',
                style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
            if (edition != null)
              Text(previous == null ? _datedEdition(edition.at)
                  : '${_datedEdition(edition.at)} compared with ${_datedEdition(previous)}',
                  style: const TextStyle(color: NeatieDesign.muted, fontSize: 12)),
          ]),
        if (edition?.sampleSize case final int size)
          Padding(padding: const EdgeInsets.only(top: 6),
            child: Text('$size Vietnam Explore videos sampled',
                style: const TextStyle(color: NeatieDesign.muted, fontSize: 12))),
        if (counts.length > 1)
          Wrap(spacing: 6, runSpacing: 3, children: [
            for (final option in counts.entries)
              ChoiceChip(label: Text(option.value), selected: activeFilter == option.key,
                onSelected: (_) => setState(() => filter = option.key)),
          ])
        else
          Padding(padding: const EdgeInsets.only(top: 6),
            child: Text('$ranked ranked $noun',
                style: const TextStyle(color: NeatieDesign.muted, fontSize: 12))),
      ]),
    );
  }

  @override
  void dispose() {
    version++;
    poll?.cancel();
    super.dispose();
  }
}

class _EditionBars extends StatelessWidget {
  const _EditionBars({required this.window, required this.selected,
    required this.formatDate, required this.onSelect});
  final List<ChartEdition> window;
  final ChartEdition? selected;
  final String Function(DateTime) formatDate;
  final ValueChanged<ChartEdition> onSelect;

  @override
  Widget build(BuildContext context) {
    final highest = window.fold(0, (value, edition) =>
        math.max(value, (edition.first ?? 0) + (edition.returned ?? 0)));
    final step = math.max(1, (highest / 4).ceil());
    const height = 112.0;
    return LayoutBuilder(builder: (context, constraints) {
      final compact = constraints.maxWidth < 370;
      return SizedBox(height: height + 27, child: Stack(children: [
        for (var tick = 0; tick <= 4; tick++)
          Positioned(top: tick * height / 4, left: 0, right: 0, child: Row(children: [
            SizedBox(width: 26, child: Text('${(4 - tick) * step}',
                style: const TextStyle(color: NeatieDesign.muted, fontSize: 10))),
            const Expanded(child: Divider(height: 1, color: NeatieDesign.line)),
          ])),
        Positioned.fill(left: 26, child: Row(children: [
          for (final point in window)
            Expanded(child: Tooltip(
              message: point.previousAt == null ? formatDate(point.at)
                  : '${formatDate(point.at)} · ${point.first ?? 0} first seen · ${point.returned ?? 0} returned',
              child: Semantics(
                selected: identical(selected, point),
                child: InkWell(
                  onTap: () => onSelect(point),
                  borderRadius: BorderRadius.circular(6),
                  child: DecoratedBox(
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(6),
                      color: identical(selected, point)
                          ? NeatieDesign.muted.withValues(alpha: .08) : Colors.transparent,
                    ),
                    child: Column(children: [
                      SizedBox(height: height + 7, child: Align(
                        alignment: Alignment.bottomCenter,
                        child: FractionallySizedBox(widthFactor: .55, child: ClipRRect(
                          borderRadius: const BorderRadius.vertical(top: Radius.circular(3)),
                          child: Column(mainAxisSize: MainAxisSize.min, children: [
                            Container(height: (point.returned ?? 0) * height / (step * 4),
                                color: _ChartDetailState._returnColor),
                            Container(height: (point.first ?? 0) * height / (step * 4),
                                color: NeatieDesign.accent),
                          ]),
                        )),
                      )),
                      const SizedBox(height: 4),
                      Text(compact && window.length > 4 ? '${point.at.day}' : formatDate(point.at),
                        overflow: TextOverflow.ellipsis, maxLines: 1,
                        style: TextStyle(fontSize: 10, color: identical(selected, point)
                            ? NeatieDesign.ink : NeatieDesign.muted)),
                    ]),
                  ),
                ),
              ),
            )),
        ])),
      ]));
    });
  }
}

class _HistoryKey extends StatelessWidget {
  const _HistoryKey({required this.color, required this.label});
  final Color color;
  final String label;

  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
    SizedBox.square(dimension: 8, child: ColoredBox(color: color)),
    const SizedBox(width: 6),
    Text(label, style: const TextStyle(color: NeatieDesign.muted, fontSize: 11)),
  ]);
}

class _ChartHistory extends StatefulWidget {
  const _ChartHistory({required this.entries});
  final List<ChartEntry> entries;
  @override
  State<_ChartHistory> createState() => _ChartHistoryState();
}

class _ChartHistoryState extends State<_ChartHistory> {
  String? selected;
  @override
  Widget build(BuildContext context) {
    final entry = widget.entries.firstWhere(
        (e) => e.playableSourceId == selected,
        orElse: () => widget.entries.first);
    final history = entry.history;
    String date(DateTime at) => '${at.day}/${at.month}';
    return Padding(
        padding: const EdgeInsets.fromLTRB(24, 12, 24, 16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('Ranking history', style: NeatieDesign.eyebrow),
          DropdownButton<String>(
              isExpanded: true,
              value: entry.playableSourceId,
              items: [
                for (final track in widget.entries)
                  DropdownMenuItem(
                      value: track.playableSourceId,
                      child: Text(track.title,
                          maxLines: 1, overflow: TextOverflow.ellipsis))
              ],
              onChanged: (value) => setState(() => selected = value)),
          Semantics(
              label:
                  'Rank history for ${entry.title}: ${history.map((p) => '#${p.rank} on ${date(p.at)}').join(', ')}',
              child: RepaintBoundary(
                  child: SizedBox(
                      height: 90,
                      width: double.infinity,
                      child: CustomPaint(
                          painter: RankHistoryPainter(history, 1))))),
          const SizedBox(height: 8),
          Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
            Text(date(history.first.at)),
            Text('#${history.last.rank}'),
            Text(date(history.last.at)),
          ]),
        ]));
  }
}
