// Sound of one camera at a time: the enlarged one, or the first visible one that has sound.
// Played with Web Audio on the master clock, at normal speed only. It starts muted.
import {address} from './api.js';
import {$} from './dom.js';
import {t} from './i18n.js';
import {saveSettings, settings} from './settings.js';
import {state} from './state.js';

const READ_AHEAD = 15;                  // seconds of sound fetched before they are needed
const KEEP_BEHIND = 10;
const IDLE_WAIT = 300;                  // milliseconds
const START_DELAY = .05;                // seconds between scheduling and the first sample
const MAX_DRIFT = .25;                  // seconds away from the master clock before starting again
const SEEK_MARGIN = 1;

let context = null, volume = null;
let isMuted = true;
let level = 1;                          // the volume heard when the sound is on
let track = null;

// The sound of one recording, fetched in pieces and scheduled on the audio clock.
class Track {
  constructor(tile, time) {
    this.tile = tile;
    this.recording = tile.recording;
    this.pieces = [];                   // {start: recording time, buffer: AudioBuffer}
    this.requested = time;
    this.from = this.upTo = null;
    this.done = this.failed = false;
    this.playing = null;                // {time: recording time, at: audio clock time, sources}
    this.request = new AbortController();
    this.load(time).catch(() => this.failed = true);
  }

  close() {
    this.request.abort();
    this.pause();
  }

  covers(time) {
    if (this.failed) return true;       // do not try again until something else is shown
    if (this.from === null) return Math.abs(time - this.requested) < SEEK_MARGIN;
    return time >= this.from - SEEK_MARGIN && (time < this.upTo + SEEK_MARGIN || this.done);
  }

  async load(time) {
    const query = {lib: state.library.key, id: this.recording.id};
    let place = {t: time};
    while (!this.done && !this.request.signal.aborted) {
      if (this.upTo !== null && this.upTo - state.clock > READ_AHEAD) {
        await new Promise(resolve => setTimeout(resolve, IDLE_WAIT));
        continue;
      }
      const reply = await fetch(address('audio', {...query, ...place}), {signal: this.request.signal});
      if (reply.status === 204) break;
      if (!reply.ok) throw new Error(reply.statusText);
      const header = name => reply.headers.get('X-' + name);
      this.add(+header('Start'), +header('Rate'), await reply.arrayBuffer());
      this.from ??= time;
      this.upTo = +header('End');
      this.done = +header('Next') < 0;
      place = {off: header('Next'), ...(header('Gap') === '1' ? {} : {base: header('End')})};
      this.forgetOld();
    }
    this.done = true;
  }

  add(start, rate, data) {
    if (!rate || !data.byteLength) return;
    const samples = new Int16Array(data), buffer = context.createBuffer(1, samples.length, rate);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;
    const piece = {start, buffer};
    this.pieces.push(piece);
    if (this.playing) this.schedule(piece);
  }

  forgetOld() {
    const limit = state.clock - KEEP_BEHIND;
    if (limit <= this.from) return;
    this.pieces = this.pieces.filter(piece => piece.start + piece.buffer.duration > limit);
    this.from = limit;                  // going back before it fetches again
  }

  // Recording time the sound is at now.
  get position() {
    return this.playing.time + context.currentTime - this.playing.at;
  }

  play(time) {
    this.pause();
    this.playing = {time: time + START_DELAY, at: context.currentTime + START_DELAY, sources: new Set()};
    for (const piece of this.pieces) this.schedule(piece);
  }

  schedule(piece) {
    const {time, at, sources} = this.playing, skip = Math.max(0, time - piece.start);
    if (skip >= piece.buffer.duration) return;
    const source = context.createBufferSource();
    source.buffer = piece.buffer;
    source.connect(volume);
    source.onended = () => sources.delete(source);
    source.start(at + Math.max(0, piece.start - time), skip);
    sources.add(source);
  }

  pause() {
    if (!this.playing) return;
    for (const source of this.playing.sources) source.stop();
    this.playing = null;
  }

  // Keep the sound where the pictures are.
  follow(shouldPlay) {
    if (!shouldPlay) return this.pause();
    if (!this.playing || Math.abs(this.position - state.clock) > MAX_DRIFT) this.play(state.clock);
  }
}

/* ------------------------------------------------------------ which camera */

function audibleTile() {
  const visible = state.tiles.filter(tile => tile.active && tile.recording);
  if (state.solo !== null) return visible.find(tile => tile.hasAudio) ?? null;
  return visible.find(tile => tile.hasAudio && !['none', 'error'].includes(tile.status())) ?? null;
}

// Called by the player on every tick.
export function followClock(isRunning) {
  const tile = audibleTile();
  const isWanted = !isMuted && tile && state.speed === 1;
  if (track && (!isWanted || track.tile !== tile || track.recording !== tile.recording || !track.covers(state.clock))) {
    track.close();
    track = null;
  }
  if (isWanted && !track) track = new Track(tile, state.clock);
  track?.follow(isRunning);
  showButton(tile);
}

/* ------------------------------------------------------------ button and volume */

let shown = '';

function showButton(tile) {
  const audible = !isMuted && state.speed === 1 ? tile : null;
  for (const each of state.tiles) each.element.classList.toggle('audible', each === audible);
  const why = !tile ? 'sound.none'
    : state.speed !== 1 ? 'sound.onlyNormalSpeed'
    : isMuted ? 'sound.unmute' : 'sound.mute';
  const look = `${why} ${isMuted}`;
  if (look === shown) return;
  shown = look;
  const button = $('sound');
  button.classList.toggle('muted', isMuted);
  button.classList.toggle('off', !tile || state.speed !== 1);
  button.title = t(why);
}

export function toggleSound() {
  isMuted = !isMuted;
  if (!isMuted && !context) {
    context = new AudioContext();
    volume = context.createGain();
    volume.gain.value = level;
    volume.connect(context.destination);
  }
  if (!isMuted) context.resume();
  showLevel();
  followClock(state.playing);
}

// The slider is at 0 while the sound is off: it comes back at the level it had.
function showLevel() {
  const slider = $('volume'), value = isMuted ? 0 : level;
  slider.value = value;
  slider.style.setProperty('--level', value);
}

// The button opens the slider above it.
function showSlider(isShown) {
  $('vpop').hidden = !isShown;
  $('sound').setAttribute('aria-expanded', String(isShown));
  if (isShown) $('volume').focus();
}

export function startSound() {
  const slider = $('volume'), box = $('sound').parentElement;
  level = settings.volume > 0 ? settings.volume : 1;
  showLevel();
  slider.oninput = () => {
    const value = +slider.value;
    if (value > 0) {
      level = value;
      if (volume) volume.gain.value = value;
    }
    if (isMuted === value > 0) toggleSound();
    else showLevel();
  };
  slider.onchange = () => {
    if (+slider.value > 0) saveSettings({volume: level});
  };
  $('sound').onclick = () => showSlider($('vpop').hidden);
  document.addEventListener('pointerdown', event => {
    if (!$('vpop').hidden && !box.contains(event.target)) showSlider(false);
  });
  box.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || $('vpop').hidden) return;
    showSlider(false);
    $('sound').focus();
  });
}
