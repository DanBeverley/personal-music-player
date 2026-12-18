import 'dart:math';

import 'guest_home_state.dart';

/// Counts observed browser attempts without sending account or recording IDs.
class PlaybackMetrics {
  PlaybackMetrics(this.send);

  final void Function(Map<String, Object> event) send;
  static final _random = Random.secure();
  final _history = PlaybackHistoryTracker();
  String? _attempt;
  String _kind = 'selection';
  Stopwatch? _startup;
  Stopwatch? _stall;
  double _stallPosition = 0;
  int _stallNumber = 0;
  bool _started = false;
  bool _succeeded = false;
  bool _seeking = false;

  void begin(String kind, {bool continuing = false}) {
    if (continuing && _attempt != null) return;
    end();
    _attempt = List.generate(
      16,
      (_) => _random.nextInt(256).toRadixString(16).padLeft(2, '0'),
    ).join();
    _kind = kind;
    _history.reset();
    _startup = Stopwatch()..start();
    _stallNumber = 0;
    _started = _succeeded = _seeking = false;
    _emit('attempt');
  }

  void observe(String event, double position,
      {int? readyState,
      double? bufferedAhead,
      required bool playing,
      required bool paused,
      required bool wantsPlayback}) {
    if (_attempt == null) return;
    if (event == 'seeking') {
      _seeking = true;
      _stall = null;
    }
    if (event == 'seeked') _seeking = false;
    if (playing && !paused) {
      if (!_started) {
        _started = true;
        _emit('start', duration: _startup?.elapsedMilliseconds);
        _startup = null;
      }
      if (_stall case final stall?) {
        final advanced = position - _stallPosition;
        _emit('stall_end',
            duration: stall.elapsedMilliseconds,
            sequence: _stallNumber,
            advancedMs: advanced.isFinite
                ? (advanced * 1000).round().clamp(0, 3600000).toInt()
                : null);
        _stall = null;
      }
    }
    if (_started &&
        !_seeking &&
        wantsPlayback &&
        !paused &&
        _stall == null &&
        (event == 'waiting' || event == 'stalled')) {
      _stall = Stopwatch()..start();
      _stallNumber++;
      _stallPosition = position;
      _emit('stall',
          sequence: _stallNumber,
          browserEvent: event,
          readyState: readyState,
          bufferedMs: bufferedAhead != null && bufferedAhead.isFinite
              ? (bufferedAhead * 1000).round().clamp(0, 86400000).toInt()
              : null);
    }
    if (!_succeeded &&
        _history.observe(event,
            operation: 0,
            trackId: 'audio',
            loadedTrackId: 'audio',
            position: position,
            paused: paused)) {
      _succeeded = true;
      _emit('success');
    }
    if (event == 'ended') end();
  }

  void fail() {
    if (_attempt != null) _emit(_succeeded ? 'interrupted' : 'failure');
    _clear();
  }

  void end() {
    if (_attempt != null && !_succeeded) _emit('cancelled');
    _clear();
  }

  void _clear() {
    _attempt = null;
    _startup = _stall = null;
  }

  void _emit(String event,
      {int? duration,
      int? sequence,
      String? browserEvent,
      int? readyState,
      int? bufferedMs,
      int? advancedMs}) {
    final attempt = _attempt;
    if (attempt == null) return;
    send({
      'attempt_id': attempt,
      'event': event,
      'kind': _kind,
      if (duration != null) 'duration_ms': duration.clamp(0, 3600000),
      if (sequence != null) 'sequence': sequence,
      if (browserEvent != null) 'browser_event': browserEvent,
      if (readyState != null) 'ready_state': readyState,
      if (bufferedMs != null) 'buffered_ms': bufferedMs,
      if (advancedMs != null) 'advanced_ms': advancedMs,
    });
  }
}
