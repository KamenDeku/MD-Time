/**
 * Estado de la cola de trabajos y del flujo SSE global (§4, "Eventos de progreso").
 *
 * El servidor manda un solo flujo `/api/events`; aquí se filtra por `job_id` y se
 * mezcla con `GET /jobs/{id}`. Si la conexión se cae, `EventSource` reintenta sola
 * y al volver a abrir se refrescan los trabajos (§4: sin `Last-Event-ID`).
 */

import {
  aiNamesState,
  cancelJob,
  dismissJob,
  errorMessage,
  getJob,
  hideFinishedJobs,
  hideJob,
  identifyState,
  listJobs,
  retryJob,
  startAiNames as startAiNamesApi,
  type AiNamesRequest,
  type AiNamesState,
  type IdentifyState,
  type RecommendState,
  type JobDetail,
  type JobItem,
  type JobStatus,
  type JobSummary,
  type JobType,
} from './api';
import { isActiveStatus } from './format';
import { recommend } from './recommend.svelte';

interface JobEvent {
  job_id: string;
  type: JobType;
  status: JobStatus;
  total: number;
  done: number;
  failed: number;
}

interface ItemEvent {
  job_id: string;
  item_id: number;
  status: string;
  stage?: string | null;
  progress?: number | null;
  speed?: number | null;
  eta?: number | null;
  error?: string | null;
  error_kind?: JobItem['error_kind'] | null;
  error_detail?: string | null;
  message?: string | null;
  track_id?: string | null;
  output_name?: string | null;
}

export interface NameProgress {
  operation_id: string;
  operation: 'analyze' | 'apply' | 'undo';
  done: number;
  total: number;
  progress: number;
}

interface LiveItem {
  status: string;
  stage: string | null;
  progress: number | null;
  speed: number | null;
  eta: number | null;
  error: string | null;
  error_kind: JobItem['error_kind'] | null;
  error_detail: string | null;
  message: string | null;
  track_id: string | null;
  output_name: string | null;
}

/** Elemento con el último progreso recibido por SSE. */
export type ItemView = Omit<JobItem, 'progress'> & {
  progress: number | null;
  stage: string | null;
  speed: number | null;
  eta: number | null;
  message: string | null;
};

function parseEvent<T>(event: Event): T | null {
  try {
    return JSON.parse((event as MessageEvent<string>).data) as T;
  } catch {
    return null;
  }
}

class QueueStore {
  jobs = $state<JobSummary[]>([]);
  details = $state<Record<string, JobDetail>>({});
  live = $state<Record<string, Record<number, LiveItem>>>({});
  loading = $state(false);
  error = $state<string | null>(null);
  connected = $state(false);
  connectionLost = $state(false);
  nameProgress = $state<NameProgress | null>(null);
  identify = $state<IdentifyState | null>(null);
  aiNames = $state<AiNamesState | null>(null);
  /** Sube cuando termina una descarga: la biblioteca se recarga sola. */
  revision = $state(0);

  #source: EventSource | null = null;
  #refreshTimer: ReturnType<typeof setTimeout> | null = null;
  #countedDone = new Set<string>();
  /** Para descartar respuestas que salieron antes que un estado más nuevo. */
  #jobEvents = 0;
  #detailRequests: Record<string, number> = {};

  connect(): void {
    if (this.#source) {
      return;
    }
    const source = new EventSource('/api/events');
    this.#source = source;
    source.addEventListener('open', () => {
      this.connected = true;
      this.connectionLost = false;
      void this.refresh();
      // Sin Last-Event-ID: al volver se pregunta cómo va la identificación.
      void identifyState()
        .then((state) => (this.identify = state))
        .catch(() => {});
      void aiNamesState()
        .then((state) => this.applyAiNames(state))
        .catch(() => {});
      recommend.resync();
    });
    source.addEventListener('error', () => {
      this.connected = false;
      this.connectionLost = true;
    });
    source.addEventListener('job', (event) => {
      const payload = parseEvent<JobEvent>(event);
      if (payload) {
        this.#onJobEvent(payload);
      }
    });
    source.addEventListener('item', (event) => {
      const payload = parseEvent<ItemEvent>(event);
      if (payload) {
        this.#onItemEvent(payload);
      }
    });
    source.addEventListener('identify', (event) => {
      const payload = parseEvent<IdentifyState>(event);
      if (payload) {
        this.identify = payload;
      }
    });
    source.addEventListener('ai-names', (event) => {
      const payload = parseEvent<AiNamesState>(event);
      if (payload) {
        this.applyAiNames(payload);
      }
    });
    source.addEventListener('recommend', (event) => {
      const payload = parseEvent<RecommendState>(event);
      if (payload) {
        recommend.receive(payload);
      }
    });
    source.addEventListener('name', (event) => {
      const payload = parseEvent<NameProgress>(event);
      if (payload) {
        this.nameProgress = payload;
      }
    });
  }

  /** Lanza la sugerencia con IA y guarda el estado; los resultados llegan también por SSE. */
  async startAiNames(body: AiNamesRequest): Promise<AiNamesState> {
    const state = await startAiNamesApi(body);
    this.applyAiNames(state);
    return state;
  }

  /**
   * Aplica un estado de `ai-names`. La respuesta del POST, el GET de reconexión y el SSE pueden
   * llegar desordenados: una operación terminada no vuelve a «running» ni pierde avance o filas.
   */
  applyAiNames(state: AiNamesState): void {
    if (!state.operation_id) {
      this.aiNames = state;
      return;
    }
    const current = this.aiNames;
    if (current?.operation_id && current.operation_id === state.operation_id) {
      const status =
        current.status !== 'running' && state.status === 'running' ? current.status : state.status;
      const newer = state.done >= current.done ? state : current;
      const byId = new Map(current.results.map((result) => [result.id, result]));
      for (const result of state.results) {
        if (!byId.has(result.id)) {
          byId.set(result.id, result);
        }
      }
      this.aiNames = {
        ...newer,
        status,
        done: Math.max(current.done, state.done),
        total: Math.max(current.total, state.total),
        ok: Math.max(current.ok, state.ok),
        progress: Math.max(current.progress, state.progress),
        results: [...byId.values()],
      };
      return;
    }
    this.aiNames = state;
  }

  disconnect(): void {
    this.#source?.close();
    this.#source = null;
    this.connected = false;
  }

  reconnect(): void {
    this.disconnect();
    this.connect();
  }

  async refresh(): Promise<void> {
    this.loading = true;
    try {
      const seen = this.#jobEvents;
      const jobs = await listJobs(20);
      if (seen !== this.#jobEvents) {
        // La foto puede ser anterior al evento: aplicarla dejaría un trabajo "en curso" para siempre.
        this.#scheduleRefresh();
        return;
      }
      this.jobs = jobs;
      this.error = null;
      await Promise.allSettled(
        jobs
          .flatMap((job) => [job, ...(job.retries ?? [])])
          .filter((job) => isActiveStatus(job.status) || job.failed > 0)
          .map((job) => this.loadDetail(job.id)),
      );
    } catch (error) {
      this.error = errorMessage(error);
    } finally {
      this.loading = false;
    }
  }

  async loadDetail(jobId: string): Promise<void> {
    const request = (this.#detailRequests[jobId] ?? 0) + 1;
    this.#detailRequests[jobId] = request;
    const detail = await getJob(jobId);
    if (request !== this.#detailRequests[jobId]) {
      return; // hay una petición posterior: su respuesta es la buena
    }
    this.details[jobId] = detail;
    this.live[jobId] = {};
    if (
      detail.type === 'download' &&
      detail.status === 'done' &&
      !this.#countedDone.has(detail.id)
    ) {
      this.#countedDone.add(detail.id);
      this.revision += 1;
    }
  }

  /** Elementos del trabajo con el progreso en vivo ya aplicado. */
  mergedItems(jobId: string): ItemView[] {
    const detail = this.details[jobId];
    if (!detail) {
      return [];
    }
    const live = this.live[jobId] ?? {};
    return detail.items.map((item) => {
      const update = live[item.id];
      return {
        ...item,
        status: update?.status ?? item.status,
        progress: update ? update.progress : item.progress,
        stage: update?.stage ?? null,
        speed: update?.speed ?? null,
        eta: update?.eta ?? null,
        error: update?.error ?? item.error,
        error_kind: update?.error_kind ?? item.error_kind,
        error_detail: update?.error_detail ?? item.error_detail,
        message: update?.message ?? null,
        track_id: update?.track_id ?? item.track_id,
        output_name: update?.output_name ?? item.output_name,
      };
    });
  }

  async cancel(jobId: string): Promise<void> {
    await cancelJob(jobId);
    try {
      await this.loadDetail(jobId);
    } catch {
      // el evento SSE también reporta el estado final
    }
  }

  /**
   * Reintenta en el servidor los elementos con error (todos si faltan `itemIds`).
   * La petición original ya no hace falta: el servidor la reconstruye.
   */
  async retry(jobId: string, itemIds?: number[]): Promise<string> {
    const job = await retryJob(jobId, itemIds);
    await this.refresh();
    // El refresco general puede saltarse por un evento SSE: el origen ya está descartado.
    await this.loadDetail(jobId);
    return job.job_id;
  }

  /** Quita un trabajo terminado de la lista (historial); no borra canciones ni archivos. */
  async hide(jobId: string): Promise<void> {
    await hideJob(jobId);
    await this.refresh();
  }

  /** Quita los terminados (todos, o solo los de un tramo ISO UTC); devuelve cuántos. */
  async hideFinished(range: { after?: string; before?: string } = {}): Promise<number> {
    const result = await hideFinishedJobs(range);
    await this.refresh();
    return result.hidden;
  }

  /** Marca errores como vistos: salen del bloque «Con errores», no se borran. */
  async dismiss(jobId: string, itemIds: number[]): Promise<number> {
    const result = await dismissJob(jobId, itemIds);
    await this.loadDetail(jobId);
    return result.dismissed;
  }

  #scheduleRefresh(): void {
    if (this.#refreshTimer !== null) {
      return;
    }
    this.#refreshTimer = setTimeout(() => {
      this.#refreshTimer = null;
      void this.refresh();
    }, 150);
  }

  #onJobEvent(event: JobEvent): void {
    this.#jobEvents += 1;
    const index = this.jobs.findIndex((job) => job.id === event.job_id);
    if (index === -1) {
      // Reintento (o trabajo nuevo): los números combinados los calcula el servidor.
      this.#scheduleRefresh();
      if (!isActiveStatus(event.status)) {
        void this.loadDetail(event.job_id).catch(() => {});
      }
      return;
    }
    const job = this.jobs[index];
    this.jobs[index] = {
      ...job,
      status: event.status,
      total: event.total,
      done: event.done,
      failed: event.failed,
    };

    if (
      job.type === 'download' &&
      event.status === 'done' &&
      !this.#countedDone.has(job.id)
    ) {
      this.#countedDone.add(job.id);
      this.revision += 1;
    }

    if (!isActiveStatus(event.status)) {
      void this.loadDetail(job.id).catch(() => {
        // la lista ya muestra el estado; el detalle se reintenta al abrir la tarjeta
      });
    }
  }

  #onItemEvent(event: ItemEvent): void {
    const previous = this.live[event.job_id]?.[event.item_id];
    const update: LiveItem = {
      status: event.status,
      stage: event.stage ?? previous?.stage ?? null,
      progress: event.progress !== undefined ? event.progress : (previous?.progress ?? null),
      speed: event.speed ?? previous?.speed ?? null,
      eta: event.eta ?? previous?.eta ?? null,
      error: event.error ?? previous?.error ?? null,
      error_kind: event.error_kind ?? previous?.error_kind ?? null,
      error_detail: event.error_detail ?? previous?.error_detail ?? null,
      message: event.message ?? null,
      track_id: event.track_id ?? previous?.track_id ?? null,
      output_name: event.output_name ?? previous?.output_name ?? null,
    };
    this.live[event.job_id] = {
      ...(this.live[event.job_id] ?? {}),
      [event.item_id]: update,
    };
    if (!this.details[event.job_id]) {
      this.#scheduleRefresh();
    }
  }
}

export const queue = new QueueStore();
