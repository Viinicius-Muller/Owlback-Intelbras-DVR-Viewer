// The user's preferences, kept by the server in config.json, and the settings dialog.
import {get, post} from './api.js';
import {chooseDestination} from './destination.js';
import {$, el, toast} from './dom.js';
import {LANGUAGES} from './i18n.js';

export const settings = {
  dest: '', keep_awake: true, keep_awake_playing: false, date_folders: false, close_to_tray: false,
  language: 'pt-BR', side_width: 300, side_collapsed: false, volume: 1,
};

export async function loadSettings() {
  try {
    Object.assign(settings, await get('settings'));
  } catch {
    // the defaults above
  }
}

export async function saveSettings(changes) {
  Object.assign(settings, changes);
  try {
    Object.assign(settings, await post('settings', changes));
  } catch (error) {
    toast(error.message);
  }
}

/* ------------------------------------------------------------ keeping the PC awake while playing */

const PLAYING_REPEAT = 20000;           // milliseconds; the server forgets after 45 s
let playingTimer = 0;

export function reportPlaying(playing) {
  clearInterval(playingTimer);
  const tell = () => post('playing', {playing}).catch(() => {});
  tell();
  if (playing) playingTimer = setInterval(tell, PLAYING_REPEAT);
}

/* ------------------------------------------------------------ dialog */

const CHECKBOXES = {
  cdates: 'date_folders', cawake: 'keep_awake', cplaying: 'keep_awake_playing', ctray: 'close_to_tray',
};

function showChoices() {
  for (const [id, name] of Object.entries(CHECKBOXES)) $(id).checked = settings[name];
  $('clang').value = settings.language;
  $('cplaying').disabled = !settings.keep_awake;
}

// onLanguage: called with the language chosen.
export function startSettings(onLanguage) {
  $('clang').replaceChildren(...Object.entries(LANGUAGES).map(([code, name]) => {
    const option = el('option', '', name);
    option.value = code;
    return option;
  }));
  $('clang').onchange = async event => {
    await saveSettings({language: event.target.value});
    onLanguage(settings.language);
  };
  $('gear').onclick = () => {
    showChoices();
    $('dconf').showModal();
  };
  for (const [id, name] of Object.entries(CHECKBOXES)) {
    $(id).onchange = async event => {
      await saveSettings({[name]: event.target.checked});
      showChoices();
    };
  }
  $('cchoose').onclick = chooseDestination;
}
