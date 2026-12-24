<script lang="ts">
  interface Props {
    /** De 0 a 1; `null` si no se conoce. */
    value: number | null;
    label: string;
  }

  let { value, label }: Props = $props();
  let percent = $derived(value === null ? null : Math.round(Math.min(Math.max(value, 0), 1) * 100));
</script>

<div
  class="energy"
  role="progressbar"
  aria-label={label}
  aria-valuemin="0"
  aria-valuemax="100"
  aria-valuenow={percent ?? undefined}
>
  <div class="fill" class:scan={percent === null} style:width={`${percent ?? 100}%`}></div>
</div>

<style>
  .energy {
    height: 0.9rem;
    background: #3a3348;
    /* Celdas de energía: el hueco recorta a la vez el fondo y el relleno. */
    mask-image: repeating-linear-gradient(90deg, #000 0 8px, transparent 8px 11px);
  }

  .fill {
    height: 100%;
    background: linear-gradient(#b8ffd2 0 25%, var(--ok) 25% 75%, #1fbf63 75%);
    transition: width 200ms steps(4);
  }

  .scan {
    background: repeating-linear-gradient(90deg, var(--ok) 0 22px, transparent 22px 66px);
    animation: scan 900ms steps(6) infinite;
  }

  @keyframes scan {
    to {
      background-position: 66px 0;
    }
  }
</style>
