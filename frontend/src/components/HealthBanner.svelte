<script lang="ts">
  import Icon from './Icon.svelte';
  import { tip } from '../lib/tooltip';
  import type { Health, Integrations } from '../lib/api';

  interface Props {
    health: Health | null;
    healthError: string | null;
    integrations?: Integrations | null;
    loading: boolean;
    onRetry: () => void;
    /** Lleva a Ajustes; sin él el aviso no ofrece el botón. */
    onOpenSettings?: () => void;
    /** En Ajustes el estado ya está en pantalla: no se repite el aviso. */
    hideCookies?: boolean;
  }

  let {
    health,
    healthError,
    integrations = null,
    loading,
    onRetry,
    onOpenSettings,
    hideCookies = false,
  }: Props = $props();

  interface Missing {
    name: string;
    detail: string;
  }

  let missing = $derived.by<Missing[]>(() => {
    if (!health) {
      return [];
    }
    const list: Missing[] = [];
    if (!health.yt_dlp) {
      list.push({
        name: 'yt-dlp',
        detail: 'Sin yt-dlp no se pueden analizar ni descargar links.',
      });
    }
    if (!health.ffmpeg) {
      list.push({
        name: 'ffmpeg',
        detail: 'Sin ffmpeg no se pueden unir video y audio, ni exportar archivos.',
      });
    }
    if (!health.js_runtime) {
      list.push({
        name: 'Node 22 o posterior',
        detail:
          'YouTube lo necesita para resolver las firmas. Sin él faltarán formatos o fallará la descarga.',
      });
    }
    if (!health.ejs) {
      list.push({
        name: 'yt-dlp-ejs',
        detail: 'Es el paquete de scripts de yt-dlp; se instala con yt-dlp[default].',
      });
    }
    return list;
  });

  // Solo avisa cuando hay algo que arreglar; con cookies activas o sin configurar no estorba.
  let cookiesProblem = $derived(
    integrations && ['invalid', 'expired', 'rejected'].includes(integrations.cookies.status)
      ? integrations.cookies.message
      : null,
  );
</script>

{#if healthError}
  <div class="banner banner-danger" role="alert">
    <p class="banner-title">No se pudo consultar el estado del servidor</p>
    <p>{healthError}</p>
    <div>
      <button use:tip={"Vuelve a comprobar las herramientas del servidor"} class="btn btn-small" type="button" onclick={onRetry} disabled={loading}>
        <Icon name={loading ? 'spinner' : 'reload'} />{loading ? 'Consultando…' : 'Reintentar'}
      </button>
    </div>
  </div>
{:else if missing.length > 0}
  <div class="banner banner-warn" role="status">
    <p class="banner-title">Falta preparar el equipo</p>
    <ul>
      {#each missing as item (item.name)}
        <li><strong>{item.name}:</strong> {item.detail}</li>
      {/each}
    </ul>
    <div>
      <button use:tip={"Vuelve a comprobar las herramientas del servidor"} class="btn btn-small" type="button" onclick={onRetry} disabled={loading}>
        <Icon name={loading ? 'spinner' : 'reload'} />{loading ? 'Consultando…' : 'Volver a comprobar'}
      </button>
    </div>
  </div>
{/if}

{#if cookiesProblem && !hideCookies}
  <div class="banner banner-warn" role="status">
    <p class="banner-title">Cookies de YouTube</p>
    <p>{cookiesProblem} Mientras tanto, los videos que piden sesión no se descargarán.</p>
    {#if onOpenSettings}
      <div>
        <button use:tip={'Abre Ajustes para subir un archivo de cookies nuevo'} class="btn btn-small" type="button" onclick={onOpenSettings}>
          <Icon name="settings" />Abrir Ajustes
        </button>
      </div>
    {/if}
  </div>
{/if}
