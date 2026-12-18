// The folder where files are saved, shown in both dialogs.
import {post} from './api.js';
import {$, toast} from './dom.js';

export function showDestination(path) {
  $('edest').textContent = $('ddest').textContent = path;
}

// Returns true if another folder was chosen.
export async function chooseDestination() {
  try {
    const {path} = await post('destination');
    if (path) showDestination(path);
    return Boolean(path);
  } catch (error) {
    toast(error.message);
    return false;
  }
}
