// Marking a clip and exporting it to MP4.
import {followJob, post, postAboutLibrary} from './api.js';
import {chooseDestination} from './destination.js';
import {$, checkedCameras, el, showBar, toast} from './dom.js';
import {dateTime, fromInput, toInput} from './format.js';
import {message, t} from './i18n.js';
import {currentSlot, events, hasRecordings, state} from './state.js';

let job = null;

/* ------------------------------------------------------------ marked range */

export function showRange() {
  const {clipStart, clipEnd} = state, isMarked = clipStart !== null || clipEnd !== null;
  const show = time => time === null ? '…' : dateTime(time);
  $('marks').textContent = isMarked ? t('clip.marked', {start: show(clipStart), end: show(clipEnd)}) : '';
  const slot = currentSlot(), range = $('range');
  const start = clipStart ?? slot?.start, end = clipEnd ?? slot?.end;
  range.hidden = !slot || !isMarked || end <= slot.start || start >= slot.end || end <= start;
  if (range.hidden) return;
  const percent = time => Math.max(0, Math.min(1, (time - slot.start) / (slot.end - slot.start))) * 100;
  range.style.left = percent(start) + '%';
  range.style.width = percent(end) - percent(start) + '%';
}

function mark(edge) {
  if (!currentSlot()) return toast(t('player.openFirst'));
  const isStart = edge === 'clipStart';
  state[edge] = Math.floor(state.clock) + (isStart ? 0 : 1);
  if (state.clipStart !== null && state.clipEnd !== null && state.clipEnd <= state.clipStart) {
    state[isStart ? 'clipEnd' : 'clipStart'] = null;
  }
  showRange();
  toast(t(isStart ? 'clip.startMarked' : 'clip.endMarked', {time: dateTime(state[edge])}));
}

/* ------------------------------------------------------------ dialog */

function showMessages(lines, className) {
  $('emsg').replaceChildren(...lines.map(line => el('p', className, line)));
}

function setBusy(isBusy) {
  $('ego').disabled = isBusy;
  showBar($('ebar'), 0);
  $('ebar').hidden = $('ecancel').hidden = !isBusy;
}

// For who closed the dialog before the end.
function tellIfClosed(message) {
  if (!$('dexp').open) toast(message);
}

function openDialog() {
  if (!hasRecordings()) return;
  const slot = currentSlot() ?? state.library.slots[0];
  $('ea').value = toInput(state.clipStart ?? slot.start);
  $('eb').value = toInput(state.clipEnd ?? slot.end);
  if (!job) showMessages([]);
  $('dexp').showModal();
}

async function exportClip(event) {
  event.preventDefault();
  if (job) return;
  showMessages([]);
  $('ego').disabled = true;
  try {
    const clip = {start: fromInput($('ea').value), end: fromInput($('eb').value), cams: checkedCameras($('ecams'))};
    job = (await postAboutLibrary('export', clip)).key;
    setBusy(true);
    const result = await followJob(job, status => showBar($('ebar'), status.progress));
    if (result.state === 'error') throw new Error(message(result.error));
    if (result.state === 'cancelled') {
      showMessages([t('export.cancelled'), ...result.outputs.map(path => t('export.alreadySaved', {path}))]);
    } else {
      showMessages([t('export.saved'), ...result.outputs, ...result.warnings.map(message)]);
      tellIfClosed(t('export.done'));
    }
  } catch (error) {
    showMessages([error.message], 'err');
    tellIfClosed(t('export.failed', {error: error.message}));
  }
  job = null;
  setBusy(false);
}

export function startExport() {
  events.addEventListener('selection', showRange);
  $('in').onclick = () => mark('clipStart');
  $('out').onclick = () => mark('clipEnd');
  $('export').onclick = openDialog;
  $('echoose').onclick = chooseDestination;
  $('ecancel').onclick = () => post('cancel', {key: job}).catch(() => {});
  $('dexp').querySelector('form').onsubmit = exportClip;
}
