<script lang="ts">
  import Icon from './Icon.svelte';
  import { tip } from '../lib/tooltip';
  import { safeYoutubeUrl, type RecommendItem } from '../lib/api';
  import { formatDate, formatDuration } from '../lib/format';
  import { describeScope, recommend } from '../lib/recommend.svelte';
  import { tick } from 'svelte';
  import Dialog from './Dialog.svelte';
  import EnergyBar from './EnergyBar.svelte';

  // Respaldo del SSE: mientras la tanda corre y el panel está abierto, se pregunta cada 3 s.
  $effect(() => {
    if (!recommend.open || recommend.data?.status !== 'running') {
      return;
    }
    const timer = setInterval(() => void recommend.poll(), 3000);
    return () => clearInterval(timer);
  });

  let root = $state<HTMLElement | null>(null);

  // El contenido cambia de estado (buscando, resultado…): si el botón enfocado desaparece,
  // el foco vuelve al primer control del panel en vez de perderse en la página.
  $effect(() => {
    void [recommend.open, recommend.needNotice, recommend.other, recommend.problem, recommend.data?.status];
    if (!recommend.open) {
      return;
    }
    void tick().then(() => {
      const panel = root?.closest('dialog');
      if (panel && (!panel.contains(document.activeElement) || document.activeElement === panel)) {
        root?.querySelector<HTMLElement>('button:not([disabled]), a[href]')?.focus();
      }
    });
  });

  let data = $derived(recommend.data);
  let items = $derived(data?.items ?? []);
  let status = $derived(data?.status ?? null);
  let loginNeeded = $derived(
    (status === 'limited' || status === 'failed') &&
      /sesi[oó]n|sign in|log ?in|cookies|inicia/i.test(data?.message ?? ''),
  );
  let title = $derived(
    recommend.target ? `Parecidas a ${recommend.target.label}` : 'Recomendar parecidas',
  );

  function reason(item: RecommendItem): string {
    const seed = [item.seed?.title, item.seed?.artist].filter(Boolean).join(' · ');
    return seed ? `Parecida a ${seed}` : item.reason || 'Parecida a lo que ya tienes';
  }
</script>

{#snippet closeButton()}
  <button class="btn btn-small" type="button" onclick={() => recommend.close()}><Icon name="close" />Cerrar</button>
{/snippet}

<Dialog open={recommend.open} {title} wide onClose={() => recommend.close()}>
  <div class="rec" data-rec bind:this={root}>
    {#if recommend.needNotice}
      <div class="notice" role="note">
        <p>
          <Icon name="globe" size={16} />YouTube recibirá el <strong>id de las canciones base</strong> (las de tu
          biblioteca que vienen de YouTube). Nada más, y no se usa tu cuenta.
        </p>
        <p class="muted">Solo se muestran links: no se descarga nada.</p>
      </div>
      <div class="actions">
        <button class="btn" type="button" onclick={() => recommend.close()}><Icon name="close" />Cancelar</button>
        <button class="btn btn-primary" type="button" onclick={() => recommend.accept()}>
          <Icon name="check" />Entendido, buscar
        </button>
      </div>
    {:else if recommend.other}
      <div class="banner banner-warn" role="status">
        <p class="banner-title">Ya hay otra búsqueda en marcha</p>
        <p>
          Se están buscando canciones parecidas a {describeScope(recommend.other)}
          ({recommend.other.done} de {recommend.other.total} leídas). Solo se puede hacer una a la vez.
        </p>
      </div>
      <div class="actions">
        {@render closeButton()}
        <button class="btn" type="button" onclick={() => recommend.viewOther(describeScope(recommend.other!))}>
          <Icon name="eye" />Ver la que está en curso
        </button>
        <button class="btn btn-danger" type="button" onclick={() => void recommend.cancelOther()}>
          <Icon name="close" />Cancelarla y buscar esta
        </button>
      </div>
    {:else if recommend.problem === 'offline'}
      <div class="banner banner-danger" role="alert">
        <p class="banner-title">Sin conexión con el servidor</p>
        <p>{recommend.problemText}</p>
      </div>
      <div class="actions">
        {@render closeButton()}
        <button class="btn btn-primary" type="button" onclick={() => void recommend.begin(false)}>
          <Icon name="reload" />Reintentar
        </button>
      </div>
    {:else if recommend.problem === 'no_seeds'}
      <div class="state" data-state="empty">
        <h3>No hay de dónde partir</h3>
        <p class="muted">
          {recommend.problemText ??
            'Hacen falta pistas descargadas de YouTube para buscar música parecida.'}
        </p>
      </div>
      <div class="actions">
        {@render closeButton()}
      </div>
    {:else if recommend.problem === 'error'}
      <div class="banner banner-danger" role="alert">
        <p class="banner-title">No se pudo buscar</p>
        <p>{recommend.problemText}</p>
      </div>
      <div class="actions">
        {@render closeButton()}
        <button class="btn btn-primary" type="button" onclick={() => void recommend.begin(false)}>
          <Icon name="reload" />Reintentar
        </button>
      </div>
    {:else if !data}
      <p class="muted" role="status"><Icon name="spinner" size={16} /> Buscando…</p>
      <div class="actions">
        {@render closeButton()}
      </div>
    {:else if status === 'running'}
      <div class="progress" data-state="running">
        <p role="status">
          Leyendo el Mix de YouTube de {data.done} de {data.total}
          {data.total === 1 ? 'canción base' : 'canciones base'}…
        </p>
        <EnergyBar value={data.total > 0 ? data.done / data.total : null} label="Progreso de la búsqueda" />
        <p class="faint small">Cerrar este panel no la detiene: el resultado te espera al volver.</p>
      </div>
      <div class="actions">
        {@render closeButton()}
        <button class="btn" type="button" onclick={() => void recommend.cancel()}>
          <Icon name="close" />Cancelar búsqueda
        </button>
      </div>
    {:else if status === 'cancelled'}
      <div class="state" data-state="cancelled">
        <h3>Búsqueda cancelada</h3>
        <p class="muted">No se guardó nada de esta tanda.</p>
      </div>
      <div class="actions">
        {@render closeButton()}
        <button class="btn btn-primary" type="button" onclick={() => void recommend.begin(true)}>
          <Icon name="search" />Buscar de nuevo
        </button>
      </div>
    {:else if status === 'failed'}
      {#if loginNeeded}
        <div class="banner banner-warn" role="alert" data-state="login">
          <p class="banner-title">YouTube pide iniciar sesión</p>
          <p>
            YouTube no dejó leer esa lista sin cuenta. Esta búsqueda no usa cookies; prueba más tarde.
          </p>
          {#if data.message}<p class="faint small">{data.message}</p>{/if}
        </div>
      {:else}
        <div class="banner banner-danger" role="alert" data-state="failed">
          <p class="banner-title">No se pudo buscar</p>
          <p>{data.message ?? 'YouTube no respondió como se esperaba.'}</p>
        </div>
      {/if}
      <div class="actions">
        {@render closeButton()}
        <button class="btn btn-primary" type="button" onclick={() => void recommend.begin(true)}>
          <Icon name="reload" />Reintentar
        </button>
      </div>
    {:else}
      {#if status === 'limited'}
        <div class="banner banner-warn" role="status" data-state={loginNeeded ? 'login' : 'limited'}>
          <p class="banner-title">
            {loginNeeded ? 'YouTube pide iniciar sesión' : 'YouTube limitó las lecturas'}
          </p>
          <p>Esto es lo que se alcanzó a leer. {data.message ?? ''}</p>
        </div>
      {:else if data.message && items.length > 0}
        <p class="banner banner-warn" role="status">{data.message}</p>
      {/if}

      {#if items.length === 0}
        <div class="state" data-state="empty">
          <Icon name="sparkles" size={48} />
          <h3>Sin recomendaciones nuevas</h3>
          <p class="muted">
            {data.message ?? 'YouTube no devolvió música parecida que no tengas ya.'}
          </p>
        </div>
      {:else}
        <p class="muted small" role="status">
          {items.length} {items.length === 1 ? 'canción parecida' : 'canciones parecidas'}
          {#if data.created_at}· calculado el {formatDate(data.created_at)}{/if}.
          Solo se muestran: nada se descarga.
        </p>
        <ol class="items" aria-label="Canciones parecidas">
          {#each items as item (item.youtube_url + item.title)}
            {@const href = safeYoutubeUrl(item.youtube_url)}
            <li class="item">
              <div class="item-main">
                <p class="item-title">{item.title}</p>
                <p class="item-sub muted">
                  {item.artist || 'Artista desconocido'}
                  {#if item.duration}· {formatDuration(item.duration)}{/if}
                </p>
                <p class="item-reason faint">{reason(item)}</p>
              </div>
              {#if href}
                <a
                  class="btn btn-small"
                  {href}
                  target="_blank"
                  rel="noopener noreferrer"
                  use:tip={'Se abre en YouTube, en otra pestaña'}
                  aria-label={`Escuchar ${item.title} en YouTube`}
                >
                  <Icon name="play" />Escuchar
                </a>
              {:else}
                <span class="faint small" use:tip={'El link no es de YouTube y no se muestra'}>
                  Sin link
                </span>
              {/if}
            </li>
          {/each}
        </ol>
      {/if}
      <div class="actions">
        {@render closeButton()}
        <button
          class="btn btn-small"
          type="button"
          use:tip={'Vuelve a leer YouTube y reemplaza esta lista'}
          onclick={() => void recommend.begin(true)}
          disabled={recommend.loading}
        >
          <Icon name="reload" />Actualizar
        </button>
      </div>
    {/if}

  </div>
</Dialog>

<style>
  .rec {
    display: grid;
    gap: 0.85rem;
    min-width: 0;
  }

  .notice {
    display: grid;
    gap: 0.5rem;
    padding: 0.75rem;
    border: 1px solid var(--line);
    background: var(--bg-raised);
  }

  .state {
    display: grid;
    gap: 0.3rem;
  }

  .state h3 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  .progress {
    display: grid;
    gap: 0.5rem;
  }

  .small {
    font-size: var(--fs-xs);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 0.6rem;
  }

  .items {
    list-style: none;
    margin: 0;
    padding: 0;
    max-height: min(26rem, 52dvh);
    overflow-y: auto;
    border: 1px solid var(--line-soft);
  }

  .item {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    padding: 0.6rem 0.75rem;
    border-top: 1px solid var(--line-soft);
  }

  .item:first-child {
    border-top: 0;
  }

  .item-main {
    min-width: 0;
  }

  .item-title {
    font-weight: 600;
    overflow-wrap: anywhere;
  }

  .item-sub,
  .item-reason {
    font-size: var(--fs-xs);
    overflow-wrap: anywhere;
  }
</style>
