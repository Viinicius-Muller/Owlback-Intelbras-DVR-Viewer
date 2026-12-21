// The folder where files are saved, shown in both dialogs.
import {post} from './api.js';
import {$, toast} from './dom.js';
import {t} from './i18n.js';
import {settings} from './settings.js';

export function showDestination(path) {
  settings.dest = path;
  $('edest').textContent = $('ddest').textContent = $('cdest').textContent = path;
}

// Returns true if another folder was chosen.
export async function chooseDestination() {
  try {
    const {path} = await post('destination', {title: t('folder.pickDestination')});
    if (path) showDestination(path);
    return Boolean(path);
  } catch (error) {
    toast(error.message);
    return false;
  }
}
