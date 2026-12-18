// Dates, numbers and sizes as text.
// Times are seconds of the recorder's clock, always formatted in UTC (no time zone).
const LOCALE = 'pt-BR';
export const DAY = 86400;

function formatter(options) {
  const format = new Intl.DateTimeFormat(LOCALE, {timeZone: 'UTC', ...options});
  return time => format.format(time * 1000);
}

const two = '2-digit', numeric = 'numeric';
export const hourMinute = formatter({hour: two, minute: two});
export const clockTime = formatter({hour: two, minute: two, second: two});
export const date = formatter({day: two, month: two, year: numeric});
export const dateTime = time => date(time) + ' ' + clockTime(time);
export const shortDay = formatter({weekday: 'short', day: two, month: two, year: numeric});
export const longDay = formatter({weekday: 'long', day: numeric, month: 'long', year: numeric});
export const monthYear = formatter({month: 'long', year: numeric});

// Values of <input type="datetime-local"> and <input type="date">
export const toInput = time => new Date(time * 1000).toISOString().slice(0, 19);
export const toDateInput = day => toInput(day * DAY).slice(0, 10);
export const fromInput = value => Date.parse((value.length === 16 ? value + ':00' : value) + 'Z') / 1000;
export const fromDateInput = value => fromInput(value + 'T00:00') / DAY;

export const number = n => n.toLocaleString(LOCALE);
export const plural = (n, one, many) => `${number(n)} ${n === 1 ? one : many}`;
export const recordings = n => plural(n, 'gravação', 'gravações');

const MB = 2 ** 20, GB = 2 ** 30;
export const size = bytes => bytes >= GB
  ? (bytes / GB).toLocaleString(LOCALE, {maximumFractionDigits: 1}) + ' GB'
  : number(Math.ceil(bytes / MB)) + ' MB';

export function remaining(seconds) {
  if (seconds < 90) return 'Falta cerca de 1 minuto';
  if (seconds < 5400) return `Faltam cerca de ${Math.round(seconds / 60)} minutos`;
  return `Faltam cerca de ${Math.round(seconds / 3600)} horas`;
}
