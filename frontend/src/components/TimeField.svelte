<script lang="ts">
  import { formatTime, parseTime } from '../lib/format';

  interface Props {
    id: string;
    label: string;
    value: number;
    onChange: (seconds: number) => void;
  }

  let { id, label, value, onChange }: Props = $props();
  let invalid = $state(false);

  function commit(input: HTMLInputElement): void {
    const seconds = parseTime(input.value);
    invalid = seconds === null;
    if (seconds !== null) {
      onChange(seconds);
    }
  }

  function onKeydown(event: KeyboardEvent): void {
    const input = event.currentTarget as HTMLInputElement;
    if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      event.preventDefault();
      const step = (event.shiftKey ? 1 : 0.1) * (event.key === 'ArrowUp' ? 1 : -1);
      invalid = false;
      onChange(value + step);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      commit(input);
      // si el valor se recortó al mismo de antes, el texto escrito no debe quedarse
      if (!invalid) {
        queueMicrotask(() => (input.value = formatTime(value)));
      }
    }
  }
</script>

<div class="field">
  <label for={id}>{label}</label>
  <input
    {id}
    class="input mono"
    type="text"
    inputmode="decimal"
    autocomplete="off"
    spellcheck="false"
    aria-invalid={invalid}
    value={formatTime(value)}
    onchange={(event) => commit(event.currentTarget)}
    onkeydown={onKeydown}
  />
  {#if invalid}
    <p class="error-text">Usa minutos:segundos, por ejemplo 1:23.500.</p>
  {/if}
</div>
