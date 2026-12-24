// Volumen manual: rango, conversión y escucha previa compartida.

export const MIN_DB = -30;
export const MAX_DB = 12;

export const clampDb = (db: number): number =>
  Math.round(Math.min(Math.max(db, MIN_DB), MAX_DB) * 10) / 10;

export const dbToFactor = (db: number): number => 10 ** (db / 20);

let context: AudioContext | null = null;

const WAIT_MS = 1000; // margen para que el contexto arranque antes de avisar

export interface PreviewGain {
  factor: number;
  /** Volumen de escucha (0 a 1) elegido en los controles; no cambia lo que se exporta. */
  listen?: number;
  /** `true`: la escucha no puede subir el volumen (sin Web Audio utilizable). */
  onBlocked: (blocked: boolean) => void;
}

/**
 * Acción para `<audio>` y `<video>`: suena con la ganancia pedida. Web Audio hace
 * falta para pasar de 0 dB, pero un elemento conectado a un contexto parado se
 * queda mudo (p. ej. sin dispositivo de audio), así que solo se conecta cuando el
 * contexto corre; mientras, se baja con `volume`. El grafo vive lo mismo que el
 * elemento, porque solo admite un `createMediaElementSource`.
 */
export function previewGain(media: HTMLMediaElement, options: PreviewGain) {
  let source: MediaElementAudioSourceNode | null = null;
  let gain: GainNode | null = null;
  let { factor, onBlocked } = options;
  let listen = options.listen ?? 1;
  /** Ganancia con la que suena de verdad: la de exportación por el volumen de escucha. */
  const heard = () => factor * listen;
  let lowered = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let gone = false;

  const attach = () => {
    if (gone || source || context?.state !== 'running') {
      return;
    }
    try {
      gain = context.createGain();
      source = context.createMediaElementSource(media);
      source.connect(gain).connect(context.destination);
    } catch {
      return;
    }
    if (lowered) {
      media.volume = 1;
    }
    gain.gain.value = heard();
    onBlocked(false);
  };
  const connect = () => {
    try {
      context ??= new AudioContext();
    } catch {
      return;
    }
    if (context.state === 'running') {
      attach();
    } else {
      // Sin dispositivo de audio esta promesa puede no resolverse nunca.
      void context.resume().then(attach, () => {});
    }
  };
  const apply = () => {
    clearTimeout(timer);
    if (source && gain) {
      gain.gain.value = heard();
      connect();
      return;
    }
    if (heard() < 1 || lowered) {
      media.volume = Math.min(1, heard());
      lowered = heard() < 1;
    }
    if (factor !== 1) {
      connect(); // con 1 el audio no pasa por Web Audio
    }
    if (factor > 1 && !source) {
      timer = setTimeout(() => onBlocked(!source), WAIT_MS);
    } else {
      onBlocked(false);
    }
  };
  const wake = () => {
    if (source || factor !== 1) {
      connect();
    }
  };
  media.addEventListener('play', wake);
  apply();
  return {
    update(next: PreviewGain) {
      onBlocked = next.onBlocked;
      const nextListen = next.listen ?? 1;
      if (next.factor !== factor || nextListen !== listen) {
        factor = next.factor;
        listen = nextListen;
        apply();
      }
    },
    destroy() {
      gone = true;
      clearTimeout(timer);
      onBlocked(false);
      media.removeEventListener('play', wake);
      source?.disconnect();
      gain?.disconnect();
    },
  };
}
