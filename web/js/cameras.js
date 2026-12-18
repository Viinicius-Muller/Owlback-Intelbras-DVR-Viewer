// Camera numbers. On SD cards, 501 is the secondary (low resolution) stream of camera 1.
const SECONDARY = 500;

export const mainCamera = channel => channel > SECONDARY && channel < SECONDARY + 100 ? channel - SECONDARY : null;

export const cameraName = channel =>
  `Câmera ${channel}` + (mainCamera(channel) ? ` (secundária da ${mainCamera(channel)})` : '');
