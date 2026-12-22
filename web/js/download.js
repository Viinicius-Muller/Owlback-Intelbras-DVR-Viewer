// Downloading whole days, as MP4 or in the original format.
import {followJob, post, postAboutLibrary} from './api.js';
import {Calendar} from './calendar.js';
import {chooseDestination} from './destination.js';
import {$, checkedCameras, el, showBar, showCameraChecks, toast} from './dom.js';
import {recordings, remaining} from './format.js';
import {message, size, t, tn} from './i18n.js';
import {currentSlot, dayOf, hasRecordings, isInDays, state} from './state.js';

const ESTIMATE_DELAY = 250;             // milliseconds without changes
const MIN_TIME_TO_PREDICT = 5;          // seconds
const MAX_FAILURES_SHOWN = 50;

const calendar = new Calendar($('cal'), estimate);
let job = null;
let estimateTimer = 0, estimateNumber = 0;

/* ------------------------------------------------------------ what to download */

function wanted() {
  const cameras = checkedCameras($('dcams'));
  const slots = state.library.slots.filter(slot => calendar.chosen.has(dayOf(slot)));
  const ids = slots.flatMap(slot => cameras.filter(c => slot.cams[c]).map(c => slot.cams[c].id));
  return {ids, format: $('dfmt').querySelector(':checked').value};
}

// kind: '', 'err' or 'loading'
function showSummary(text, kind = '') {
  $('dsum').textContent = text;
  $('dsum').className = kind;
}

function forgetEstimate() {
  clearTimeout(estimateTimer);
  return ++estimateNumber;
}

function estimate() {
  if (job) return;
  const number = forgetEstimate(), choice = wanted();
  $('dgo').disabled = true;
  if (!choice.ids.length) return showSummary(whatIsMissing());
  const days = tn('download.days', calendar.chosen.size);
  showSummary(t('download.estimating', {days, recordings: recordings(choice.ids.length)}), 'loading');
  estimateTimer = setTimeout(async () => {
    const isCurrent = () => number === estimateNumber && !job;
    try {
      const result = await postAboutLibrary('estimate', choice);
      if (isCurrent()) showEstimate(result, days);
    } catch (error) {
      if (isCurrent()) showSummary(error.message, 'err');
    }
  }, ESTIMATE_DELAY);
}

function whatIsMissing() {
  if (!calendar.chosen.size) return t('download.chooseDay');
  return t(checkedCameras($('dcams')).length ? 'download.noRecordingOnDays' : 'download.chooseCamera');
}

function showEstimate({count, have, bytes, free}, days) {
  if (count === have) {
    return showSummary(count === 1 ? t('download.alreadyOne')
      : t('download.alreadyAll', {recordings: recordings(count)}));
  }
  const fits = bytes <= free;
  const parts = [t('download.estimate', {days, recordings: recordings(count - have), size: size(bytes)})];
  if (!fits) parts.push(t('download.doesNotFit'));
  parts.push(t('download.free', {size: size(free)}));
  if (have) parts.push(tn('download.skipped', have));
  showSummary(parts.join(' '), fits ? '' : 'err');
  $('dgo').disabled = !fits;
}

/* ------------------------------------------------------------ dialog */

function openDialog() {
  if (!job) {
    if (!hasRecordings()) return;
    $('dmsg').replaceChildren();
    const extensions = state.library.originals.join(t('download.extensionsJoin'));
    $('dorig').textContent = t('download.original', {extensions});
    showCameraChecks($('dcams'), state.library.channels, channel => state.filters.cameras.has(channel), estimate);
    calendar.show(state.library.slots.map(dayOf), initialDays());
  }
  $('ddl').showModal();
  if (!job) calendar.scrollToFocused();
}

function initialDays() {
  const {from, to} = state.filters, slot = currentSlot();
  if (from !== null || to !== null) return new Set(state.library.slots.filter(isInDays).map(dayOf));
  return new Set(slot ? [dayOf(slot)] : []);
}

function setBusy(isBusy) {
  $('dset').disabled = isBusy;
  $('dgo').hidden = isBusy;
  $('dbar').hidden = $('dcancel').hidden = !isBusy;
  $('dcancel').disabled = false;
  $('download').classList.toggle('busy', isBusy);
  if (isBusy) showProgress(0);
  else $('dtext').textContent = t('download.button');
  updateDownloadButton();
}

// While downloading, the button shows the progress.
export function updateDownloadButton() {
  $('download').disabled = !hasRecordings() && !job;
}

function showProgress(progress) {
  const percent = Math.floor(progress * 100) + '%';
  showBar($('dbar'), progress);
  $('download').style.setProperty('--p', percent);
  $('download').dataset.percent = percent;
  $('dtext').textContent = t('download.progress', {percent});
}

function showStatus(status) {
  showProgress(status.progress);
  if (!status.bytes) return showSummary(t('download.preparing'), 'loading');
  const left = status.elapsed * (status.total / status.bytes - 1);
  const values = {
    count: status.count, recordings: recordings(status.todo), done: size(status.bytes), total: size(status.total),
  };
  const hasPrediction = status.elapsed > MIN_TIME_TO_PREDICT && left;
  showSummary(hasPrediction ? t('download.statusWithTime', {...values, left: remaining(left)})
    : t('download.status', values));
}

function addMessages(lines, className) {
  $('dmsg').append(...lines.map(line => el('p', className, line)));
}

// For who closed the dialog before the end.
function tellIfClosed(message) {
  if (!$('ddl').open) toast(message);
}

async function download(event) {
  event.preventDefault();
  if (job || $('dgo').disabled) return;
  forgetEstimate();
  $('dmsg').replaceChildren();
  $('dgo').disabled = true;
  showSummary(t('download.preparing'), 'loading');
  await follow(async () => (await postAboutLibrary('download', wanted())).key);
}

// One started by a window closed before it ended.
export function resumeDownload(running) {
  follow(async () => running.key);
}

// start() gives the key of the download.
async function follow(start) {
  try {
    job = await start();
    setBusy(true);
    $('dcancel').focus();
    showResult(await followJob(job, showStatus));
  } catch (error) {
    showSummary('');
    addMessages([error.message], 'err');
    tellIfClosed(t('download.failed', {error: error.message}));
  }
  job = null;
  setBusy(false);
  $('dgo').disabled = false;
}

function showResult(result) {
  const saved = tn('download.saved', result.saved);
  showSummary(t(result.folders.length ? 'download.savedIn' : 'download.savedDone', {saved}));
  addMessages(result.folders);
  if (result.state === 'error') {
    const error = message(result.error);
    addMessages([error], 'err');
    tellIfClosed(t('download.failed', {error}));
  } else if (result.state === 'cancelled') {
    addMessages([t('download.cancelled')]);
    tellIfClosed(t('download.cancelled'));
  } else {
    tellIfClosed(t('download.done', {saved}));
  }
  if (result.skipped) addMessages([tn('download.wasSkipped', result.skipped)]);
  if (result.holes) addMessages([tn('download.withGaps', result.holes)]);
  if (result.failed.length) showFailures(result.failed);
}

function showFailures(failures) {
  addMessages([tn('download.failures', failures.length)], 'err');
  addMessages(failures.slice(0, MAX_FAILURES_SHOWN).map(message));
  if (failures.length > MAX_FAILURES_SHOWN) addMessages([t('list.andMore', {n: failures.length - MAX_FAILURES_SHOWN})]);
}

export function startDownload() {
  $('download').onclick = openDialog;
  $('dall').onclick = () => calendar.chooseAll();
  $('dnone').onclick = () => calendar.choose([]);
  $('dfmt').onchange = estimate;
  $('dchoose').onclick = async () => { if (await chooseDestination()) estimate(); };
  $('dcancel').onclick = () => {
    $('dcancel').disabled = true;
    post('cancel', {key: job}).catch(() => {});
  };
  $('ddl').querySelector('form').onsubmit = download;
}
