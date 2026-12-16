import 'package:auralis_engine/web/design_system.dart';
import 'package:auralis_engine/web/library_screen.dart';
import 'package:auralis_engine/web/web_library.dart';
import 'package:auralis_engine/web/web_player.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'web_player_test.dart' show FakeApi, FakeAudio, MemoryStore, first, second;

class _Library extends ChangeNotifier implements WebLibrary {
  @override
  bool get playlistWritesEnabled => true;
  @override
  bool get loading => false;
  @override
  String? get error => null;
  @override
  List<Map<String, dynamic>> get likes => [first, second];
  @override
  List<Map<String, dynamic>> get playlists => [
    for (var i = 0; i < 3; i++)
      {'name': 'A very long playlist name that might overflow $i', 'id': '$i', 'tracks': []},
  ];
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  for (final width in [350.0, 1100.0]) {
    testWidgets('library collections and history at ${width}px', (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = Size(width, 1100);
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final api = FakeApi();
      final audio = FakeAudio();
      final player = WebPlayer(api, audio, MemoryStore());
      final repo = _Library();
      addTearDown(repo.dispose);
      addTearDown(api.client.close);
      addTearDown(audio.changes.close);
      addTearDown(player.dispose);
      var opened = false;
      await tester.pumpWidget(MaterialApp(
        theme: NeatieDesign.theme,
        home: Scaffold(body: LibraryScreen(
          player: player,
          library: repo,
          onSignIn: () {},
          onOpenDownloads: () => opened = true,
          listeningHistory: const [first, second],
        )),
      ));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text('Ask Neatie'), findsNothing);
      expect(find.byTooltip('Refresh library'), findsNothing);
      expect(find.text('Listening history'), findsOneWidget);
      expect(find.text('First'), findsOneWidget);
      expect(find.text('Second'), findsOneWidget);
      expect(find.textContaining('A very long playlist'), findsNWidgets(3));
      expect(find.byTooltip('Create playlist'), findsOneWidget);
      await tester.tap(find.text('Downloads'));
      expect(opened, isTrue);
      await tester.tap(find.text('Liked songs'));
      await tester.pumpAndSettle();
      expect(find.text('Back to library'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
}
