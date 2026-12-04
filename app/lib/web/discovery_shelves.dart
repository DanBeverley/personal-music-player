import 'dart:async';

import 'package:flutter/material.dart';

import '../logic/charts_provider.dart';
import '../logic/new_releases_provider.dart';
import '../logic/track_metadata.dart';
import 'catalog_api.dart';
import 'catalog_detail.dart';
import 'browse_widgets.dart' show BrowsePageStack;
import 'chart_detail.dart';
import 'chart_region.dart';
import 'design_system.dart';
import 'home_widgets.dart';
import 'web_player.dart';

class ExploreScreen extends StatefulWidget {
  const ExploreScreen({
    super.key,
    required this.api,
    required this.player,
    required this.active,
    required this.region,
    required this.onLike,
    required this.isLiked,
    required this.affinityArtists,
    this.onAddToPlaylist,
    this.onDownload,
    this.savedAlbums = const [],
    this.onSaveAlbum,
  });

  final CatalogApi api;
  final WebPlayer player;
  final bool active;
  final ChartRegion region;
  final Future<void> Function(Map<String, dynamic>) onLike;
  final Future<void> Function(Map<String, dynamic>)? onAddToPlaylist;
  final Future<void> Function(Map<String, dynamic>)? onDownload;
  final bool Function(Map<String, dynamic>) isLiked;
  final Set<String> affinityArtists;
  final List<Map<String, dynamic>> savedAlbums;
  final ValueChanged<Map<String, dynamic>>? onSaveAlbum;

  @override
  State<ExploreScreen> createState() => _ExploreScreenState();
}

class _ExploreScreenState extends State<ExploreScreen> {
  static const sources = {
    'all': 'All charts',
    'youtube': 'YouTube Music',
    'listenbrainz': 'ListenBrainz',
    'lastfm': 'Last.fm',
  };

  String view = 'charts', source = 'all', kind = 'album';
  String soundRegion = 'VN';
  static const soundRegions = {'VN': 'Vietnam', 'GLOBAL': 'Global'};
  Map<String, ChartsSnapshot> soundCharts = {};
  Timer? _soundPoll;
  bool _checkingSounds = false;
  bool forYou = false;
  Future<NewReleasesSnapshot>? releases;
  Timer? _releasePoll;
  int _releasePolls = 0;
  final _details = <({String kind, String id, String title, Map<String, dynamic>? seed})>[];

  @override
  void initState() {
    super.initState();
    if (widget.active) {
      unawaited(widget.region.initialize());
      unawaited(_loadSoundCharts());
    }
  }

  @override
  void didUpdateWidget(covariant ExploreScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active && !oldWidget.active) {
      unawaited(widget.region.initialize());
      unawaited(_loadSoundCharts());
      if (view == 'releases') _loadReleases();
    } else if (!widget.active) {
      _releasePoll?.cancel();
      _soundPoll?.cancel();
    }
  }

  Future<void> _loadSoundCharts({int retries = 12}) async {
    if (_checkingSounds || !widget.active) return;
    _checkingSounds = true;
    final found = await Future.wait(soundRegions.keys.map((country) async {
      try {
        return await widget.api.cachedCharts(
            ChartQuery(country: country, source: 'tiktok', range: 'day'));
      } catch (_) {
        return null;
      }
    }));
    _checkingSounds = false;
    if (!mounted || !widget.active) return;
    final published = {
      for (final chart in found.whereType<ChartsSnapshot>())
        if (chart.entries.any((entry) => entry.isTikTokSound)) chart.country: chart,
    };
    setState(() {
      soundCharts = {...soundCharts, ...published};
      if (soundCharts.isEmpty && view == 'tiktok') view = 'charts';
      if (soundCharts.isNotEmpty && !soundCharts.containsKey(soundRegion)) {
        soundRegion = soundCharts.keys.first;
      }
    });
    if (retries > 0 && found.whereType<ChartsSnapshot>()
        .any((chart) => chart.refreshing || chart.isWarming)) {
      _soundPoll = Timer(const Duration(seconds: 6),
          () => unawaited(_loadSoundCharts(retries: retries - 1)));
    }
  }

  void _loadReleases({bool refresh = false}) {
    _releasePoll?.cancel();
    if (refresh) _releasePolls = 0;
    final task = widget.api.cachedNewReleases(refresh: refresh);
    setState(() => releases = task);
    unawaited(task.then<void>((value) {
      if (!mounted ||
          !widget.active ||
          view != 'releases' ||
          !identical(releases, task)) return;
      if ((value.status == 'preparing' ||
              value.status == 'stale' ||
              const {'queued', 'running', 'preparing'}
                  .contains(value.refreshStatus)) &&
          _releasePolls++ < 12) {
        _releasePoll = Timer(const Duration(seconds: 5), _loadReleases);
      }
    }, onError: (Object _, StackTrace __) {}));
  }

  @override
  void dispose() {
    _releasePoll?.cancel();
    _soundPoll?.cancel();
    super.dispose();
  }

  void _open(String kind, String id, String title,
      {Map<String, dynamic>? seed}) {
    if (id.isEmpty) return;
    final current = _details.lastOrNull;
    if (current?.kind == kind && current?.id == id) return;
    setState(() => _details.add((kind: kind, id: id, title: title, seed: seed)));
  }

  @override
  Widget build(BuildContext context) => BrowsePageStack(children: [
    _buildExplore(),
    for (final (index, opened) in _details.indexed)
      CatalogDetail(
        key: ValueKey('${opened.kind}:${opened.id}'),
        api: widget.api,
        player: widget.player,
        active: widget.active && index == _details.length - 1,
        kind: opened.kind,
        id: opened.id,
        title: opened.title,
        initialItem: opened.seed,
        onLike: widget.onLike,
        isLiked: widget.isLiked,
        onAddToPlaylist: widget.onAddToPlaylist,
        isAlbumSaved: (album) => widget.savedAlbums.any(
            (item) => catalogAlbumId(item) == catalogAlbumId(album)),
        onSaveAlbum: widget.onSaveAlbum,
        onOpen: _open,
        onBack: () => setState(() { _details.removeLast(); }),
      ),
  ]);

  Widget _buildExplore() {
    final wide = MediaQuery.sizeOf(context).width >= 850;
    return Padding(
      padding: EdgeInsets.fromLTRB(wide ? 36 : 16, 10, wide ? 36 : 16, 0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Explore', style: NeatieDesign.display(wide ? 54 : 36)),
          const SizedBox(height: 12),
          Wrap(spacing: 8, children: [
            if (soundCharts.isNotEmpty) ChoiceChip(
              label: const Text('TikTok Trending'),
              selected: view == 'tiktok',
              onSelected: (_) {
                _releasePoll?.cancel();
                setState(() => view = 'tiktok');
              },
            ),
            ChoiceChip(
              label: const Text('Charts'),
              selected: view == 'charts',
              onSelected: (_) {
                _releasePoll?.cancel();
                setState(() => view = 'charts');
              },
            ),
            ChoiceChip(
              label: const Text('New Releases'),
              selected: view == 'releases',
              onSelected: (_) {
                setState(() => view = 'releases');
                _releasePolls = 0;
                _loadReleases();
              },
            ),
          ]),
          const SizedBox(height: 12),
          Expanded(child: switch (view) {
            'charts' => _charts(),
            'tiktok' => _tiktok(),
            _ => _releases(),
          }),
        ],
      ),
    );
  }

  Widget _tiktok() => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Wrap(spacing: 8, children: [
        for (final entry in soundRegions.entries)
          if (soundCharts.containsKey(entry.key)) ChoiceChip(
            label: Text(entry.value),
            selected: soundRegion == entry.key,
            onSelected: (_) => setState(() => soundRegion = entry.key),
          ),
      ]),
      Expanded(child: widget.active ? ChartDetail(
        key: ValueKey('tiktok:$soundRegion'),
        embedded: true,
        api: widget.api,
        player: widget.player,
        query: ChartQuery(country: soundRegion, source: 'tiktok', range: 'day'),
        initial: soundCharts[soundRegion],
        title: soundRegion == 'VN' ? 'Rising Sounds in Vietnam' : 'TikTok Viral Sounds · Global',
        onLike: widget.onLike,
        isLiked: widget.isLiked,
        isActive: () => mounted && widget.active && view == 'tiktok',
      ) : const SizedBox.shrink()),
    ],
  );

  Widget _charts() => ListenableBuilder(
        listenable: widget.region,
        builder: (context, _) {
          final region = widget.region;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(spacing: 12, runSpacing: 8, children: [
                SizedBox(
                  width: 156,
                  child: DropdownButtonFormField<String>(
                    key: ValueKey(region.selection),
                    initialValue: region.selection,
                    isExpanded: true,
                    decoration: const InputDecoration(
                        labelText: 'Region', isDense: true),
                    items: [
                      const DropdownMenuItem(
                          value: 'AUTO', child: Text('Automatic')),
                      for (final entry in chartCountries.entries)
                        DropdownMenuItem(
                            value: entry.key, child: Text(entry.value)),
                    ],
                    onChanged: (value) {
                      if (value != null) unawaited(region.choose(value));
                    },
                  ),
                ),
                SizedBox(
                  width: 155,
                  child: DropdownButtonFormField<String>(
                    initialValue: source,
                    isExpanded: true,
                    decoration: const InputDecoration(
                        labelText: 'Source', isDense: true),
                    items: [
                      for (final entry in sources.entries)
                        DropdownMenuItem(
                            value: entry.key, child: Text(entry.value)),
                    ],
                    onChanged: (value) {
                      if (value != null) setState(() => source = value);
                    },
                  ),
                ),
              ]),
              const SizedBox(height: 6),
              Expanded(
                  child: widget.active
                      ? ChartDetail(
                          key: ValueKey('${region.country}:$source'),
                          embedded: true,
                          api: widget.api,
                          player: widget.player,
                          query: ChartQuery(
                              country: region.country, source: source),
                          title: source == 'all'
                              ? '${chartCountries[region.country] ?? region.country} Top 60'
                              : sources[source]!,
                          onLike: widget.onLike,
                          isLiked: widget.isLiked,
                          onAddToPlaylist: widget.onAddToPlaylist,
                          onDownload: widget.onDownload,
                          isActive: () =>
                              mounted && widget.active && view == 'charts',
                        )
                      : const SizedBox.shrink()),
            ],
          );
        },
      );

  Widget _releases() => FutureBuilder<NewReleasesSnapshot>(
        future: releases,
        builder: (context, snapshot) {
          final entries = [
            for (final entry
                in snapshot.data?.entries ?? const <NewReleaseEntry>[])
              if (entry.raw['entry_type'] == kind &&
                  (!forYou ||
                      widget.affinityArtists
                          .contains(entry.artist.trim().toLowerCase())) &&
                  (kind != 'album' || entry.raw['detail_ready'] == true))
                entry,
          ]..sort((a, b) => b.releaseDate.compareTo(a.releaseDate));
          final loading = snapshot.connectionState == ConnectionState.waiting;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(children: [
                Expanded(
                    child: Wrap(spacing: 8, children: [
                  for (final (value, label) in [
                    ('album', 'Albums'),
                    ('track', 'Singles')
                  ])
                    ChoiceChip(
                      label: Text(label),
                      selected: kind == value,
                      onSelected: (_) => setState(() => kind = value),
                    ),
                  if (widget.affinityArtists.isNotEmpty)
                    FilterChip(
                      label: const Text('For You'),
                      selected: forYou,
                      onSelected: (value) => setState(() => forYou = value),
                    ),
                ])),
                IconButton(
                  tooltip: 'Refresh new releases',
                  icon: const Icon(Icons.refresh_rounded),
                  onPressed:
                      loading ? null : () => _loadReleases(refresh: true),
                ),
              ]),
              const SizedBox(height: 16),
              Expanded(
                  child: entries.isEmpty
                      ? Center(
                          child: loading
                              ? const NeatieLoading(
                                  label: 'Loading new releases',
                                  showLabel: true)
                              : Text(snapshot.hasError
                                  ? 'New releases could not load.'
                                  : snapshot.data?.status == 'preparing'
                                      ? 'Preparing new releases…'
                                      : forYou
                                          ? 'No recent releases match your artists.'
                                          : 'No new releases are available yet.'))
                      : GridView.builder(
                          key: PageStorageKey('explore-releases:$kind:$forYou'),
                          padding: const EdgeInsets.only(bottom: 20),
                          gridDelegate:
                              const SliverGridDelegateWithMaxCrossAxisExtent(
                            maxCrossAxisExtent: 230,
                            mainAxisExtent: 244,
                            mainAxisSpacing: 14,
                            crossAxisSpacing: 14,
                          ),
                          itemCount: entries.length,
                          itemBuilder: (context, index) {
                            final entry = entries[index];
                            return EditorialSurface(
                                child: Material(
                              color: Colors.transparent,
                              child: InkWell(
                                onTap: () {
                                  if (kind == 'album') {
                                    _open('album', entry.id, entry.title,
                                        seed: entry.raw);
                                  } else {
                                    unawaited(widget.player.startQueue(
                                      [
                                        for (final song in entries)
                                          normalizeTrack({
                                            ...song.raw,
                                            'channel': song.artist,
                                          })
                                      ],
                                      index,
                                      'New Releases',
                                    ));
                                  }
                                },
                                child: Padding(
                                  padding: const EdgeInsets.all(10),
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Expanded(
                                          child: LayoutBuilder(
                                              builder: (context, bounds) =>
                                                  Align(
                                                      alignment:
                                                          Alignment.center,
                                                      child: HomeArtwork(
                                                        api: widget.api.api,
                                                        item: entry.raw,
                                                        kind: kind,
                                                        size: bounds.maxWidth <
                                                                bounds.maxHeight
                                                            ? bounds.maxWidth
                                                            : bounds.maxHeight,
                                                      )))),
                                      const SizedBox(height: 8),
                                      Text(entry.title,
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis),
                                      Text(entry.artist,
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: const TextStyle(
                                              color: NeatieDesign.muted)),
                                      if (entry.releaseDate.isNotEmpty)
                                        Text(entry.releaseDate,
                                            style: const TextStyle(
                                                color: NeatieDesign.muted,
                                                fontSize: 11)),
                                    ],
                                  ),
                                ),
                              ),
                            ));
                          },
                        )),
            ],
          );
        },
      );
}
