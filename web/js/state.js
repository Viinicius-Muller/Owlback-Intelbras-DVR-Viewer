// What is open and how it is being shown. Shared by all modules.
import {DAY} from './format.js';

export const state = {
  library: null,
  slotIndex: -1,        // open recording: position in library.slots
  clock: 0,             // recording time being shown, common to all cameras
  epoch: 0,             // recording time of second 0 of the videos
  playing: false,
  speed: 1,
  timeScale: 1,         // how many seconds of recording fit in 1 s of video
  solo: null,           // the enlarged camera
  tiles: [],
  newestFirst: false,
  clipStart: null,
  clipEnd: null,
  filters: {join: true, from: null, to: null, cameras: new Set()},    // from, to: days since 1970
};

// Events: 'selection' (another recording or camera; detail.reveal: show it in the list)
export const events = new EventTarget();
export const selectionChanged = (reveal = false) =>
  events.dispatchEvent(new CustomEvent('selection', {detail: {reveal}}));

export const currentSlot = () => state.library?.slots[state.slotIndex];
export const hasRecordings = () => Boolean(state.library?.slots.length);
export const dayOf = slot => Math.floor(slot.start / DAY);

export const enabledCameras = slot =>
  state.library.channels.filter(channel => slot.cams[channel] && state.filters.cameras.has(channel));

export function isInDays(slot) {
  const {from, to} = state.filters, day = dayOf(slot);
  return (from === null || day >= from) && (to === null || day <= to);
}

export const passesFilters = slot => isInDays(slot) && enabledCameras(slot).length > 0;
