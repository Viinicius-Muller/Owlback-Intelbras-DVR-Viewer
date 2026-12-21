// One camera: downloads its video in segments and keeps it on the master clock.
import {address, CONFLICT} from './api.js';
import {mainCamera} from './cameras.js';
import {el} from './dom.js';
import {message, t} from './i18n.js';
import {state} from './state.js';

const READ_AHEAD = 40;                  // seconds
const KEEP_BEHIND = 20;
const IDLE_WAIT = 150;                  // milliseconds
const EDGE = .05;                       // tolerance at the ends of the recording

const mediaTime = time => (time - state.epoch) / state.timeScale;

export class Tile {
  constructor(channel, onToggle) {
    this.channel = channel;
    this.generation = 0;                // changes whenever what was being loaded is no longer wanted
    this.operations = Promise.resolve();
    this.element = el('div', 'tile none');
    this.video = el('video');
    this.video.muted = true;
    this.video.playsInline = true;
    this.message = el('div', 'msg');
    const name = el('b', '', t('camera.name', {n: channel}));
    if (mainCamera(channel)) name.append(el('span', 'dim', ' ' + t('camera.secondary', {main: mainCamera(channel)})));
    this.element.append(this.video, this.message, name);
    this.element.ondblclick = () => onToggle(channel);
  }

  get active() {
    return state.filters.cameras.has(this.channel) && (state.solo === null || state.solo === this.channel);
  }

  /* ---------------------------------------------------------- loading */

  load(recording, time) {
    this.stop();
    this.recording = recording;
    this.hasAudio = false;
    this.buffer = null;
    this.operations = Promise.resolve();
    if (this.source) URL.revokeObjectURL(this.source);
    this.source = null;
    this.video.removeAttribute('src');
    this.video.load();
    if (!recording) return;
    this.media = new MediaSource();
    this.opened = new Promise(resolve => this.media.addEventListener('sourceopen', resolve, {once: true}));
    this.source = this.video.src = URL.createObjectURL(this.media);
    this.seek(time);
  }

  stop() {
    this.generation++;
    this.request?.abort();
    this.from = this.upTo = null;       // recording time already loaded
    this.next = null;                   // position of the next segment
    this.done = false;
    this.error = '';
  }

  // Only fetches what is not loaded yet.
  ensure(time) {
    const isLoaded = this.from !== null && time >= this.from && (time < this.upTo || this.done);
    if (this.recording && !isLoaded) this.seek(time);
  }

  seek(time) {
    this.stop();
    if (this.buffer) this.change(() => this.buffer.remove(0, Infinity)).catch(() => {});
    this.loadFrom(time);
  }

  // The SourceBuffer takes one operation at a time.
  change(operation) {
    const buffer = this.buffer;
    const run = () => new Promise((resolve, reject) => {
      const finish = then => () => {
        buffer.removeEventListener('updateend', onEnd);
        buffer.removeEventListener('error', onError);
        then();
      };
      const onEnd = finish(resolve);
      const onError = finish(() => reject(new Error(t('player.cannotDecode'))));
      buffer.addEventListener('updateend', onEnd);
      buffer.addEventListener('error', onError);
      try {
        operation();
        if (!buffer.updating) onEnd();
      } catch (error) {
        finish(() => reject(error))();
      }
    });
    return this.operations = this.operations.catch(() => {}).then(run);
  }

  shouldWait() {
    const ahead = READ_AHEAD * Math.max(1, state.speed / 2);
    return !this.active || (this.upTo !== null && this.upTo - state.clock > ahead);
  }

  async loadFrom(time) {
    const generation = this.generation, isWanted = () => generation === this.generation;
    const view = {lib: state.library.key, id: this.recording.id, epoch: state.epoch, scale: state.timeScale};
    let place = {t: time};
    try {
      while (isWanted() && !this.done) {
        if (this.shouldWait()) {
          await new Promise(resolve => setTimeout(resolve, IDLE_WAIT));
          continue;
        }
        const segment = await this.fetchSegment({...view, ...place});
        await this.opened;
        if (!isWanted()) return;
        if (!segment) {                 // nothing else can be read
          this.done = true;
          return;
        }
        this.buffer ??= this.media.addSourceBuffer(`video/mp4; codecs="${segment.codec}"`);
        await this.change(() => { if (isWanted()) this.buffer.appendBuffer(segment.data); });
        if (!isWanted()) return;
        this.from ??= segment.start;
        this.hasAudio ||= segment.hasAudio;
        this.upTo = segment.end;
        this.next = segment.next;
        this.done = segment.next < 0;
        place = {off: segment.next, ...(segment.hasGap ? {} : {base: segment.end})};
        await this.forgetOld(view);
      }
    } catch (error) {
      if (!isWanted() || error.name === 'AbortError' || error.status === CONFLICT) return;
      this.error = error instanceof TypeError ? t('app.noAnswer') : error.message;
    }
  }

  // The next segment, or null at the end.
  async fetchSegment(query) {
    this.request = new AbortController();
    const reply = await fetch(address('segment', query), {signal: this.request.signal});
    if (reply.status === 204) return null;
    if (!reply.ok) throw Object.assign(new Error(message((await reply.json()).error)), {status: reply.status});
    const header = name => reply.headers.get('X-' + name);
    return {
      data: await reply.arrayBuffer(), codec: header('Codec'), start: +header('Start'), end: +header('End'),
      next: +header('Next'), hasGap: header('Gap') === '1', hasAudio: header('Audio') === '1',
    };
  }

  async forgetOld({epoch, scale}) {
    const limit = state.clock - KEEP_BEHIND * scale;
    if (limit - this.from <= 30 * scale) return;
    this.from = limit + 6 * scale;
    await this.change(() => this.buffer.remove(0, (limit - epoch) / scale));
  }

  /* ---------------------------------------------------------- showing */

  // 'ok', 'wait' (loading), 'none' (no recording at this time) or 'error'
  status() {
    if (this.error) return 'error';
    if (!this.recording) return 'none';
    if (this.from === null) return 'wait';
    const {clock} = state, time = mediaTime(clock), {buffered} = this.video;
    if (clock < this.from - EDGE || (this.done && clock >= this.upTo - EDGE)) return 'none';
    for (let i = 0; i < buffered.length; i++) {
      const start = buffered.start(i), end = buffered.end(i);
      if (time < start - .12 || time >= end - .02) continue;
      const isEnding = this.done && time > end - .5;
      return this.video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA && !isEnding ? 'wait' : 'ok';
    }
    return clock < this.upTo - EDGE ? 'none' : 'wait';
  }

  show(status, isSlow) {
    this.element.classList.toggle('none', status === 'none' || status === 'error');
    this.element.classList.toggle('wait', status === 'wait');
    const texts = {error: this.error, none: t('player.noRecording'), wait: isSlow ? t('player.loading') : ''};
    const text = texts[status] ?? '';
    if (this.message.textContent !== text) this.message.textContent = text;
  }

  jump(time) {                          // a seek stuck at the end of the video must not block the next one
    if (this.video.seeking && Math.abs(this.target - time) < 1) return;
    this.video.currentTime = this.target = time;
  }

  // Follow the master clock: jump when far from it, adjust the speed when close.
  sync(status, isRunning) {
    const {video} = this;
    if (!this.recording || this.from === null) return;
    const wanted = mediaTime(state.clock), drift = video.currentTime - wanted;
    const isVisible = status !== 'none' && status !== 'error';
    if (!isVisible || !isRunning) {
      if (!video.paused) video.pause();
      if (isVisible && Math.abs(drift) > .08) this.jump(wanted);
      return;
    }
    const speed = state.speed / state.timeScale;
    if (Math.abs(drift) > .6 + .25 * speed) this.jump(wanted);
    const correction = Math.abs(drift) < .05 ? 0 : Math.max(-.2, Math.min(.2, drift / speed));
    const rate = Math.round(speed * (1 - correction) * 50) / 50;
    if (video.playbackRate !== rate) video.playbackRate = rate;
    if (video.paused) video.play().catch(() => {});
  }
}
