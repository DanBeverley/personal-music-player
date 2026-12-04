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
    this.queueOpen = false,
    this.onAddToPlaylist,
  });
  final WebPlayer player;
  final BrowserAudio audio;
  final bool wide, liked;
  final bool queueOpen;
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
        const SizedBox(width: 14),
        Expanded(
            child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
              Text('${player.current?['title'] ?? ''}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                      fontSize: 13, fontWeight: FontWeight.w700)),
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
                      fontSize: 11,
                      color:
                          player.error != null || player.selectionError != null
                              ? Colors.orangeAccent
                              : NeatieDesign.muted)),
            ])),
      ]);
  Widget _trackButton() => Semantics(
      button: true,
      excludeSemantics: true,
      label: 'Expand player: ${player.current?['title'] ?? ''}',
      value: player.error,
      liveRegion: player.error != null,
      onTap: () => onOpen(),
      child: InkWell(
        onTap: () => onOpen(),
        borderRadius: BorderRadius.circular(8),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 4),
          child: _identity(cover: wide ? 46 : 38),
        ),
      ));

  bool _supportsVolume(BuildContext context) =>
      Theme.of(context).platform != TargetPlatform.iOS &&
      Theme.of(context).platform != TargetPlatform.android;

  Widget _separator() =>
      const SizedBox(height: 25, width: 10, child: VerticalDivider(width: 10));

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

  Widget _desktopActions(BuildContext context, {required bool compact}) => Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (_supportsVolume(context)) ...[
            _DesktopVolume(audio: audio, compact: compact),
            _separator(),
          ],
          if (onAddToPlaylist != null)
            _action('Add current song to playlist', Icons.playlist_add_rounded,
                _addCurrent),
          _action(liked ? 'Remove from likes' : 'Like current song',
              liked ? Icons.favorite : Icons.favorite_border, onLike,
              selected: liked),
          _action(audio.repeatOne ? 'Turn off repeat' : 'Repeat this song',
              Icons.repeat_one, onRepeat,
              selected: audio.repeatOne),
          _separator(),
          _action('Lyrics', Icons.lyrics_outlined, _lyrics),
          const SizedBox(width: 3),
          QueuePageButton(
              onPressed: _queue, iconOnly: compact, selected: queueOpen),
        ],
      );

  Widget _desktop(BuildContext context, double width) {
    final compact = width < 1018;
    final actionSpace = compact ? 270.0 : 326.0;
    final transportWidth = math.min(610.0, width - 2 * actionSpace - 20);
    return Row(children: [
      Expanded(child: _trackButton()),
      const SizedBox(width: 10),
      SizedBox(
        width: transportWidth,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          PlaybackTransport(player: player, compact: true),
          const SizedBox(height: 4),
          PlaybackProgressBar(player: player, compact: true),
        ]),
      ),
      const SizedBox(width: 10),
      Expanded(
          child: Align(
              alignment: Alignment.centerRight,
              child: _desktopActions(context, compact: compact))),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    if (player.current == null) return const SizedBox.shrink();
    return Material(
      color: NeatieDesign.surface,
      child: DecoratedBox(
        decoration: const BoxDecoration(
          border: Border(top: BorderSide(color: NeatieDesign.line)),
        ),
        child: Padding(
          padding: EdgeInsets.symmetric(
              horizontal: wide ? 16 : 8, vertical: wide ? 8 : 5),
          child: LayoutBuilder(builder: (context, bounds) {
            if (wide) return _desktop(context, bounds.maxWidth);
            return Row(children: [
              Expanded(child: _trackButton()),
              PlaybackTransport(player: player, phoneDock: true),
              _action(
                  'Add current song to playlist',
                  Icons.playlist_add_rounded,
                  onAddToPlaylist == null ? null : _addCurrent,
                  mobile: true),
              _action(liked ? 'Remove from likes' : 'Like current song',
                  liked ? Icons.favorite : Icons.favorite_border, onLike,
                  selected: liked, mobile: true),
            ]);
          }),
        ),
      ),
    );
  }
}

class _DesktopVolume extends StatefulWidget {
  const _DesktopVolume({required this.audio, this.compact = false});
  final BrowserAudio audio;
  final bool compact;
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
      SizedBox(
        width: widget.compact ? 51 : 62,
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
