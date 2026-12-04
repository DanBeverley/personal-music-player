import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show ScrollDirection;
import '../logic/track_metadata.dart';
import 'design_system.dart';
import 'web_player.dart';

/// Presentation for Android's existing /lyrics contract; shares the live player.
class LyricsPanel extends StatefulWidget {
  const LyricsPanel(
      {super.key,
      required this.player,
      this.onClose,
      this.onAsk,
      this.onAskLine,
      this.active = true,
      this.minimalHeader = false});
  final WebPlayer player;
  final VoidCallback? onClose;
  final VoidCallback? onAsk;
  final ValueChanged<String?>? onAskLine;
  final bool active;
  final bool minimalHeader;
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
  List<Map<String, dynamic>> get lines => (data['lines'] as List? ?? [])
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
    unawaited(_load());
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
      if (context != null && line != null && line.attached &&
          _lyricsScroll.hasClients) {
        // Following a line must only move the lyrics, even inside Now Playing.
        unawaited(_lyricsScroll.position.ensureVisible(line,
            alignment: .5,
            duration: MediaQuery.disableAnimationsOf(context)
                ? Duration.zero
                : const Duration(milliseconds: 400),
            curve: Curves.easeInOutCubic));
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
      child: AnimatedContainer(
        duration: motion,
        curve: Curves.easeOutCubic,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          color: NeatieDesign.accent.withValues(alpha: highlighted ? .10 : 0),
        ),
        child: TextButton(
          style: TextButton.styleFrom(
            alignment: Alignment.centerLeft,
            shape:
                RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
          ),
          onPressed: canSeek
              ? () => widget.player.seek(start.toDouble() / 1000)
              : null,
          child: AnimatedSlide(
            offset: highlighted && motion != Duration.zero
                ? const Offset(.022, 0)
                : Offset.zero,
            duration: motion,
            curve: Curves.easeOutCubic,
            child: AnimatedDefaultTextStyle(
              duration: motion,
              curve: Curves.easeOutCubic,
              style: const TextStyle(
                      fontFamily: 'NeatieSans',
                      fontSize: 23,
                      height: 1.4,
                      fontWeight: FontWeight.w600)
                  .copyWith(
                color: !synced
                    ? NeatieDesign.ink
                    : highlighted
                        ? NeatieDesign.accent
                        : NeatieDesign.muted,
              ),
              child: Text('${line['text']}'),
            ),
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
    final ask = widget.onAskLine == null
        ? widget.onAsk
        : () {
            final line = active >= 0 && active < currentLines.length
                ? currentLines[active]['text']?.toString()
                : null;
            widget.onAskLine!(line);
          };
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (widget.minimalHeader)
        Align(
            alignment: Alignment.centerRight,
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              if (ask != null)
                IconButton(
                    tooltip: 'Ask about the lyrics',
                    iconSize: 18,
                    onPressed: ask,
                    icon: const Icon(Icons.auto_awesome_outlined)),
              TooltipVisibility(
                  visible: widget.active,
                  child: IconButton(
                      tooltip: 'Close lyrics',
                      iconSize: 16,
                      onPressed: () {
                        Tooltip.dismissAllToolTips();
                        (widget.onClose ?? () => Navigator.pop(context))();
                      },
                      icon: const Icon(Icons.close)))
            ]))
      else
        Padding(
            padding: const EdgeInsets.fromLTRB(24, 12, 16, 12),
            child: Row(children: [
              Expanded(
                  child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                    Text('Lyrics', style: NeatieDesign.display(28)),
                    Text('${widget.player.current?['title'] ?? ''}',
                        maxLines: 1, overflow: TextOverflow.ellipsis),
                    if (hasLyrics)
                      Text(
                          '${synced ? 'Synced lyrics' : 'Lyrics'}${data['source'] == null ? '' : ' · ${data['source']}'}',
                          style: const TextStyle(
                              color: NeatieDesign.muted, fontSize: 12)),
                  ])),
              IconButton(
                  tooltip: 'Retry lyrics',
                  onPressed: loading ? null : () => _load(refresh: true),
                  icon: const Icon(Icons.refresh)),
              if (ask != null)
                IconButton(
                  tooltip: 'Behind the lyrics',
                  onPressed: ask,
                  icon: const Icon(Icons.forum_outlined),
                ),
              IconButton(
                  tooltip: 'Close lyrics',
                  onPressed: widget.onClose ?? () => Navigator.pop(context),
                  icon: const Icon(Icons.close)),
            ])),
      if (synced && !follow)
        Align(
            alignment: Alignment.centerRight,
            child: TextButton(
                onPressed: () {
                  setState(() => follow = true);
                  _scroll();
                },
                child: const Text('Follow lyrics'))),
      Expanded(
          child: loading
              ? const Center(
                  child:
                      NeatieLoading(label: 'Finding lyrics', showLabel: true))
              : !hasLyrics
                  ? Center(
                      child: Padding(
                          padding: const EdgeInsets.all(24),
                          child: Text(
                              failed
                                  ? (widget.minimalHeader
                                      ? 'Lyrics are unavailable right now. Please try again later.'
                                      : 'Lyrics are unavailable right now. Tap Retry to try again.')
                                  : data['lyrics_status'] == 'instrumental'
                                      ? 'This recording is instrumental.'
                                      : 'No lyrics found for this recording.',
                              textAlign: TextAlign.center)))
                  : NotificationListener<UserScrollNotification>(
                      onNotification: (notification) {
                        if (follow &&
                            notification.direction != ScrollDirection.idle) {
                          setState(() => follow = false);
                        }
                        return false;
                      },
                      child: SingleChildScrollView(
                          controller: _lyricsScroll,
                          primary: false,
                          padding: const EdgeInsets.fromLTRB(24, 16, 24, 40),
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                for (var i = 0; i < currentLines.length; i++)
                                  _line(currentLines[i], i, motion),
                              ])))),
    ]);
  }
}
