/** Textos de tiempo, tamaño y estado para toda la interfaz. */

export function formatDuration(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value) || value < 0) {
    return '—';
  }
  const total = Math.round(value);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  }
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

export function formatBytes(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value) || value < 0) {
    return '—';
  }
  if (value < 1024) {
    return `${Math.round(value)} B`;
  }
  const units = ['KB', 'MB', 'GB'];
  let size = value / 1024;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(size >= 10 ? 0 : 1)} ${units[unit]}`;
}

export function formatSpeed(bytesPerSecond: number | null | undefined): string {
  return bytesPerSecond == null ? '—' : `${formatBytes(bytesPerSecond)}/s`;
}

export function formatEta(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) {
    return '—';
  }
  if (seconds < 60) {
    return `${Math.round(seconds)} s`;
  }
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return rest > 0 ? `${minutes} min ${rest} s` : `${minutes} min`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) {
    return '—';
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat('es', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

export function formatPercent(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) {
    return '';
  }
  return `${Math.round(Math.min(Math.max(value, 0), 1) * 100)} %`;
}

const JOB_STATUS: Record<string, string> = {
  queued: 'En espera',
  running: 'En curso',
  done: 'Terminado',
  failed: 'Falló',
  cancelled: 'Cancelado',
};

const ITEM_STATUS: Record<string, string> = {
  queued: 'En espera',
  running: 'En curso',
  done: 'Listo',
  skipped: 'Ya estaba',
  failed: 'Error',
  cancelled: 'Cancelado',
};

const STAGES: Record<string, string> = {
  waiting: 'Esperando por límite de YouTube',
  downloading: 'Descargando',
  processing: 'Procesando con ffmpeg',
  measuring: 'Midiendo volumen',
  encoding: 'Codificando',
};

export function jobStatusLabel(status: string, failed = 0): string {
  if (status === 'done' && failed > 0) {
    return `Terminado con ${failed} ${failed === 1 ? 'error' : 'errores'}`;
  }
  if (status === 'failed') {
    return 'Falló';
  }
  return JOB_STATUS[status] ?? status;
}

/** Clase de color del chip de un trabajo: verde, amarillo, naranja, gris, rosa, gris. */
export function jobChipClass(status: string, failed = 0): string {
  if (status === 'done') {
    return failed > 0 ? 'chip-warn' : 'chip-done';
  }
  if (status === 'failed') {
    return 'chip-failed';
  }
  if (status === 'running') {
    return 'chip-live';
  }
  return 'chip-queued'; // en espera y cancelado: gris
}

const JOB_HINT: Record<string, string> = {
  queued: 'Espera su turno para empezar',
  running: 'Se está procesando ahora',
  done: 'Todo salió bien',
  failed: 'No se pudo completar nada de este trabajo',
  cancelled: 'Lo detuviste antes de terminar',
};

const ITEM_HINT: Record<string, string> = {
  queued: 'Espera su turno',
  running: 'Se está procesando ahora',
  done: 'Listo: el archivo ya está en tu biblioteca',
  skipped: 'Ya existía, no hizo falta repetirlo',
  failed: 'No se pudo; puedes reintentarlo',
  cancelled: 'Lo detuviste antes de terminar',
};

/** Qué significa el chip de estado de un trabajo (tooltip). */
export function jobStatusHint(status: string, failed = 0): string {
  if (status === 'done' && failed > 0) {
    return 'Terminó, pero algunos elementos fallaron; reintenta los que faltan';
  }
  return JOB_HINT[status] ?? status;
}

/** Qué significa el chip de estado de un elemento (tooltip). */
export function itemStatusHint(status: string): string {
  return ITEM_HINT[status] ?? status;
}

export function itemStatusLabel(status: string): string {
  return ITEM_STATUS[status] ?? status;
}

const NAME_STATUS_HINT: Record<string, string> = {
  segura: 'Segura: el nombre sale de una regla o del canal, sin suposiciones; se puede aplicar sin revisar',
  probable: 'Probable: el nombre se dedujo del título u otros datos; conviene revisarlo antes de aplicarlo',
  revisar: 'Por revisar: el programa no está seguro de este nombre; revísalo antes de aplicarlo',
};

/** Qué significa el chip de estado de una propuesta de nombre (tooltip). */
export function nameStatusHint(status: string): string {
  return NAME_STATUS_HINT[status] ?? status;
}

export function stageLabel(stage: string | null | undefined): string {
  return stage ? (STAGES[stage] ?? stage) : '';
}

export function isActiveStatus(status: string): boolean {
  return status === 'queued' || status === 'running';
}

/** "m:ss.mmm" (o "h:mm:ss.mmm") para los campos del editor. */
export function formatTime(seconds: number): string {
  const ms = Math.round(Math.max(seconds, 0) * 1000);
  const hours = Math.floor(ms / 3_600_000);
  const minutes = Math.floor((ms % 3_600_000) / 60_000);
  const rest = ((ms % 60_000) / 1000).toFixed(3).padStart(6, '0');
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}` : `${minutes}:${rest}`;
}

/** Acepta "83.5", "1:23,5" o "1:02:03"; `null` si no es un tiempo. */
export function parseTime(text: string): number | null {
  const parts = text.trim().replace(',', '.').split(':');
  if (parts.length > 3 || !parts.every((part) => /^(\d+(\.\d*)?|\.\d+)$/.test(part))) {
    return null;
  }
  return parts.reduce((total, part) => total * 60 + Number(part), 0);
}

// Mismos límites que backend/app/safety.py.
const MAX_NAME_CHARS = 120;
const MAX_NAME_BYTES = 200;
const RESERVED = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/;
const byteLength = (text: string): number => new TextEncoder().encode(text).length;

function cleanName(value: string): string {
  return value
    .normalize('NFC')
    .replace(/[<>:"/\\|?*\p{Cc}\p{Cf}\p{Cs}]/gu, '')
    .trim()
    .replace(/[. ]+$/, '');
}

function sanitizeName(value: string): string {
  let text = cleanName(value);
  if (RESERVED.test(text.split('.')[0].trimEnd().toUpperCase())) text = `_${text}`;
  let cut = '';
  let bytes = 0;
  for (const char of Array.from(text).slice(0, MAX_NAME_CHARS)) {
    bytes += byteLength(char);
    if (bytes > MAX_NAME_BYTES) break;
    cut += char;
  }
  return cut.replace(/[. ]+$/, '') || 'sin titulo';
}

/**
 * Nombre que pone el servidor si no se escribe uno (`default_base_name` en backend/app/exports.py):
 * «artista - título»; si no cabe, se recorta el artista y se conserva el título.
 */
export function defaultBaseName(artist: string, title: string): string {
  if (!artist || !title) return sanitizeName(title);
  const full = `${artist} - ${title}`;
  const clean = cleanName(full);
  if (Array.from(clean).length <= MAX_NAME_CHARS && byteLength(clean) <= MAX_NAME_BYTES) {
    return sanitizeName(full);
  }
  const name = Array.from(cleanName(artist));
  const song = cleanName(title);
  if (!song) return sanitizeName(full);
  const tail = `… - ${song}`;
  let keep = name.slice(0, Math.max(MAX_NAME_CHARS - Array.from(tail).length - 1, 0));
  while (keep.length && byteLength(keep.join('') + tail) >= MAX_NAME_BYTES) keep.pop();
  if (keep.length < name.length) {
    // Mejor en una coma que a mitad de un nombre.
    const head = name.slice(0, keep.length + 1);
    const comma = Math.max(...[',', '、', '，'].map((mark) => head.lastIndexOf(mark)));
    if (comma > 0) keep = keep.slice(0, comma);
  }
  const kept = keep.join('').replace(/[ .,、，&-]+$/, '');
  return sanitizeName(kept ? `${kept}${tail}` : song);
}
