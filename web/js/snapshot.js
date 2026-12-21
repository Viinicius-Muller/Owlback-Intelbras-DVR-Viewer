// Saving the picture the cameras show as PNG, at the size of the video and not of the screen.
import {postData} from './api.js';
import {toast} from './dom.js';
import {t} from './i18n.js';
import {currentSlot, state} from './state.js';

function picture(video) {
  const canvas = document.createElement('canvas');
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext('2d').drawImage(video, 0, 0);
  return new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
}

// The enlarged camera, or every camera on the screen that shows a picture now.
const camerasShowingPictures = () =>
  state.tiles.filter(tile => tile.active && tile.status() === 'ok' && tile.video.videoWidth);

export async function takeSnapshot() {
  if (!currentSlot()) return toast(t('player.openFirst'));
  const tiles = camerasShowingPictures(), time = Math.floor(state.clock);
  if (!tiles.length) return toast(t('snapshot.noPicture'));
  try {
    const paths = [];
    for (const tile of tiles) {
      const body = await picture(tile.video);
      paths.push((await postData('snapshot', {channel: tile.channel, time}, body)).path);
    }
    const folder = paths[0].replace(/[\\/][^\\/]*$/, '');
    toast(paths.length === 1 ? t('snapshot.saved', {path: paths[0]})
      : t('snapshot.savedMany', {n: paths.length, folder}));
  } catch (error) {
    toast(t('snapshot.failed', {error: error.message}));
  }
}
