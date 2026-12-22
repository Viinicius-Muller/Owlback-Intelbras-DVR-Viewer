// The spinning circle shown on the stage while a folder or card is read, with the percentage below it.
import {$} from './dom.js';

const EASE_TIME = 450;                  // milliseconds for the percentage to reach a new value

let shown = 0, target = 0, from = 0, since = 0, frame = 0;

export function showLoader(text) {
  $('ltext').textContent = text;
  $('loader').hidden = false;
}

// fraction: from 0 to 1. The number glides there instead of jumping, as it is only known every half second.
export function setLoaderProgress(fraction) {
  if (fraction <= target) return;
  from = shown;
  target = fraction;
  since = performance.now();
  frame ||= requestAnimationFrame(glide);
}

export function hideLoader() {
  cancelAnimationFrame(frame);
  shown = target = from = frame = 0;
  $('lpercent').textContent = '';
  $('loader').hidden = true;
}

function glide(now) {
  const step = Math.min(1, (now - since) / EASE_TIME);
  shown = from + (target - from) * easeOut(step);
  $('lpercent').textContent = Math.floor(100 * shown) + '%';
  frame = step < 1 ? requestAnimationFrame(glide) : 0;
}

const easeOut = step => 1 - (1 - step) ** 3;
