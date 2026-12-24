<script lang="ts">
  import Icon from './Icon.svelte';
  import { tip } from '../lib/tooltip';
  import { onDestroy } from 'svelte';
  import { POWER_OFF_LINK, isUp, isWindows, openLink } from '../lib/power';
  import { quitApp } from '../lib/api';
  import { desktop } from '../lib/desktop.svelte';
  import { queue } from '../lib/queue.svelte';
  import Dialog from './Dialog.svelte';
  
  const POLL_MS = 1000;
  const GIVE_UP_MS = 60_000;

  type Phase = 'idle' | 'confirm' | 'working' | 'slow' | 'closed';

  let phase = $state<Phase>('idle');
  /** La app de Windows se cierra con su API; la de Docker, con el enlace del instalador. */
  let isDesktop = $derived(desktop.info?.desktop === true);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let run = 0;

  // Trabajos activos, reintentos incluidos (los mismos que cuenta el script de Windows).
  let activeJobs = $derived(
    queue.jobs.reduce((total, job) => {
      const active = (item: { status: string }) => item.status === 'queued' || item.status === 'running';
      return total + (active(job) ? 1 : 0) + (job.retries ?? []).filter(active).length;
    }, 0),
  );

  function stopPolling(): void {
    run += 1;
    clearTimeout(timer);
  }

  function turnOff(): void {
    stopPolling();
    const mine = run;
    const deadline = Date.now() + GIVE_UP_MS;
    phase = 'working';
    if (isDesktop) {
      quitApp().catch(() => {
        if (mine === run) {
          stopPolling();
          phase = 'slow';
        }
      });
    } else {
      openLink(POWER_OFF_LINK);
    }
    const tick = async (): Promise<void> => {
      const up = await isUp();
      if (mine !== run) {
        return;
      }
      if (!up) {
        if (isDesktop) {
          phase = 'closed';
        } else {
          // Sin servidor, recargar muestra la pantalla de encendido.
          location.reload();
        }
        return;
      }
      if (Date.now() >= deadline) {
        phase = 'slow';
        return;
      }
      timer = setTimeout(() => void tick(), POLL_MS);
    };
    timer = setTimeout(() => void tick(), POLL_MS);
  }

  function close(): void {
    if (phase === 'working' || phase === 'closed') {
      return;
    }
    stopPolling();
    phase = 'idle';
  }

  /** Saca el nodo de la navegación: ahí los estilos de `.app-nav button` pisarían los del diálogo. */
  function toBody(node: HTMLElement) {
    document.body.append(node);
    return { destroy: () => node.remove() };
  }

  onDestroy(stopPolling);
</script>

<!-- En la app de Windows no hay botón: se apaga cerrando la ventana (lo dice Ajustes). -->
{#if desktop.loaded && !isDesktop && isWindows()}
  <button
    class="power-button"
    type="button"
    use:tip={"Apaga MD-Time por completo"}
    aria-label="Apagar MD-Time"
    onclick={() => (phase = 'confirm')}
  >
    <span class="nav-icon-always"><Icon name="power" /></span>
  </button>

<div use:toBody>
  <Dialog open={phase !== 'idle'} title="Apagar MD-Time" onClose={close}>
    {#if phase === 'confirm'}
      {#if activeJobs > 0}
        <p class="warning" role="alert">
          Hay {activeJobs}
          {activeJobs === 1 ? 'descarga o conversión en curso' : 'descargas o conversiones en curso'}. Si
          apagas ahora se interrumpirán.
        </p>
      {:else}
        <p>No hay trabajos en curso.</p>
      {/if}
      <p class="muted">
        {#if isDesktop}
          Se cierra MD-Time. Para volver a abrirlo, usa su icono.
        {:else}
          Se detiene el servidor. Para volver a usar MD-Time, enciéndelo de nuevo desde esta página.
        {/if}
      </p>
      <div class="dialog-actions">
        <button class="btn" type="button" onclick={close}><Icon name="close" />Cancelar</button>
        <button class="btn btn-danger" type="button" onclick={turnOff}><Icon name="power" />Apagar</button>
      </div>
    {:else if phase === 'working'}
      <p role="status" aria-live="polite">Apagando…</p>
      {#if !isDesktop}<p class="muted">Esta página pasará sola a la pantalla de encendido.</p>{/if}
    {:else if phase === 'closed'}
      <p role="status">MD-Time se cerró.</p>
      <p class="muted">Para volver a abrirlo, usa el icono de MD-Time. Ya puedes cerrar esta ventana.</p>
    {:else if phase === 'slow'}
      <p role="alert">
        {isDesktop ? 'No se pudo cerrar MD-Time.' : 'MD-Time sigue encendido después de 60 segundos.'}
      </p>
      <p class="muted">
        {#if isDesktop}
          Vuelve a intentarlo en un momento.
        {:else}
          Puede que el navegador haya pedido permiso para abrir el enlace y no lo hayas aceptado, o que
          el icono no esté instalado. Revisa el aviso del navegador y vuelve a intentarlo.
        {/if}
      </p>
      <div class="dialog-actions">
        <button class="btn" type="button" onclick={close}><Icon name="close" />Cerrar</button>
        <button class="btn btn-primary" type="button" onclick={turnOff}><Icon name="reload" />Reintentar</button>
      </div>
    {/if}
  </Dialog>
</div>
{/if}

<style>
  .power-button {
    display: inline-grid;
    place-items: center;
    min-width: 2.75rem;
    min-height: 2.75rem;
    padding: 0;
    border: 0;
    background: transparent;
    color: var(--danger);
  }

  .power-button:hover {
    background: var(--danger-soft);
  }

  .nav-icon-always {
    display: block;
  }

  .warning {
    padding: 0.6rem 0.8rem;
    border-left: 4px solid var(--warn);
    background: var(--warn-soft);
  }

  .dialog-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.6rem;
    margin-top: 0.2rem;
  }
</style>
