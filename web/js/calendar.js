// Calendar where several days can be chosen by clicking, dragging or with the keyboard.
import {el} from './dom.js';
import {DAY, fromDateInput, longDay, monthYear, toDateInput, weekdayLetter} from './format.js';
import {t} from './i18n.js';

const SUNDAY = 3;                       // 1970-01-04, in days since 1970
const ARROWS = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7};
const SCROLL_EDGE = 14, SCROLL_STEP = 12;       // pixels, while dragging

export class Calendar {
  constructor(box, onChange) {
    this.box = box;
    this.onChange = onChange;
    this.available = [];                // days with recordings
    this.chosen = new Set();
    this.drag = null;
    box.onpointerdown = event => this.startDrag(event);
    box.onclick = event => this.toggleByKeyboard(event);
    box.onkeydown = event => this.moveByKeyboard(event);
    document.addEventListener('pointermove', event => this.continueDrag(event));
    for (const name of ['pointerup', 'pointercancel']) document.addEventListener(name, () => this.drag = null);
  }

  show(days, chosen) {
    this.available = [...new Set(days)].sort((a, b) => a - b);
    const months = new Set(this.available.map(day => toDateInput(day).slice(0, 7)));
    this.box.replaceChildren(...[...months].map(month => this.monthBox(month)));
    this.choose(chosen, [...chosen][0]);
  }

  choose(days, focused) {
    this.chosen = new Set(days);
    this.refresh(focused);
  }

  chooseAll() {
    this.choose(this.available);
  }

  scrollToFocused() {
    this.box.querySelector('button.d[tabindex="0"]')?.scrollIntoView({block: 'nearest'});
  }

  // focused: the only day reached with Tab
  refresh(focused) {
    const buttons = [...this.box.querySelectorAll('button.d')];
    focused ??= +(buttons.find(button => button.tabIndex === 0)?.dataset.day ?? NaN);
    const target = buttons.find(button => +button.dataset.day === focused) ?? buttons[0];
    for (const button of buttons) {
      button.setAttribute('aria-pressed', this.chosen.has(+button.dataset.day));
      button.tabIndex = button === target ? 0 : -1;
    }
    this.onChange();
  }

  set(days, isChosen) {
    for (const day of days) this.chosen[isChosen ? 'add' : 'delete'](day);
  }

  /* ---------------------------------------------------------- drawing */

  monthBox(month) {                     // month: '2026-03'
    const box = el('div', 'mon'), first = fromDateInput(month + '-01'), [year, number] = month.split('-').map(Number);
    const length = new Date(Date.UTC(year, number, 0)).getUTCDate();
    const own = this.available.filter(day => day >= first && day < first + length);
    const name = el('button', 'mname', monthYear(first * DAY));
    name.type = 'button';
    name.title = t('calendar.toggleMonth');
    name.onclick = () => {
      this.set(own, !own.every(day => this.chosen.has(day)));
      this.refresh();
    };
    const weekdays = Array.from({length: 7}, (_, i) => weekdayLetter((SUNDAY + i) * DAY));
    box.append(name, ...weekdays.map(letter => el('i', '', letter)));
    for (let i = 0; i < length; i++) box.append(this.dayCell(first + i, i + 1, own.includes(first + i)));
    box.querySelector('.d').style.gridColumnStart = (first + 4) % 7 + 1;        // 1970-01-01 was a Thursday
    return box;
  }

  dayCell(day, number, isAvailable) {
    const cell = el(isAvailable ? 'button' : 'span', 'd', number);
    cell.dataset.day = day;
    if (isAvailable) {
      cell.type = 'button';
      cell.setAttribute('aria-label', longDay(day * DAY));
    } else {
      cell.title = t('calendar.noRecording');
    }
    return cell;
  }

  /* ---------------------------------------------------------- mouse */

  startDrag(event) {
    const button = event.target.closest('button.d');
    if (!button || event.button || button.matches(':disabled')) return;
    const day = +button.dataset.day;
    this.drag = {from: day, isChosen: !this.chosen.has(day), before: new Set(this.chosen), at: null};
    this.dragTo(day);
  }

  continueDrag(event) {
    if (!this.drag) return;
    if (!(event.buttons & 1)) {
      this.drag = null;
      return;
    }
    const {top, bottom} = this.box.getBoundingClientRect();
    if (event.clientY > bottom - SCROLL_EDGE) this.box.scrollTop += SCROLL_STEP;
    else if (event.clientY < top + SCROLL_EDGE) this.box.scrollTop -= SCROLL_STEP;
    const cell = document.elementFromPoint(event.clientX, event.clientY)?.closest('.d');
    if (cell && this.box.contains(cell)) this.dragTo(+cell.dataset.day);
  }

  dragTo(day) {                         // recomputed from the initial state: moving back undoes it
    const {drag} = this;
    if (day === drag.at) return;
    drag.at = day;
    this.chosen = new Set(drag.before);
    const start = Math.min(drag.from, day), end = Math.max(drag.from, day);
    this.set(this.available.filter(other => other >= start && other <= end), drag.isChosen);
    this.refresh(drag.from);
  }

  /* ---------------------------------------------------------- keyboard */

  toggleByKeyboard(event) {             // the mouse already marked on pointerdown
    const button = event.target.closest('button.d');
    if (!button || event.detail) return;
    const day = +button.dataset.day;
    this.set([day], !this.chosen.has(day));
    this.refresh(day);
  }

  moveByKeyboard(event) {
    const button = event.target.closest('button.d'), days = ARROWS[event.key];
    if (!button || !days) return;
    event.preventDefault();
    const wanted = +button.dataset.day + days;
    const day = days > 0 ? this.available.find(d => d >= wanted) : this.available.findLast(d => d <= wanted);
    if (day === undefined) return;
    const target = this.box.querySelector(`button.d[data-day="${day}"]`);
    button.tabIndex = -1;
    target.tabIndex = 0;
    target.focus();
  }
}
