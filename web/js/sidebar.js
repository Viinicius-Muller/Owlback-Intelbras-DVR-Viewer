// The list on the left: collapsed to a narrow strip, or resized by dragging its edge.
import {$} from './dom.js';
import {t} from './i18n.js';
import {saveSettings, settings} from './settings.js';

const MIN_WIDTH = 220, MAX_WIDTH = 640, DEFAULT_WIDTH = 300;     // pixels, as in config.py
const KEY_STEP = 20;

const clamp = width => Math.round(Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, width)));

function showWidth(width) {
  document.body.style.setProperty('--side', width + 'px');
  $('resizer').setAttribute('aria-valuenow', width);
}

function showCollapsed() {
  const isCollapsed = settings.side_collapsed, button = $('collapse');
  document.body.classList.toggle('collapsed', isCollapsed);
  button.setAttribute('aria-expanded', !isCollapsed);
  button.title = t(isCollapsed ? 'side.expandTitle' : 'side.collapseTitle');
  button.setAttribute('aria-label', t(isCollapsed ? 'side.expand' : 'side.collapse'));
}

export function toggleSidebar() {
  saveSettings({side_collapsed: !settings.side_collapsed});
  showCollapsed();
}

function resize(width) {
  showWidth(width);
  saveSettings({side_width: width});
}

function startDragging(event) {
  if (event.button) return;
  const handle = $('resizer'), startX = event.clientX, startWidth = $('side').getBoundingClientRect().width;
  let width = startWidth;
  handle.setPointerCapture(event.pointerId);
  document.body.classList.add('resizing');
  handle.onpointermove = moved => {
    width = clamp(startWidth + moved.clientX - startX);
    showWidth(width);
  };
  handle.onpointerup = handle.onpointercancel = () => {
    handle.onpointermove = handle.onpointerup = handle.onpointercancel = null;
    document.body.classList.remove('resizing');
    if (width !== startWidth) resize(width);
  };
}

function resizeByKeyboard(event) {
  const width = $('side').getBoundingClientRect().width;
  const targets = {ArrowLeft: width - KEY_STEP, ArrowRight: width + KEY_STEP, Home: MIN_WIDTH, End: MAX_WIDTH};
  const wanted = targets[event.key];
  if (wanted === undefined) return;
  event.preventDefault();
  event.stopPropagation();              // the arrows also move the video
  resize(clamp(wanted));
}

export function startSidebar() {
  const handle = $('resizer');
  handle.setAttribute('aria-valuemin', MIN_WIDTH);
  handle.setAttribute('aria-valuemax', MAX_WIDTH);
  handle.onpointerdown = startDragging;
  handle.onkeydown = resizeByKeyboard;
  handle.ondblclick = () => resize(DEFAULT_WIDTH);
  $('collapse').onclick = toggleSidebar;
  showWidth(settings.side_width);
  showCollapsed();
}
