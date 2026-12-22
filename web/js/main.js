// Starts every part of the page and connects the buttons and the keyboard.
import {address, get} from './api.js';
import {$} from './dom.js';
import {resumeDownload, startDownload} from './download.js';
import {resumeExport, startExport} from './export.js';
import {startFilters} from './filters.js';
import {startGoTo} from './goto.js';
import {loadLanguage} from './i18n.js';
import {loadInitialFolder, rememberPosition, startLibrary} from './library.js';
import {startList} from './list.js';
import {closeVideos, openNeighbour, setSolo, setSpeed, startPlayer, step, togglePlaying} from './player.js';
import {loadSettings, settings, startSettings} from './settings.js';
import {takeSnapshot} from './snapshot.js';
import {startSound, toggleSound} from './sound.js';
import {startSidebar, toggleSidebar} from './sidebar.js';
import {state} from './state.js';

const STEP = 10;                        // seconds

// The page is built again in the new language, at the same point of the same recording.
function changeLanguage() {
  const url = new URL(location.href);
  if (state.library) {
    rememberPosition();
    url.searchParams.set('load', '1');
  }
  location.replace(url);
}

// A download or export started by a window that was closed before it ended: shown here too.
const RESUME = {download: resumeDownload, export: resumeExport};

async function resumeJob() {
  const running = await get('running').catch(() => ({}));
  RESUME[running.kind]?.(running);
}

function toggleFullScreen() {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen();
}

$('play').onclick = togglePlaying;
$('stop').onclick = closeVideos;
$('back').onclick = () => step(-STEP);
$('fwd').onclick = () => step(STEP);
$('prev').onclick = () => openNeighbour(-1);
$('next').onclick = () => openNeighbour(1);
$('speed').onchange = event => setSpeed(+event.target.value);
$('grid').onclick = () => setSolo(null);
$('full').onclick = toggleFullScreen;
$('snap').onclick = takeSnapshot;
for (const button of document.querySelectorAll('[data-close]')) {
  button.onclick = () => button.closest('dialog').close();
}

/* ------------------------------------------------------------ keyboard */

const SHORTCUTS = {
  ' ': togglePlaying,
  arrowleft: () => step(-STEP),
  arrowright: () => step(STEP),
  f: toggleFullScreen,
  l: toggleSidebar,
  m: toggleSound,
  p: takeSnapshot,
  0: () => setSolo(null),
  escape: () => $('fdrop').open = false,
};

function cameraShortcut(key) {
  const tile = state.tiles.find(tile => String(tile.channel) === key && state.filters.cameras.has(tile.channel));
  return tile && (() => setSolo(tile.channel));
}

document.addEventListener('keydown', event => {
  if (event.ctrlKey || event.altKey || event.metaKey || document.querySelector('dialog[open]')) return;
  if (/^(INPUT|SELECT)$/.test(event.target.tagName)) return;
  if (event.key === ' ' && event.target.closest('button,summary')) return;
  const key = event.key.toLowerCase(), action = SHORTCUTS[key] ?? cameraShortcut(key);
  if (!action) return;
  action();
  if (key !== 'escape') event.preventDefault();
});

// After using the mouse, space and arrows control the video again.
let isUsingMouse = false;
document.addEventListener('pointerdown', () => isUsingMouse = true, true);
document.addEventListener('keydown', () => isUsingMouse = false, true);
document.addEventListener('click', event => {
  if (event.detail && event.target.closest('button') && !event.target.closest('dialog')) document.activeElement?.blur();
});
$('filters').addEventListener('click', event => {
  if (isUsingMouse && event.target.closest('label.chk,summary')) setTimeout(() => document.activeElement?.blur());
});

/* ------------------------------------------------------------ start */

await loadSettings();
await loadLanguage(settings.language);
startSidebar();
startSettings(changeLanguage);
startSound();
startPlayer();
startList();
startFilters();
startGoTo();
startExport();
startDownload();
resumeJob();
startLibrary();
new EventSource(address('alive'));      // the server stops when this connection ends
if (new URLSearchParams(location.search).has('load')) loadInitialFolder();
