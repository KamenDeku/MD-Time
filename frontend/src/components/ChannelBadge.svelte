<script lang="ts">
  import { safeHttpUrl } from '../lib/api';
  import { avatars } from '../lib/avatars.svelte';

  interface Props {
    name: string | null | undefined;
    avatar?: string | null;
    /** URL del canal: con ella se pide el avatar cuando la insignia se ve. */
    url?: string | null;
    /** Logo arriba y nombre debajo, con el estilo de la duración. */
    stacked?: boolean;
    mono?: boolean;
  }

  let { name, avatar = null, url = null, stacked = false, mono = false }: Props = $props();
  let failed = $state<string | null>(null);
  let element = $state<HTMLElement | null>(null);
  let src = $derived(safeHttpUrl(avatar ?? (url ? avatars.known[url] : null)));
  let label = $derived(name || (stacked ? 'Sin canal' : 'Canal desconocido'));

  $effect(() => {
    const node = element;
    const channel = url;
    if (!node || !channel || src) {
      return;
    }
    let cancel = () => {};
    const observer = new IntersectionObserver((entries) => {
      cancel();
      cancel = entries.at(-1)?.isIntersecting ? avatars.want(channel) : () => {};
    });
    observer.observe(node);
    return () => {
      cancel();
      observer.disconnect();
    };
  });
</script>

<span class="channel" class:stacked bind:this={element}>
  {#if src && src !== failed}
    <img
      class="avatar"
      {src}
      alt=""
      width="36"
      height="36"
      loading="lazy"
      decoding="async"
      referrerpolicy="no-referrer"
      onerror={() => (failed = src)}
    />
  {:else}
    <span class="avatar initial" aria-hidden="true">{(name || '?').slice(0, 1)}</span>
  {/if}
  <span class="name" class:muted={stacked} class:mono title={stacked ? label : undefined}>
    {label}
  </span>
</span>

<style>
  .channel {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    min-width: 0;
    font-weight: 700;
  }

  .stacked {
    flex: none;
    flex-direction: column;
    gap: 0.2rem;
    width: 6.5rem;
    text-align: center;
    font-weight: 400;
  }

  .avatar {
    width: 2.25rem;
    height: 2.25rem;
    flex: none;
    object-fit: cover;
    border: 2px solid var(--ok);
  }

  .initial {
    display: grid;
    place-items: center;
    color: var(--ok);
    font-family: var(--font-display);
    font-weight: 700;
    text-transform: uppercase;
  }

  .name {
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .stacked .name {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    overflow: hidden;
    max-width: 100%;
    font-size: var(--fs-xs);
    line-height: 1.25;
  }

  @media (max-width: 640px) {
    .stacked {
      width: 4.5rem;
    }
  }
</style>
