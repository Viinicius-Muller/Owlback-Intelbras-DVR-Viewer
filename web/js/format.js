// Dates and durations as text, in the chosen language.
// Times are seconds of the recorder's clock, always formatted in UTC (no time zone).
import {language, t, tn} from './i18n.js';

export const DAY = 86400;

// The clock always has 24 hours, like the one the recorder draws on the video.
function formatter(options) {
  let format = null, formatLanguage = '';
  return time => {
    if (formatLanguage !== language) {
      format = new Intl.DateTimeFormat(language, {timeZone: 'UTC', ...options});
      formatLanguage = language;
    }
    return format.format(time * 1000);
  };
}

const two = '2-digit', numeric = 'numeric';
export const hourMinute = formatter({hour: two, minute: two, hourCycle: 'h23'});
export const clockTime = formatter({hour: two, minute: two, second: two, hourCycle: 'h23'});
export const date = formatter({day: two, month: two, year: numeric});
export const dateTime = time => date(time) + ' ' + clockTime(time);
export const shortDay = formatter({weekday: 'short', day: two, month: two, year: numeric});
export const longDay = formatter({weekday: 'long', day: numeric, month: 'long', year: numeric});
export const monthYear = formatter({month: 'long', year: numeric});
export const weekdayLetter = formatter({weekday: 'narrow'});

// Values of <input type="datetime-local"> and <input type="date">
export const toInput = time => new Date(time * 1000).toISOString().slice(0, 19);
export const toDateInput = day => toInput(day * DAY).slice(0, 10);
export const fromInput = value => Date.parse((value.length === 16 ? value + ':00' : value) + 'Z') / 1000;
export const fromDateInput = value => fromInput(value + 'T00:00') / DAY;

export const recordings = n => tn('count.recordings', n);

export function remaining(seconds) {
  if (seconds < 90) return t('time.leftMinute');
  if (seconds < 5400) return t('time.leftMinutes', {n: Math.round(seconds / 60)});
  return t('time.leftHours', {n: Math.round(seconds / 3600)});
}
