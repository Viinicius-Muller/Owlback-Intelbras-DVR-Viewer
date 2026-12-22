// Opening a folder or an SD card.
import {get, post} from './api.js';
import {showDestination} from './destination.js';
import {$, showCameraChecks, toast} from './dom.js';
import {updateDownloadButton} from './download.js';
import {applyFilters, resetFilters} from './filters.js';
import {recordings} from './format.js';
import {t} from './i18n.js';
import {hideLoader, setLoaderProgress, showLoader} from './loader.js';
import {closeVideos, openSlot, setSolo, toggleSolo} from './player.js';
import {hasRecordings, state} from './state.js';
import {Tile} from './tile.js';

const SCAN_INTERVAL = 500;              // milliseconds
const SHOW_AFTER = 300;                 // milliseconds: what opens sooner shows no circle

// Some folders take minutes the first time. While a folder is being picked, the circle waits for the reading.
async function withProgress(request, text, isPicking = false) {
  const show = () => showLoader(text);
  const delay = isPicking ? 0 : setTimeout(show, SHOW_AFTER);
  let finished = false;
  const timer = setInterval(async () => {
    const {done, total} = await get('scan').catch(() => ({}));
    if (!total || finished) return;
    show();
    setLoaderProgress(done / total);
  }, SCAN_INTERVAL);
  try {
    return await request;
  } finally {
    finished = true;
    clearTimeout(delay);
    clearInterval(timer);
    hideLoader();
  }
}

export async function loadLibrary() {
  closeVideos();
  state.clipStart = state.clipEnd = null;
  $('count').textContent = t('folder.reading');
  const library = state.library = await withProgress(get('library'), t('folder.reading'));
  const unsupported = library.unsupported.reduce((sum, group) => sum + group.count, 0);
  $('folder').textContent = library.card ? t('folder.cardName', {drive: library.card})
    : library.folder.split(/[\\/]/).filter(Boolean).slice(-2).join(' / ');
  $('folder').title = library.card ? '' : library.folder;
  $('count').textContent = recordings(library.total);
  $('etext').textContent = whatToDo(unsupported);
  showDestination(library.dest);
  updateDownloadButton();
  state.tiles = library.channels.map(channel => new Tile(channel, toggleSolo));
  $('stage').replaceChildren(...state.tiles.map(tile => tile.element), $('empty'), $('loader'));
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

// busy: the text of the button meanwhile; reading: the text under the circle; picks: a folder is picked first.
async function openWith(button, path, {busy, reading, picks = false, request = {}}) {
  const count = $('count').textContent;
  button.disabled = true;
  button.textContent = busy;
  try {
    if ((await withProgress(post(path, request), reading, picks)).path) await loadLibrary();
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
  $('open').onclick = () => openWith($('open'), 'folder', {busy: t('folder.opening'), reading: t('folder.reading'),
                                                         picks: true, request: {title: t('folder.pickRecordings')}});
  $('card').onclick = () => openWith($('card'), 'card', {busy: t('folder.readingCard'), reading: t('folder.readingCard')});
}
