// Filters by day and camera.
import {$, checkedCameras, showCameraChecks} from './dom.js';
import {fromDateInput, toDateInput} from './format.js';
import {t} from './i18n.js';
import {showList} from './list.js';
import {layout, seek, updateNeighbours} from './player.js';
import {currentSlot, dayOf, state} from './state.js';

const MAX_NAMED = 4;                    // more cameras than this are only counted

export function applyFilters({reveal = false} = {}) {
  const {filters} = state, all = state.library.channels, enabled = all.filter(c => filters.cameras.has(c));
  if (state.solo !== null && !filters.cameras.has(state.solo)) state.solo = null;
  const isAll = enabled.length === all.length;
  const isActive = !isAll || filters.from !== null || filters.to !== null;
  $('fjoin').checked = filters.join;
  $('ffrom').value = filters.from === null ? '' : toDateInput(filters.from);
  $('fto').value = filters.to === null ? '' : toDateInput(filters.to);
  $('fcsum').textContent = isAll ? t('filters.all')
    : enabled.length > MAX_NAMED ? t('filters.someOf', {n: enabled.length, total: all.length}) : enabled.join(', ');
  for (const input of $('fcams').querySelectorAll('input')) {
    input.checked = filters.cameras.has(+input.value);
    input.disabled = input.checked && enabled.length === 1;
    input.parentNode.title = input.disabled ? t('filters.oneNeeded') : '';
  }
  $('fclear').hidden = !isActive;
  $('fstate').textContent = isActive ? t('filters.active') : '';
  layout();
  showList({keepPosition: !reveal});
  updateNeighbours();
  if (currentSlot()) seek(state.clock); // a camera turned back on returns to the current point
}

function setCameras(channels) {
  state.filters.cameras = new Set(channels);
  for (const input of $('ecams').querySelectorAll('input')) input.checked = state.filters.cameras.has(+input.value);
  applyFilters();
}

export function clearDays() {
  state.filters.from = state.filters.to = null;
  applyFilters();
}

export function resetFilters() {
  const {channels, slots} = state.library;
  state.filters = {join: true, from: null, to: null, cameras: new Set(channels)};
  for (const id of ['ffrom', 'fto']) {
    $(id).min = slots.length ? toDateInput(dayOf(slots[0])) : '';
    $(id).max = slots.length ? toDateInput(dayOf(slots.at(-1))) : '';
  }
  showCameraChecks($('fcams'), channels, () => true, () => setCameras(checkedCameras($('fcams'))));
  $('filters').hidden = !slots.length;
  $('fdrop').open = false;
}

export function startFilters() {
  $('fjoin').onchange = event => {
    state.filters.join = event.target.checked;
    applyFilters({reveal: true});
  };
  for (const [id, edge] of [['ffrom', 'from'], ['fto', 'to']]) {
    $(id).onchange = ({target}) => {
      state.filters[edge] = target.value ? fromDateInput(target.value) : null;
      applyFilters();
    };
  }
  $('fclear').onclick = () => {
    state.filters.from = state.filters.to = null;
    setCameras(state.library.channels);
  };
  document.addEventListener('pointerdown', event => {
    if (!event.target.closest('#fdrop')) $('fdrop').open = false;
  });
}
