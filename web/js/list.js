// The list of recordings by date.
import {cameraName, mainCamera} from './cameras.js';
import {$, el} from './dom.js';
import {clockTime, DAY, hourMinute, monthYear, shortDay} from './format.js';
import {message, t} from './i18n.js';
import {layout, openSlot} from './player.js';
import {currentSlot, dayOf, enabledCameras, events, hasRecordings, passesFilters, state} from './state.js';

const FULL_HOUR = 3590;                 // shorter recordings show their duration

const dayBoxes = () => [...document.querySelectorAll('#days details[data-day]')];

// keepPosition: leave the open days and the scroll position as they are.
export function showList({keepPosition = false} = {}) {
  const list = $('days'), top = list.scrollTop;
  const wasOpen = new Set(dayBoxes().filter(box => box.open).map(box => +box.dataset.day));
  list.replaceChildren();
  let month = '';
  for (const [day, indexes] of visibleDays()) {
    const name = monthYear(day * DAY);
    if (name !== month) list.append(el('h2', '', name));
    month = name;
    const box = dayBox(day, indexes);
    if (keepPosition && wasOpen.has(day)) {
      box.fill();
      box.open = true;
    }
    list.append(box);
  }
  if (!month && hasRecordings()) list.append(el('p', 'none-found', nothingFound()));
  if (state.library.unsupported.length) list.append(unsupportedBox());
  markCurrent(!keepPosition);
  if (keepPosition) list.scrollTop = top;
}

// [[day, indexes of its slots]], in the chosen order
function visibleDays() {
  const days = new Map();
  state.library.slots.forEach((slot, i) => {
    if (!passesFilters(slot)) return;
    const day = dayOf(slot);
    if (!days.has(day)) days.set(day, []);
    days.get(day).push(i);
  });
  if (!state.newestFirst) return [...days];
  return [...days].reverse().map(([day, indexes]) => [day, indexes.reverse()]);
}

function nothingFound() {
  const {from, to} = state.filters;
  return from !== null && to !== null && from > to
    ? t('list.fromAfterTo') : t('list.nothingFound');
}

// The recordings of a day are only created when it is opened.
function dayBox(day, indexes) {
  const box = el('details'), summary = el('summary');
  box.dataset.day = day;
  summary.append(el('span', '', shortDay(day * DAY)));
  box.append(summary);
  box.fill = () => {
    if (box.children.length > 1) return;
    for (const i of indexes) {
      if (state.filters.join) box.append(slotButton(i));
      else box.append(...enabledCameras(state.library.slots[i]).map(channel => cameraButton(i, channel)));
    }
  };
  box.ontoggle = () => {
    if (!box.open) return;
    box.fill();
    markCurrent(false);
  };
  return box;
}

function timeButton(index, {start, end}) {
  const button = el('button', 'slot'), minutes = Math.round((end - start) / 60);
  button.dataset.index = index;
  button.title = t('list.timeRange', {start: clockTime(start), end: clockTime(end)});
  button.append(el('span', '', `${hourMinute(start)} – ${hourMinute(end)}`));
  const duration = minutes ? t('list.minutes', {n: minutes}) : t('list.seconds', {n: end - start});
  if (end - start < FULL_HOUR) button.append(el('span', 'part', duration));
  return button;
}

function slotButton(index) {
  const slot = state.library.slots[index], button = timeButton(index, slot), cameras = el('span', 'chs');
  for (const channel of state.library.channels) {
    if (state.filters.cameras.has(channel)) cameras.append(el(slot.cams[channel] ? 'span' : 's', '', channel));
  }
  cameras.title = t('list.camerasWithRecording');
  button.append(cameras);
  button.onclick = () => openSlot(index);
  return button;
}

function cameraButton(index, channel) {
  const recording = state.library.slots[index].cams[channel], button = timeButton(index, recording);
  button.dataset.channel = channel;
  button.append(el('span', 'cam', t('camera.name', {n: channel})));
  if (mainCamera(channel)) button.title += ` (${cameraName(channel)})`;
  button.onclick = () => {
    state.solo = channel;
    layout();
    openSlot(index, recording.start);
  };
  return button;
}

function unsupportedBox() {
  const groups = state.library.unsupported, box = el('details'), summary = el('summary');
  const total = groups.reduce((sum, group) => sum + group.count, 0);
  summary.append(el('span', '', t('list.others')), el('span', 'dim', t('list.unsupported', {n: total})));
  box.append(summary);
  box.open = !hasRecordings();
  for (const {reason, count, paths} of groups) {
    box.append(el('p', 'others', t('list.reasonCount', {reason: message(reason), n: count})),
      ...paths.map(path => el('div', 'others', path)));
    if (count > paths.length) box.append(el('div', 'others', t('list.andMore', {n: count - paths.length})));
  }
  return box;
}

function markCurrent(reveal) {
  const slot = currentSlot(), day = slot ? dayOf(slot) : null;
  for (const box of dayBoxes()) {
    const isCurrent = +box.dataset.day === day;
    box.classList.toggle('has', isCurrent);
    if (isCurrent && reveal) {
      box.fill();
      box.open = true;
    }
  }
  for (const button of document.querySelectorAll('.slot')) {
    const {index, channel} = button.dataset;
    const isCurrent = +index === state.slotIndex && (!channel || state.solo === null || +channel === state.solo);
    button.setAttribute('aria-current', isCurrent);
    if (isCurrent && reveal) button.scrollIntoView({block: 'nearest'});
  }
}

function showOrder() {                  // the icon shows the order the button will apply
  const toNewest = !state.newestFirst;
  $('otext').textContent = t(toNewest ? 'list.newestFirst' : 'list.oldestFirst');
  $('oarrow').setAttribute('d', toNewest ? 'M4 2.5v11M1.5 11L4 13.5 6.5 11' : 'M4 13.5v-11M1.5 5L4 2.5 6.5 5');
  $('olines').setAttribute('d', toNewest ? 'M9 3.5h6M9 8h4M9 12.5h2' : 'M9 3.5h2M9 8h4M9 12.5h6');
}

export function startList() {
  events.addEventListener('selection', event => markCurrent(event.detail.reveal));
  $('order').onclick = () => {
    state.newestFirst = !state.newestFirst;
    showOrder();
    if (state.library) showList();
  };
  showOrder();
}
