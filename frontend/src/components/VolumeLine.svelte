<!-- Línea de volumen sobre la onda: se arrastra arriba y abajo. Va dentro de un
     contenedor con position: relative. -->
<script lang="ts">
  import { MAX_DB, MIN_DB, clampDb } from '../lib/volume';

  interface Props {
    gainDb: number;
  }

  let { gainDb = $bindable() }: Props = $props();

  const SPAN = MAX_DB - MIN_DB;
  const STEPS: Record<string, number> = {
    ArrowUp: 0.5,
    ArrowRight: 0.5,
    ArrowDown: -0.5,
    ArrowLeft: -0.5,
    PageUp: 3,
    PageDown: -3,
    Home: -SPAN,
    End: SPAN,
  };

  let top = $derived(((MAX_DB - gainDb) / SPAN) * 100);
  let label = $derived(`${gainDb > 0 ? '+' : ''}${gainDb.toFixed(1)} dB`);
  /** Distancia entre el puntero y la línea al tomarla: así no salta. */
  let grab = 0;

  type Pointer = PointerEvent & { currentTarget: HTMLElement };

  function onDown(event: Pointer): void {
    if (event.button !== 0) {
      return;
    }
    event.preventDefault();
    const line = event.currentTarget;
    const box = line.getBoundingClientRect();
    grab = event.clientY - (box.top + box.height / 2);
    line.focus();
    line.setPointerCapture(event.pointerId);
  }

  function onMove(event: Pointer): void {
    const line = event.currentTarget;
    if (!line.hasPointerCapture(event.pointerId)) {
      return;
    }
    const wave = line.parentElement!.getBoundingClientRect();
    gainDb = clampDb(MAX_DB - ((event.clientY - grab - wave.top) / wave.height) * SPAN);
  }

  function onKey(event: KeyboardEvent): void {
    const step = STEPS[event.key];
    if (step !== undefined) {
      event.preventDefault();
      gainDb = clampDb(gainDb + step);
    }
  }
</script>

<div
  class="line"
  role="slider"
  tabindex="0"
  aria-label="Volumen manual en dB"
  aria-orientation="vertical"
  aria-valuemin={MIN_DB}
  aria-valuemax={MAX_DB}
  aria-valuenow={gainDb}
  aria-valuetext={label}
  style:top="{top}%"
  onpointerdown={onDown}
  onpointermove={onMove}
  onkeydown={onKey}
>
  <span class="mono" aria-hidden="true">{label}</span>
</div>

<style>
  /* Franja fácil de tomar, con la línea en el centro. */
  .line {
    position: absolute;
    z-index: 10;
    left: 0;
    right: 0;
    height: 24px;
    margin-top: -12px;
    cursor: ns-resize;
    touch-action: none;
    user-select: none;
  }

  .line::before {
    content: '';
    position: absolute;
    inset: 11px 0 auto;
    height: 2px;
    background: var(--warn);
  }

  span {
    position: absolute;
    right: 16px; /* sin tapar el tirador del fin */
    top: 2px;
    padding: 0 0.35rem;
    background: var(--warn);
    color: var(--bg);
    font-size: var(--fs-xs);
    font-weight: 700;
    line-height: 20px;
  }
</style>
