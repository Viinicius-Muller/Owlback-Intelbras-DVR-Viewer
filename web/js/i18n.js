// Texts in the chosen language (web/lang/<language>.json), with numbers and sizes in its format.
export const LANGUAGES = {'pt-BR': 'Português (Brasil)', en: 'English'};    // each in itself
export let language = 'pt-BR';
let texts = {};

export async function loadLanguage(code) {
  language = code in LANGUAGES ? code : 'pt-BR';
  try {
    texts = await (await fetch(`/lang/${language}.json`)).json();
  } catch {
    texts = {};                         // the keys are shown instead
  }
  document.documentElement.lang = language;
  translatePage();
}

const MB = 2 ** 20, GB = 2 ** 30;
export const number = n => n.toLocaleString(language);
export const size = bytes => bytes >= GB
  ? (bytes / GB).toLocaleString(language, {maximumFractionDigits: 1}) + ' GB'
  : number(Math.ceil(bytes / MB)) + ' MB';

// Values named *_size are bytes. A value may be a message itself.
function show(name, value) {
  if (value?.code) return message(value);
  if (typeof value === 'number') return name.endsWith('_size') ? size(value) : number(value);
  return String(value ?? '');
}

// The text of a key, with each {name} replaced by values[name].
export function t(key, values = {}) {
  return (texts[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => show(name, values[name]));
}

// key.one when n is 1, key.other otherwise; {n} shows the number.
export const tn = (key, n, values = {}) => t(`${key}.${n === 1 ? 'one' : 'other'}`, {n, ...values});

// A message from the server: {code, values}.
export const message = ({code, values}) => t('error.' + code, values);

// Elements marked in index.html: data-t (text), data-t-title and data-t-label (aria-label).
export function translatePage() {
  for (const element of document.querySelectorAll('[data-t]')) element.textContent = t(element.dataset.t);
  for (const element of document.querySelectorAll('[data-t-title]')) element.title = t(element.dataset.tTitle);
  for (const element of document.querySelectorAll('[data-t-label]')) {
    element.setAttribute('aria-label', t(element.dataset.tLabel));
  }
}
