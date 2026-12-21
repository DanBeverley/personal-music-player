import 'dart:async';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'browser_audio.dart';
import 'design_system.dart';
import 'home_widgets.dart';
import 'web_player.dart';
import 'listening_room.dart';

/// Both layouts control the same browser audio element and playback session.
class PlaybackDock extends StatelessWidget {
  const PlaybackDock({
    super.key,
    required this.player,
    required this.audio,
    required this.wide,
    required this.liked,
    required this.onLike,
    required this.onRepeat,
    required this.onOpen,
    this.onAddToPlaylist,
  });
  final WebPlayer player;
  final BrowserAudio audio;
  final bool wide, liked;
  final VoidCallback onLike, onRepeat;
  final OpenListeningRoom onOpen;
  final Future<void> Function(Map<String, dynamic>)? onAddToPlaylist;
  Widget _identity({double cover = 52}) => Row(children: [
        HomeArtwork(
            api: player.api,
            item: player.current!,
            kind: 'track',
            size: cover,
            diagnosticKey: 'dock-${player.diagnostics['operation']}'),
        SizedBox(width: wide ? 14 : 9),
        Expanded(
            child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
              Text('${player.current?['title'] ?? ''}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                      fontSize: wide ? 14 : 13, fontWeight: FontWeight.w700)),
              const SizedBox(height: 4),
              Text(
                  player.selectionError ??
                      (player.pendingSelection != null
                          ? 'Preparing ${player.pendingSelection!['title'] ?? 'next song'}'
                          : player.error != null
                              ? player.error!
                              : '${player.current?['artist'] ?? player.current?['channel'] ?? ''}'),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                      fontSize: wide ? 12 : 11,
                      color:
                          player.error != null || player.selectionError != null
                              ? Colors.orangeAccent
                              : NeatieDesign.muted)),
            ])),
      ]);
  Widget _trackButton({double cover = 38}) => Semantics(
      button: true,
      excludeSemantics: true,
      label: 'Expand player: ${player.current?['title'] ?? ''}',
      value: player.error,
      liveRegion: player.error != null,
      onTap: () => onOpen(),
      child: InkWell(
        onTap: () => onOpen(),
        onLongPress: !wide && onAddToPlaylist != null ? _addCurrent : null,
        borderRadius: BorderRadius.circular(8),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 4),
          child: _identity(cover: cover),
        ),
      ));

  bool _supportsVolume(BuildContext context) =>
      Theme.of(context).platform != TargetPlatform.iOS &&
      Theme.of(context).platform != TargetPlatform.android;

  void _addCurrent() {
    final current = player.current;
    if (current != null && onAddToPlaylist != null) {
      unawaited(onAddToPlaylist!(current));
    }
  }

  void _queue() =>
      onOpen(pane: ListeningRoomPane.list);
  void _lyrics() =>
      onOpen(pane: ListeningRoomPane.lyrics);

  Widget _action(String label, IconData icon, VoidCallback? onPressed,
          {bool selected = false, bool mobile = false}) =>
      SizedBox(
        width: mobile ? 40 : 30,
        height: mobile ? 44 : 36,
        child: IconButton(
          tooltip: label,
          icon: Icon(icon, size: 18),
          onPressed: onPressed,
          padding: EdgeInsets.zero,
          color: selected ? NeatieDesign.accent : NeatieDesign.muted,
        ),
      );

  Widget _desktop(BuildContext context, double width) {
    final slim = width < 770;
    final compact = width < 1018;
    // Three Material icon targets (48), the play circle (34) and repeat (30).
    final transportWidth = slim ? (width * .32).clamp(210.0, 250.0).toDouble()
        : math.min(630.0, width * .34);
    final tools = Row(mainAxisSize: MainAxisSize.min, spacing: compact ? 0 : 9, children: [
      if (_supportsVolume(context))
        _DesktopVolume(audio: audio, compact: compact, muteOnly: slim),
      if (onAddToPlaylist != null)
        _action('Add current song to playlist', Icons.playlist_add_rounded, _addCurrent),
      _action('Lyrics', Icons.lyrics_outlined, _lyrics),
      if (compact)
        _action('Open queue', Icons.queue_music_rounded, _queue)
      else
        TextButton.icon(
          onPressed: _queue,
          style: TextButton.styleFrom(
            foregroundColor: NeatieDesign.muted,
            padding: const EdgeInsets.symmetric(horizontal: 6),
          ),
          icon: const Icon(Icons.queue_music_rounded, size: 19),
          label: const Text('Queue'),
        ),
    ]);
    return Row(children: [
      Expanded(child: Align(alignment: Alignment.centerLeft,
        child: ConstrainedBox(constraints: BoxConstraints(maxWidth: math.max(265, width * .25)),
          child: Row(children: [
            Expanded(child: _trackButton(cover: slim ? 42 : 55)),
            _action(liked ? 'Remove from likes' : 'Like current song',
                liked ? Icons.favorite : Icons.favorite_border, onLike, selected: liked),
          ])),
      )),
      const SizedBox(width: 10),
      SizedBox(
        width: transportWidth,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          PlaybackTransport(player: player, compact: true,
            dockRepeat: _action(audio.repeatOne ? 'Turn off repeat' : 'Repeat this song',
                audio.repeatOne ? Icons.repeat_one : Icons.repeat, onRepeat, selected: audio.repeatOne)),
          const SizedBox(height: 4),
          PlaybackProgressBar(player: player, compact: true),
        ]),
      ),
      const SizedBox(width: 10),
      if (slim) tools else Expanded(child: Align(alignment: Alignment.centerRight, child: tools)),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    if (player.current == null) return const SizedBox.shrink();
    return Material(
      color: NeatieDesign.surface,
      child: wide
          ? DecoratedBox(
              decoration: const BoxDecoration(
                border: Border(top: BorderSide(color: NeatieDesign.line)),
              ),
              child: Padding(
                padding: EdgeInsets.symmetric(
                    horizontal: MediaQuery.sizeOf(context).width > 940 ? 28 : 15,
                    vertical: 10),
                child: LayoutBuilder(
                    builder: (context, bounds) => _desktop(context, bounds.maxWidth)),
              ),
            )
          : Stack(children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(14, 10, 6, 8),
                child: Row(children: [
                  Expanded(child: _trackButton(cover: 43)),
                  _action(liked ? 'Remove from likes' : 'Like current song',
                      liked ? Icons.favorite : Icons.favorite_border, onLike,
                      selected: liked, mobile: true),
                  PlaybackTransport(player: player, phoneDock: true, compact: true),
                  _action('Open queue', Icons.queue_music_rounded, _queue, mobile: true),
                ]),
              ),
              Positioned(top: 0, left: 0, right: 0,
                child: _DockSeekBar(key: ValueKey(player.current), player: player)),
            ]),
    );
  }
}

class _DockSeekBar extends StatefulWidget {
  const _DockSeekBar({super.key, required this.player});
  final WebPlayer player;
  @override
  State<_DockSeekBar> createState() => _DockSeekBarState();
}

class _DockSeekBarState extends State<_DockSeekBar> {
  double? preview;

  @override
  Widget build(BuildContext context) => LayoutBuilder(builder: (context, bounds) {
    final player = widget.player;
    void update(double x) {
      if (player.duration > 0 && bounds.maxWidth > 0) {
        setState(() => preview = (x / bounds.maxWidth).clamp(0.0, 1.0));
      }
    }
    void finish(bool commit) {
      final value = preview;
      setState(() => preview = null);
      if (commit && value != null && player.duration > 0) {
        player.seek(value * player.duration);
      }
    }
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onLongPressStart: (d) => update(d.localPosition.dx),
      onLongPressMoveUpdate: (d) => update(d.localPosition.dx),
      onLongPressEnd: (_) => finish(true),
      onLongPressCancel: () => finish(false),
      child: SizedBox(height: 18, child: AnimatedBuilder(
        animation: player.progress,
        builder: (_, __) {
          final value = preview ?? (player.duration > 0
              ? (player.position / player.duration).clamp(0.0, 1.0) : 0.0);
          return Semantics(
            label: 'Seek', value: '${(value * 100).round()}%',
            onIncrease: player.duration > 0 ? () => player.seek(math.min(player.duration, player.position + 10)) : null,
            onDecrease: player.duration > 0 ? () => player.seek(math.max(0.0, player.position - 10)) : null,
            child: Stack(children: [
              AnimatedContainer(
                duration: const Duration(milliseconds: 120),
                height: preview == null ? 2 : 6,
                child: LinearProgressIndicator(value: value, minHeight: 2,
                  color: NeatieDesign.accent, backgroundColor: NeatieDesign.line)),
              if (preview != null) Positioned(
                left: (bounds.maxWidth * value - 6).clamp(0.0, math.max(0.0, bounds.maxWidth - 12)),
                child: const DecoratedBox(decoration: BoxDecoration(
                  color: NeatieDesign.accent, shape: BoxShape.circle),
                  child: SizedBox.square(dimension: 12))),
            ]));
        })));
  });
}

class _DesktopVolume extends StatefulWidget {
  const _DesktopVolume({required this.audio, required this.compact, required this.muteOnly});
  final BrowserAudio audio;
  final bool compact, muteOnly;
  @override
  State<_DesktopVolume> createState() => _DesktopVolumeState();
}

class _DesktopVolumeState extends State<_DesktopVolume> {
  double _previous = 1;

  @override
  Widget build(BuildContext context) {
    final volume = widget.audio.element.volume.clamp(0.0, 1.0);
    return Row(mainAxisSize: MainAxisSize.min, children: [
      SizedBox(
          width: 30,
          height: 36,
          child: IconButton(
            tooltip: volume == 0 ? 'Unmute' : 'Mute',
            padding: EdgeInsets.zero,
            onPressed: () => setState(() {
              if (volume > 0) _previous = volume;
              widget.audio.element.volume = volume == 0 ? _previous : 0;
            }),
            icon: Icon(
                volume == 0
                    ? Icons.volume_off_outlined
                    : Icons.volume_up_outlined,
                size: 18),
          )),
      if (!widget.muteOnly) SizedBox(
        width: widget.compact ? 51 : 104,
        child: MergeSemantics(
          child: Semantics(
            label: 'Volume',
            child: Slider(
              value: volume,
              semanticFormatterCallback: (value) =>
                  'Volume ${(value * 100).round()} percent',
              onChanged: (value) =>
                  setState(() => widget.audio.element.volume = value),
            ),
          ),
        ),
      ),
    ]);
  }
}
