<script lang="ts">
  import { tip } from '../lib/tooltip';
  /**
   * Casilla de tres estados de la cabecera de una lista: vacía, intermedia o completa.
   * `total` y `count` hablan de lo mismo: las filas que alcanza «todo».
   */
  interface Props {
    total: number;
    count: number;
    /** «lo filtrado» cuando hay búsqueda o filtro; si no, «todo». */
    filtered: boolean;
    /** Qué alcanza «todo»; sale como tooltip. */
    hint: string;
    disabled?: boolean;
    onToggle: (checked: boolean) => void;
  }

  let { total, count, filtered, hint, disabled = false, onToggle }: Props = $props();

  let box = $state<HTMLInputElement | null>(null);
  let all = $derived(total > 0 && count === total);
  let some = $derived(count > 0 && !all);

  $effect(() => {
    if (box) {
      box.indeterminate = some;
    }
  });
</script>

<label class="check select-all">
  <input
    use:tip={hint}
    type="checkbox"
    bind:this={box}
    checked={all}
    disabled={disabled || total === 0}
    onchange={(event) => {
      // Con selección parcial (estado intermedio) el clic desmarca todo. El navegador
      // ya marcó la casilla: se devuelve a lo que dice el estado para que no quede torcida.
      const next = some ? false : event.currentTarget.checked;
      event.currentTarget.checked = next;
      onToggle(next);
    }}
  />
  <span>{filtered ? 'Seleccionar lo filtrado' : 'Seleccionar todo'}</span>
</label>

<style>
  .select-all {
    align-items: center;
    font-weight: 600;
    user-select: none;
  }

  .select-all input {
    margin-top: 0;
  }
</style>
