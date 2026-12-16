// One controller per audio element. The staged element keeps its controller on adoption.
(() => {
  const active = new WeakMap();

  function release(audio) {
    const state = active.get(audio);
    if (!state) return;
    active.delete(audio);
    state.player?.destroy();
  }

  function attach(audio, source, changed) {
    release(audio);
    const url = new URL(source, document.baseURI);
    const q = url.searchParams;
    if (!url.pathname.startsWith('/playback/stream/') ||
        url.pathname.includes('/window/') || !q.has('playback_session') ||
        ['cache_version', 'stream_version', 'cache_variant', 'retry_source', 'cache_only'].some(k => q.has(k))) {
      return false;
    }
    const apple = /iPhone|iPad|iPod/.test(navigator.userAgent) ||
      (navigator.vendor === 'Apple Computer, Inc.' && !/CriOS|FxiOS/.test(navigator.userAgent));
    if ((apple || !window.Hls?.isSupported()) && audio.canPlayType('application/vnd.apple.mpegurl')) {
      q.set('hls', 'native');
      audio.src = url.href;
      return true;
    }
    if (!window.Hls?.isSupported()) return false;

    // Advertise native WebM support only for clients that can decode it.
    if (audio.canPlayType('audio/webm; codecs="opus"')) {
      q.set('accept_opus', '1');
      source = url.href;
    }
    let cached = false;
    const player = new Hls({
      xhrSetup(xhr) {
        xhr.addEventListener('readystatechange', () => {
          if (xhr.readyState === 2 && xhr.status === 204 &&
              xhr.getResponseHeader('X-Neatie-Cached-Audio') === '1') cached = true;
        });
      },
      enableWorker: false,
      preferManagedMediaSource: false,
      maxBufferLength: 16,
      maxMaxBufferLength: 22,
      backBufferLength: 12,
      manifestLoadingMaxRetry: 0,
      fragLoadingMaxRetry: 0,
      manifestLoadingTimeOut: 30000,
    });
    const state = { player, fallback: null };
    active.set(audio, state);
    // A trailing TS fragment can contain only padding. Once the last fragment
    // is processed and the buffer covers the declared duration, let MSE end
    // the stream naturally even when the fragment tracker missed the marker.
    player.on(Hls.Events.FRAG_BUFFERED, (_, { frag }) => {
      if (!frag.endList || !audio.buffered.length || !Number.isFinite(audio.duration)) return;
      const end = audio.buffered.end(audio.buffered.length - 1);
      if (Math.abs(audio.duration - end) < 0.05) player.trigger(Hls.Events.BUFFER_EOS, {});
    });
    player.on(Hls.Events.ERROR, (_, event) => {
      if (!event.fatal || active.get(audio) !== state || !state.player) return;
      // An explicit policy denial must not launch another acquisition.
      const status = event.response?.code;
      if (status === 403 || status === 429 || status === 410 || status === 422) {
        release(audio);
        audio.dispatchEvent(new Event('error'));
        return;
      }
      const resume = !audio.paused;
      const position = audio.currentTime;
      state.player = null;
      player.destroy();
      if (cached) {
        // A cache handoff must never re-enter acquisition after eviction.
        const saved = new URL(source, document.baseURI);
        saved.searchParams.set('cache_only', '1');
        source = saved.href;
      }
      audio.src = source;
      changed(audio.src);
      if (position > 0) {
        audio.addEventListener('loadedmetadata', () => {
          if (active.get(audio) === state) audio.currentTime = position;
        }, { once: true });
      }
      audio.load();
      if (resume) {
        state.fallback = audio.play();
        state.fallback.catch(() => {}); // Also observed by play() or the media error event.
      }
    });
    q.set('hls', 'mse');
    player.attachMedia(audio);
    player.loadSource(url.href);
    return true;
  }

  function play(audio) {
    const state = active.get(audio);
    const pending = audio.play();
    if (!state?.player) return pending;
    return pending.catch(error => {
      if (state.fallback && active.get(audio) === state) return state.fallback;
      throw error;
    });
  }

  window.neatieHls = { attach, release, play, managed: audio => !!active.get(audio)?.player };
})();



