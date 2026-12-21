// Downloading whole days, as MP4 or in the original format.
import {followJob, post, postAboutLibrary} from './api.js';
import {Calendar} from './calendar.js';
import {chooseDestination} from './destination.js';
import {$, checkedCameras, el, showBar, showCameraChecks, toast} from './dom.js';
import {plural, recordings, remaining, size} from './format.js';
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
  const days = plural(calendar.chosen.size, 'dia', 'dias');
  showSummary(`${days}, ${recordings(choice.ids.length)}. Calculando o tamanho e o espaço livre…`, 'loading');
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
  if (!calendar.chosen.size) return 'Escolha pelo menos um dia.';
  return checkedCameras($('dcams')).length
    ? 'As câmeras marcadas não têm gravação nesses dias.' : 'Escolha pelo menos uma câmera.';
}

function showEstimate({count, have, bytes, free}, days) {
  if (count === have) {
    return showSummary(count === 1 ? 'Essa gravação já foi baixada nessa pasta.'
      : `Todas as ${recordings(count)} já foram baixadas nessa pasta.`);
  }
  const fits = bytes <= free;
  const skipped = plural(have, 'já foi baixada e será pulada', 'já foram baixadas e serão puladas');
  showSummary(`${days}, ${recordings(count - have)}, cerca de ${size(bytes)}. ${fits ? '' : 'Não cabe no disco: '}`
    + `Livre no disco: ${size(free)}.` + (have ? ` ${skipped}.` : ''), fits ? '' : 'err');
  $('dgo').disabled = !fits;
}

/* ------------------------------------------------------------ dialog */

function openDialog() {
  if (!job) {
    if (!hasRecordings()) return;
    $('dmsg').replaceChildren();
    $('dorig').textContent = `Original (${state.library.originals.join(' e ')})`;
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
  else {
    $('dtext').textContent = 'Baixar gravações';
    updateDownloadButton();
  }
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
  $('dtext').textContent = 'Baixando ' + percent;
}

function showStatus(status, startedAt) {
  showProgress(status.progress);
  if (!status.bytes) return showSummary('Preparando o download…', 'loading');
  const elapsed = (performance.now() - startedAt) / 1000;
  const left = status.bytes ? elapsed * (status.total / status.bytes - 1) : 0;
  const prediction = elapsed > MIN_TIME_TO_PREDICT && left ? '. ' + remaining(left) : '';
  showSummary(`${status.count} de ${recordings(status.todo)}, ${size(status.bytes)} de ${size(status.total)}${prediction}.`);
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
  showSummary('Preparando o download…', 'loading');
  try {
    job = (await postAboutLibrary('download', wanted())).key;
    setBusy(true);
    $('dcancel').focus();
    const startedAt = performance.now();
    showResult(await followJob(job, status => showStatus(status, startedAt)));
  } catch (error) {
    showSummary('');
    addMessages([error.message], 'err');
    tellIfClosed('Download: ' + error.message);
  }
  job = null;
  setBusy(false);
  $('dgo').disabled = false;
}

function showResult(result) {
  const saved = plural(result.saved, 'gravação salva', 'gravações salvas');
  showSummary(saved + (result.folders.length ? ' em:' : '.'));
  addMessages(result.folders);
  if (result.state === 'error') {
    addMessages([result.error], 'err');
    tellIfClosed('Download: ' + result.error);
  } else if (result.state === 'cancelled') {
    addMessages(['Download cancelado.']);
    tellIfClosed('Download cancelado.');
  } else {
    tellIfClosed(`Download concluído: ${saved}.`);
  }
  if (result.skipped) {
    addMessages([plural(result.skipped, 'já estava na pasta e foi pulada.', 'já estavam na pasta e foram puladas.')]);
  }
  if (result.holes) {
    addMessages([plural(result.holes, 'gravação tem', 'gravações têm')
      + ' falhas do gravador; no MP4 esses trechos foram omitidos.']);
  }
  if (result.failed.length) showFailures(result.failed);
}

function showFailures(failures) {
  addMessages([plural(failures.length, 'gravação falhou:', 'gravações falharam:')], 'err');
  addMessages(failures.slice(0, MAX_FAILURES_SHOWN));
  if (failures.length > MAX_FAILURES_SHOWN) addMessages([`… e mais ${failures.length - MAX_FAILURES_SHOWN}`]);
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
