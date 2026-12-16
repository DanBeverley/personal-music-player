import 'package:auralis_engine/web/music_api.dart';
import 'package:auralis_engine/web/playback_port.dart';
import 'package:auralis_engine/web/web_player.dart';
import 'package:flutter_test/flutter_test.dart';
import 'web_player_test.dart'
    show FakeApi, MemoryStore, StagedAudio, first, second;

class Device extends StagedAudio {
  Device(this.isAndroid);
  @override
  final bool isAndroid;
  @override
  bool repeatOne = false;
}

void main() {
  final tracks = [
    first,
    second,
    for (var i = 2; i < 14; i++) {'id': 'recording:$i', 'title': 'Title $i'}
  ];
  Future<void> flush() => Future<void>.delayed(Duration.zero);

  test('same recording uses the device file without changing queue identity', () async {
    final audio = Device(false);
    final player = WebPlayer(FakeApi(), audio, MemoryStore(), demandDriven: true);
    addTearDown(player.dispose);
    final file = Uri.parse('blob:https://example.org/device');
    player.offlineSource = (id) => id == 'offline:recording:first'
        ? (uri: file, mimeType: 'audio/mp4') : null;
    await player.startQueue(tracks, 0, 'Queue', allowRelated: false);
    expect(audio.uri, file);
    expect(audio.loadedTrackId, first['id']);
    expect(player.current?['id'], first['id']);
  });

  test('device file is staged and adopted for the exact next recording', () async {
    final audio = Device(false);
    final player = WebPlayer(FakeApi(), audio, MemoryStore(), demandDriven: true);
    addTearDown(player.dispose);
    final file = Uri.parse('blob:https://example.org/next');
    player.offlineSource = (id) => id == 'offline:recording:second'
        ? (uri: file, mimeType: 'audio/mp4') : null;
    await player.startQueue(tracks, 0, 'Queue', allowRelated: false);
    expect(audio.uri, isNot(file));
    audio.position = 88;
    audio.changes.add('timeupdate');
    await flush();
    expect(audio.stagedUri, file);
    audio.staged!.complete();
    await flush();
    audio.reportedPhase = PlaybackPhase.ended;
    audio.changes.add('ended');
    await flush();
    expect(audio.loadedTrackId, second['id']);
    expect(audio.commits, 1);
  });

  for (final demand in [false, true]) {
    test('balanced search and queue request counts demand=$demand', () async {
      final api = FakeApi()
        ..preparationPolicy = () => PreparationPolicy.balanced;
      final audio = Device(false);
      final player = WebPlayer(api, audio, MemoryStore(), demandDriven: demand);
      addTearDown(player.dispose);
      player.preloadSearch(tracks);
      await flush();
      expect(api.prepared.length, demand ? 0 : 5);
      await player.startQueue(tracks, 0, 'Queue', allowRelated: false);
      await flush();
      expect(api.queuePlans.isEmpty, demand);
      if (!demand) expect(api.queuePlans.first.length, 10);
      if (demand) expect(api.prepared, isEmpty);
      expect(audio.loadedTrackId, first['id']);
    });
  }

  for (final policy in PreparationPolicy.values) {
    for (final android in [true, false]) {
      test('one successor and automatic handoff $policy android=$android',
          () async {
        final api = FakeApi()..preparationPolicy = () => policy;
        final audio = Device(android);
        final player = WebPlayer(api, audio, MemoryStore(), demandDriven: true);
        addTearDown(player.dispose);
        await player.startQueue(tracks, 0, 'Queue', allowRelated: false);
        await flush();
        for (final pos in [3, 42, 84]) {
          audio.position = pos.toDouble();
          audio.changes.add('timeupdate');
          expect(audio.staged, isNull);
        }
        audio.position = 88;
        audio.changes.add('timeupdate');
        await flush();
        expect(api.queuePlans, isEmpty);
        expect(api.prepared, isEmpty);
        if (policy == PreparationPolicy.dataSaver) {
          expect(audio.staged, isNull);
          return;
        }
        expect(audio.candidate?['id'], second['id']);
        expect(audio.stagedUri?.queryParameters['stage_next'], '1');
        final staged = audio.staged!;
        audio.position = 92;
        audio.changes.add('timeupdate');
        expect(audio.staged, same(staged));
        staged.complete();
        await flush();
        audio.reportedPhase = PlaybackPhase.ended;
        audio.changes.add('ended');
        await flush();
        expect(audio.commits, 1);
        expect(audio.loadedTrackId, second['id']);
      });
    }
  }

  test('long mix defers work and cancels on pause', () async {
    final api = FakeApi()..preparationPolicy = () => PreparationPolicy.balanced;
    final audio = Device(false)..duration = 3327;
    final player = WebPlayer(api, audio, MemoryStore(), demandDriven: true);
    addTearDown(player.dispose);
    await player.startQueue(tracks, 0, 'Queue', allowRelated: false);
    await flush();
    audio.position = 3200;
    audio.changes.add('timeupdate');
    expect(audio.staged, isNull);
    audio.position = 3300;
    audio.changes.add('timeupdate');
    await flush();
    expect(audio.candidate?['id'], second['id']);
    player.pause();
    expect(audio.candidate, isNull);
    expect(api.queuePlans, isEmpty);
  });

  test('repeat, replacement and seek-back withdraw stale work', () async {
    final api = FakeApi()..preparationPolicy = () => PreparationPolicy.balanced;
    final audio = Device(false);
    final player = WebPlayer(api, audio, MemoryStore(), demandDriven: true);
    addTearDown(player.dispose);
    await player.startQueue(tracks, 0, 'Queue', allowRelated: false);
    await flush();
    audio.position = 88;
    audio.changes.add('timeupdate');
    await flush();
    expect(audio.candidate?['id'], second['id']);
    player.toggleRepeatOne();
    expect(audio.candidate, isNull);
    audio.position = 89;
    audio.changes.add('timeupdate');
    expect(audio.candidate, isNull);
    player.toggleRepeatOne();
    player.playNext(tracks[2], fromIndex: 2);
    audio.position = 91;
    audio.changes.add('timeupdate');
    await flush();
    expect(audio.candidate?['id'], tracks[2]['id']);
    audio.position = 4;
    audio.changes.add('timeupdate');
    await flush();
    expect(audio.candidate, isNull);
    expect(api.queuePlans, isEmpty);
  });
}
