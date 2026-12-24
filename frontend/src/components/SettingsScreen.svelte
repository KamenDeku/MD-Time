<script lang="ts">
  import Icon from './Icon.svelte';
  import { onMount, tick } from 'svelte';
  import { fit } from '../lib/fit';
  import { tip } from '../lib/tooltip';
  import {
    ApiError,
    COOKIES_MAX_BYTES,
    checkFolders,
    checkUpdate,
    deleteCookies,
    errorMessage,
    saveCookies,
    type FolderCheck,
    type FoldersChecked,
    type Integrations,
    type UpdateCheck,
  } from '../lib/api';
  import { desktop } from '../lib/desktop.svelte';
  import Dialog from './Dialog.svelte';
  import FolderChange from './FolderChange.svelte';
  import type { IconName } from '../lib/icons';

  type Cookies = Integrations['cookies'];

  interface Props {
    integrations: Integrations | null;
    loading: boolean;
    /** Estado nuevo tras subir o quitar: el padre lo guarda y vuelve a consultar. */
    onChanged: (cookies: Cookies) => void;
    onRetry: () => void;
  }

  let { integrations, loading, onChanged, onRetry }: Props = $props();

  let cookies = $derived(integrations?.cookies ?? null);
  let busy = $state(false);
  let notice = $state<string | null>(null);
  let errorText = $state<string | null>(null);
  let confirmOpen = $state(false);

  let broken = $derived(cookies !== null && ['invalid', 'expired', 'rejected'].includes(cookies.status));
  let inUse = $derived(cookies !== null && cookies.source !== 'none');
  let fromEnv = $derived(cookies?.source === 'env');
  let fromApp = $derived(cookies?.source === 'app');

  const MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

  /** «1 mar 2027» a partir de AAAA-MM-DD; sin fecha válida, nada. */
  function formatDate(value: string | null): string | null {
    const match = value ? /^(\d{4})-(\d{2})-(\d{2})/.exec(value) : null;
    if (!match) {
      return null;
    }
    const month = MONTHS[Number(match[2]) - 1];
    return month ? `${Number(match[3])} ${month} ${match[1]}` : null;
  }

  type Tone = 'ok' | 'warn' | 'neutral';
  interface Badge {
    tone: Tone;
    icon: IconName | null;
    text: string;
  }

  /** Estado de las cookies de un vistazo. Nunca cuentas, nombres ni valores. */
  let cookiesBadge = $derived.by((): Badge | null => {
    if (!cookies) {
      return null;
    }
    if (broken) {
      return {
        tone: 'warn',
        icon: 'warn',
        text: cookies.status === 'expired' ? 'Vencidas' : 'Inválidas',
      };
    }
    if (cookies.status === 'active') {
      const date = formatDate(cookies.expires);
      return { tone: 'ok', icon: 'check', text: date ? `Activas · vencen el ${date}` : 'Activas' };
    }
    return { tone: 'neutral', icon: null, text: 'Sin cookies · opcional' };
  });

  // -- Tus carpetas ----------------------------------------------------------------------------

  let folders = $state<FoldersChecked | null>(null);
  let checking = $state(false);
  let folderError = $state<string | null>(null);
  /** 409: ya hay otra comprobación en marcha. No es una avería de las carpetas, solo un aviso. */
  let folderBusy = $state<string | null>(null);
  let checkedOnce = $state(false);
  let lastRun = 0;

  /** Se comprueba al abrir y con el botón; nunca de forma periódica porque el recorrido puede tardar. */
  async function runCheck(): Promise<void> {
    if (checking) {
      return;
    }
    const run = ++lastRun;
    checking = true;
    folderError = null;
    folderBusy = null;
    try {
      const result = await checkFolders();
      if (run === lastRun) {
        folders = result;
      }
    } catch (cause) {
      if (run === lastRun) {
        if (cause instanceof ApiError && cause.status === 409 && cause.code === 'folders_busy') {
          folderBusy = cause.message;
        } else {
          folderError = errorMessage(cause);
        }
      }
    } finally {
      if (run === lastRun) {
        checking = false;
        checkedOnce = true;
      }
    }
  }

  onMount(() => {
    void runCheck();
    return () => {
      lastRun++; // si se sale de Ajustes, el resultado tardío se ignora
    };
  });

  const FOLDER_INFO: Record<
    FolderCheck['key'],
    { title: string; what: string; unit: [string, string] }
  > = {
    data: {
      title: 'Descargas y biblioteca',
      what: 'Aquí se guardan tus descargas y la lista de canciones.',
      unit: ['canción', 'canciones'],
    },
    music: {
      title: 'Tu música',
      what: 'Aquí están tus archivos y aquí se guarda lo que exportas.',
      unit: ['archivo de audio o video', 'archivos de audio o video'],
    },
  };

  /** Ruta del equipo como texto. «./data» es una carpeta dentro de la de MD-Time. */
  function shownPath(path: string | null): { text: string; code: boolean } {
    if (!path) {
      return { text: 'No se conoce la ruta en tu equipo.', code: false };
    }
    const relative = /^\.[\\/](.+)$/.exec(path);
    if (relative) {
      return { text: `la carpeta «${relative[1]}» dentro de MD-Time`, code: false };
    }
    return { text: path, code: true };
  }

  /** Cantidad destacada («340») y su descripción; sin número si no hay nada que contar. */
  /** Trozos de la ruta que terminan en «/» o «\»: el salto de línea cae entre carpetas, no a mitad de nombre. */
  function pathParts(path: string): string[] {
    return path.split(/(?<=[\\/])/);
  }

  function countParts(folder: FolderCheck): { num: string | null; label: string } {
    const [one, many] = FOLDER_INFO[folder.key].unit;
    if (folder.count === null) {
      return { num: null, label: 'No se pudo contar lo que hay.' };
    }
    if (folder.count === 0) {
      return {
        num: null,
        label: folder.key === 'data' ? 'Todavía no hay canciones.' : 'No hay música en la carpeta.',
      };
    }
    const more = folder.truncated ? 'Más de ' : '';
    return {
      num: `${more}${folder.count}`,
      label: folder.count === 1 && !folder.truncated ? one : many,
    };
  }

  /** Qué pasa y qué hacer, o null si todo está bien. */
  function problem(folder: FolderCheck): string | null {
    if (!folder.exists) {
      return 'La carpeta no existe.';
    }
    if (!folder.readable) {
      return 'MD-Time no tiene permiso para leer la carpeta.';
    }
    if (folder.key === 'data' && !folder.writable) {
      return 'MD-Time no puede escribir en esta carpeta: no podrá guardar descargas.';
    }
    if (folder.key === 'music' && !folder.writable) {
      return 'MD-Time no puede escribir en esta carpeta: no podrá guardar exportaciones, corregir nombres ni convertir a FLAC.';
    }
    return null;
  }

  let allGood = $derived(folders !== null && folders.folders.every((folder) => problem(folder) === null));

  /** Estado de las carpetas de un vistazo. */
  let foldersBadge = $derived.by((): Badge => {
    if (checking) {
      return { tone: 'neutral', icon: null, text: 'Comprobando…' };
    }
    if (folderError || folderBusy || !folders) {
      return { tone: 'neutral', icon: null, text: 'Sin comprobar' };
    }
    return allGood
      ? { tone: 'ok', icon: 'check', text: 'Todo bien' }
      : { tone: 'warn', icon: 'warn', text: 'Hay un problema' };
  });

  /** La app de Windows: aquí sí se cambian las carpetas. */
  let isDesktop = $derived(desktop.info?.desktop === true);
  let changer = $state<FolderChange | null>(null);

  // -- Actualizaciones (solo escritorio): se consulta al pulsar, nunca sola. --------------------

  let searching = $state(false);
  let update = $state<UpdateCheck | null>(null);
  let updateError = $state<string | null>(null);

  async function searchUpdate(): Promise<void> {
    if (searching) {
      return;
    }
    searching = true;
    update = null;
    updateError = null;
    try {
      update = await checkUpdate();
    } catch (cause) {
      updateError = errorMessage(cause);
    } finally {
      searching = false;
    }
  }

  let helpOpen = $state(false);
  let helpSummary = $state<HTMLElement | null>(null);

  /** Abre «Cómo cambiar las carpetas» y lleva el foco ahí. */
  async function openFolderHelp(): Promise<void> {
    helpOpen = true;
    await tick();
    helpSummary?.focus();
  }

  async function onPick(event: Event): Promise<void> {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    // El selector se vacía siempre: así se puede elegir de nuevo el mismo archivo.
    input.value = '';
    if (!file || busy) {
      return;
    }
    notice = null;
    errorText = null;
    if (file.size === 0) {
      errorText = 'El archivo está vacío. Exporta las cookies otra vez.';
      return;
    }
    if (file.size > COOKIES_MAX_BYTES) {
      errorText = 'El archivo pesa más de 1 MB, demasiado para ser un archivo de cookies.';
      return;
    }
    busy = true;
    try {
      const saved = await saveCookies(file);
      const dropped =
        saved.ignored > 0
          ? saved.ignored === 1
            ? ' Se descartó 1 cookie de otros sitios.'
            : ` Se descartaron ${saved.ignored} cookies de otros sitios.`
          : '';
      notice = `Cookies guardadas. Ya puedes reintentar la descarga.${dropped} Ahora borra el archivo exportado de tu carpeta Descargas.`;
      onChanged(saved.cookies);
    } catch (cause) {
      errorText = errorMessage(cause);
    } finally {
      busy = false;
    }
  }

  async function remove(): Promise<void> {
    busy = true;
    notice = null;
    errorText = null;
    try {
      const result = await deleteCookies();
      confirmOpen = false;
      notice = 'Cookies quitadas de MD-Time.';
      onChanged(result.cookies);
    } catch (cause) {
      confirmOpen = false;
      errorText = errorMessage(cause);
    } finally {
      busy = false;
    }
  }
</script>

<section class="screen settings fit" use:fit>
  <header class="screen-head">
    <h1>Ajustes</h1>
    <p>Tus cookies de YouTube y las carpetas que usa MD-Time.</p>
  </header>

  <div class="settings-grid fill">
    <section class="panel settings-block scroll-y" data-scroll-main aria-labelledby="cookies-heading">
      <div class="block-head">
        <h2 id="cookies-heading"><Icon name="cookie" />Cookies de YouTube</h2>
        {#if cookiesBadge}
          <p class="badge tone-{cookiesBadge.tone}" role="status" data-testid="cookies-status">
            {#if cookiesBadge.icon}<Icon name={cookiesBadge.icon} size={16} />{/if}
            <span>{cookiesBadge.text}</span>
          </p>
        {/if}
      </div>
      <p>
        Archivo con tu sesión de YouTube. <strong>Es opcional:</strong> solo si un video pide iniciar sesión.
      </p>

      {#if !cookies}
        {#if loading}
          <p class="muted" role="status"><Icon name="spinner" size={16} /> Consultando…</p>
        {:else}
          <div class="banner banner-danger" role="alert">
            <p>No se pudo consultar el estado de las cookies.</p>
            <div>
              <button class="btn btn-small" type="button" onclick={onRetry}><Icon name="reload" />Reintentar</button>
            </div>
          </div>
        {/if}
      {:else}
        {#if broken}
          <p class="tone-text-warn">Exporta un archivo nuevo para volver a descargar esos videos.</p>
        {/if}

        {#if fromEnv}
          <p class="muted">
            Se usa el archivo configurado en tu equipo (<code>.env</code>). Si eliges otro, se usa el nuevo; si lo quitas, vuelve este.
          </p>
        {:else if fromApp}
          <p class="muted">
            Guardadas en MD-Time. Si las quitas y tu equipo tiene otro archivo configurado, se usa ese.
          </p>
        {/if}

        {#if !cookies.can_save}
          <div class="banner banner-warn" role="status">
            <p class="banner-title">MD-Time no puede guardar cookies en este equipo.</p>
            <p>
              Su carpeta privada no admite escritura. Configura el archivo a mano en <code>.env</code> o pide ayuda a quien instaló MD-Time.
            </p>
          </div>
        {:else}
          <p class="safety">
            <Icon name="lock" size={16} />
            <span>
              Da acceso a esa cuenta de YouTube. Usa una cuenta secundaria y no lo compartas.
            </span>
          </p>

          <div class="action-row">
            <label
              class="btn btn-primary file-btn"
              class:is-busy={busy}
              use:tip={'Elige el archivo de cookies que exportaste'}
            >
              <Icon name={busy ? 'spinner' : 'upload'} />{busy ? 'Guardando…' : inUse ? 'Reemplazar' : 'Elegir archivo'}
              <input
                class="sr-only"
                type="file"
                accept=".txt,text/plain"
                disabled={busy}
                aria-label={inUse ? 'Reemplazar el archivo de cookies' : 'Elegir archivo de cookies'}
                onchange={(event) => void onPick(event)}
              />
            </label>
            {#if fromApp}
              <button
                class="btn btn-danger"
                type="button"
                disabled={busy}
                onclick={() => (confirmOpen = true)}
              >
                <Icon name="trash" />Quitar
              </button>
            {/if}
          </div>
        {/if}

        {#if notice}
          <p class="result" role="status">
            <Icon name="check" size={16} />
            <span>{notice}</span>
          </p>
        {/if}
        {#if errorText}<p class="error-text" role="alert">{errorText}</p>{/if}

        <details class="help">
          <summary><Icon name="chevron-right" size={16} />Cómo exportar las cookies</summary>
          <ol>
            <li>
              Abre una ventana privada e inicia sesión en YouTube con una cuenta secundaria. La
              extensión de cookies debe poder usarse en ventanas privadas; se activa en la página
              de extensiones del navegador.
            </li>
            <li>
              Exporta las cookies de YouTube a un archivo <code>cookies.txt</code> (formato
              Netscape) y cierra la ventana privada.
            </li>
            <li>Pulsa <strong>{inUse ? 'Reemplazar' : 'Elegir archivo'}</strong> y elige ese archivo.</li>
            <li>Cuando diga «Activas», borra el archivo exportado de tu carpeta Descargas.</li>
          </ol>
          <p class="muted">
            MD-Time solo guarda las cookies de YouTube y nunca muestra su contenido ni el nombre del
            archivo.
          </p>
        </details>
      {/if}
    </section>

    <section class="panel settings-block scroll-y" data-scroll-main aria-labelledby="folders-heading">
      <div class="block-head">
        <h2 id="folders-heading"><Icon name="folder" />Tus carpetas</h2>
        <div class="head-status">
          <p class="badge tone-{foldersBadge.tone}" role="status">
            {#if foldersBadge.icon}<Icon name={foldersBadge.icon} size={16} />{/if}
            <span>{foldersBadge.text}</span>
          </p>
          <button
            class="btn btn-small"
            type="button"
            disabled={checking}
            onclick={() => void runCheck()}
          >
            <Icon name={checking ? 'spinner' : 'reload'} />{checking ? 'Comprobando…' : 'Volver a comprobar'}
          </button>
        </div>
      </div>
      {#if isDesktop}
        {#if desktop.info?.notice === 'carpetas_revertidas'}
          <div class="banner banner-warn" role="status">
            <p class="banner-title">MD-Time volvió a las carpetas de antes.</p>
            <p>
              No pudo arrancar con las que elegiste (¿otro MD-Time usa esa biblioteca?). No se movió ni borró nada.
            </p>
          </div>
        {/if}
        <p>
          Dos carpetas. Con <strong>Cambiar</strong> eliges otra: la app se reinicia y no mueve ni borra tus archivos.
        </p>
        <p class="power-note"><Icon name="power" size={16} />Para apagar MD-Time, cierra la ventana. Si hay descargas en curso, termina antes.</p>
      {:else if desktop.loaded}
        <p>
          Dos carpetas. Se eligen antes de abrir la app: <strong>desde aquí no se pueden cambiar</strong>.
        </p>
      {/if}

      {#if folderBusy}
        <div class="banner banner-warn" role="status">
          <p>{folderBusy}</p>
        </div>
      {/if}

      {#if folderError}
        <div class="banner banner-danger" role="alert">
          <p>No se pudieron comprobar las carpetas. {folderError}</p>
        </div>
      {/if}

      {#if folders}
        <ul class="folder-list" aria-busy={checking}>
          {#each folders.folders as folder (folder.key)}
            {@const info = FOLDER_INFO[folder.key]}
            {@const where = shownPath(folder.path)}
            {@const issue = problem(folder)}
            {@const count = countParts(folder)}
            <li class="folder" class:is-bad={issue !== null} data-testid={`folder-${folder.key}`}>
              <div class="folder-head">
                <h3>{info.title}</h3>
                {#if issue}
                  <span class="badge tone-warn"><Icon name="warn" size={16} /><span>Con problema</span></span>
                {:else}
                  <span class="badge tone-ok"><Icon name="check" size={16} /><span>Lista para usar</span></span>
                {/if}
              </div>
              <p class="muted">{info.what}</p>
              {#if where.code}
                <code class="folder-path">{#each pathParts(where.text) as part}{part}<wbr />{/each}</code>
              {:else}
                <p class="folder-path">{where.text}</p>
              {/if}
              {#if folder.readable}
                <p class="folder-count">
                  {#if count.num}<strong class="num">{count.num}</strong>{' '}{/if}<span>{count.label}</span>
                </p>
              {/if}
              {#if issue}
                <div class="folder-issue" role="status">
                  <p><strong>{issue}</strong></p>
                  <ul class="checks">
                    <li class:is-fail={!folder.exists}>
                      <Icon name={folder.exists ? 'check' : 'close'} size={16} />
                      {folder.exists ? 'Existe' : 'No existe'}
                    </li>
                    <li class:is-fail={!folder.readable}>
                      <Icon name={folder.readable ? 'check' : 'close'} size={16} />
                      {folder.readable ? 'Se puede leer' : 'No se puede leer'}
                    </li>
                    <li class:is-fail={!folder.writable}>
                      <Icon name={folder.writable ? 'check' : 'close'} size={16} />
                      {folder.writable ? 'Se puede escribir' : 'No se puede escribir'}
                    </li>
                  </ul>
                </div>
              {/if}
              {#if isDesktop}
                <button
                  class="btn change-btn"
                  type="button"
                  aria-label={`Cambiar la carpeta de ${folder.key === 'data' ? 'descargas y biblioteca' : 'tu música'}`}
                  onclick={() => void changer?.start(folder.key)}
                >
                  <Icon name="edit" />Cambiar
                </button>
              {/if}
            </li>
          {/each}
        </ul>
        {#if folders && !allGood}
          {#if isDesktop}
            <p class="fix-hint">Para arreglarlo, pulsa «Cambiar» y elige otra carpeta.</p>
          {:else}
            <p class="fix-hint">
              Para arreglarlo, mira
              <button class="btn-link" type="button" onclick={() => void openFolderHelp()}>
                «Cómo cambiar las carpetas»
              </button>.
            </p>
          {/if}
        {/if}
      {:else if checking || !checkedOnce}
        <p class="muted" role="status"><Icon name="spinner" size={16} /> Comprobando…</p>
      {:else if isDesktop}
        <!-- Sin comprobación no hay tarjetas, pero se tiene que poder elegir otra carpeta. -->
        <div class="action-row">
          <button class="btn change-btn" type="button" onclick={() => void changer?.start('data')}>
            <Icon name="edit" />Cambiar la carpeta de descargas
          </button>
          <button class="btn change-btn" type="button" onclick={() => void changer?.start('music')}>
            <Icon name="edit" />Cambiar la carpeta de música
          </button>
        </div>
      {/if}

      {#if isDesktop}
        <FolderChange bind:this={changer} />
      {:else if desktop.loaded}
      <details class="help" bind:open={helpOpen}>
        <summary bind:this={helpSummary}><Icon name="chevron-right" size={16} />Cómo cambiar las carpetas</summary>
        <ul>
          <li>
            <strong>Windows con Docker:</strong> abre <code>Instalar.cmd</code> otra vez (está en la
            carpeta de MD-Time) y elige las carpetas nuevas.
          </li>
          <li>
            <strong>Linux:</strong> en una terminal, dentro de la carpeta de MD-Time, ejecuta
            <code>./start.sh --configurar</code>.
          </li>
        </ul>
        <p class="muted">
          Tu música y tus descargas no se mueven ni se borran. Al terminar, pulsa «Volver a comprobar».
        </p>
      </details>
      {/if}
    </section>
  </div>

  {#if isDesktop}
    <div class="version">
      <span class="faint">MD-Time {desktop.info?.version}</span>
      <button class="btn btn-small" type="button" disabled={searching} onclick={() => void searchUpdate()}>
        <Icon name={searching ? 'spinner' : 'search'} />{searching ? 'Buscando…' : 'Buscar actualizaciones'}
      </button>
      <!-- Siempre en la página: así el lector de pantalla anuncia lo que aparece dentro. -->
      <p class="update-result" role="status">
        {#if update}
          <span class:is-new={update.newer}>{update.message}</span>
          {#if update.url}
            <a class="btn btn-small" class:btn-primary={update.newer} href={update.url} target="_blank" rel="noopener noreferrer">
              <Icon name={update.newer ? 'download' : 'globe'} />{update.newer ? 'Descargar' : 'Ver versiones'}
            </a>
          {/if}
        {:else if updateError}
          <span class="error-text">{updateError}</span>
        {/if}
      </p>
    </div>
  {/if}
</section>

<Dialog open={confirmOpen} title="Quitar las cookies" onClose={() => (confirmOpen = false)}>
  <p>¿Quitar las cookies guardadas en MD-Time?</p>
  <p class="muted">
    Los videos que piden sesión dejarán de descargarse. Si hay un archivo en <code>.env</code>, se usará ese.
  </p>
  <p class="muted">
    Quitarlas no cierra la sesión en YouTube. Si alguien pudo copiar el archivo, ciérrala desde tu cuenta.
  </p>
  <div class="dialog-actions">
    <button class="btn" type="button" onclick={() => (confirmOpen = false)} disabled={busy}><Icon name="close" />Cancelar</button>
    <button class="btn btn-danger" type="button" onclick={() => void remove()} disabled={busy}>
      <Icon name={busy ? 'spinner' : 'trash'} />{busy ? 'Quitando…' : 'Quitar cookies'}
    </button>
  </div>
</Dialog>

<style>
  .settings-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 1.5rem;
    align-items: start;
  }

  @media (min-width: 62rem) {
    .settings-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  .settings-block {
    display: grid;
    gap: 0.85rem;
    padding: 1.25rem;
    min-width: 0;
  }

  .settings-block p {
    max-width: 62ch;
  }

  .settings-block h2 {
    font-family: var(--font-display);
  }

  .head-status .btn-small {
    padding-inline: 0.55rem;
  }

  .fix-hint {
    color: var(--warn);
  }

  .change-btn {
    justify-self: start;
    min-height: 2.75rem;
  }

  .version,
  .update-result {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    align-items: center;
    gap: 0.5rem 0.75rem;
    text-align: center;
  }

  .version {
    margin-top: 1.5rem;
    font-size: var(--fs-xs);
  }

  .version .btn {
    min-height: 2.75rem;
  }

  .update-result {
    flex-basis: 100%;
    margin: 0;
  }

  .update-result a {
    display: inline-flex;
    align-items: center;
    text-decoration: none;
  }

  .update-result .is-new {
    color: var(--ok);
    font-weight: 700;
  }

  .block-head,
  .head-status,
  .folder-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem 0.75rem;
  }

  .block-head {
    justify-content: space-between;
    min-height: 2.25rem;
  }

  /* Estado, no botón: sin marco, fondo tenue, icono + texto. */
  .badge {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.25rem 0.55rem;
    border-radius: 0;
    background: var(--tint);
    font-size: var(--fs-xs);
    font-weight: 700;
    white-space: nowrap;
  }

  .tone-ok {
    --tint: rgba(57, 255, 136, 0.13);
    color: var(--ok);
  }

  .tone-warn {
    --tint: rgba(255, 228, 92, 0.13);
    color: var(--warn);
  }

  .tone-neutral {
    --tint: rgba(203, 197, 218, 0.13);
    color: var(--text-muted);
  }

  .tone-text-warn {
    color: var(--warn);
  }

  .safety {
    display: flex;
    gap: 0.5rem;
    align-items: flex-start;
    padding-left: 0.65rem;
    border-left: 3px solid var(--warn);
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }

  .safety :global(svg) {
    color: var(--warn);
    margin-top: 0.1rem;
  }

  .action-row,
  .dialog-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    align-items: center;
  }

  .file-btn {
    cursor: pointer;
  }

  .file-btn:focus-within {
    outline: 2px solid var(--text);
    outline-offset: 2px;
  }

  .file-btn.is-busy {
    opacity: 0.6;
    cursor: not-allowed;
  }

  .result {
    display: flex;
    gap: 0.5rem;
    align-items: flex-start;
    color: var(--ok);
  }

  .result :global(svg) {
    margin-top: 0.15rem;
  }

  .help {
    border-top: 2px solid var(--line-soft);
  }

  .help summary {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    min-height: 2.75rem;
    cursor: pointer;
    font-weight: 600;
    list-style: none;
  }

  .help summary::-webkit-details-marker {
    display: none;
  }

  .help summary:focus-visible {
    outline: 2px solid var(--text);
    outline-offset: 2px;
  }

  .help[open] summary :global(svg) {
    transform: rotate(90deg);
  }

  .help ol,
  .help ul {
    margin: 0.25rem 0 0.5rem;
    padding-left: 1.25rem;
    display: grid;
    gap: 0.4rem;
    max-width: 62ch;
  }

  code {
    overflow-wrap: anywhere;
  }

  .folder-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: 1rem;
  }

  .folder {
    display: grid;
    gap: 0.5rem;
    min-width: 0;
    padding: 0.9rem 1rem;
    background: var(--panel-strong);
    border: 2px solid var(--line-soft);
  }

  .folder.is-bad {
    border-color: var(--warn);
  }

  .folder-head {
    justify-content: space-between;
  }

  .folder h3 {
    font-family: var(--font-display);
  }

  .folder-path {
    display: block;
    padding: 0.35rem 0.55rem;
    background: var(--bg);
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    overflow-wrap: break-word;
  }

  .folder-count {
    color: var(--text-muted);
  }

  .folder-count .num {
    font-family: var(--font-display);
    font-size: var(--fs-xl);
    color: var(--text);
  }

  .folder-issue {
    display: grid;
    gap: 0.4rem;
    color: var(--warn);
  }

  .checks {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem 1rem;
    font-size: var(--fs-sm);
    color: var(--ok);
  }

  .checks li {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
  }

  .checks li.is-fail {
    color: var(--danger);
  }

  /* Escritorio: cada columna (cookies, carpetas) tiene su propio scroll; la versión
     queda fija debajo. */
  @media (min-width: 1181px) {
    .settings-grid {
      grid-template-rows: minmax(0, 1fr);
      align-items: stretch;
    }

    /* En columna (no en rejilla) para que ninguna fila se encoja al hacer scroll la columna. */
    .settings-block {
      display: flex;
      flex-direction: column;
      min-height: 0;
    }

    .settings-block > :global(*) {
      flex: none;
    }
  }
</style>
