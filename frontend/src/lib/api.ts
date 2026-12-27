/** Cliente de la API local (§4 del contrato). Solo JSON; nunca rutas. */

export type TrackKind = 'audio' | 'video';

export interface Health {
  status: string;
  yt_dlp: string | null;
  ffmpeg: string | null;
  node: string | null;
  js_runtime: string | null;
  ejs: string | null;
}

export type CookiesStatus = 'unset' | 'active' | 'invalid' | 'expired' | 'rejected';

export interface Integrations {
  cookies: {
    status: CookiesStatus;
    message: string;
    /** Fecha (AAAA-MM-DD) del vencimiento más próximo; nunca la ruta del archivo. */
    expires: string | null;
    mode: 'fallback' | 'always';
    /** De dónde salen las cookies en uso: `app` (subidas aquí), `env` (configuradas en el equipo) o `none`. */
    source: 'none' | 'app' | 'env';
    /** Si este equipo puede guardar cookies subidas desde la app. */
    can_save: boolean;
  };
}

export interface CookiesSaved {
  cookies: Integrations['cookies'];
  /** Cuántas cookies de otros sitios se descartaron. */
  ignored: number;
}

export const COOKIES_MAX_BYTES = 1024 * 1024;

export interface Existing {
  video: string | null;
  audio: string | null;
}

export interface Channel {
  channel: string | null;
  channel_url: string | null;
  channel_avatar: string | null;
}

export interface VideoPreview {
  kind: 'video';
  url: string;
  title: string;
  uploader: string | null;
  channel_url: string | null;
  channel_avatar: string | null;
  duration: number | null;
  thumbnail: string | null;
  existing: Existing;
}

export interface PlaylistEntry {
  index: number;
  url: string | null;
  title: string;
  duration: number | null;
  thumbnail: string | null;
  available: boolean;
  channel: string | null;
  channel_url: string | null;
  existing: Existing;
}

export interface PlaylistPreview {
  kind: 'playlist';
  title: string;
  uploader: string | null;
  channel_url: string | null;
  channel_avatar: string | null;
  /** Elementos de este bloque (en la pantalla, los cargados hasta ahora). */
  count: number;
  /** Índice real del primer elemento del bloque (desde 1). */
  start?: number;
  /** Total de la lista si el sitio lo dice; null si no se sabe. */
  total?: number | null;
  /** Quedan más por cargar (con un nuevo ``start``). */
  has_more?: boolean;
  /** La lista sigue pasado el tope de ``max_items``: no se puede cargar más. */
  limit_reached?: boolean;
  max_items?: number;
  truncated: boolean;
  entries: PlaylistEntry[];
}

export type AnalyzeResult = VideoPreview | PlaylistPreview;

export interface DownloadItem {
  url: string;
  title?: string | null;
  /** Nombre elegido en «Poner nombres»: el servidor lo sanea y lo usa como título. */
  name?: string | null;
}

export interface DownloadRequest {
  mode: TrackKind;
  items: DownloadItem[];
  /** Repetirla devuelve el mismo trabajo en vez de crear otro. */
  request_id?: string;
}

export type JobType = 'download' | 'export';
export type JobStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled';

export interface JobSummary {
  id: string;
  type: JobType;
  status: JobStatus;
  created_at: string;
  finished_at: string | null;
  total: number;
  done: number;
  failed: number;
  /** Id del trabajo raíz si este es un reintento (la lista solo trae raíces). */
  retry_of?: string | null;
  /** Reintentos de este trabajo; los números del raíz ya los combinan. */
  retries?: JobSummary[];
}

export type ErrorKind =
  | 'bot_check'
  | 'login_required'
  | 'unavailable'
  | 'forbidden'
  | 'music_folder'
  | 'other';

export interface JobItem extends Channel {
  id: number;
  position: number;
  label: string;
  status: string;
  progress: number;
  track_id: string | null;
  format: string | null;
  output_name: string | null;
  error: string | null;
  error_kind: ErrorKind;
  error_detail: string | null;
  /** El error ya se vio y no sale en el bloque «Con errores». */
  dismissed: boolean;
}

export interface JobDetail extends JobSummary {
  items: JobItem[];
}

export interface JobCreated {
  job_id: string;
  status: string;
}

export type LocationKind = 'track' | 'local' | 'export' | 'rename';

export interface Track extends Channel {
  id: string;
  title: string;
  artist: string | null;
  album: string | null;
  kind: TrackKind;
  duration: number;
  container: string;
  height: number | null;
  has_cover: boolean;
  created_at: string;
  /** Géneros principales (máx. 3 automáticos, 5 si los puso el usuario). */
  genres: string[];
  tags: string[];
  /** `auto`: salen de los datos de YouTube; `user`: puestos a mano, nunca se sobrescriben. */
  genre_source: GenreSource;
}

export type GenreSource = 'auto' | 'user' | null;

export interface TrackDetail extends Track {
  vcodec: string | null;
  acodec: string | null;
  source_url: string | null;
  has_user_cover: boolean;
}

export interface Peaks {
  duration: number;
  peaks: number[];
  /** Pico real del audio en dBFS; null en silencio. */
  peak_db: number | null;
}

export interface TrackPatch {
  title?: string;
  artist?: string;
  album?: string;
}

/** Lo que acepta `PATCH /tracks/{id}`: `genres: null` vuelve a los géneros automáticos. */
export interface TrackEdit extends TrackPatch {
  genres?: string[] | null;
}

export interface GenresFillResult {
  total: number;
  updated: number;
  without_genre: number;
}

export type RecommendScope = 'track' | 'job' | 'library';
export type RecommendStatus = 'idle' | 'running' | 'done' | 'cancelled' | 'limited' | 'failed';

export interface RecommendItem {
  kind: 'track';
  title: string;
  artist: string;
  reason: string;
  seed: { title: string; artist: string };
  score: number;
  youtube_url: string;
  duration: number | null;
}

export interface RecommendState {
  operation_id: string | null;
  scope: RecommendScope | null;
  id: string | null;
  status: RecommendStatus;
  done: number;
  total: number;
  progress: number;
  message: string | null;
  created_at: string | null;
  items: RecommendItem[];
}

export interface Settings {
  data_dir: string;
  default_mode: TrackKind;
  target_lufs: number;
  true_peak: number;
}

export const AUDIO_FORMATS = ['mp3', 'm4a', 'opus', 'ogg', 'flac', 'wav'] as const;
export const VIDEO_FORMATS = ['mp4', 'mkv', 'webm'] as const;
export type ExportFormat = (typeof AUDIO_FORMATS)[number] | (typeof VIDEO_FORMATS)[number];

export interface ExportTrackSpec {
  track_id: string;
  trim?: { start: number; end: number };
  metadata?: TrackPatch;
  file_name?: string;
}

export interface ExportRequest {
  tracks: ExportTrackSpec[];
  formats: ExportFormat[];
  loudness?: {
    enabled: boolean;
    mode?: 'auto' | 'manual';
    target_lufs?: number;
    gain_db?: number;
    true_peak?: number;
  };
  cover?: boolean;
}

export interface LocalFile {
  id: string;
  name: string;
  folder: string;
  ext: string;
  size: number;
}

/** Una fila de «Archivos»: música propia o descarga de la Biblioteca. */
export type FileSource = 'local' | 'download';

export interface FileEntry extends LocalFile {
  source: FileSource;
  kind: TrackKind;
  /** Copia hecha por MD-Time (exportación de una descarga o copia de igualar el volumen). */
  copy?: boolean;
  /** Solo en descargas: ya tiene una exportación en la carpeta de música. */
  exported?: boolean;
  /** Solo en descargas. */
  channel?: string | null;
}

export interface FilesListing {
  folder: string;
  exists: boolean;
  truncated: boolean;
  files: FileEntry[];
}

export interface LocalListing {
  folder: string;
  exists: boolean;
  truncated: boolean;
  files: LocalFile[];
}

export interface FlacFile {
  id: string;
  name: string;
  folder: string;
  ext: string;
  size: number;
}

export interface FlacListing {
  folder: string;
  exists: boolean;
  truncated: boolean;
  free: number;
  counts: { wav: number; mp3: number; m4a: number; flac: number };
  files: FlacFile[];
}

export interface FlacTags {
  title: string | null;
  artist: string | null;
  album: string | null;
  album_artist: string | null;
  comment: string | null;
  has_cover: boolean;
  duration: number | null;
}

export interface FlacSearchState {
  operation_id: string | null;
  status: IdentifyState['status'];
  done: number;
  total: number;
  found: number;
  progress: number;
  message: string | null;
}

export interface FlacCandidate {
  video_id: string;
  title: string;
  channel: string;
  url: string;
  thumbnail: string | null;
}

export interface FlacCandidates {
  files: Array<{
    id: string;
    searched: boolean;
    origin: string | null;
    candidates: FlacCandidate[];
  }>;
}

export interface FlacJobFile {
  id: string;
  title?: string;
  artist?: string;
  album?: string;
  album_artist?: string;
  comment?: string;
  video_id?: string;
  cover_id?: string;
}

export interface LocalExportRequest {
  files: string[];
  format: 'keep' | ExportFormat;
  mode: 'auto' | 'manual';
  target_lufs?: number;
  gain_db?: number;
}

export type NameStatus = 'segura' | 'probable' | 'revisar';

interface Proposal {
  proposed: string;
  origin: string | null;
  status: NameStatus;
  changes: boolean;
  reason: string;
}

export interface TrackProposal extends Proposal, Channel {
  track_id: string;
  title: string;
}

/** `name` y `proposed` van sin extensión. */
export interface NameFile extends Proposal {
  id: string;
  folder: string;
  name: string;
  ext: string;
  conflict: boolean;
  /** Resultado de YouTube del que sale la sugerencia. */
  link: string | null;
  searched: boolean;
}

export interface IdentifyState {
  operation_id: string | null;
  status: 'idle' | 'running' | 'done' | 'cancelled' | 'limited' | 'failed';
  done: number;
  total: number;
  found: number;
  progress: number;
  message: string | null;
}

export interface AiNameResult {
  id: string;
  ai_name: string | null;
  ai_error: string | null;
  detail?: string | null;
  provider: string;
}

export interface AiNamesState {
  operation_id: string | null;
  status: 'idle' | 'running' | 'done' | 'cancelled' | 'failed';
  done: number;
  total: number;
  ok: number;
  progress: number;
  provider: string | null;
  message: string | null;
  results: AiNameResult[];
}

export type AiNamesRequest = { tracks: string[] } | { files: string[] };

export interface UndoInfo {
  batch: string;
  count: number;
  created_at: string;
}

export interface NameAnalysis {
  folder: string;
  exists: boolean;
  truncated: boolean;
  warning: string | null;
  undo: UndoInfo | null;
  files: NameFile[];
}

export interface RenameResult {
  id: string;
  status: 'renamed' | 'skipped';
  name: string | null;
  new_id: string | null;
  reason: string | null;
}

export interface RenameOutcome {
  batch: string | null;
  results: RenameResult[];
}

export interface RuleEntry {
  nombre: string;
  alias: string[];
}

export const RULE_GROUPS = ['riders', 'sentai', 'hololive', 'origenes'] as const;
export type RuleGroup = (typeof RULE_GROUPS)[number];

export interface Rules extends Record<RuleGroup, RuleEntry[]> {
  version: number;
  limpiar_titulo: boolean;
  quitar_repetidos: boolean;
  canales: Record<string, string>;
  formato: string;
  ignoradas: string[];
}

export const DEFAULT_FORMAT = '{titulo} - {origen}';
export const FORMAT_VARIABLES = ['titulo', 'origen', 'canal', 'artista', 'playlist', 'n'] as const;

export interface FormatPreview {
  error: string | null;
  warning?: string;
  examples: { label: string; name: string }[];
}

export interface RulesInfo {
  rules: Rules;
  warning: string | null;
  entries: Record<RuleGroup, RuleListing[]>;
}

export interface RuleListing {
  nombre: string;
  /** Alias de fábrica. */
  alias: string[];
  fabrica: boolean;
  /** Posiciones en `rules[grupo]` de lo que puso el usuario. */
  propias: number[];
}

export interface RuleSuggestion {
  nombre: string;
  alias: string[];
  grupo: RuleGroup;
  /** Regla que ya existe y a la que le faltan estos alias. */
  regla: string | null;
  /** Varios nombres que suelen salir juntos: falta escribir de qué origen son. */
  posible_origen: boolean;
  archivos: number;
  ejemplos: string[];
}

export interface Favorito {
  nombre: string;
  url: string;
}

export interface FavoritosInfo {
  favoritos: Favorito[];
  warning: string | null;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    let code = 'http_error';
    let message = `El servidor respondió con HTTP ${response.status}.`;
    try {
      const body = (await response.json()) as { error?: { code?: string; message?: string } };
      if (body.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
      }
    } catch {
      // respuesta sin JSON: se conserva el mensaje genérico
    }
    throw new ApiError(response.status, code, message);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

function jsonBody(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  };
}

/** Mensaje legible para cualquier error de la API o de la red. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  if (error instanceof TypeError) {
    return 'No se pudo conectar con el servidor. Comprueba que siga abierto.';
  }
  if (error instanceof Error) {
    return error.message;
  }
  return String(error);
}

export function getHealth(): Promise<Health> {
  return request<Health>('/api/health');
}

/** Sube el archivo como cuerpo binario: sin su nombre y con un tipo fijo. */
export function saveCookies(file: Blob): Promise<CookiesSaved> {
  return request<CookiesSaved>('/api/cookies', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: file,
  });
}

export function deleteCookies(): Promise<{ cookies: Integrations['cookies'] }> {
  return request('/api/cookies', { method: 'DELETE' });
}

export type FolderKey = 'data' | 'music';

export interface FolderCheck {
  key: FolderKey;
  /** Ruta del equipo como texto (nunca se abre). `null` si no se conoce. */
  path: string | null;
  exists: boolean;
  readable: boolean;
  writable: boolean;
  /** Canciones de la biblioteca (datos) o archivos de audio y video (música); `null` si no se pudo contar. */
  count: number | null;
  /** El recorrido llegó a su tope: hay más de las contadas. */
  truncated: boolean;
}

export interface FoldersChecked {
  /** MD-Time corre en Docker: las carpetas se eligen al instalar. */
  docker: boolean;
  folders: FolderCheck[];
}

/** La petición no lleva rutas: el servidor mira solo sus dos carpetas. */
export function checkFolders(): Promise<FoldersChecked> {
  return request<FoldersChecked>('/api/folders/check', jsonBody('POST', {}));
}

export interface DesktopInfo {
  /** `true` solo en la app de Windows (.exe). */
  desktop: boolean;
  version: string;
  notice?: 'carpetas_revertidas' | null;
  /** Solo en escritorio: distinto en cada arranque del servidor. */
  instance?: string;
}

export interface UpdateCheck {
  newer: boolean;
  message: string;
  /** Página de la versión nueva o, si no se pudo comprobar, la lista de versiones en GitHub. */
  url?: string;
}

export interface FolderProposal {
  cancelled?: false;
  /** Sirve una vez y caduca; la API nunca recibe rutas. */
  proposal: string;
  path: string;
  ok: boolean;
  message: string;
  warnings: string[];
  library: boolean;
  count: number | null;
}

export function getDesktop(signal?: AbortSignal): Promise<DesktopInfo> {
  return request<DesktopInfo>('/api/desktop', { signal });
}

/** El servidor pregunta a GitHub; no descarga nada. */
export function checkUpdate(): Promise<UpdateCheck> {
  return request<UpdateCheck>('/api/desktop/update', jsonBody('POST', {}));
}

/** Abre el selector de carpetas del sistema; no responde hasta que se cierra. */
export function pickFolder(key: FolderKey, signal: AbortSignal): Promise<{ cancelled: true } | FolderProposal> {
  return request('/api/desktop/folders/pick', { ...jsonBody('POST', { key }), signal });
}

export function applyFolder(proposal: string): Promise<unknown> {
  return request('/api/desktop/folders/apply', jsonBody('POST', { proposal }));
}

export function quitApp(): Promise<unknown> {
  return request('/api/desktop/quit', jsonBody('POST', {}));
}

export function getIntegrations(): Promise<Integrations> {
  return request<Integrations>('/api/integrations');
}

export interface AiProvider {
  id: string;
  label: string;
  /** `null`: todavía no se comprobó (el GET no lanza ningún proceso). */
  installed: boolean | null;
  version: string;
  reason: string;
}

export type AiRunner = 'auto' | 'native' | 'wsl';

export interface AiSettings {
  enabled: boolean;
  provider: string;
  model: string;
  style_examples: boolean;
  /** Aviso si `ia.json` no se pudo leer; la IA queda apagada. */
  warning: string | null;
  providers: AiProvider[];
  windows: boolean;
  runner?: AiRunner;
  wsl_distro?: string;
  wsl_distros?: string[];
}

export interface AiUpdate {
  enabled?: boolean;
  provider?: string;
  model?: string;
  style_examples?: boolean;
  runner?: AiRunner;
  wsl_distro?: string;
}

export function getAi(): Promise<AiSettings> {
  return request<AiSettings>('/api/ai');
}

export function putAi(change: AiUpdate): Promise<AiSettings> {
  return request<AiSettings>('/api/ai', jsonBody('PUT', change));
}

/** Vuelve a comprobar los CLIs (y, en Windows, las distros de WSL). */
export function checkAi(): Promise<AiSettings> {
  return request<AiSettings>('/api/ai/check', jsonBody('POST', {}));
}

export function getSettings(): Promise<Settings> {
  return request<Settings>('/api/settings');
}

export function analyze(
  url: string,
  playlist: boolean,
  start?: number,
  signal?: AbortSignal,
): Promise<AnalyzeResult> {
  const body = start === undefined ? { url, playlist } : { url, playlist, start };
  return request<AnalyzeResult>('/api/analyze', { ...jsonBody('POST', body), signal });
}

export function createDownload(body: DownloadRequest): Promise<JobCreated> {
  return request<JobCreated>('/api/downloads', jsonBody('POST', body));
}

export function createExport(body: ExportRequest): Promise<JobCreated> {
  return request<JobCreated>('/api/exports', jsonBody('POST', body));
}

export function listLocal(): Promise<LocalListing> {
  return request<LocalListing>('/api/local');
}

/** Música propia y descargas juntas; una descarga ya exportada sale solo exportada. */
export function listFiles(): Promise<FilesListing> {
  return request<FilesListing>('/api/files');
}

/** Volumen de una descarga de la Biblioteca (`null` si es silencio). */
export function measureTrack(trackId: string): Promise<{ lufs: number | null }> {
  return request<{ lufs: number | null }>(
    `/api/tracks/${encodeURIComponent(trackId)}/loudness`,
    jsonBody('POST', {}),
  );
}

export function listFlac(q = '', ext: string[] = []): Promise<FlacListing> {
  const params = new URLSearchParams();
  if (q.trim()) params.set('q', q.trim());
  for (const value of ext) params.append('ext', value);
  const query = params.toString();
  return request<FlacListing>(`/api/flac/files${query ? `?${query}` : ''}`);
}

export function getFlacTags(id: string): Promise<FlacTags> {
  return request<FlacTags>(`/api/flac/files/${encodeURIComponent(id)}`);
}

export function searchFlac(ids: string[]): Promise<FlacSearchState> {
  return request<FlacSearchState>('/api/flac/search', jsonBody('POST', { ids }));
}

export function getFlacSearch(): Promise<FlacSearchState> {
  return request<FlacSearchState>('/api/flac/search');
}

export function cancelFlacSearch(): Promise<FlacSearchState> {
  return request<FlacSearchState>('/api/flac/search/cancel', jsonBody('POST', {}));
}

export function getFlacCandidates(ids: string[]): Promise<FlacCandidates> {
  return request<FlacCandidates>('/api/flac/candidates', jsonBody('POST', { ids }));
}

export function uploadFlacCover(file: File): Promise<{ cover_id: string }> {
  return request<{ cover_id: string }>('/api/flac/cover', {
    method: 'PUT',
    headers: { 'Content-Type': file.type || 'image/jpeg' },
    body: file,
  });
}

export function createFlacJob(files: FlacJobFile[]): Promise<JobCreated> {
  return request<JobCreated>('/api/flac/jobs', jsonBody('POST', { files }));
}

/** `lufs` es `null` si el archivo está en silencio. */
export function measureLocal(fileId: string): Promise<{ lufs: number | null }> {
  return request<{ lufs: number | null }>(
    `/api/local/${encodeURIComponent(fileId)}/loudness`,
    jsonBody('POST', {}),
  );
}

export function getLocalPeaks(fileId: string): Promise<Peaks> {
  return request<Peaks>(`/api/local/${encodeURIComponent(fileId)}/peaks`);
}

export function createLocalExport(body: LocalExportRequest): Promise<JobCreated> {
  return request<JobCreated>('/api/local/exports', jsonBody('POST', body));
}

export function showInFolder(kind: LocationKind, id: string): Promise<{ opened: boolean; path: string }> {
  return request<{ opened: boolean; path: string }>(
    '/api/locations/open',
    jsonBody('POST', { kind, id }),
  );
}

export function listJobs(limit = 20): Promise<JobSummary[]> {
  return request<JobSummary[]>(`/api/jobs?limit=${limit}`);
}

export function getJob(jobId: string): Promise<JobDetail> {
  return request<JobDetail>(`/api/jobs/${encodeURIComponent(jobId)}`);
}

export function cancelJob(jobId: string): Promise<{ status: string }> {
  return request<{ status: string }>(
    `/api/jobs/${encodeURIComponent(jobId)}/cancel`,
    jsonBody('POST', {}),
  );
}

/** Copia al servidor los elementos con error; sin `itemIds`, todos los fallidos. */
export function retryJob(jobId: string, itemIds?: number[]): Promise<JobCreated> {
  return request<JobCreated>(
    `/api/jobs/${encodeURIComponent(jobId)}/retry`,
    jsonBody('POST', itemIds ? { item_ids: itemIds } : {}),
  );
}

/** Quita un trabajo terminado (y sus reintentos) de la lista; no borra canciones ni archivos. */
export function hideJob(jobId: string): Promise<{ hidden: number }> {
  return request<{ hidden: number }>(
    `/api/jobs/${encodeURIComponent(jobId)}/hide`,
    jsonBody('POST', {}),
  );
}

/** Quita los terminados; con `after`/`before` (ISO UTC) solo los de ese tramo. */
export function hideFinishedJobs(range: { after?: string; before?: string } = {}): Promise<{ hidden: number }> {
  return request<{ hidden: number }>('/api/jobs/hide-finished', jsonBody('POST', range));
}

/** Marca errores como vistos: dejan de salir en el bloque «Con errores». */
export function dismissJob(jobId: string, itemIds: number[]): Promise<{ dismissed: number }> {
  return request<{ dismissed: number }>(
    `/api/jobs/${encodeURIComponent(jobId)}/dismiss`,
    jsonBody('POST', { item_ids: itemIds }),
  );
}

/** Límite del servidor de elementos por trabajo (`safety.MAX_JOB_ITEMS`). */
export const MAX_JOB_ITEMS = 500;

export function listTracks(q?: string, kind?: TrackKind): Promise<Track[]> {
  const params = new URLSearchParams();
  if (q) {
    params.set('q', q);
  }
  if (kind) {
    params.set('kind', kind);
  }
  const query = params.toString();
  return request<Track[]>(`/api/tracks${query ? `?${query}` : ''}`).then((tracks) =>
    tracks.map(withGenres),
  );
}

/** Un servidor o una respuesta vieja sin géneros no debe romper la lista. */
function withGenres<T extends Track>(track: T): T {
  return Array.isArray(track.genres)
    ? track
    : { ...track, genres: [], tags: track.tags ?? [], genre_source: track.genre_source ?? null };
}

export function getTrack(trackId: string): Promise<TrackDetail> {
  return request<TrackDetail>(`/api/tracks/${encodeURIComponent(trackId)}`).then(withGenres);
}

export function getPeaks(trackId: string): Promise<Peaks> {
  return request<Peaks>(`/api/tracks/${encodeURIComponent(trackId)}/peaks`);
}

/** La imagen va tal cual (sin multipart); el servidor la valida y la convierte. */
export function putCover(trackId: string, file: File): Promise<TrackDetail> {
  return request<TrackDetail>(`/api/tracks/${encodeURIComponent(trackId)}/cover`, {
    method: 'PUT',
    headers: { 'Content-Type': file.type || 'image/jpeg' },
    body: file,
  });
}

export function deleteCover(trackId: string): Promise<TrackDetail> {
  return request<TrackDetail>(`/api/tracks/${encodeURIComponent(trackId)}/cover`, {
    method: 'DELETE',
  });
}

export function channelAvatar(url: string): Promise<{ avatar: string | null }> {
  return request<{ avatar: string | null }>('/api/channels/avatar', jsonBody('POST', { url }));
}

export function patchTrack(trackId: string, body: TrackEdit): Promise<TrackDetail> {
  return request<TrackDetail>(
    `/api/tracks/${encodeURIComponent(trackId)}`,
    jsonBody('PATCH', body),
  );
}

export function fillGenres(trackIds: string[] | null, force: boolean): Promise<GenresFillResult> {
  return request<GenresFillResult>(
    '/api/genres/fill',
    jsonBody('POST', { track_ids: trackIds, force }),
  );
}

/** Solo muestra música parecida: nunca descarga ni encola nada. */
export function startRecommendations(
  scope: RecommendScope,
  id: string | null,
  refresh: boolean,
): Promise<RecommendState> {
  return request<RecommendState>('/api/recommendations', jsonBody('POST', { scope, id, refresh }));
}

export function getRecommendations(scope?: RecommendScope, id?: string | null): Promise<RecommendState> {
  const params = new URLSearchParams();
  if (scope) {
    params.set('scope', scope);
    if (id) {
      params.set('id', id);
    }
  }
  const query = params.toString();
  return request<RecommendState>(`/api/recommendations${query ? `?${query}` : ''}`);
}

export function cancelRecommendations(): Promise<RecommendState> {
  return request<RecommendState>('/api/recommendations/cancel', jsonBody('POST', {}));
}

export function deleteTrack(trackId: string): Promise<void> {
  return request<void>(`/api/tracks/${encodeURIComponent(trackId)}`, { method: 'DELETE' });
}

export function getRules(): Promise<RulesInfo> {
  return request<RulesInfo>('/api/rules');
}

export function getFavoritos(): Promise<FavoritosInfo> {
  return request<FavoritosInfo>('/api/favoritos');
}

export function addFavorito(nombre: string, url: string): Promise<FavoritosInfo> {
  return request<FavoritosInfo>('/api/favoritos', jsonBody('POST', { nombre, url }));
}

export function deleteFavorito(index: number): Promise<FavoritosInfo> {
  return request<FavoritosInfo>(`/api/favoritos/${index}`, { method: 'DELETE' });
}

export function previewFormat(formato: string): Promise<FormatPreview> {
  return request<FormatPreview>('/api/rules/preview', jsonBody('POST', { formato }));
}

export function putRules(rules: Rules): Promise<RulesInfo> {
  return request<RulesInfo>('/api/rules', jsonBody('PUT', rules));
}

export function getRuleSuggestions(): Promise<{ suggestions: RuleSuggestion[] }> {
  return request('/api/rules/suggestions');
}

export function ignoreSuggestion(nombre: string, alias: string[] = []): Promise<RulesInfo> {
  return request<RulesInfo>('/api/rules/suggestions/ignore', jsonBody('POST', { nombre, alias }));
}

export function addRule(group: RuleGroup, nombre: string, alias: string[]): Promise<RulesInfo> {
  return request<RulesInfo>('/api/rules/entries', jsonBody('POST', { group, nombre, alias }));
}

export function rememberChannel(origin: string, source: Channel): Promise<RulesInfo> {
  const { channel, channel_url } = source;
  return request<RulesInfo>(
    '/api/rules/channels',
    jsonBody('POST', { origin, channel, channel_url }),
  );
}

export function proposeNames(
  tracks: string[],
): Promise<{ warning: string | null; proposals: TrackProposal[] }> {
  return request('/api/names/propose', jsonBody('POST', { tracks }));
}

export interface NamePreviewInput {
  title: string;
  channel?: string | null;
  channel_url?: string | null;
  artist?: string | null;
  playlist?: string | null;
  n?: number | null;
}

export interface NamePreview {
  proposed: string;
  origin: string | null;
  status: NameStatus;
  reason: string;
}

/** Propone nombres para datos sueltos (Link), sin tocar nada. */
export function previewNames(
  items: NamePreviewInput[],
): Promise<{ warning: string | null; previews: NamePreview[] }> {
  return request('/api/names/preview', jsonBody('POST', { items }));
}

export function analyzeNames(): Promise<NameAnalysis> {
  return request<NameAnalysis>('/api/names/analyze', jsonBody('POST', {}));
}

export function applyNames(files: { id: string; name: string }[]): Promise<RenameOutcome> {
  return request<RenameOutcome>('/api/names/apply', jsonBody('POST', { files }));
}

export function identifyNames(ids: string[]): Promise<IdentifyState> {
  return request<IdentifyState>('/api/names/identify', jsonBody('POST', { ids }));
}

export function identifyState(): Promise<IdentifyState> {
  return request<IdentifyState>('/api/names/identify');
}

export function cancelIdentify(): Promise<IdentifyState> {
  return request<IdentifyState>('/api/names/identify/cancel', jsonBody('POST', {}));
}

export function startAiNames(body: AiNamesRequest): Promise<AiNamesState> {
  return request<AiNamesState>('/api/names/ai', jsonBody('POST', body));
}

export function aiNamesState(): Promise<AiNamesState> {
  return request<AiNamesState>('/api/names/ai');
}

export function cancelAiNames(): Promise<AiNamesState> {
  return request<AiNamesState>('/api/names/ai/cancel', jsonBody('POST', {}));
}

export function rememberOrigin(origin: string): Promise<RulesInfo> {
  return request<RulesInfo>('/api/rules/origins', jsonBody('POST', { origin }));
}

export function lastRename(): Promise<{ undo: UndoInfo | null }> {
  return request('/api/names/last');
}

export function undoNames(): Promise<RenameOutcome> {
  return request<RenameOutcome>('/api/names/undo', jsonBody('POST', {}));
}

/** Solo http(s) llega a `src` o `href` (§7, H12). */
export function safeHttpUrl(value: string | null | undefined): string | null {
  if (typeof value !== 'string') {
    return null;
  }
  const text = value.trim();
  if (!/^https?:\/\//i.test(text)) {
    return null;
  }
  try {
    const url = new URL(text);
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.toString() : null;
  } catch {
    return null;
  }
}

/** Solo `https://www.youtube.com/…` y `https://youtu.be/…`, sin credenciales ni puerto. */
export function safeYoutubeUrl(value: unknown): string | null {
  if (typeof value !== 'string') {
    return null;
  }
  try {
    const url = new URL(value.trim());
    const host = url.hostname;
    if (
      url.protocol === 'https:' &&
      (host === 'www.youtube.com' || host === 'youtu.be') &&
      url.username === '' &&
      url.password === '' &&
      url.port === ''
    ) {
      return url.toString();
    }
  } catch {
    // no es una URL
  }
  return null;
}
