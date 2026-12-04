import 'dart:async';

import 'package:flutter/material.dart';

import '../logic/track_metadata.dart';
import 'web_library.dart';
import 'web_player.dart';
import 'design_system.dart';
import 'web_auth.dart';
import 'account_screen.dart';
import 'collection_search.dart';
import 'browse_widgets.dart';
import 'catalog_detail.dart' show AlbumSaveButton, catalogAlbumId;
import 'home_widgets.dart' show HomeArtwork;
import 'library_assistant.dart';

String _songCount(int count) => '$count ${count == 1 ? 'song' : 'songs'}';

String _createdLabel(Map<String, dynamic> playlist) {
  final date = catalogReleaseDate({'release_date': playlist['created_at']});
  return date.isEmpty ? '' : 'Created $date';
}

/// Every web surface uses the same account-scoped cloud edits as Library.
Future<void> showSongPlaylistPicker(BuildContext context, WebLibrary? library,
    WebPlayer player, Map<String, dynamic> track,
    {required VoidCallback onSignIn}) async {
  if (library == null) {
    final signIn = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
                title: const Text('Keep this song'),
                content: const Text('Sign in to save songs to your playlists.'),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(context),
                      child: const Text('Not now')),
                  FilledButton(
                      onPressed: () => Navigator.pop(context, true),
                      child: const Text('Sign in'))
                ]));
    if (signIn == true && context.mounted) onSignIn();
    return;
  }
  if (!library.active) return;
  await showDialog<void>(
      context: context,
      builder: (_) => _SongPlaylistPicker(
          library: library, player: player, track: Map.of(track)));
}

class _SongPlaylistPicker extends StatefulWidget {
  const _SongPlaylistPicker(
      {required this.library, required this.player, required this.track});
  final WebLibrary library;
  final WebPlayer player;
  final Map<String, dynamic> track;
  @override
  State<_SongPlaylistPicker> createState() => _SongPlaylistPickerState();
}

class _SongPlaylistPickerState extends State<_SongPlaylistPicker> {
  final _name = TextEditingController();
  bool _busy = false;
  String? _error;
  bool _contains(Map<String, dynamic> playlist) =>
      (playlist['tracks'] as List? ?? const []).whereType<Map>().any((track) =>
          extractTrackId(Map<String, dynamic>.from(track)) ==
          extractTrackId(widget.track));

  void _finish(Map<String, dynamic> playlist, {bool alreadySaved = false}) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(alreadySaved
          ? 'Already saved in ${playlist['name']}'
          : 'Added to ${playlist['name']}'),
    ));
    Navigator.pop(context);
  }

  Future<void> _save([String? id]) async {
    final owner = widget.library;
    if (_busy || !owner.active || !owner.playlistWritesEnabled) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (id == null) {
        id = await owner.createPlaylist(_name.text, initialTrack: widget.track);
      } else {
        final playlist =
            owner.playlists.where((p) => p['id'] == id).firstOrNull;
        if (playlist == null)
          throw StateError('This playlist is no longer available.');
        if (!_contains(playlist))
          await owner.addTrack(id, widget.track,
              expectedRevision: playlist['revision'] as int?);
      }
      if (!mounted || !owner.active) return;
      final playlist = owner.playlists.where((p) => p['id'] == id).first;
      _finish(playlist);
    } catch (error) {
      if (!mounted || !owner.active) return;
      final latest = owner.playlists.where((p) => p['id'] == id).firstOrNull;
      if (latest != null && _contains(latest)) {
        _finish(latest, alreadySaved: true);
        return;
      }
      setState(() => _error = error is StateError
          ? error.message.toString()
          : (owner.error ?? 'Could not add this song. Please retry.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
      animation: Listenable.merge([widget.library, widget.player]),
      builder: (context, _) {
        final owner = widget.library;
        return AlertDialog(
            title: Row(children: [
              const Expanded(child: Text('Add to playlist')),
              IconButton(
                  tooltip: 'Close playlist picker',
                  onPressed: () => Navigator.pop(context),
                  icon: const Icon(Icons.close))
            ]),
            content: SizedBox(
                width: 420,
                child: !owner.active
                    ? const Text(
                        'Your account changed. Reopen this window to continue.')
                    : !owner.playlistWritesEnabled
                        ? const Text(WebLibrary.playlistWritesOffMessage)
                        : SingleChildScrollView(
                            child: Column(
                                mainAxisSize: MainAxisSize.min,
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                ListTile(
                                    contentPadding: EdgeInsets.zero,
                                    leading: HomeArtwork(
                                        api: widget.player.api,
                                        item: widget.track,
                                        kind: 'track',
                                        size: 48),
                                    title: Text(
                                        '${widget.track['title'] ?? 'Song'}',
                                        maxLines: 2,
                                        overflow: TextOverflow.ellipsis),
                                    subtitle: Text(
                                        '${widget.track['artist'] ?? widget.track['channel'] ?? ''}',
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis)),
                                if (_error != null)
                                  Padding(
                                      padding: const EdgeInsets.symmetric(
                                          vertical: 12),
                                      child: Text(_error!,
                                          semanticsLabel: _error)),
                                if (owner.loading)
                                  const LinearProgressIndicator(),
                                for (final playlist in owner.playlists)
                                  ListTile(
                                      contentPadding: EdgeInsets.zero,
                                      title: Text('${playlist['name']}',
                                          maxLines: 2,
                                          overflow: TextOverflow.ellipsis),
                                      subtitle: Text([
                                        _songCount((playlist['tracks'] as List)
                                            .length),
                                        _createdLabel(playlist)
                                      ].where((s) => s.isNotEmpty).join(' · ')),
                                      trailing: Icon(_contains(playlist)
                                          ? Icons.check_rounded
                                          : Icons.add_rounded),
                                      enabled: !_busy && !_contains(playlist),
                                      onTap: () =>
                                          _save(playlist['id'] as String)),
                                const Divider(height: 28),
                                TextField(
                                    controller: _name,
                                    enabled: !_busy,
                                    maxLength: 120,
                                    decoration: const InputDecoration(
                                        labelText: 'New playlist name'),
                                    onChanged: (_) => setState(() {}),
                                    onSubmitted: (_) {
                                      if (_name.text.trim().isNotEmpty) _save();
                                    }),
                                Align(
                                    alignment: Alignment.centerRight,
                                    child: FilledButton.icon(
                                        onPressed:
                                            _busy || _name.text.trim().isEmpty
                                                ? null
                                                : () => _save(),
                                        icon: _busy
                                            ? const SizedBox(
                                                width: 16,
                                                height: 16,
                                                child:
                                                    CircularProgressIndicator(
                                                        strokeWidth: 2))
                                            : const Icon(Icons.add),
                                        label: Text(_busy
                                            ? 'Saving…'
                                            : 'Create and add'))),
                              ]))));
      });
}

typedef PlaylistShortcut = ({String id, int revision, VoidCallback onBack});

class LibraryScreen extends StatefulWidget {
  const LibraryScreen(
      {super.key,
      required this.library,
      required this.player,
      this.auth,
      this.active = true,
      this.playlistShortcut,
      this.onOpenDownloads,
      this.savedAlbums = const [],
      this.onOpenAlbum,
      this.onSaveAlbum,
      this.listeningHistory = const [],
      required this.onSignIn});

  final WebLibrary? library;
  final WebPlayer player;
  final WebAuth? auth;
  final bool active;
  final VoidCallback onSignIn;
  final PlaylistShortcut? playlistShortcut;
  final List<Map<String, dynamic>> listeningHistory;
  final VoidCallback? onOpenDownloads;
  final List<Map<String, dynamic>> savedAlbums;
  final ValueChanged<Map<String, dynamic>>? onOpenAlbum, onSaveAlbum;

  @override
  State<LibraryScreen> createState() => _LibraryScreenState();
}

class _LibraryScreenState extends State<LibraryScreen> {
  String? _selectedPlaylist;
  bool _showLikes = false;
  String? _writeError;
  bool _writing = false;
  int _writeGeneration = 0;
  final _playlistSearch = TextEditingController();
  final _shortcutHistory = <({
    String? playlist, bool likes, String query, VoidCallback onBack,
  })>[];

  @override
  void dispose() {
    _playlistSearch.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant LibraryScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.library, widget.library)) {
      _shortcutHistory.clear();
      _selectedPlaylist = null;
      _showLikes = false;
      _playlistSearch.clear();
      _writeGeneration++;
      _writing = false;
      _writeError = null;
    }
    if (widget.playlistShortcut case final shortcut?
        when shortcut != oldWidget.playlistShortcut) {
      _shortcutHistory.add((
        playlist: _selectedPlaylist, likes: _showLikes,
        query: _playlistSearch.text, onBack: shortcut.onBack,
      ));
      _selectedPlaylist = shortcut.id;
      _showLikes = false;
      _playlistSearch.clear();
    }
  }

  void _backFromCollection() {
    final previous =
        _shortcutHistory.isEmpty ? null : _shortcutHistory.removeLast();
    setState(() {
      _selectedPlaylist = previous?.playlist;
      _showLikes = previous?.likes ?? false;
      _playlistSearch.text = previous?.query ?? '';
    });
    previous?.onBack();
  }

  Future<bool> _write(Future<void> Function(WebLibrary repo) action,
      {WebLibrary? owner}) async {
    final repo = owner ?? widget.library;
    if (!mounted ||
        repo == null ||
        !identical(repo, widget.library) ||
        _writing) return false;
    final generation = ++_writeGeneration;
    setState(() {
      _writing = true;
      _writeError = null;
    });
    try {
      await action(repo);
      return mounted && identical(repo, widget.library);
    } catch (_) {
      if (mounted && identical(repo, widget.library))
        setState(() =>
            _writeError = repo.error ?? 'Could not save this change. Retry.');
      return false;
    } finally {
      if (mounted && generation == _writeGeneration)
        setState(() => _writing = false);
    }
  }

  Future<String?> _nameDialog({String? initial, required String title}) =>
      showDialog<String>(
          context: context,
          builder: (_) =>
              _PlaylistNameDialog(initial: initial ?? '', title: title));

  void _askNeatie(WebLibrary repo) {
    final auth = widget.auth;
    if (auth == null) return;
    final scope = widget.player.api.userScopeId;
    showDialog<void>(context: context, builder: (_) => AnimatedBuilder(
      animation: auth,
      builder: (context, _) => Dialog(
        child: auth.userId == scope
            ? LibraryAssistant(library: repo, player: widget.player)
            : const Padding(padding: EdgeInsets.all(24),
                child: Text('Account changed. Reopen chat to continue.')),
      ),
    ));
  }

  Future<bool> _confirm(String title, String message) async =>
      await showDialog<bool>(
          context: context,
          builder: (context) =>
              AlertDialog(title: Text(title), content: Text(message), actions: [
                TextButton(
                    onPressed: () => Navigator.pop(context, false),
                    child: const Text('Cancel')),
                FilledButton(
                    onPressed: () => Navigator.pop(context, true),
                    child: const Text('Delete'))
              ])) ??
      false;

  String _trackTitle(Map<String, dynamic> track) =>
      track['title']?.toString() ?? 'Untitled song';
  String _trackSubtitle(Map<String, dynamic> track) =>
      track['artist']?.toString() ?? track['channel']?.toString() ?? '';

  Widget _trackTile(
      Map<String, dynamic> track, List<Map<String, dynamic>> queue, int index,
      {VoidCallback? remove, VoidCallback? moveUp, VoidCallback? moveDown}) {
    final playable = extractTrackId(track)?.isNotEmpty == true;
    final owner = widget.library;
    final seconds = trackDurationSeconds(track);
    return BrowseTrackRow(
        title: _trackTitle(track),
        artist: [_trackSubtitle(track), catalogReleaseDate(track)]
            .where((value) => value.isNotEmpty)
            .join(' · '),
        number: index + 1,
        duration: seconds > 0
            ? '${seconds ~/ 60}:${(seconds % 60).toString().padLeft(2, '0')}'
            : '',
        artwork: _trackArtwork(track),
        onTap: playable
            ? () => unawaited(widget.player.startQueue(queue, index, 'Library'))
            : null,
        actions: [
          IconButton(
              tooltip: 'Add ${_trackTitle(track)} to playlist',
              onPressed: !playable
                  ? null
                  : () => showSongPlaylistPicker(
                      context, widget.library, widget.player, track,
                      onSignIn: widget.onSignIn),
              icon: const Icon(Icons.playlist_add_rounded)),
          IconButton(
              tooltip: 'Play next ${_trackTitle(track)}',
              onPressed: !playable
                  ? null
                  : () {
                      if (mounted && identical(owner, widget.library))
                        widget.player.playNext(track);
                    },
              icon: const Icon(Icons.playlist_play)),
          if (moveUp != null || moveDown != null)
            PopupMenuButton<String>(
                tooltip: 'Playlist options for ${_trackTitle(track)}',
                enabled: !_writing,
                onSelected: (value) => switch (value) {
                      'up' => moveUp?.call(),
                      'down' => moveDown?.call(),
                      _ => remove?.call(),
                    },
                itemBuilder: (_) => [
                      PopupMenuItem(
                          value: 'up',
                          enabled: moveUp != null,
                          child: const Text('Move up')),
                      PopupMenuItem(
                          value: 'down',
                          enabled: moveDown != null,
                          child: const Text('Move down')),
                      PopupMenuItem(
                          value: 'remove',
                          enabled: remove != null,
                          child: const Text('Remove from playlist')),
                    ])
          else if (remove != null)
            IconButton(
                tooltip: 'Remove from playlist',
                onPressed: _writing ? null : remove,
                icon: const Icon(Icons.remove_circle_outline))
        ]);
  }

  Widget _trackArtwork(Map<String, dynamic> track) {
    return HomeArtwork(
        api: widget.player.api, item: track, kind: 'track', size: 46);
  }

  Widget _historyHeading() => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const BrowseSectionHeading(title: 'Listening history'),
      if (widget.listeningHistory.isEmpty)
        const Text('Your recent plays will appear here.'),
    ],
  );

  Widget _historyTrack(BuildContext context, Map<String, dynamic> track) {
    final playedAt = track['last_played_at'] as num?;
    final date = playedAt != null && playedAt > 0
        ? MaterialLocalizations.of(context).formatShortDate(
            DateTime.fromMillisecondsSinceEpoch((playedAt * 1000).round()))
        : '';
    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: _trackArtwork(track),
      title: Text(_trackTitle(track)),
      subtitle: Text([_trackSubtitle(track), date]
          .where((value) => value.isNotEmpty).join(' · ')),
      onTap: extractTrackId(track) != null && track['playable'] != false
          ? () => unawaited(widget.player.start(track))
          : null,
    );
  }

  Widget _downloadsEntry() => ListTile(
    contentPadding: EdgeInsets.zero,
    leading: const Icon(Icons.download_for_offline_outlined),
    title: const Text('Downloads'),
    subtitle: const Text('Saved on this device'),
    trailing: const Icon(Icons.chevron_right),
    onTap: widget.onOpenDownloads,
  );

  @override
  Widget build(BuildContext context) {
    if (widget.auth?.passwordRecovery == true) {
      return AccountScreen(auth: widget.auth!);
    }
    final repo = widget.library;
    if (repo == null)
      return ListView(padding: const EdgeInsets.all(32), children: [
        BrowseHero(
            title: 'Make yourself at home.',
            eyebrow: 'A SPACE FOR YOUR MUSIC',
            compact: true,
            artwork: (size) => _collectionArtwork([], size, liked: true),
            subtitle: const Text(
                'Keep your favourite songs and build playlists you can return to, on any device.',
                style: TextStyle(
                    fontSize: 14, height: 1.6, color: BrowsePalette.muted)),
            actions: [
              FilledButton.icon(
                  onPressed: widget.onSignIn,
                  icon: const Icon(Icons.arrow_forward_rounded, size: 18),
                  label: const Text('Sign in'))
            ]),
        if (widget.onOpenDownloads != null) _downloadsEntry(),
        _historyHeading(),
        for (final track in widget.listeningHistory) _historyTrack(context, track),
      ]);
    return AnimatedBuilder(
        animation: repo,
        builder: (context, _) {
          final selected = repo.playlists
              .where((p) => p['id'] == _selectedPlaylist)
              .firstOrNull;
          if (_selectedPlaylist != null && selected == null) {
            _selectedPlaylist = null;
            _shortcutHistory.clear();
          }
          final selectedTracks = selected == null
              ? const <Map<String, dynamic>>[]
              : List<Map<String, dynamic>>.from(
                  selected['tracks'] as List? ?? const []);
          final visible =
              matchingTrackIndices(selectedTracks, _playlistSearch.text);
          final collectionOpen = selected != null || _showLikes;
          return PageEntrance(
              key: ValueKey(
                  selected?['id'] ?? (_showLikes ? 'likes' : 'library')),
              active: true,
              child: ListView.builder(
                  key: PageStorageKey(
                      selected?['id'] ?? (_showLikes ? 'likes' : 'library')),
                  padding: EdgeInsets.fromLTRB(
                      MediaQuery.sizeOf(context).width < 700 ? 20 : 36,
                      12,
                      MediaQuery.sizeOf(context).width < 700 ? 20 : 36,
                      48),
                  itemCount: 1 +
                      (_showLikes
                          ? repo.likes.length
                          : selected != null
                              ? visible.length
                              : 1 + widget.listeningHistory.length +
                                  (widget.onOpenDownloads == null ? 0 : 1)),
                  itemBuilder: (context, row) {
                    if (row > 0) {
                      if (!collectionOpen) {
                        final downloads = widget.onOpenDownloads != null;
                        if (downloads && row == 1) return _downloadsEntry();
                        final historyRow = downloads ? row - 1 : row;
                        return historyRow == 1 ? _historyHeading()
                            : _historyTrack(context, widget.listeningHistory[historyRow - 2]);
                      }
                      if (_showLikes) {
                        final i = row - 1;
                        return _trackTile(repo.likes[i], repo.likes, i,
                            remove: () => _write(
                                (r) => r.setLiked(repo.likes[i], false)));
                      }
                      final i = visible[row - 1];
                      final playlist = selected!;
                      final id = playlist['id'].toString();
                      final entry = '${selectedTracks[i]['playlist_entry_id']}';
                      final revision = playlist['revision'] as int?;
                      return _trackTile(selectedTracks[i], selectedTracks, i,
                          remove: repo.playlistWritesEnabled
                              ? () => _write(
                                  (r) => r.removeTrack(id, entry,
                                      expectedRevision: revision),
                                  owner: repo)
                              : null,
                          moveUp: repo.playlistWritesEnabled && i > 0
                              ? () => _write(
                                  (r) => r.moveTrack(id, entry, i - 1,
                                      expectedRevision: revision),
                                  owner: repo)
                              : null,
                          moveDown: repo.playlistWritesEnabled &&
                                  i + 1 < selectedTracks.length
                              ? () => _write(
                                  (r) => r.moveTrack(id, entry, i + 1, expectedRevision: revision),
                                  owner: repo)
                              : null);
                    }
                    return Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          if (collectionOpen)
                            Align(
                                alignment: Alignment.centerLeft,
                                child: TextButton.icon(
                                    onPressed: _backFromCollection,
                                    icon: const Icon(Icons.arrow_back_rounded,
                                        size: 18),
                                    label: Text(_shortcutHistory.isEmpty
                                        ? 'Back to library' : 'Back')))
                          else
                            _libraryHeading(repo),
                          if (!collectionOpen)
                            Align(alignment: Alignment.centerLeft,
                              child: TextButton.icon(
                                onPressed: () => _askNeatie(repo),
                                icon: const Icon(Icons.auto_awesome_outlined, size: 18),
                                label: const Text('Ask Neatie'),
                              )),
                          if (repo.loading)
                            const Padding(
                                padding: EdgeInsets.symmetric(vertical: 12),
                                child: NeatieLoading(
                                    label: 'Opening your library',
                                    showLabel: true)),
                          if (repo.error != null) ...[
                            Text(repo.error!,
                                style: TextStyle(
                                    color:
                                        Theme.of(context).colorScheme.error)),
                            TextButton(
                                onPressed: () => unawaited(repo.refresh()),
                                child: const Text('Retry'))
                          ],
                          if (_writeError != null)
                            Text(_writeError!,
                                style: TextStyle(
                                    color:
                                        Theme.of(context).colorScheme.error)),
                          if (!collectionOpen) ...[
                            LayoutBuilder(builder: (context, bounds) {
                              final favourites = _likedCollection(repo);
                              if (bounds.maxWidth < 900 || repo.likes.isEmpty)
                                return favourites;
                              return Row(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Expanded(flex: 5, child: favourites),
                                    const SizedBox(width: 36),
                                    Expanded(
                                        flex: 6,
                                        child: Column(
                                            crossAxisAlignment:
                                                CrossAxisAlignment.start,
                                            children: [
                                              const Padding(
                                                  padding: EdgeInsets.only(
                                                      bottom: 16),
                                                  child: Text(
                                                      'SAVED TRACKS',
                                                      style: NeatieDesign
                                                          .eyebrow)),
                                              for (var i = 0;
                                                  i <
                                                      repo.likes.length
                                                          .clamp(0, 3);
                                                  i++)
                                                _trackTile(repo.likes[i],
                                                    repo.likes, i),
                                            ])),
                                  ]);
                            }),
                            if (widget.savedAlbums.isNotEmpty) ...[
                              const BrowseSectionHeading(title: 'Saved albums'),
                              for (final album in widget.savedAlbums)
                                ListTile(
                                  key: ValueKey(catalogAlbumId(album)),
                                  leading: HomeArtwork(
                                    api: widget.player.api, item: album,
                                    kind: 'album', size: 44,
                                  ),
                                  title: Text('${album['title']}'),
                                  subtitle: album['artist'] == null
                                      ? null : Text('${album['artist']}'),
                                  onTap: widget.onOpenAlbum == null
                                      ? null : () => widget.onOpenAlbum!(album),
                                  trailing: widget.onSaveAlbum == null
                                      ? null : AlbumSaveButton(saved: true,
                                          onPressed: () => widget.onSaveAlbum!(album)),
                                ),
                            ],
                            BrowseSectionHeading(
                                title: 'Playlists',
                                caption:
                                    '${repo.playlists.length} collections, made by you.',
                                action: repo.playlistWritesEnabled
                                    ? TextButton.icon(
                                        onPressed: _writing
                                            ? null
                                            : () async {
                                                final name = await _nameDialog(
                                                    title: 'New playlist');
                                                if (name != null)
                                                  await _write(
                                                      (r) => r
                                                          .createPlaylist(name),
                                                      owner: repo);
                                              },
                                        icon: const Icon(Icons.add),
                                        label: const Text('Create playlist'))
                                    : null),
                            if (repo.playlists.isEmpty)
                              const Text('No playlists yet.'),
                            LayoutBuilder(builder: (context, bounds) {
                              final width = bounds.maxWidth >= 660
                                  ? 176.0 : (bounds.maxWidth - 18) / 2;
                              return Wrap(
                                  spacing: 18,
                                  runSpacing: 24,
                                  children: [
                                    for (final playlist in repo.playlists)
                                      SizedBox(
                                          width: width,
                                          child: _playlistRow(playlist)),
                                  ]);
                            }),
                            if (widget.auth case final auth?) ...[
                              const SizedBox(height: 36),
                              const Divider(),
                              Row(children: [
                                CircleAvatar(
                                    radius: 16,
                                    child: Text(auth.initial,
                                        style: const TextStyle(fontSize: 12))),
                                const SizedBox(width: 12),
                                Expanded(
                                    child: Text(
                                        auth.displayName ?? 'Your account',
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis)),
                                TextButton(
                                    onPressed: auth.busy ? null : auth.signOut,
                                    child: const Text('Sign out'))
                              ]),
                              if (auth.error != null) Text(auth.error!),
                            ],
                          ],
                          if (_showLikes) ...[
                            BrowseHero(
                                title: 'Liked songs',
                                compact: true,
                                eyebrow: 'YOUR FAVOURITES',
                                metadata: _songCount(repo.likes.length),
                                artwork: (size) => _collectionArtwork(
                                    repo.likes, size,
                                    liked: true),
                                actions: [
                                  NeatiePlayButton(
                                      onPressed: repo.likes.isEmpty
                                          ? null
                                          : () => unawaited(widget.player
                                              .startQueue(repo.likes, 0,
                                                  'Liked songs')),
                                      label: 'Play liked songs')
                                ]),
                            const SizedBox(height: 24),
                            if (!repo.loading && repo.likes.isEmpty)
                              const Text('No liked songs yet.'),
                          ],
                          if (selected != null) ...[
                            const SizedBox(height: 12),
                            BrowseHero(
                                title:
                                    selected['name']?.toString() ?? 'Playlist',
                                compact: true,
                                eyebrow: 'YOUR PLAYLIST',
                                metadata: [
                                  _songCount(selectedTracks.length),
                                  _createdLabel(selected)
                                ].where((s) => s.isNotEmpty).join(' · '),
                                artwork: (size) =>
                                    _collectionArtwork(selectedTracks, size),
                                actions: [
                                  NeatiePlayButton(
                                      onPressed: selectedTracks.isEmpty
                                          ? null
                                          : () => unawaited(widget.player
                                              .startQueue(selectedTracks, 0,
                                                  '${selected['name'] ?? 'Playlist'}')),
                                      label: 'Play playlist'),
                                  if (repoActions(selected) case final actions?)
                                    actions,
                                ]),
                            const SizedBox(height: 28),
                            if (repo.playlistWritesEnabled) ...[
                              CatalogTrackSearch(
                                  key: ValueKey(('playlist-catalog', selected['id'])),
                                  api: widget.player.api,
                                  active: widget.active,
                                  label: 'Find songs to add to this playlist',
                                  actionLabel: 'Add to playlist',
                                  isAdded: (track) => selectedTracks.any((saved) =>
                                      extractTrackId(saved) == extractTrackId(track)),
                                  onAdd: (track) => _write(
                                      (r) => r.addTrack(
                                          selected['id'].toString(), track,
                                          expectedRevision: selected['revision'] as int?),
                                      owner: repo)),
                              const SizedBox(height: 16),
                            ],
                            CollectionSearchField(
                                controller: _playlistSearch,
                                label: 'Search this playlist',
                                onChanged: (_) => setState(() {})),
                            const SizedBox(height: 8),
                            Text(
                                '${visible.length} of ${_songCount(selectedTracks.length)}'),
                            if (selectedTracks.isEmpty)
                              const Text('This playlist is empty.'),
                            if (selectedTracks.isNotEmpty && visible.isEmpty)
                              const Text('No matching songs in this playlist.'),
                          ]
                        ]);
                  }));
        });
  }

  Widget _collectionArtwork(List<Map<String, dynamic>> tracks, double size,
      {bool liked = false}) {
    if (tracks.isEmpty)
      return Container(
          width: size,
          height: size,
          decoration: const BoxDecoration(
              gradient: LinearGradient(
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                  colors: [Color(0xff71856d), Color(0xff293b32)])),
          child: Icon(
              liked ? Icons.favorite_rounded : Icons.library_music_rounded,
              size: size * .32,
              color: NeatieDesign.accent));
    return HomeArtwork(
        api: widget.player.api,
        item: {'tracks': tracks.take(4).toList()},
        kind: 'mix',
        size: size);
  }

  Widget _libraryHeading(WebLibrary repo) => Row(children: [
    Text('Library', style: NeatieDesign.display(32)),
    const Spacer(),
    IconButton(
      tooltip: 'Refresh library',
      onPressed: repo.loading ? null : () => unawaited(repo.refresh()),
      icon: const Icon(Icons.refresh_rounded, size: 20),
    ),
  ]);

  Widget _likedCollection(WebLibrary repo) => ArtworkSurface(
      artwork: repo.likes.isEmpty
          ? null
          : (size) => _collectionArtwork(repo.likes, size, liked: true),
      child: Material(
          color: Colors.transparent,
          borderRadius: BorderRadius.circular(4),
          child: InkWell(
              onTap: () => setState(() => _showLikes = true),
              hoverColor: BrowsePalette.ink.withValues(alpha: .07),
              borderRadius: BorderRadius.circular(4),
              child: Padding(
                  padding: const EdgeInsets.all(28),
                  child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Row(children: [
                          Icon(Icons.favorite_rounded,
                              size: 22, color: BrowsePalette.ink),
                          Spacer(),
                          Text('SAVED BY YOU',
                              style: TextStyle(
                                  fontSize: 9,
                                  letterSpacing: 2,
                                  color: BrowsePalette.muted))
                        ]),
                        const SizedBox(height: 32),
                        Text('Liked songs',
                            style: NeatieDesign.display(44)
                                .copyWith(color: BrowsePalette.ink)),
                        const SizedBox(height: 14),
                        Row(children: [
                          Expanded(
                              child: Text(
                                  '${repo.likes.length} favourites worth keeping.',
                                  style: const TextStyle(
                                      fontSize: 12,
                                      color: BrowsePalette.muted))),
                          const Icon(Icons.arrow_forward_rounded,
                              size: 28, color: BrowsePalette.ink)
                        ]),
                      ])))));

  void _openPlaylist(Map<String, dynamic> playlist) => setState(() {
        if (_selectedPlaylist != playlist['id']?.toString())
          _playlistSearch.clear();
        _selectedPlaylist = playlist['id']?.toString();
        widget.player.api.preloadCachedMedia(List<Map<String, dynamic>>.from(
            playlist['tracks'] as List? ?? const []));
      });

  Widget _playlistRow(Map<String, dynamic> playlist) =>
      ArtworkSurface(
          child: Material(
              color: Colors.transparent,
              borderRadius: BorderRadius.circular(4),
              child: InkWell(
                  borderRadius: BorderRadius.circular(4),
                  hoverColor: BrowsePalette.ink.withValues(alpha: .08),
                  onTap: () => _openPlaylist(playlist),
                  child: Semantics(
                      label:
                          'Open playlist: ${playlist['name'] ?? 'Untitled playlist'}',
                      excludeSemantics: true,
                      child: Padding(
                          padding: const EdgeInsets.all(14),
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                LayoutBuilder(
                                    builder: (_, bounds) => _collectionArtwork(
                                        List<Map<String, dynamic>>.from(
                                            playlist['tracks'] as List? ??
                                                const []),
                                        bounds.maxWidth)),
                                const SizedBox(height: 10),
                                Text(
                                    playlist['name']?.toString() ??
                                        'Untitled playlist',
                                    maxLines: 2,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(
                                        fontSize: 18,
                                        fontWeight: FontWeight.w600,
                                        color: BrowsePalette.ink)),
                                const SizedBox(height: 4),
                                Text(
                                    _songCount((playlist['tracks'] as List? ??
                                            const [])
                                        .length),
                                    style: const TextStyle(
                                        fontSize: 11,
                                        color: BrowsePalette.muted)),
                                if (_createdLabel(playlist).isNotEmpty)
                                  Padding(
                                      padding: const EdgeInsets.only(top: 4),
                                      child: Text(_createdLabel(playlist),
                                          style: const TextStyle(
                                              fontSize: 10,
                                              color: BrowsePalette.muted))),
                              ]))))));

  Widget? repoActions(Map<String, dynamic> playlist) => widget
          .library!.playlistWritesEnabled
      ? Row(mainAxisSize: MainAxisSize.min, children: [
          IconButton(
              tooltip: 'Rename playlist',
              onPressed: _writing
                  ? null
                  : () async {
                      final owner = widget.library;
                      final name = await _nameDialog(
                          initial: playlist['name']?.toString(),
                          title: 'Rename playlist');
                      if (name != null)
                        await _write(
                            (r) => r.renamePlaylist(
                                playlist['id'].toString(), name,
                                expectedRevision: playlist['revision'] as int?),
                            owner: owner);
                    },
              icon: const Icon(Icons.edit_outlined)),
          IconButton(
              tooltip: 'Delete playlist',
              onPressed: _writing
                  ? null
                  : () async {
                      final owner = widget.library;
                      if (await _confirm('Delete playlist?',
                          'This will remove the playlist and its tracks.'))
                        await _write(
                            (r) => r.deletePlaylist(playlist['id'].toString(),
                                expectedRevision: playlist['revision'] as int?),
                            owner: owner);
                    },
              icon: const Icon(Icons.delete_outline))
        ])
      : null;
}

class _PlaylistNameDialog extends StatefulWidget {
  const _PlaylistNameDialog({required this.initial, required this.title});
  final String initial, title;
  @override
  State<_PlaylistNameDialog> createState() => _PlaylistNameDialogState();
}

class _PlaylistNameDialogState extends State<_PlaylistNameDialog> {
  late final _name = TextEditingController(text: widget.initial);
  void _save() {
    if (_name.text.trim().isNotEmpty) Navigator.pop(context, _name.text.trim());
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
          title: Text(widget.title),
          content: TextField(
              controller: _name,
              autofocus: true,
              maxLength: 120,
              decoration: const InputDecoration(labelText: 'Playlist name'),
              onChanged: (_) => setState(() {}),
              onSubmitted: (_) => _save()),
          actions: [
            TextButton(
                onPressed: () => Navigator.pop(context),
                child: const Text('Cancel')),
            FilledButton(
                onPressed: _name.text.trim().isEmpty ? null : _save,
                child: const Text('Save')),
          ]);
  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }
}
