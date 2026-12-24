<script lang="ts">
  import Icon from './Icon.svelte';
  // Cambiar una carpeta en la app de Windows: selector del sistema, confirmación y reinicio.
  import { onDestroy } from 'svelte';
  import {
    ApiError,
    applyFolder,
    errorMessage,
    getDesktop,
    pickFolder,
    type FolderKey,
    type FolderProposal,
  } from '../lib/api';
  import { desktop, reloadInSettings } from '../lib/desktop.svelte';
  import Dialog from './Dialog.svelte';

  const POLL_MS = 500;
  const GIVE_UP_MS = 180_000;

  type Phase = 'idle' | 'picking' | 'confirm' | 'applying' | 'restarting' | 'lost';

  let phase = $state<Phase>('idle');
  let key = $state<FolderKey>('data');
  let proposal = $state<FolderProposal | null>(null);
  let errorText = $state<string | null>(null);
  /** Con trabajos activos la misma elección vale cuando terminen. */
  let canRetry = $state(true);
  let abort: AbortController | null = null;
  let alive = true;

  const TITLES: Record<FolderKey, string> = {
    data: 'Cambiar la carpeta de descargas',
    music: 'Cambiar la carpeta de tu música',
  };

  export async function start(which: FolderKey): Promise<void> {
    if (phase === 'picking' || phase === 'applying' || phase === 'restarting') {
      return;
    }
    key = which;
    proposal = null;
    errorText = null;
    canRetry = true;
    phase = 'picking';
    const mine = new AbortController();
    abort = mine;
    try {
      const picked = await pickFolder(which, mine.signal);
      if (abort !== mine) {
        return;
      }
      if (picked.cancelled) {
        phase = 'idle';
        return;
      }
      proposal = picked;
    } catch (cause) {
      if (abort !== mine) {
        return;
      }
      errorText = errorMessage(cause);
    }
    phase = 'confirm';
  }

  function close(): void {
    if (phase === 'applying' || phase === 'restarting' || phase === 'lost') {
      return;
    }
    // Al cortar la petición, el servidor cierra el selector.
    abort?.abort();
    abort = null;
    phase = 'idle';
  }

  async function apply(): Promise<void> {
    if (!proposal) {
      return;
    }
    phase = 'applying';
    errorText = null;
    try {
      await applyFolder(proposal.proposal);
    } catch (cause) {
      errorText = errorMessage(cause);
      canRetry = cause instanceof ApiError && cause.code === 'jobs_active';
      phase = 'confirm';
      return;
    }
    phase = 'restarting';
    void waitRestart();
  }

  async function waitRestart(): Promise<void> {
    const started = Date.now();
    const before = desktop.info?.instance;
    while (alive && Date.now() - started < GIVE_UP_MS) {
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      // Otro «instance» es el servidor ya reiniciado, por rápido que haya sido.
      const now = await getDesktop(AbortSignal.timeout(3000)).catch(() => null);
      if (now?.instance && now.instance !== before) {
        reloadInSettings();
        return;
      }
    }
    phase = 'lost';
  }

  onDestroy(() => {
    alive = false;
    abort?.abort();
  });

  function songs(count: number | null): string {
    if (count === null) {
      return 'No se pudieron contar sus canciones.';
    }
    if (count === 0) {
      return 'Todavía no tiene canciones.';
    }
    return count === 1 ? 'Tiene 1 canción.' : `Tiene ${count} canciones.`;
  }
</script>

<Dialog open={phase !== 'idle'} title={TITLES[key]} onClose={close}>
  {#if phase === 'picking'}
    <p role="status">Elige la carpeta en la ventana que se abrió.</p>
    <p class="muted">Si no la ves, búscala en la barra de tareas.</p>
    <div class="actions">
      <button class="btn" type="button" onclick={close}><Icon name="close" />Cancelar</button>
    </div>
  {:else if phase === 'restarting'}
    <p role="status" aria-live="polite">Reiniciando MD-Time…</p>
    <p class="muted">Esta página se recarga sola.</p>
  {:else if phase === 'lost'}
    <p role="alert">MD-Time no volvió a responder.</p>
    <p class="muted">Ábrelo con el icono de MD-Time y vuelve a intentarlo.</p>
    <div class="actions">
      <button class="btn btn-primary" type="button" onclick={reloadInSettings}><Icon name="reload" />Recargar</button>
    </div>
  {:else}
    {#if proposal}
      <code class="path">{proposal.path}</code>
      {#if proposal.ok}
        {#if key === 'data'}
          {#if proposal.library}
            <p><strong>Aquí ya hay una biblioteca de MD-Time.</strong> {songs(proposal.count)} Se usará tal como está.</p>
          {:else}
            <p><strong>Se empezará sin canciones:</strong> aquí todavía no hay biblioteca.</p>
          {/if}
          <p class="muted">Las canciones de ahora siguen en su carpeta, sin cambios.</p>
        {:else}
          <p>MD-Time buscará aquí tu música y guardará aquí lo que exportes. Tu biblioteca no cambia.</p>
        {/if}
        <p class="muted">MD-Time se reiniciará. No mueve, copia ni borra tu música.</p>
      {:else}
        <div class="banner banner-warn" role="alert">
          <p class="banner-title">No se puede usar esta carpeta.</p>
          <p>{proposal.message}</p>
        </div>
      {/if}
      {#if proposal.warnings.length > 0}
        <div class="banner banner-warn">
          {#each proposal.warnings as warning (warning)}
            <p>{warning}</p>
          {/each}
        </div>
      {/if}
    {/if}
    {#if errorText}<p class="error-text" role="alert">{errorText}</p>{/if}
    <div class="actions">
      <button class="btn" type="button" onclick={close} disabled={phase === 'applying'}>
        <Icon name="close" />{proposal?.ok && canRetry ? 'Cancelar' : 'Cerrar'}
      </button>
      {#if proposal?.ok && canRetry}
        <button class="btn btn-primary" type="button" onclick={() => void apply()} disabled={phase === 'applying'}>
          <Icon name={phase === 'applying' ? 'spinner' : 'check'} />{phase === 'applying' ? 'Comprobando…' : 'Usar esta carpeta'}
        </button>
      {:else}
        <button class="btn btn-primary" type="button" onclick={() => void start(key)}><Icon name="folder" />Elegir otra</button>
      {/if}
    </div>
  {/if}
</Dialog>

<style>
  .path {
    display: block;
    padding: 0.5rem 0.65rem;
    background: var(--bg);
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    overflow-wrap: anywhere;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 0.6rem;
  }

  .actions .btn {
    min-height: 2.75rem;
  }
</style>
