// Modo escritorio (la app de Windows): lo dice el servidor. En los demás modos nada cambia.

import { getDesktop, type DesktopInfo } from './api';

/** `offline.js` lo lee: sin servidor no hay a quién preguntar. */
const FLAG = 'mdtime-escritorio';
/** Pestaña a la que volver tras recargar. */
const TAB = 'mdtime-pestana';

export const desktop = $state<{ info: DesktopInfo | null; loaded: boolean }>({ info: null, loaded: false });

export async function loadDesktop(): Promise<void> {
  try {
    desktop.info = await getDesktop();
    if (desktop.info.desktop) {
      localStorage.setItem(FLAG, '1');
    } else {
      localStorage.removeItem(FLAG);
    }
  } catch {
    // Sin respuesta se trata como los demás modos; el aviso de servidor ya lo da la app.
  }
  desktop.loaded = true;
}

export function reloadInSettings(): void {
  sessionStorage.setItem(TAB, 'ajustes');
  location.reload();
}

/** `true` una sola vez, si la recarga pidió volver a Ajustes. */
export function takeSettingsReturn(): boolean {
  const wanted = sessionStorage.getItem(TAB) === 'ajustes';
  sessionStorage.removeItem(TAB);
  return wanted;
}
