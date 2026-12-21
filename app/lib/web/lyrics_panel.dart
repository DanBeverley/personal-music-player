import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show ScrollDirection;
import '../logic/track_metadata.dart';
import 'design_system.dart';
import 'web_player.dart';

/// Presentation for Android's existing /lyrics contract; shares the live player.
class LyricsPanel extends StatefulWidget {
  const LyricsPanel({
    super.key,
    required this.player,
    required this.onAskLine,
    this.active = true,
  });
  final WebPlayer player;
  final ValueChanged<String?> onAskLine;
  final bool active;
  @override
  State<LyricsPanel> createState() => _LyricsPanelState();
}

class _LyricsPanelState extends State<LyricsPanel> {
  final _lyricsScroll = ScrollController();
  Map<String, dynamic> data = {};
  String selected = '';
  int generation = 0, active = -1;
  bool loading = false, failed = false, follow = true;
  bool _scrollScheduled = false;
  List<GlobalKey> lineKeys = [];
  // Parse each answer once. Progress can tick many times during one line.
  List<Map<String, dynamic>> lines = const [];
  List<Map<String, dynamic>> _parseLines() => (data['lines'] as List? ?? [])
      .whereType<Map>()
      .map((value) => Map<String, dynamic>.from(value))
      .where((value) => '${value['text'] ?? ''}'.trim().isNotEmpty)
      .toList();
  bool get synced => data['has_timestamps'] == true;
  String get currentKey =>
      '${widget.player.api.userScopeId}|${extractTrackId(widget.player.current) ?? ''}';
  @override
  void initState() {
    super.initState();
    widget.player.addListener(_changed);
    widget.player.progress.addListener(_changed);
    if (widget.active) unawaited(_load());
  }

  void _changed() {
    if (!widget.active) return;
    if (currentKey != selected) {
      unawaited(_load());
      return;
    }
    final position = widget.player.position * 1000;
    var index = -1;
    final currentLines = lines;
    if (synced) {
      for (var i = 0; i < currentLines.length; i++) {
        final start = currentLines[i]['start_time_ms'];
        final end = currentLines[i]['end_time_ms'];
        if (start is num &&
            start >= 0 &&
            position >= start &&
            (end is! num || position < end)) index = i;
      }
    }
    if (index != active && mounted) {
      setState(() => active = index);
      _scroll();
    }
  }

  void _scroll() {
    if (_scrollScheduled ||
        !widget.active ||
        !follow ||
        active < 0 ||
        active >= lineKeys.length) return;
    _scrollScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _scrollScheduled = false;
      if (!mounted ||
          !widget.active ||
          !follow ||
          active < 0 ||
          active >= lineKeys.length) return;
      final context = lineKeys[active].currentContext;
      final line = context?.findRenderObject();
      if (context != null &&
          line != null &&
          line.attached &&
          _lyricsScroll.hasClients) {
        // Following a line must only move the lyrics, even inside Now Playing.
        unawaited(
          _lyricsScroll.position.ensureVisible(
            line,
            alignment: .5,
            duration: MediaQuery.disableAnimationsOf(context)
                ? Duration.zero
                : const Duration(milliseconds: 400),
            curve: Curves.easeInOutCubic,
          ),
        );
      }
    });
  }

  Future<void> _load({bool refresh = false}) async {
    final track = widget.player.current;
    final key = currentKey;
    final version = ++generation;
    final ready =
        !refresh && track != null ? widget.player.cachedLyrics(track) : null;
    selected = key;
    setState(() {
      data = ready ?? {};
      lines = const [];
      active = -1;
      failed = false;
      loading = ready == null;
      follow = true;
      lineKeys = [];
    });
    if (track == null) {
      setState(() => loading = false);
      return;
    }
    try {
      final result =
          ready ?? await widget.player.lyricsFor(track, refresh: refresh);
      if (!mounted || version != generation || key != currentKey) return;
      setState(() {
        data = result;
        lines = _parseLines();
        loading = false;
        failed = result['lyrics_status'] == 'provider_error';
        lineKeys = List.generate(lines.length, (_) => GlobalKey());
      });
      _changed();
    } catch (_) {
      if (mounted && version == generation && key == currentKey)
        setState(() {
          loading = false;
          failed = true;
        });
    }
  }

  @override
  void didUpdateWidget(covariant LyricsPanel old) {
    super.didUpdateWidget(old);
    if (old.player != widget.player) {
      old.player.removeListener(_changed);
      old.player.progress.removeListener(_changed);
      widget.player.addListener(_changed);
      widget.player.progress.addListener(_changed);
    }
    if (widget.active && (!old.active || old.player != widget.player)) {
      _changed();
      _scroll();
    } else if (!widget.active &&
        currentKey != selected &&
        selected.isNotEmpty) {
      // A stale answer must never appear while scrolling to a new song.
      generation++;
      selected = '';
      data = {};
      lines = const [];
      lineKeys = [];
      active = -1;
      failed = loading = false;
    }
  }

  @override
  void dispose() {
    generation++;
    widget.player.removeListener(_changed);
    widget.player.progress.removeListener(_changed);
    _lyricsScroll.dispose();
    super.dispose();
  }

  Widget _line(Map<String, dynamic> line, int index, Duration motion) {
    final highlighted = synced && active == index;
    final start = line['start_time_ms'];
    final canSeek = synced && start is num && start >= 0;
    return Padding(
      key: lineKeys[index],
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: TextButton(
        style: TextButton.styleFrom(
          alignment: Alignment.centerLeft,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(8),
          ),
          padding: const EdgeInsets.symmetric(vertical: 10),
        ),
        onPressed:
            canSeek ? () => widget.player.seek(start.toDouble() / 1000) : null,
        child: AnimatedSlide(
          offset: highlighted && motion != Duration.zero
              ? const Offset(.022, 0)
              : Offset.zero,
          duration: motion,
          curve: Curves.easeOutCubic,
          child: AnimatedDefaultTextStyle(
            duration: motion,
            curve: Curves.easeOutCubic,
            style: TextStyle(
              fontFamily: 'NeatieSans',
              fontSize:
                  (MediaQuery.sizeOf(context).width * .02).clamp(19.0, 31.0),
              height: 1.35,
              letterSpacing: -.8,
              fontWeight: FontWeight.w800,
            ).copyWith(
              color: !synced
                  ? NeatieDesign.ink
                  : highlighted
                      ? NeatieDesign.accent
                      : const Color(0xff868681),
            ),
            child: Text('${line['text']}'),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final motion = MediaQuery.disableAnimationsOf(context)
        ? Duration.zero
        : const Duration(milliseconds: 290);
    final currentLines = lines;
    final hasLyrics = data['has_lyrics'] == true && currentLines.isNotEmpty;
    void ask() {
      final line = active >= 0 && active < currentLines.length
          ? currentLines[active]['text']?.toString()
          : null;
      widget.onAskLine(line);
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
                child: Text('Lyrics',
                    style: NeatieDesign.display(
                        MediaQuery.sizeOf(context).width > 1000 ? 32 : 24))),
            if (synced)
              OutlinedButton.icon(
                style: OutlinedButton.styleFrom(
                    shape: const StadiumBorder(),
                    minimumSize: const Size(0, 42)),
                onPressed: () {
                  setState(() => follow = !follow);
                  if (follow) _scroll();
                },
                icon: const Icon(Icons.graphic_eq, size: 17),
                label: Text(follow ? 'Following' : 'Follow'),
              ),
            if (failed)
              IconButton(
                  tooltip: 'Retry lyrics',
                  onPressed: () => _load(refresh: true),
                  icon: const Icon(Icons.refresh)),
          ],
        ),
        Expanded(
          child: loading
              ? const Center(
                  child: NeatieLoading(
                    label: 'Finding lyrics',
                    showLabel: true,
                  ),
                )
              : !hasLyrics
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Text(
                          failed
                              ? 'Lyrics are unavailable right now. Tap Retry to try again.'
                              : data['lyrics_status'] == 'instrumental'
                                  ? 'This recording is instrumental.'
                                  : 'No lyrics found for this recording.',
                          textAlign: TextAlign.center,
                        ),
                      ),
                    )
                  : NotificationListener<UserScrollNotification>(
                      onNotification: (notification) {
                        if (follow &&
                            notification.direction != ScrollDirection.idle) {
                          setState(() => follow = false);
                        }
                        return false;
                      },
                      child: LayoutBuilder(
                          builder: (_, bounds) => ShaderMask(
                              blendMode: BlendMode.dstIn,
                              shaderCallback: (rect) => const LinearGradient(
                                      begin: Alignment.topCenter,
                                      end: Alignment.bottomCenter,
                                      colors: [
                                        Colors.transparent,
                                        Colors.black,
                                        Colors.black,
                                        Colors.transparent
                                      ],
                                      stops: [
                                        0,
                                        .15,
                                        .85,
                                        1
                                      ]).createShader(rect),
                              child: SingleChildScrollView(
                                controller: _lyricsScroll,
                                physics: synced && follow
                                    ? const NeverScrollableScrollPhysics()
                                    : null,
                                primary: false,
                                padding: EdgeInsets.symmetric(
                                    vertical: synced && follow
                                        ? bounds.maxHeight * .46
                                        : bounds.maxHeight * .13),
                                child: Column(
                                  crossAxisAlignment:
                                      CrossAxisAlignment.stretch,
                                  children: [
                                    for (var i = 0;
                                        i < currentLines.length;
                                        i++)
                                      _line(currentLines[i], i, motion),
                                  ],
                                ),
                              ))),
                    ),
        ),
        Align(
            alignment: Alignment.centerRight,
            child: OutlinedButton.icon(
                style: OutlinedButton.styleFrom(
                    shape: const StadiumBorder(),
                    minimumSize: const Size(0, 42)),
                onPressed: ask,
                icon: const Icon(Icons.lyrics_outlined, size: 17),
                label: const Text('Behind the Line'))),
      ],
    );
  }
}
