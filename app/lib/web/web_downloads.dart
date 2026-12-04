import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:web/web.dart' as web;

import '../logic/track_metadata.dart';
import 'design_system.dart';
import 'web_player.dart';

typedef LocalAudioSource = ({Uri uri, String mimeType});

/// Stores the audio and its Library metadata together, under the current account.
class WebDownloads extends ChangeNotifier {
  WebDownloads(this._scope);

  static const _maxFile = 32 * 1024 * 1024;
  static const _maxStorage = 160 * 1024 * 1024;
  static const _media = {
    'mp3': 'audio/mpeg',
    'm4a': 'audio/mp4',
    'aac': 'audio/aac',
    'wav': 'audio/wav',
    'ogg': 'audio/ogg',
    'opus': 'audio/ogg',
    'flac': 'audio/flac',
    'webm': 'audio/webm',
  };
  final _downloads =
      <String, ({Map<String, dynamic> track, LocalAudioSource source})>{};
  String _scope;
  bool _disposed = false;
  bool busy = false;
  bool loaded = false;
  String? error;
  int _generation = 0;
  int _fileIndex = 0;

  List<Map<String, dynamic>> get tracks =>
      _downloads.values.map((entry) => entry.track).toList();
  LocalAudioSource? source(String id) => _downloads[id]?.source;

  static bool canDownload(Map<String, dynamic> track) {
    final uri = Uri.tryParse('${track['offline_download_url'] ?? ''}');
    final size = track['offline_download_size'];
    return track['offline_download_allowed'] == true &&
        uri != null &&
        uri.hasAuthority &&
        (uri.scheme == 'http' || uri.scheme == 'https') &&
        uri.origin == Uri.base.origin &&
        size is int &&
        size > 0 &&
        size <= _maxFile;
  }

  Future<web.Cache> _cache(String scope) =>
      web.window.caches.open('neatie-downloads-v1:$scope').toDart;

  String _key(String id) => Uri.base
      .resolve('/.neatie/download/${Uri.encodeComponent(id)}')
      .toString();

  void changeScope(String scope) {
    if (scope == _scope) return;
    _generation++;
    _scope = scope;
    _releaseUrls();
    busy = loaded = false;
    error = null;
    notifyListeners();
  }

  bool _current(int generation) => !_disposed && generation == _generation;

  void _releaseUrls() {
    for (final entry in _downloads.values) {
      web.URL.revokeObjectURL(entry.source.uri.toString());
    }
    _downloads.clear();
  }

  Future<void> _run(Future<void> Function(web.Cache, int) action) async {
    if (busy || _disposed) return;
    final generation = _generation;
    final scope = _scope;
    busy = true;
    error = null;
    notifyListeners();
    try {
      final cache = await _cache(scope);
      if (_current(generation)) await action(cache, generation);
    } catch (failure) {
      if (_current(generation)) {
        error = failure is StateError
            ? '${failure.message}'
            : 'Downloads are unavailable in this browser. Check available storage and try again.';
      }
    } finally {
      if (_current(generation)) {
        busy = false;
        notifyListeners();
      }
    }
  }

  Future<void> _load(web.Cache cache, int generation) async {
    final present = <String>{};
    for (final request in (await cache.keys().toDart).toDart) {
      final response = await cache.match(request).toDart;
      final header = response?.headers.get('X-Neatie-Track');
      if (!_current(generation)) return;
      if (response == null || header == null) continue;
      final track = Map<String, dynamic>.from(
          jsonDecode(Uri.decodeComponent(header)) as Map);
      final id = extractTrackId(track);
      if (id == null) continue;
      present.add(id);
      if (_downloads.containsKey(id)) continue;
      final file = await response.blob().toDart;
      if (!_current(generation)) return;
      _downloads[id] = (
        track: track,
        source: (
          uri: Uri.parse(web.URL.createObjectURL(file)),
          mimeType: response.headers.get('Content-Type') ?? file.type,
        )
      );
    }
    for (final id
        in _downloads.keys.where((id) => !present.contains(id)).toList()) {
      web.URL.revokeObjectURL(_downloads.remove(id)!.source.uri.toString());
    }
    loaded = true;
  }

  Future<void> refresh() => _run(_load);

  Future<void> _store(web.Cache cache, int generation,
      Map<String, dynamic> track, web.Blob file, String mime) async {
    if (!_current(generation)) return;
    final id = extractTrackId(track)!;
    final used = _downloads.entries.where((entry) => entry.key != id).fold<int>(
        0,
        (total, entry) => total + (entry.value.track['offline_bytes'] as int));
    if (file.size <= 0 || file.size > _maxFile) {
      throw StateError('Choose an audio file smaller than 32 MB.');
    }
    if (used + file.size > _maxStorage) {
      throw StateError('Downloads are full. Remove a song to make room.');
    }
    final local = {
      ...track,
      'id': id,
      'track_key': id,
      'offline_local': true,
      'offline_bytes': file.size
    };
    final headers = web.Headers()
      ..set('Content-Type', mime)
      ..set('X-Neatie-Track', Uri.encodeComponent(jsonEncode(local)));
    await cache
        .put(_key(id).toJS,
            web.Response(file, web.ResponseInit(headers: headers)))
        .toDart;
    if (_current(generation)) await _load(cache, generation);
    unawaited(_keepOffline());
  }

  Future<void> _keepOffline() async {
    try {
      await web.window.navigator.serviceWorker
          .register('neatie-offline.js'.toJS)
          .toDart;
      await web.window.navigator.storage.persist().toDart;
    } catch (_) {
      // The downloaded file still plays in an open Library if the shell
      // cannot be installed or the browser limits persistent storage.
    }
  }

  void pickFiles({Map<String, dynamic>? track}) {
    if (busy || _disposed) return;
    final generation = _generation;
    final input = web.HTMLInputElement()
      ..type = 'file'
      ..accept = 'audio/*,.${_media.keys.join(',.')}'
      ..multiple = track == null;
    input.addEventListener(
        'change',
        ((web.Event _) {
          final files = input.files;
          if (!_current(generation) || files == null || files.length == 0)
            return;
          unawaited(_run((cache, generation) async {
            await _load(cache, generation);
            for (var index = 0;
                index < files.length && _current(generation);
                index++) {
              final file = files.item(index)!;
              final extension = file.name.split('.').last.toLowerCase();
              final mime = _media[extension];
              if (mime == null)
                throw StateError('Choose a supported audio file.');
              final title = file.name.replaceFirst(RegExp(r'\.[^.]+$'), '');
              final id =
                  'offline:${DateTime.now().microsecondsSinceEpoch}-${++_fileIndex}';
              await _store(cache, generation,
                  track == null
                      ? {'id': id, 'title': title}
                      : _offlineTrack(track, id),
                  file, mime);
            }
          }));
        }).toJS,
        web.AddEventListenerOptions(once: true));
    input.click();
  }

  Future<void> download(Map<String, dynamic> track) =>
      _run((cache, generation) async {
        if (!canDownload(track)) return;
        await _load(cache, generation);
        if (!_current(generation)) return;
        final id = extractTrackId(track);
        if (id == null || _downloads.containsKey('offline:$id')) return;
        final response = await web.window
            .fetch(
              ('${track['offline_download_url']}').toJS,
              web.RequestInit(redirect: 'error', credentials: 'same-origin'),
            )
            .toDart;
        final mime = response.headers.get('Content-Type')?.split(';').first;
        final length =
            int.tryParse(response.headers.get('Content-Length') ?? '');
        if (!response.ok ||
            !_media.containsValue(mime) ||
            length == null ||
            length <= 0 ||
            length > _maxFile) {
          throw StateError('This audio file could not be saved.');
        }
        final file = await response.blob().toDart;
        if (file.size != length)
          throw StateError('The download was incomplete. Try again.');
        await _store(
            cache,
            generation,
            _offlineTrack(track, 'offline:$id'),
            file,
            mime!);
      });

  static Map<String, dynamic> _offlineTrack(
          Map<String, dynamic> track, String fallbackId) {
    final id = extractTrackId(track);
    return {
      'id': id == null ? fallbackId : 'offline:$id',
      'title': '${track['title'] ?? 'Song'}',
      'artist': '${track['artist'] ?? track['channel'] ?? ''}',
      'duration': trackDurationSeconds(track),
    };
  }

  Future<void> remove(String id) => _run((cache, generation) async {
        await cache.delete(_key(id).toJS).toDart;
        if (_current(generation)) await _load(cache, generation);
      });

  @override
  void dispose() {
    _disposed = true;
    _releaseUrls();
    super.dispose();
  }
}

class DownloadsPanel extends StatelessWidget {
  const DownloadsPanel(
      {super.key, required this.downloads, required this.player});
  final WebDownloads downloads;
  final WebPlayer player;

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
        animation: Listenable.merge([downloads, player]),
        builder: (context, _) {
          final tracks = downloads.tracks;
          return Dialog(
            child: SizedBox(
                width: 520,
                height: MediaQuery.sizeOf(context).height * .72,
                child: Padding(
                    padding: const EdgeInsets.all(20),
                    child: Column(children: [
                      Row(children: [
                        Expanded(
                            child: Text('Downloads',
                                style:
                                    Theme.of(context).textTheme.headlineSmall)),
                        IconButton(
                            tooltip: 'Close downloads',
                            onPressed: () => Navigator.pop(context),
                            icon: const Icon(Icons.close)),
                      ]),
                      Align(
                          alignment: Alignment.centerLeft,
                          child: TextButton.icon(
                            onPressed:
                                downloads.busy ? null : downloads.pickFiles,
                            icon: const Icon(Icons.add),
                            label: const Text('Import audio files'),
                          )),
                      if (downloads.busy) const LinearProgressIndicator(),
                      if (downloads.error case final message?) Text(message),
                      if (downloads.loaded && tracks.isEmpty)
                        const Padding(
                            padding: EdgeInsets.all(12),
                            child: Text(
                                'Audio you save on this device appears here.')),
                      Expanded(
                          child: ListView.builder(
                        itemCount: tracks.length,
                        itemBuilder: (context, index) {
                          final track = tracks[index];
                          final id = extractTrackId(track)!;
                          return ListTile(
                            leading: const NeatiePlayGlyph(),
                            title: Text('${track['title'] ?? 'Song'}',
                                maxLines: 1, overflow: TextOverflow.ellipsis),
                            subtitle: track['artist'] is String &&
                                    (track['artist'] as String).isNotEmpty
                                ? Text(track['artist'] as String)
                                : null,
                            onTap: () => unawaited(player.startQueue(
                                tracks, index, 'Downloads',
                                allowRelated: false)),
                            trailing: IconButton(
                              tooltip: 'Remove downloaded copy',
                              onPressed: downloads.busy ||
                                      id == extractTrackId(player.current)
                                  ? null
                                  : () => unawaited(downloads.remove(id)),
                              icon: const Icon(Icons.delete_outline),
                            ),
                          );
                        },
                      )),
                    ]))),
          );
        },
      );
}
