@TestOn('browser')
library;

import 'dart:convert';

import 'package:auralis_engine/web/browser_audio.dart';
import 'package:auralis_engine/web/home_widgets.dart';
import 'package:auralis_engine/web/playback_dock.dart';
import 'package:auralis_engine/web/web_app.dart';
import 'package:auralis_engine/web/web_auth.dart';
import 'package:flutter/foundation.dart' show debugPrintSynchronously;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:web/web.dart' as web;

void main() {
  late WebAuth auth;
  setUpAll(() async => auth = await WebAuth.initialize());

  for (final width in [1440.0, 390.0]) {
    testWidgets('restored playback leaves navigation visible at ${width}px', (
      tester,
    ) async {
      const height = 800.0;
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = Size(width, height);
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetPhysicalSize);

      final store = BrowserSessionStore(Uri.base.origin);
      addTearDown(() => web.window.localStorage.removeItem(store.key));
      store.write(
        jsonEncode({
          'version': 1,
          'queue': [
            {'id': 'fixture', 'title': 'Saved song', 'artist': 'Band'},
          ],
          'current': 'fixture',
          'position': 61,
        }),
      );
      await tester.runAsync(() async {
        try {
          await tester.pumpWidget(NeatieWebApp(auth: auth));
          await tester.pump(const Duration(milliseconds: 300));
          expect(tester.takeException(), isNull);
          final dock = find.byType(PlaybackDock);
          expect(find.text('Saved song'), findsOneWidget);
          expect(tester.getRect(dock).bottom, height);
          expect(tester.getSize(dock).height, lessThan(height / 5));
          expect(
            tester.getSize(find.byType(GuestHome)).height,
            greaterThan(height * .7),
          );
          if (width >= 850) {
            expect(tester.getTopLeft(find.text('Explore')).dy, lessThan(300));
            await tester.tap(find.text('Search').first);
            await tester.pump(const Duration(milliseconds: 400));
            await tester.tap(find.text('Saved song').last);
            await tester.pump(const Duration(milliseconds: 400));
            await tester.tap(find.text('Artist').first);
            await tester.pump(const Duration(milliseconds: 450));
            await tester.tap(find.byTooltip('Back to Search'));
            await tester.pump(const Duration(milliseconds: 350));
            expect(find.byTooltip('Back to Search'), findsNothing);
            expect(find.text('Search'), findsWidgets);
          } else {
            expect(
              tester.getTopLeft(find.byTooltip('Search')).dy,
              lessThan(80),
            );
            await tester.tap(find.text('Saved song'));
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 350));
            expect(find.byTooltip('Search'), findsNothing);
            expect(find.byTooltip('Open navigation'), findsNothing);
            expect(find.byType(PlaybackDock), findsNothing);
            expect(
              tester.getCenter(find.text('Listening Room')).dx,
              closeTo(width / 2 + 7, 2),
            );
            expect(find.byTooltip('Now Playing options'), findsNothing);
            await tester.tap(find.text('List'));
            await tester.pumpAndSettle();
            expect(find.text('Play queue'), findsOneWidget);
            await tester.tap(find.byTooltip('Back to Home'));
            await tester.pump();
            expect(find.byType(PlaybackDock), findsOneWidget);
            await tester.tap(find.byTooltip('Open navigation'));
            await tester.pumpAndSettle();
            expect(tester.takeException(), isNull);
            for (final label in [
              'Home',
              'Search',
              'Library',
              'Explore',
              'Now Playing',
            ]) {
              expect(
                find.descendant(
                  of: find.byType(Drawer),
                  matching: find.text(label),
                ),
                findsOneWidget,
              );
            }
            expect(find.text('LIBRARY SHORTCUTS'), findsNothing);
            await tester.tap(find.text('Explore'));
            await tester.pumpAndSettle();
            expect(find.byType(Drawer), findsNothing);
          }
        } catch (error, stack) {
          debugPrintSynchronously('$error\n$stack');
          rethrow;
        } finally {
          await tester.pumpWidget(const SizedBox.shrink());
        }
      });
    });
  }
}
