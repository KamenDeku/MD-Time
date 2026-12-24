<script lang="ts">
  import Icon from './components/Icon.svelte';
  import { scrollMainProgress, watchScrollMain } from './lib/fit';
  import { tip } from './lib/tooltip';
  import { onMount } from 'svelte';
  import EditorScreen from './components/EditorScreen.svelte';
  import FlacScreen from './components/FlacScreen.svelte';
  import HealthBanner from './components/HealthBanner.svelte';
  import LibraryScreen from './components/LibraryScreen.svelte';
  import LinkScreen from './components/LinkScreen.svelte';
  import LocalScreen from './components/LocalScreen.svelte';
  import NamesScreen from './components/NamesScreen.svelte';
    import PixelLogo from './components/PixelLogo.svelte';
  import RecommendationsDialog from './components/RecommendationsDialog.svelte';
  import PowerButton from './components/PowerButton.svelte';
  import QueueScreen from './components/QueueScreen.svelte';
  import RulesScreen from './components/RulesScreen.svelte';
  import SettingsScreen from './components/SettingsScreen.svelte';
  import { errorMessage, getHealth, getIntegrations, type Health, type Integrations } from './lib/api';
  import { queue } from './lib/queue.svelte';
  import { loadDesktop, takeSettingsReturn } from './lib/desktop.svelte';
  import type { IconName } from './lib/icons';

  type Tab = 'link' | 'cola' | 'biblioteca' | 'archivos' | 'ajustes';

  let tab = $state<Tab>(takeSettingsReturn() ? 'ajustes' : 'link');
  let editing = $state<string | null>(null);
  const FILE_VIEWS = {
    volumen: 'Volumen',
    flac: 'FLAC y portadas',
    nombres: 'Ordenar nombres',
    reglas: 'Reglas',
  } as const;
  const FILE_ICONS: Record<keyof typeof FILE_VIEWS, IconName> = {
    volumen: 'volume',
    flac: 'wave',
    nombres: 'label',
    reglas: 'sliders',
  };
  const FILE_HINTS: Record<keyof typeof FILE_VIEWS, string> = {
    volumen: 'Mide e iguala el volumen de tu música',
    flac: 'Pasa a FLAC y busca portadas',
    nombres: 'Propone nombres limpios; no cambia nada hasta que lo apliques',
    reglas: 'Reglas de canales y formato para nombrar',
  };
  const VIEW_KEYS = Object.keys(FILE_VIEWS) as Array<keyof typeof FILE_VIEWS>;
  let filesView = $state<keyof typeof FILE_VIEWS>('volumen');
  let health = $state<Health | null>(null);
  let healthError = $state<string | null>(null);
  let healthLoading = $state(false);
  let integrations = $state<Integrations | null>(null);
  // Alto real del submenú de Archivos: lo usan las barras fijas y scroll-padding.
  let subnavHeight = $state(0);
  let scrollProgress = $state(0);

  let activeJobs = $derived(
    queue.jobs.filter((job) => job.status === 'queued' || job.status === 'running').length,
  );

  async function loadHealth(): Promise<void> {
    healthLoading = true;
    try {
      health = await getHealth();
      healthError = null;
      // El estado de las cookies es un aviso extra: si falla, no estorba.
      integrations = await getIntegrations().catch(() => null);
    } catch (cause) {
      healthError = errorMessage(cause);
    } finally {
      healthLoading = false;
    }
  }

  onMount(() => {
    void loadDesktop();
    void loadHealth();
    queue.connect();
    void queue.refresh();
    const stopScroll = watchScrollMain(() => (scrollProgress = scrollMainProgress()));
    return () => {
      queue.disconnect();
      stopScroll();
    };
  });

  $effect(() => {
    const root = document.documentElement;
    root.style.setProperty('--subnav-h', `${tab === 'archivos' ? subnavHeight : 0}px`);
    return () => root.style.removeProperty('--subnav-h');
  });

  /** Activación manual (patrón ARIA): flechas, Inicio y Fin solo mueven el foco; Enter, Espacio o clic activan. */
  function onTabKeys(event: KeyboardEvent): void {
    const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
    if (!keys.includes(event.key) || event.altKey || event.ctrlKey || event.metaKey) {
      return;
    }
    const focused = (event.target as HTMLElement).id?.replace('files-tab-', '') as keyof typeof FILE_VIEWS;
    const at = Math.max(VIEW_KEYS.indexOf(focused), 0);
    event.preventDefault();
    const last = VIEW_KEYS.length - 1;
    const next =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? last
          : event.key === 'ArrowRight'
            ? (at + 1) % VIEW_KEYS.length
            : (at - 1 + VIEW_KEYS.length) % VIEW_KEYS.length;
    document.getElementById(`files-tab-${VIEW_KEYS[next]}`)?.focus();
  }

  function goToQueue(): void {
    tab = 'cola';
  }
</script>

<header class="app-header">
  <div class="scroll-progress" aria-hidden="true">
    <div style={`transform: scaleX(${scrollProgress})`}></div>
  </div>
  <div class="app-header-inner">
    <PixelLogo />

    <nav class="app-nav" aria-label="Secciones">
      <button
        type="button"
        aria-current={tab === 'link' ? 'page' : undefined}
        onclick={() => (tab = 'link')}
      >
        <span class="nav-icon"><Icon name="link" /></span>
        Link
      </button>
      <button
        type="button"
        aria-current={tab === 'cola' ? 'page' : undefined}
        onclick={() => (tab = 'cola')}
      >
        <span class="nav-icon"><Icon name="queue" /></span>
        Cola
        {#if activeJobs > 0}
          <span class="nav-count" aria-hidden="true">{activeJobs}</span>
          <span class="sr-only">{activeJobs} trabajos activos</span>
        {/if}
      </button>
      <button
        type="button"
        aria-current={tab === 'biblioteca' ? 'page' : undefined}
        onclick={() => {
          editing = null;
          tab = 'biblioteca';
        }}
      >
        <span class="nav-icon"><Icon name="library" /></span>
        Biblioteca
      </button>
      <button
        type="button"
        aria-current={tab === 'archivos' ? 'page' : undefined}
        onclick={() => (tab = 'archivos')}
      >
        <span class="nav-icon"><Icon name="files" /></span>
        Archivos
      </button>
      <button
        type="button"
        aria-current={tab === 'ajustes' ? 'page' : undefined}
        onclick={() => (tab = 'ajustes')}
      >
        <span class="nav-icon"><Icon name="settings" /></span>
        Ajustes
      </button>
      <PowerButton />
    </nav>
  </div>
</header>

<main class="app-shell">
  <div class="health-slot">
    <HealthBanner
      {health}
      {healthError}
      {integrations}
      loading={healthLoading}
      onRetry={() => void loadHealth()}
      onOpenSettings={() => (tab = 'ajustes')}
      hideCookies={tab === 'ajustes'}
    />
  </div>

  {#if tab === 'link'}
    <LinkScreen onQueued={goToQueue} />
  {:else if tab === 'cola'}
    <QueueScreen onGoLink={() => (tab = 'link')} onOpenSettings={() => (tab = 'ajustes')} />
  {:else if tab === 'archivos'}
    <div
      class="subnav tabs"
      role="tablist"
      aria-label="Mis archivos"
      tabindex="-1"
      bind:offsetHeight={subnavHeight}
      onkeydown={onTabKeys}
    >
      {#each VIEW_KEYS as view (view)}
        <button
          class="tab"
          id={`files-tab-${view}`}
          role="tab"
          use:tip={FILE_HINTS[view]}
          type="button"
          aria-selected={filesView === view}
          aria-controls="files-panel"
          tabindex={filesView === view ? 0 : -1}
          onclick={() => (filesView = view)}
        >
          <Icon name={FILE_ICONS[view]} />{FILE_VIEWS[view]}
        </button>
      {/each}
    </div>
    <div id="files-panel" role="tabpanel" aria-labelledby={`files-tab-${filesView}`}>
      {#if filesView === 'volumen'}
        <LocalScreen onQueued={goToQueue} onOpenSettings={() => (tab = 'ajustes')} />
      {:else if filesView === 'flac'}
        <FlacScreen />
      {:else if filesView === 'nombres'}
        <NamesScreen />
      {:else}
        <RulesScreen />
      {/if}
    </div>
  {:else if tab === 'ajustes'}
    <SettingsScreen
      {integrations}
      loading={healthLoading}
      onChanged={(cookies) => {
        if (integrations) integrations = { ...integrations, cookies };
        void loadHealth();
      }}
      onRetry={() => void loadHealth()}
    />
  {:else if editing}
    <EditorScreen trackId={editing} onClose={() => (editing = null)} onQueued={goToQueue} />
  {:else}
    <LibraryScreen onQueued={goToQueue} onEdit={(id) => (editing = id)} />
  {/if}
</main>

<RecommendationsDialog />

<style>
  .health-slot {
    padding-top: 1rem;
  }

  .health-slot:empty {
    display: none;
  }

  .subnav {
    position: sticky;
    top: var(--header-h);
    z-index: 15;
    margin-top: 1.25rem;
    /* Cubre el marco lateral de 3px de .panel sin mover las pestañas. */
    margin-inline: -4px;
    padding-inline: 4px;
    background: var(--bg);
  }
</style>
