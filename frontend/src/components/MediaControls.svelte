<!-- Controles propios para un <audio> o <video>: play/pausa, búsqueda, tiempo y volumen de escucha.
     El volumen de escucha (0 a 1) no cambia lo que se exporta; lo aplica previewGain. -->
<script lang="ts">
  import Icon from './Icon.svelte';
  import { formatTime } from '../lib/format';

  interface Props {
    media: HTMLMediaElement | null;
    /** Duración conocida de la pista (el archivo puede tardar en informarla). */
    duration: number;
    /** Volumen de escucha, de 0 a 1. */
    volume?: number;
    label?: string;
    /** Para columnas estrechas: la barra de posición baja a su propia fila. */
    compact?: boolean;
  }

  let { media, duration, volume = $bindable(1), label = 'la pista', compact = false }: Props = $props();

  let time = $state(0);
  let paused = $state(true);
  let muted = $state(false);
  let known = $state(0);

  let total = $derived(duration > 0 ? duration : known);
  let seekPercent = $derived(total > 0 ? Math.min(Math.max(time / total, 0), 1) * 100 : 0);
  let silent = $derived(muted || volume === 0);
  let volumePercent = $derived(Math.round((muted ? 0 : volume) * 100));

  $effect(() => {
    const element = media;
    if (!element) {
      return;
    }
    const sync = () => {
      time = element.currentTime;
      paused = element.paused;
      muted = element.muted;
      known = Number.isFinite(element.duration) ? element.duration : 0;
    };
    sync();
    // El intervalo mantiene la barra al día aunque `timeupdate` llegue cada 250 ms o la pestaña esté oculta.
    const timer = setInterval(() => {
      if (!element.paused) {
        time = element.currentTime;
      }
    }, 100);
    const names = ['timeupdate', 'seeked', 'play', 'pause', 'ended', 'durationchange', 'loadedmetadata', 'volumechange'];
    for (const name of names) {
      element.addEventListener(name, sync);
    }
    return () => {
      clearInterval(timer);
      for (const name of names) {
        element.removeEventListener(name, sync);
      }
    };
  });

  function toggle(): void {
    if (!media) {
      return;
    }
    if (media.paused) {
      void media.play().catch(() => {});
    } else {
      media.pause();
    }
  }

  function seek(event: Event & { currentTarget: HTMLInputElement }): void {
    if (!media) {
      return;
    }
    time = Number(event.currentTarget.value);
    media.currentTime = time;
  }

  function setVolume(event: Event & { currentTarget: HTMLInputElement }): void {
    volume = Number(event.currentTarget.value) / 100;
    if (media && volume > 0) {
      media.muted = false;
    }
  }

  function toggleMute(): void {
    if (!media) {
      return;
    }
    if (volume === 0) {
      volume = 1; // sin sonido por volumen 0: silenciar de nuevo equivale a subirlo
      media.muted = false;
    } else {
      media.muted = !media.muted;
    }
  }
</script>

<div class="controls" class:compact role="group" aria-label={`Reproducción de ${label}`}>
  <button
    class="btn btn-primary ctl-btn"
    type="button"
    aria-label={paused ? `Reproducir ${label}` : `Pausar ${label}`}
    disabled={!media}
    onclick={toggle}
  >
    <Icon name={paused ? 'play' : 'pause'} />
  </button>

  <span class="clock mono" aria-hidden="true">{formatTime(time)} / {formatTime(total)}</span>

  <input
    class="range seek"
    type="range"
    min="0"
    max={total || 1}
    step="0.1"
    value={time}
    style:--pct={`${seekPercent}%`}
    aria-label="Posición de reproducción"
    aria-valuetext={`${formatTime(time)} de ${formatTime(total)}`}
    disabled={!media || total <= 0}
    oninput={seek}
  />

  <div class="listen">
    <button
      class="btn ctl-btn"
      type="button"
      aria-label={silent ? 'Activar el sonido' : 'Silenciar'}
      aria-pressed={silent}
      disabled={!media}
      onclick={toggleMute}
    >
      <Icon name={silent ? 'volume-x' : 'volume'} />
    </button>
    <input
      class="range vol"
      type="range"
      min="0"
      max="100"
      step="5"
      value={volumePercent}
      style:--pct={`${volumePercent}%`}
      aria-label="Volumen de escucha"
      aria-valuetext={`${volumePercent} %`}
      disabled={!media}
      oninput={setVolume}
    />
  </div>
</div>

<style>
  .controls {
    display: flex;
    align-items: center;
    gap: 0.65rem;
    padding: 0.5rem 0.65rem;
    background: var(--bg-raised);
    border: 2px solid var(--line-soft);
    border-top-color: var(--silver-lo);
    min-width: 0;
  }

  .ctl-btn {
    flex: none;
    min-width: 2.75rem;
    min-height: 2.75rem;
    padding: 0.25rem;
  }

  .clock {
    flex: none;
    font-size: var(--fs-sm);
    color: var(--text-muted);
    min-width: 8.5ch;
  }

  .listen {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    flex: none;
  }

  .range {
    -webkit-appearance: none;
    appearance: none;
    flex: 1 1 8rem;
    min-width: 0;
    height: 2.75rem;
    margin: 0;
    background: transparent;
    cursor: pointer;
    --track: #3a3348;
    --fill: var(--ok);
  }

  .vol {
    flex: none;
    width: 6.5rem;
    --fill: var(--state-blue);
  }

  .range:disabled {
    cursor: not-allowed;
    opacity: 0.5;
  }

  /* Pista en celdas, como la barra de energía de la app. */
  .range::-webkit-slider-runnable-track {
    height: 0.9rem;
    background: linear-gradient(90deg, var(--fill) var(--pct), var(--track) var(--pct));
    -webkit-mask-image: repeating-linear-gradient(90deg, #000 0 8px, transparent 8px 11px);
  }

  .range::-moz-range-track {
    height: 0.9rem;
    background: linear-gradient(90deg, var(--fill) var(--pct), var(--track) var(--pct));
    mask-image: repeating-linear-gradient(90deg, #000 0 8px, transparent 8px 11px);
  }

  /* Tirador plateado y biselado. */
  .range::-webkit-slider-thumb {
    -webkit-appearance: none;
    width: 1rem;
    height: 1.9rem;
    margin-top: -0.5rem;
    border: 2px solid var(--silver-lo);
    border-radius: 0;
    background: linear-gradient(var(--silver), var(--silver-mid));
    box-shadow: 0 2px 0 var(--accent-shade);
  }

  .range::-moz-range-thumb {
    box-sizing: border-box;
    width: 1rem;
    height: 1.9rem;
    border: 2px solid var(--silver-lo);
    border-radius: 0;
    background: linear-gradient(var(--silver), var(--silver-mid));
    box-shadow: 0 2px 0 var(--accent-shade);
  }

  .range:focus-visible {
    outline: 3px solid var(--state-yellow);
    outline-offset: 2px;
  }

  .controls.compact {
    flex-wrap: wrap;
  }

  .compact .seek {
    order: 3;
    flex: 1 1 100%;
  }

  .compact .clock {
    flex: 1;
    white-space: nowrap;
    font-size: var(--fs-xs);
  }

  .compact .vol {
    width: 5rem;
  }

  @media (max-width: 560px) {
    .controls {
      flex-wrap: wrap;
    }

    .seek {
      order: 3;
      flex: 1 1 100%;
    }

    .clock {
      flex: 1;
    }

    .vol {
      width: 5rem;
    }
  }
</style>
