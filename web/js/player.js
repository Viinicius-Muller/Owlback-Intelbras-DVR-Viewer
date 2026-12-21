// Plays all cameras on one master clock.
import {$} from './dom.js';
import {clockTime, dateTime} from './format.js';
import {t} from './i18n.js';
import {reportPlaying} from './settings.js';
import {followClock} from './sound.js';
import {currentSlot, passesFilters, selectionChanged, state} from './state.js';

const TICK = 40;                        // milliseconds
const SLOW_LOADING = 300;
const MAX_STEP = 1.5;                   // seconds: longest advance in one tick
const EPOCH_MARGIN = 60;                // a camera may start a little before the others
const NO_TIME = '--:--:--';
const KEY_FRAMES_ABOVE = 8;             // faster than this, only key frames, with the time compressed

let isDragging = false;                 // moving the seek bar
let lastTick = performance.now(), waitingSince = 0;

function tick() {
  const now = performance.now(), elapsed = Math.min(MAX_STEP, (now - lastTick) / 1000);
  lastTick = now;
  const slot = currentSlot();
  if (!slot) return followClock(false);
  const active = state.tiles.filter(tile => tile.active), statuses = active.map(tile => tile.status());
  const isWaiting = statuses.includes('wait');
  waitingSince = isWaiting ? waitingSince || now : 0;
  const isRunning = state.playing && !isWaiting;
  if (isRunning) {
    state.clock += elapsed * state.speed;
    if (state.clock >= slot.end) {
      state.clock = slot.end;
      setPlaying(false);
    }
  }
  const isSlow = waitingSince && now - waitingSince > SLOW_LOADING;
  active.forEach((tile, i) => {
    tile.show(statuses[i], isSlow);
    tile.sync(statuses[i], isRunning);
  });
  for (const tile of state.tiles) if (!tile.active && !tile.video.paused) tile.video.pause();
  followClock(isRunning);
  const text = dateTime(state.clock);
  if ($('clock').textContent !== text) $('clock').textContent = text;
  if (!isDragging) moveBar(state.clock);
}

function moveBar(time) {
  const bar = $('seek');
  bar.value = time;
  showPlayed(bar);
}

function showPlayed(bar) {
  bar.style.setProperty('--played', (bar.value - bar.min) / (bar.max - bar.min) || 0);
}

/* ------------------------------------------------------------ playback */

export function setPlaying(playing) {
  const wasPlaying = state.playing;
  state.playing = playing && Boolean(currentSlot());
  if (state.playing !== wasPlaying) reportPlaying(state.playing);
  $('play').textContent = t(state.playing ? 'player.pause' : 'player.play');
}

export function togglePlaying() {
  const slot = currentSlot();
  if (slot && state.clock >= slot.end - 1) seek(slot.start);
  setPlaying(!state.playing);
}

export function seek(time) {
  const slot = currentSlot();
  if (!slot) return;
  state.clock = Math.max(slot.start, Math.min(slot.end - 1, time));
  for (const tile of state.tiles) if (tile.active) tile.ensure(state.clock);
}

export const step = seconds => seek(state.clock + seconds);

export function setSpeed(speed) {
  state.speed = speed;
  const scale = speed > KEY_FRAMES_ABOVE ? KEY_FRAMES_ABOVE : 1;
  if (scale === state.timeScale) return;
  state.timeScale = scale;
  for (const tile of state.tiles) if (tile.recording) tile.seek(state.clock);
}

/* ------------------------------------------------------------ what is open */

export function openSlot(index, time, play = true) {
  const slot = state.library.slots[index];
  if (!slot) return;
  state.slotIndex = index;
  state.epoch = slot.start - EPOCH_MARGIN;
  state.clock = time ?? slot.start;
  $('empty').hidden = true;
  $('stop').disabled = false;
  Object.assign($('seek'), {disabled: false, min: slot.start, max: slot.end});
  moveBar(state.clock);
  $('t0').textContent = clockTime(slot.start);
  $('t1').textContent = clockTime(slot.end);
  for (const tile of state.tiles) tile.load(slot.cams[tile.channel], state.clock);
  setPlaying(play);
  updateNeighbours();
  selectionChanged(true);
}

// Back to the start screen. Filters and the marked range stay.
export function closeVideos() {
  setPlaying(false);
  for (const tile of state.tiles) tile.load(null);
  state.slotIndex = -1;
  state.solo = null;
  isDragging = false;
  $('seek').disabled = $('stop').disabled = true;
  moveBar($('seek').min);
  $('clock').textContent = NO_TIME;
  $('t0').textContent = $('t1').textContent = $('hover').textContent = '';
  $('empty').hidden = false;
  layout();
  updateNeighbours();
  selectionChanged();
}

// Grid with only the cameras enabled in the filter.
export function layout() {
  const {cameras} = state.filters, columns = Math.max(1, Math.ceil(Math.sqrt(cameras.size)));
  const stage = $('stage');
  stage.style.setProperty('--cols', columns);
  stage.style.setProperty('--rows', Math.max(1, Math.ceil(cameras.size / columns)));
  stage.classList.toggle('solo', state.solo !== null);
  for (const tile of state.tiles) {
    tile.element.hidden = !cameras.has(tile.channel);
    tile.element.classList.toggle('on', tile.channel === state.solo);
  }
  $('grid').hidden = state.solo === null || cameras.size < 2;
}

export function setSolo(channel) {
  state.solo = channel;
  layout();
  if (currentSlot()) seek(state.clock);
  updateNeighbours();
  selectionChanged();
}

export const toggleSolo = channel => setSolo(state.solo === null ? channel : null);

// Index of the next (1) or previous (-1) recording that passes the filters, or -1.
function neighbour(direction) {
  const slots = state.library?.slots ?? [];
  for (let i = state.slotIndex + direction; slots[i]; i += direction) {
    if (passesFilters(slots[i]) && (state.solo === null || slots[i].cams[state.solo])) return i;
  }
  return -1;
}

export function updateNeighbours() {
  $('prev').disabled = neighbour(-1) < 0;
  $('next').disabled = neighbour(1) < 0;
}

export const openNeighbour = direction => openSlot(neighbour(direction));

/* ------------------------------------------------------------ seek bar */

const THUMB_RADIUS = 8;

function timeAtPointer(event, slot) {
  const bar = event.target.getBoundingClientRect();
  const part = (event.clientX - bar.left - THUMB_RADIUS) / (bar.width - 2 * THUMB_RADIUS);
  return slot.start + Math.max(0, Math.min(1, part)) * (slot.end - slot.start);
}

export function startPlayer() {
  const bar = $('seek'), hover = $('hover');
  bar.oninput = () => {
    isDragging = true;
    hover.textContent = clockTime(+bar.value);
    showPlayed(bar);
  };
  bar.onchange = () => {
    isDragging = false;
    hover.textContent = '';
    seek(+bar.value);
    bar.blur();
  };
  bar.onpointermove = event => {
    const slot = currentSlot();
    if (slot && !isDragging) hover.textContent = clockTime(timeAtPointer(event, slot));
  };
  bar.onpointerleave = () => { if (!isDragging) hover.textContent = ''; };
  updateNeighbours();
  setInterval(tick, TICK);
}
