<!-- Ganancia en dB, sincronizada con la línea, y aviso de saturación. -->
<script lang="ts">
  import { MAX_DB, MIN_DB, clampDb } from '../lib/volume';

  interface Props {
    id: string;
    gainDb: number;
    /** Pico real del audio en dBFS; null si es silencio o aún no se conoce. */
    peakDb: number | null;
  }

  let { id, gainDb = $bindable(), peakDb }: Props = $props();

  /** Lo que se está escribiendo: no se reescribe a media palabra. */
  let draft = $state<string | null>(null);
  let over = $derived(peakDb === null ? 0 : peakDb + gainDb);

  function onInput(event: Event & { currentTarget: HTMLInputElement }): void {
    const raw = event.currentTarget.value;
    if (raw === '') {
      return; // "-" o vacío: aún no es un número
    }
    draft = raw;
    const value = Number(raw);
    if (value >= MIN_DB && value <= MAX_DB) {
      gainDb = clampDb(value);
    }
  }

  // Al salir o pulsar Intro: fuera de rango se ajusta al límite.
  function onDone(event: Event & { currentTarget: HTMLInputElement }): void {
    const raw = event.currentTarget.value;
    if (raw !== '') {
      gainDb = clampDb(Number(raw));
    }
    draft = null;
    event.currentTarget.value = String(gainDb);
  }
</script>

<div class="field">
  <label for={id}>Ganancia (dB, de {MIN_DB} a +{MAX_DB})</label>
  <input
    {id}
    class="input mono"
    type="number"
    min={MIN_DB}
    max={MAX_DB}
    step="0.1"
    value={draft ?? String(gainDb)}
    oninput={onInput}
    onchange={onDone}
    onblur={onDone}
  />
</div>
{#if over > 0.001}
  <p class="banner banner-warn" role="status">
    Va a saturar: el pico pasaría {over.toFixed(1)} dB del máximo.
  </p>
{/if}
