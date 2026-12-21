// Small helpers to build the page.
import {cameraName} from './cameras.js';

export const $ = id => document.getElementById(id);

export function el(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text != null) element.textContent = text;
  return element;
}

const TOAST_TIME = 5000;
let toastTimer;
export function toast(message) {
  $('toast').textContent = message;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('toast').hidden = true, TOAST_TIME);
}

// One labelled checkbox for each camera. `checked` receives the channel.
export function showCameraChecks(box, channels, checked, onchange = null) {
  box.replaceChildren(...channels.map(channel => {
    const label = el('label', 'chk'), input = el('input');
    input.type = 'checkbox';
    input.value = channel;
    input.checked = checked(channel);
    input.onchange = onchange;
    label.append(input, cameraName(channel));
    return label;
  }));
}

// Until the work really starts, the bar moves back and forth.
export function showBar(bar, progress) {
  if (progress > 0) bar.value = progress;
  else bar.removeAttribute('value');
}

export const checkedCameras = box => [...box.querySelectorAll(':checked')].map(input => +input.value);
