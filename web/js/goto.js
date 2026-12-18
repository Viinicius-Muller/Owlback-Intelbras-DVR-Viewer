// "Go to": jump to a date and time.
import {$, toast} from './dom.js';
import {clearDays} from './filters.js';
import {dateTime, fromInput, toInput} from './format.js';
import {openSlot, seek} from './player.js';
import {currentSlot, enabledCameras, hasRecordings, isInDays, state} from './state.js';

function goTo(time) {
  const {slots} = state.library, hasCamera = slot => enabledCameras(slot).length > 0;
  let index = slots.findLastIndex(slot => hasCamera(slot) && slot.start <= time && time < slot.end);
  const isExact = index >= 0, notes = [];
  if (!isExact) index = slots.findIndex(slot => hasCamera(slot) && slot.start > time);
  if (index < 0) return toast('Não há gravações depois desse horário.');
  if (!isExact) notes.push(`Sem gravação nesse horário. Abrindo a próxima: ${dateTime(slots[index].start)}.`);
  if (!isInDays(slots[index])) {
    clearDays();
    notes.push('O filtro de dias foi limpo para mostrar essa data.');
  }
  if (notes.length) toast(notes.join(' '));
  if (isExact && index === state.slotIndex) seek(time);
  else openSlot(index, isExact ? time : undefined);
}

export function startGoTo() {
  const dialog = $('dgoto');
  $('goto').onclick = () => {
    if (!hasRecordings()) return;
    $('gwhen').value = toInput(Math.floor(currentSlot() ? state.clock : state.library.slots[0].start));
    dialog.returnValue = '';
    dialog.showModal();
  };
  dialog.onclose = () => { if (dialog.returnValue === 'ok') goTo(fromInput($('gwhen').value)); };
}
