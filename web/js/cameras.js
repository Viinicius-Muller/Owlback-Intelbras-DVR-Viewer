// Camera numbers. On SD cards, 501 is the secondary (low resolution) stream of camera 1.
import {t} from './i18n.js';

const SECONDARY = 500;

export const mainCamera = channel => channel > SECONDARY && channel < SECONDARY + 100 ? channel - SECONDARY : null;

export const cameraName = channel => mainCamera(channel)
  ? t('camera.fullName', {n: channel, main: mainCamera(channel)}) : t('camera.name', {n: channel});
