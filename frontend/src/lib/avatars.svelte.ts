/**
 * Avatares de canal: se piden solo para filas visibles, una vez por canal y con
 * pocas peticiones a la vez. Una lista puede traer 500 videos de cientos de canales.
 */

import { channelAvatar } from './api';

const MAX_ACTIVE = 3;

class Avatars {
  known = $state<Record<string, string | null>>({});
  /** Filas visibles que esperan cada canal, en orden de llegada. */
  #waiting = new Map<string, number>();
  #active = new Set<string>();

  /** Pide el avatar; la función devuelta desiste si la fila deja de verse. */
  want(url: string): () => void {
    if (url in this.known) {
      return () => {};
    }
    this.#waiting.set(url, (this.#waiting.get(url) ?? 0) + 1);
    this.#pump();
    return () => {
      const rows = (this.#waiting.get(url) ?? 0) - 1;
      if (rows > 0) {
        this.#waiting.set(url, rows);
      } else {
        this.#waiting.delete(url);
      }
    };
  }

  #pump(): void {
    for (const url of this.#waiting.keys()) {
      if (this.#active.size >= MAX_ACTIVE) {
        return;
      }
      if (!this.#active.has(url)) {
        this.#active.add(url);
        void this.#load(url);
      }
    }
  }

  async #load(url: string): Promise<void> {
    try {
      this.known[url] = (await channelAvatar(url)).avatar;
    } catch {
      this.known[url] = null; // sin avatar queda la inicial
    }
    this.#active.delete(url);
    this.#waiting.delete(url);
    this.#pump();
  }
}

export const avatars = new Avatars();
