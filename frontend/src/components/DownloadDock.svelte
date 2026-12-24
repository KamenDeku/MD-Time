<script lang="ts">
  import Icon from './Icon.svelte';
  import { tip } from '../lib/tooltip';
  /** Consola fija de la pantalla Link: modo, marcados, descargar y la cola en curso. */
  import type { TrackKind } from '../lib/api';
  import { formatPercent, isActiveStatus } from '../lib/format';
  import { queue } from '../lib/queue.svelte';
  import EnergyBar from './EnergyBar.svelte';

  interface Props {
    mode: TrackKind;
    count: number;
    canSubmit: boolean;
    submitting: boolean;
    note: string;
    error: string | null;
    /** Hay algo analizado (o analizándose): la consola se muestra entera. */
    analyzed?: boolean;
    /** Poner nombres → revisar → Aplicar. */
    renameState?: 'idle' | 'review' | 'applied';
    canName?: boolean;
    naming?: boolean;
    named?: number;
    onName?: () => void;
    onApply?: () => void;
    onCancelNames?: () => void;
    onDownload: () => void;
    /** Texto del botón (p. ej. «Reintentar lo que falta (2)»). */
    downloadLabel?: string;
    /** Con una descarga a medias, deja lo pendiente. */
    onDiscard?: () => void;
    onShowQueue: (jobId: string) => void;
  }

  let {
    mode = $bindable(),
    count,
    canSubmit,
    submitting,
    note,
    error,
    analyzed = false,
    renameState = 'idle',
    canName = false,
    naming = false,
    named = 0,
    onName,
    onApply,
    onCancelNames,
    onDownload,
    downloadLabel = 'Descargar',
    onDiscard,
    onShowQueue,
  }: Props = $props();

  let height = $state(0);

  // La página reserva este alto para que la consola no tape el final ni el foco.
  $effect(() => {
    const root = document.documentElement;
    root.style.setProperty('--dock-h', `${height}px`);
    return () => root.style.removeProperty('--dock-h');
  });

  let active = $derived(queue.jobs.filter((job) => isActiveStatus(job.status)));
  // La lista llega del más reciente al más antiguo: sin uno en curso, toca el último.
  let job = $derived(active.find((entry) => entry.status === 'running') ?? active.at(-1) ?? null);

  // En reposo (nada analizado ni en curso) la consola es una sola línea; se expande sola.
  let compact = $derived(!analyzed && !job && !error && renameState === 'idle');

  let progress = $derived.by(() => {
    if (!job) {
      return null;
    }
    const items = queue.mergedItems(job.id);
    const running = items.find((item) => item.status === 'running');
    const finished = items.length
      ? items.filter((item) => !isActiveStatus(item.status)).length
      : job.done + job.failed;
    const total = Math.max(job.total, 1);
    return {
      level: Math.min(finished + 1, total),
      total,
      ratio: (finished + (running?.progress ?? 0)) / total,
      label: running?.label ?? 'En espera',
    };
  });
</script>

<section class="dock" class:compact aria-label="Descarga" bind:offsetHeight={height}>
  <div class="rest" aria-hidden={!compact} inert={!compact}>
    <div class="rest-clip">
    <p class="rest-line muted">Analiza un link para elegir qué descargar{" "}<span class="rest-extra">· Sin descargas en curso.</span></p>
    </div>
  </div>
  <div class="full" aria-hidden={compact} inert={compact}>
  <div class="full-clip">
  <div class="dock-inner">
    <div class="pick">
      <fieldset class="mode">
        <legend class="sr-only">Descargar como</legend>
        <label>
          <input type="radio" name="modo" value="audio" bind:group={mode} />
          <span><Icon name="headphone" />Audio</span>
        </label>
        <label>
          <input type="radio" name="modo" value="video" bind:group={mode} />
          <span><Icon name="video" />Video</span>
        </label>
      </fieldset>

      <p class="count" aria-live="polite">
        <strong>{count}</strong>
        {count === 1 ? 'marcado' : 'marcados'}
      </p>

      {#if renameState === 'review'}
        <button use:tip={"Cambia los nombres de los archivos de esta descarga por los propuestos"} class="btn btn-primary go" type="button" onclick={onApply}><Icon name="check" />Aplicar nombres</button>
        <button use:tip={"Descarta los nombres propuestos y deja los de siempre"} class="btn" type="button" onclick={onCancelNames}><Icon name="close" />Cancelar nombres</button>
      {:else}
        <button use:tip={naming ? "Espera: se están buscando los nombres" : renameState === "applied" ? "Vuelve a revisar y cambiar los nombres propuestos" : "Propone un nombre limpio para cada archivo; no cambia nada todavía"} class="btn" type="button" onclick={onName} disabled={!canName || naming} data-edit-names>
          <Icon name={naming ? 'spinner' : renameState === 'applied' ? 'edit' : 'label'} />
          {naming ? 'Poniendo nombres…' : renameState === 'applied' ? 'Editar nombres' : 'Poner nombres'}
        </button>
        <button use:tip={"Empieza a descargar lo marcado"} class="btn btn-primary go" type="button" onclick={onDownload} disabled={!canSubmit}>
          <Icon name={submitting ? 'spinner' : 'download'} />
          {submitting ? 'Enviando…' : downloadLabel}
        </button>
        {#if onDiscard}
          <button use:tip={"Deja sin crear lo que falta; lo ya creado sigue en la cola"} class="btn" type="button" onclick={onDiscard} disabled={submitting}><Icon name="trash" />Descartar lo pendiente</button>
        {/if}
      {/if}
      {#if renameState === 'applied' && named > 0}
        <p class="named" role="status">
          <strong>{named}</strong>
          {named === 1 ? 'nombre aplicado' : 'nombres aplicados'}
        </p>
      {/if}

      {#if error}
        <p class="note error-text" role="alert">{error}</p>
      {:else}
        <p class="note muted">{note}</p>
      {/if}
    </div>

    <div class="stage">
      {#if job && progress}
        <div class="stage-head">
          <span class="level"><Icon name="zap" size={16} />Nivel {progress.level} de {progress.total}</span>
          <span class="label" title={progress.label}>{progress.label}</span>
          <button use:tip={"Abre la Cola para ver el avance de las descargas"} class="btn-link" type="button" onclick={() => onShowQueue(job.id)}>
            <Icon name="queue" size={16} />Ver cola{active.length > 1 ? ` (${active.length})` : ''}
          </button>
        </div>
        <div class="stage-bar">
          <EnergyBar value={progress.ratio} label="Progreso de la cola en curso" />
          <span class="mono percent">{formatPercent(progress.ratio)}</span>
        </div>
      {:else}
        <p class="muted">Sin descargas en curso.</p>
        <EnergyBar value={0} label="Progreso de la cola en curso" />
      {/if}
    </div>
  </div>
  </div>
  </div>
</section>

<style>
  .dock {
    position: fixed;
    inset: auto 0 0;
    z-index: 15;
    background: var(--panel);
    border-top: 4px solid var(--accent);
    box-shadow: 0 -4px 0 #000;
    padding-bottom: env(safe-area-inset-bottom);
  }

  /* Dos filas que se reparten el alto (0fr ↔ 1fr): al expandir no hay saltos bruscos. */
  .rest,
  .full {
    display: grid;
    grid-template-rows: 1fr;
    transition: grid-template-rows 0.2s ease;
  }

  .rest > *,
  .full > * {
    min-height: 0;
    overflow: hidden;
  }

  .dock:not(.compact) .rest,
  .dock.compact .full {
    grid-template-rows: 0fr;
  }

  .rest-line {
    width: min(var(--shell-w), 100%);
    margin: 0 auto;
    padding: 0.5rem 2rem;
    /* Alto entero en px: el avance del scroll de la cabecera llega justo a 1. */
    line-height: 1.5rem;
    font-size: var(--fs-sm);
    white-space: nowrap;
    text-overflow: ellipsis;
  }

  @media (max-width: 520px) {
    .rest-extra {
      display: none;
    }
  }

  @media (max-width: 820px) {
    .rest-line {
      padding-inline: 1.1rem;
    }
  }

  .dock-inner {
    width: min(var(--shell-w), 100%);
    margin: 0 auto;
    padding: 0.75rem 2rem;
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    align-items: center;
    gap: 0.75rem 2rem;
  }

  .pick {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem 1rem;
    max-width: 30rem;
  }

  .mode {
    display: flex;
    margin: 0;
    padding: 0;
    border: 2px solid var(--line);
  }

  .mode label {
    position: relative;
    cursor: pointer;
  }

  .mode input {
    position: absolute;
    inset: 0;
    opacity: 0;
    margin: 0;
    cursor: pointer;
  }

  .mode span {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.35rem 0.8rem;
    font-weight: 700;
  }

  .mode input:checked + span {
    background: var(--ok);
    color: #04170b;
  }

  .mode input:focus-visible + span {
    outline: 3px solid #fff;
    outline-offset: 3px;
  }

  @media (pointer: coarse) {
    .mode span {
      display: flex;
      align-items: center;
      justify-content: center;
      min-width: 2.75rem;
      min-height: 2.75rem;
    }
  }

  .count {
    min-width: 7.5rem;
  }

  .count strong {
    color: var(--ok);
    font-family: var(--font-mono);
    font-size: var(--fs-xl);
    font-variant-numeric: tabular-nums;
  }

  .go {
    min-width: 8.5rem;
  }

  .named {
    color: var(--ok);
    font-size: var(--fs-sm);
  }

  .note {
    flex-basis: 100%;
    font-size: var(--fs-xs);
    line-height: 1.35;
  }

  .stage {
    display: grid;
    gap: 0.35rem;
    min-width: 0;
  }

  .stage-head,
  .stage-bar {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    min-width: 0;
  }

  .level {
    flex: none;
    color: var(--ok);
    font-family: var(--font-display);
    font-weight: 700;
    font-variant-numeric: tabular-nums;
  }

  .label {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .stage-bar :global(.energy) {
    flex: 1;
  }

  .percent {
    flex: none;
    min-width: 3.2rem;
    text-align: right;
    font-size: var(--fs-sm);
  }

  @media (max-width: 820px) {
    .dock-inner {
      grid-template-columns: minmax(0, 1fr);
      padding: 0.6rem 1.1rem;
      gap: 0.5rem;
    }

    .count {
      min-width: 0;
      margin-right: auto;
    }
  }

  @media (max-width: 520px) {
    .go {
      flex: 1 1 100%;
    }
  }

  /* Escritorio: modo, cuenta y botones en una sola fila (la nota debajo), para que la
     lista de arriba tenga más alto. */
  @media (min-width: 1181px) {
    /* Los botones se reparten en dos filas antes que aplastar el estado de la descarga. */
    .dock-inner {
      padding-block: 0.5rem;
      grid-template-columns: minmax(0, max-content) minmax(15rem, 1fr);
    }

    .pick {
      max-width: none;
      gap: 0.35rem 1rem;
    }

    .count {
      min-width: 6.5rem;
    }
  }
</style>
