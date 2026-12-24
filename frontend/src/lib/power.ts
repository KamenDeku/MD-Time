// Encender y apagar MD-Time desde la app (solo Windows). La app no apaga nada por sí misma:
// abre un enlace de Windows (mdtime-encender: / mdtime-apagar:) sin parámetros, que el
// instalador registró para lanzar los scripts de la carpeta MD-Time.

export const POWER_ON_LINK = 'mdtime-encender:';
export const POWER_OFF_LINK = 'mdtime-apagar:';

/** Los botones solo existen en Windows. */
export function isWindows(): boolean {
  return typeof navigator !== 'undefined' && /Windows/i.test(navigator.userAgent);
}

/** Abre un enlace de Windows sin salir de la página (un clic en un enlace oculto). */
export function openLink(href: string): void {
  const link = document.createElement('a');
  link.href = href;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
}

/** `true` si el servidor de MD-Time responde ahora. */
export async function isUp(timeoutMs = 3000): Promise<boolean> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch('/api/health', { cache: 'no-store', signal: controller.signal });
    return response.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}
