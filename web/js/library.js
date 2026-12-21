// Opening a folder or an SD card.
import {get, post} from './api.js';
import {showDestination} from './destination.js';
import {$, showCameraChecks, toast} from './dom.js';
import {updateDownloadButton} from './download.js';
import {applyFilters, resetFilters} from './filters.js';
import {recordings} from './format.js';
import {t} from './i18n.js';
import {closeVideos, openSlot, setSolo, toggleSolo} from './player.js';
import {hasRecordings, state} from './state.js';
import {Tile} from './tile.js';

const SCAN_INTERVAL = 500;              // milliseconds

// Some folders take minutes the first time.
async function withProgress(request) {
  let finished = false;
  const timer = setInterval(async () => {
    const {done, total} = await get('scan').catch(() => ({}));
    if (!total || finished) return;
    $('count').textContent = t('folder.readingPercent', {percent: Math.floor(100 * done / total)});
  }, SCAN_INTERVAL);
  try {
    return await request;
  } finally {
    finished = true;
    clearInterval(timer);
  }
}

export async function loadLibrary() {
  closeVideos();
  state.clipStart = state.clipEnd = null;
  $('count').textContent = t('folder.reading');
  const library = state.library = await withProgress(get('library'));
  const unsupported = library.unsupported.reduce((sum, group) => sum + group.count, 0);
  $('folder').textContent = library.card ? t('folder.cardName', {drive: library.card})
    : library.folder.split(/[\\/]/).filter(Boolean).slice(-2).join(' / ');
  $('folder').title = library.card ? '' : library.folder;
  $('count').textContent = recordings(library.total);
  $('etext').textContent = whatToDo(unsupported);
  showDestination(library.dest);
  updateDownloadButton();
  state.tiles = library.channels.map(channel => new Tile(channel, toggleSolo));
  $('stage').replaceChildren(...state.tiles.map(tile => tile.element), $('empty'));
  showCameraChecks($('ecams'), library.channels, () => true);
  resetFilters();
  $('days').replaceChildren();
  applyFilters();
  closeVideos();
}

function whatToDo(unsupported) {
  if (hasRecordings()) return t('folder.chooseRecording');
  return unsupported ? t('folder.noCompatible', {count: unsupported}) : t('folder.noRecordings');
}

async function openWith(button, path, busyText, request = {}) {
  const count = $('count').textContent;
  button.disabled = true;
  button.textContent = busyText;
  try {
    if ((await withProgress(post(path, request))).path) await loadLibrary();
  } catch (error) {
    $('count').textContent = count;
    toast(error.message);
  }
  button.disabled = false;
  button.textContent = t(button.dataset.t);
}

export async function loadInitialFolder() {
  try {
    await loadLibrary();
    resume();
  } catch (error) {
    $('count').textContent = '';
    $('folder').textContent = t('folder.unreadable');
    toast(error.message);
  }
}

/* ------------------------------------------------------------ reloading the page in another language */

const RESUME = 'resume';

// Remembered only by this window, until it reloads.
export function rememberPosition() {
  const slot = state.library?.slots[state.slotIndex];
  sessionStorage.setItem(RESUME, JSON.stringify({time: slot ? state.clock : null, solo: state.solo}));
}

function resume() {
  const saved = JSON.parse(sessionStorage.getItem(RESUME) || 'null');
  sessionStorage.removeItem(RESUME);
  if (saved?.time == null) return;
  const index = state.library.slots.findIndex(slot => slot.start <= saved.time && saved.time < slot.end);
  if (index < 0) return;
  openSlot(index, saved.time, false);
  if (state.tiles.some(tile => tile.channel === saved.solo)) setSolo(saved.solo);
}

export function startLibrary() {
  $('open').onclick = () => openWith($('open'), 'folder', t('folder.opening'), {title: t('folder.pickRecordings')});
  $('card').onclick = () => openWith($('card'), 'card', t('folder.readingCard'));
}
