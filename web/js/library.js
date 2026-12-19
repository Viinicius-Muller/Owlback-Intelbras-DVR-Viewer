// Opening a folder or an SD card.
import {get, post} from './api.js';
import {showDestination} from './destination.js';
import {$, showCameraChecks, toast} from './dom.js';
import {updateDownloadButton} from './download.js';
import {applyFilters, resetFilters} from './filters.js';
import {number, recordings} from './format.js';
import {closeVideos, toggleSolo} from './player.js';
import {hasRecordings, state} from './state.js';
import {Tile} from './tile.js';

const SCAN_INTERVAL = 500;              // milliseconds

// Some folders take minutes the first time.
async function withProgress(request) {
  let finished = false;
  const timer = setInterval(async () => {
    const {done, total} = await get('scan').catch(() => ({}));
    if (total && !finished) $('count').textContent = `Lendo a pasta: ${Math.floor(100 * done / total)}%`;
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
  $('count').textContent = 'Lendo a pasta…';
  const library = state.library = await withProgress(get('library'));
  const unsupported = library.unsupported.reduce((sum, group) => sum + group.count, 0);
  $('folder').textContent = library.folder.split(/[\\/]/).filter(Boolean).slice(-2).join(' / ');
  $('folder').title = library.folder;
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
  if (hasRecordings()) return 'Escolha um dia e um horário na lista.';
  const advice = 'Use “Abrir pasta” para escolher outra.';
  if (!unsupported) return `Nenhuma gravação nesta pasta. ${advice}`;
  return `Nenhuma gravação compatível nesta pasta. Há ${number(unsupported)} arquivos não suportados, `
    + `listados à esquerda. ${advice}`;
}

async function openWith(button, path, busyText) {
  const text = button.textContent, count = $('count').textContent;
  button.disabled = true;
  button.textContent = busyText;
  try {
    if ((await withProgress(post(path))).path) await loadLibrary();
  } catch (error) {
    $('count').textContent = count;
    toast(error.message);
  }
  button.disabled = false;
  button.textContent = text;
}

export async function loadInitialFolder() {
  try {
    await loadLibrary();
  } catch (error) {
    $('count').textContent = '';
    $('folder').textContent = 'Não foi possível ler a pasta';
    toast(error.message);
  }
}

export function startLibrary() {
  $('open').onclick = () => openWith($('open'), 'folder', 'Abrindo…');
  $('card').onclick = () => openWith($('card'), 'card', 'Lendo o cartão…');
}
