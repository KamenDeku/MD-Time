<script lang="ts">
  import Icon from './Icon.svelte';
  import { tip } from '../lib/tooltip';
  import { errorMessage, rememberChannel, type Channel } from '../lib/api';

  interface Props {
    source: Channel;
    onSaved: () => void;
  }

  let { source, onSaved }: Props = $props();

  let origin = $state('');
  let message = $state<string | null>(null);
  let failed = $state(false);
  let busy = $state(false);

  async function save(): Promise<void> {
    if (!origin.trim()) {
      return;
    }
    busy = true;
    try {
      await rememberChannel(origin.trim(), source);
      failed = false;
      message = `Canal recordado como «${origin.trim()}».`;
      origin = '';
      onSaved();
    } catch (cause) {
      failed = true;
      message = errorMessage(cause);
    } finally {
      busy = false;
    }
  }
</script>

{#if source.channel || source.channel_url}
  <div class="remember">
    <input
      class="input"
      maxlength="80"
      placeholder="Origen (p. ej. KR W)"
      aria-label={`Recordar el canal ${source.channel ?? source.channel_url} como`}
      bind:value={origin}
    />
    <button use:tip={"Guarda este canal en las reglas para nombrar mejor"}
      class="btn btn-small"
      type="button"
      onclick={() => void save()}
      disabled={busy || !origin.trim()}
    >
      <Icon name="star" />Recordar este canal
    </button>
  </div>
  {#if message}
    <p class={failed ? 'error-text' : 'muted'} role={failed ? 'alert' : 'status'}>{message}</p>
  {/if}
{/if}

<style>
  .remember {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
  }

  .remember .input {
    flex: 1;
    width: auto;
    min-width: 9rem;
  }
</style>
