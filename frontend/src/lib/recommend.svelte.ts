/**
 * Estado del panel «Recomendar parecidas».
 *
 * Solo hay una tanda a la vez en el servidor. El panel sigue el evento SSE `recommend`
 * (que llega por el flujo global de `queue`) y, mientras corre, pregunta con GET como
 * respaldo. Cerrar el panel no cancela nada: la tanda y su resultado siguen aquí y en el
 * servidor. Esto solo muestra links: nunca llama a /api/downloads.
 */

import {
  ApiError,
  cancelRecommendations,
  errorMessage,
  getRecommendations,
  startRecommendations,
  type RecommendScope,
  type RecommendState,
} from './api';

export interface RecommendTarget {
  scope: RecommendScope;
  id: string | null;
  /** Texto para el título del panel: «Mi canción», «Descarga del 12 dic», «Toda la biblioteca». */
  label: string;
}

export type RecommendProblem = 'offline' | 'error' | 'no_seeds';

const NOTICE_KEY = 'md-time.recomendar.aviso';

function noticeSeen(): boolean {
  try {
    return localStorage.getItem(NOTICE_KEY) === '1';
  } catch {
    return false;
  }
}

class RecommendStore {
  open = $state(false);
  target = $state<RecommendTarget | null>(null);
  data = $state<RecommendState | null>(null);
  /** Falta que el usuario lea el aviso de privacidad antes de la primera búsqueda. */
  needNotice = $state(false);
  loading = $state(false);
  problem = $state<RecommendProblem | null>(null);
  problemText = $state<string | null>(null);
  /** Otra tanda en curso (distinta de la que se pidió). */
  other = $state<RecommendState | null>(null);
  /** Para que una respuesta lenta no pise un estado más nuevo. */
  #seq = 0;

  #matches(state: { scope: RecommendScope | null; id: string | null }): boolean {
    const target = this.target;
    return (
      target !== null &&
      state.scope === target.scope &&
      (state.id ?? null) === (target.id ?? null)
    );
  }

  /** Abre el panel para un objetivo. Si ya hay resultado o tanda de ese objetivo, lo muestra sin pedir otra. */
  request(target: RecommendTarget): void {
    const same =
      this.target !== null && this.target.scope === target.scope && this.target.id === target.id;
    this.target = target;
    this.open = true;
    this.other = null;
    if (same && this.data && this.data.status !== 'idle' && this.problem === null) {
      if (this.data.status === 'running') {
        void this.poll();
      }
      return;
    }
    this.data = null;
    this.problem = null;
    this.problemText = null;
    if (!noticeSeen()) {
      this.needNotice = true;
      return;
    }
    this.needNotice = false;
    void this.begin(false);
  }

  accept(): void {
    try {
      localStorage.setItem(NOTICE_KEY, '1');
    } catch {
      // sin almacenamiento: el aviso saldrá otra vez, nada más
    }
    this.needNotice = false;
    void this.begin(false);
  }

  close(): void {
    this.open = false;
    this.needNotice = false;
  }

  async begin(refresh: boolean): Promise<void> {
    const target = this.target;
    if (!target) {
      return;
    }
    const seq = ++this.#seq;
    this.loading = true;
    this.problem = null;
    this.problemText = null;
    this.other = null;
    try {
      const state = await startRecommendations(target.scope, target.id, refresh);
      if (seq === this.#seq && this.#matches({ scope: target.scope, id: target.id })) {
        this.data = state;
      }
    } catch (cause) {
      if (seq !== this.#seq) {
        return;
      }
      if (cause instanceof ApiError && cause.code === 'conflict') {
        await this.#showBusy();
      } else if (cause instanceof ApiError && cause.code === 'no_seeds') {
        this.problem = 'no_seeds';
        this.problemText = cause.message;
      } else if (cause instanceof TypeError) {
        this.problem = 'offline';
        this.problemText = errorMessage(cause);
      } else {
        this.problem = 'error';
        this.problemText = errorMessage(cause);
      }
    } finally {
      if (seq === this.#seq) {
        this.loading = false;
      }
    }
  }

  async #showBusy(): Promise<void> {
    try {
      const current = await getRecommendations();
      if (current.status === 'running') {
        if (this.#matches(current)) {
          this.data = current;
        } else {
          this.other = current;
        }
        return;
      }
      // Ya terminó entre tanto: se vuelve a pedir.
      await this.begin(false);
    } catch (cause) {
      this.problem = cause instanceof TypeError ? 'offline' : 'error';
      this.problemText = errorMessage(cause);
    }
  }

  /** Respaldo del SSE: lee el estado de lo que se está mirando. */
  async poll(): Promise<void> {
    const target = this.target;
    if (!target) {
      return;
    }
    const seq = this.#seq;
    try {
      const state = await getRecommendations(target.scope, target.id);
      if (seq === this.#seq && state.status !== 'idle' && this.#matches(state)) {
        this.#apply(state);
      }
    } catch {
      // se reintenta en la próxima vuelta; el SSE o el botón también sirven
    }
  }

  /** Evento SSE `recommend`. */
  receive(state: RecommendState): void {
    if (this.other && state.status !== 'running') {
      this.other = null;
    }
    if (this.#matches(state)) {
      this.#apply(state);
    }
  }

  #apply(state: RecommendState): void {
    // El evento de una tanda vieja no pisa la actual.
    if (
      this.data &&
      state.operation_id !== null &&
      this.data.operation_id !== null &&
      state.operation_id !== this.data.operation_id &&
      this.data.status === 'running'
    ) {
      return;
    }
    this.data = state;
    this.problem = null;
    this.problemText = null;
  }

  /** Al reconectar el SSE se pierde lo que pasó mientras tanto. */
  resync(): void {
    if (this.data?.status === 'running') {
      void this.poll();
    }
  }

  async cancel(): Promise<void> {
    try {
      const state = await cancelRecommendations();
      if (this.#matches(state)) {
        this.#apply(state);
      }
    } catch (cause) {
      this.problem = cause instanceof TypeError ? 'offline' : 'error';
      this.problemText = errorMessage(cause);
    }
  }

  /** Cancela la tanda ajena y pide la que se quería. */
  async cancelOther(): Promise<void> {
    this.other = null;
    await this.cancel();
    await this.begin(false);
  }

  /** Cambia el panel a la tanda que corre. */
  viewOther(label: string): void {
    const other = this.other;
    if (!other || !other.scope) {
      return;
    }
    this.target = { scope: other.scope, id: other.id, label };
    this.data = other;
    this.other = null;
  }
}

export const recommend = new RecommendStore();

export function describeScope(state: RecommendState): string {
  if (state.scope === 'library') {
    return 'toda la biblioteca';
  }
  return state.scope === 'job' ? 'una descarga' : 'una canción';
}
