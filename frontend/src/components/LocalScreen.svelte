<script module lang="ts">
  // Lo ya medido se conserva al cambiar de pestaña.
  const measured = $state<Record<string, number | null>>({});
</script>

<script lang="ts">
  import Icon from './Icon.svelte';
  import { fit } from '../lib/fit';
  import { tip } from '../lib/tooltip';
  import { onDestroy, onMount, untrack } from 'svelte';
  import WaveSurfer from 'wavesurfer.js';
  import {
    AUDIO_FORMATS,
    VIDEO_FORMATS,
    createExport,
    createLocalExport,
    errorMessage,
    getSettings,
    getLocalPeaks,
    getPeaks,
    listFiles,
    measureLocal,
    measureTrack,
    showInFolder,
    type ExportFormat,
    type FileEntry,
    type FileSource,
    type FilesListing,
    type LocalExportRequest,
    type Peaks,
  } from '../lib/api';
  import { formatBytes, isActiveStatus } from '../lib/format';
  import { pickRange } from '../lib/select';
  import { queue } from '../lib/queue.svelte';
  import { dbToFactor, previewGain } from '../lib/volume';
  import EnergyBar from './EnergyBar.svelte';
  import GainField from './GainField.svelte';
    import SelectAll from './SelectAll.svelte';
  import VolumeLine from './VolumeLine.svelte';

  interface Props {
    onQueued: () => void;
    /** Lleva a Ajustes → «Tus carpetas». */
    onOpenSettings?: () => void;
  }

  let { onQueued, onOpenSettings }: Props = $props();

  const BATCH = 500; // máximo de archivos por trabajo
  const ORIGINALS_KEY = 'md-time.archivos.solo-originales';
  const FORMAT_ORDER = ['mp3', 'm4a', 'opus', 'flac', 'wav', 'mp4'];

  function readOriginals(): boolean {
    try {
      return localStorage.getItem(ORIGINALS_KEY) === '1';
    } catch {
      return false;
    }
  }

  function formatRank(ext: string): number {
    const at = FORMAT_ORDER.indexOf(ext);
    return at === -1 ? FORMAT_ORDER.length : at;
  }

  function toggleFormat(ext: string): void {
    formatFilter = formatFilter.includes(ext)
      ? formatFilter.filter((value) => value !== ext)
      : [...formatFilter, ext];
  }

  function setOriginals(value: boolean): void {
    originalsOnly = value;
    try {
      if (value) localStorage.setItem(ORIGINALS_KEY, '1');
      else localStorage.removeItem(ORIGINALS_KEY);
    } catch {
      // sin almacenamiento: vale solo para esta visita
    }
  }

  let gainBlocked = $state(false);
  let listing = $state<FilesListing | null>(null);
  let loading = $state(false);
  let error = $state<string | null>(null);
  let query = $state('');
  /** Todo, solo la música propia o solo las descargas de la Biblioteca. */
  let sourceFilter = $state<'all' | FileSource>('all');
  /** Formatos elegidos (vacío = todos). */
  let formatFilter = $state<string[]>([]);
  /** «Solo originales»: sin las copias que hizo MD-Time. Se recuerda entre visitas. */
  let originalsOnly = $state(readOriginals());
  let selected = $state<Record<string, boolean>>({});
  let failed = $state<Record<string, string>>({});
  let measuring = $state<string | null>(null);
  let measuringAll = $state(false);
  let measureDone = $state(0);
  let measureTotal = $state(0);
  let measureName = $state<string | null>(null);
  let target = $state<number | null>(-14);
  let format = $state<LocalExportRequest['format']>('keep');
  let sending = $state(false);
  let sendError = $state<string | null>(null);
  let notice = $state<string | null>(null);
  let volumeMode = $state<'auto' | 'manual'>('auto');
  let gainDb = $state(0);
  /** Onda del archivo de la vista previa. */
  let loaded = $state<{ id: string; data: Peaks } | null>(null);
  let waveError = $state<string | null>(null);
  let localWaveHost = $state<HTMLElement | null>(null);
  let localPlayer = $state<HTMLAudioElement | null>(null);
  let localWave: WaveSurfer | null = null;
  let gone = false;
  let lastPicked: string | null = null;

  let files = $derived(listing?.files ?? []);
  // Vista normal: una descarga ya exportada se oculta (sale su exportación). «Solo originales»:
  // sale la descarga y no sus copias.
  let base = $derived(
    originalsOnly ? files.filter((file) => !file.copy) : files.filter((file) => !file.exported),
  );
  let formatSet = $derived(new Set(formatFilter));
  const bySource = (file: FileEntry) => sourceFilter === 'all' || file.source === sourceFilter;
  const byFormat = (file: FileEntry) => formatSet.size === 0 || formatSet.has(file.ext);
  // El filtro y la búsqueda mandan sobre la lista, el «marcar todo» y los contadores.
  let inFilter = $derived(base.filter((file) => bySource(file) && byFormat(file)));
  let formatChips = $derived.by(() => {
    const counts = new Map<string, number>();
    for (const file of base) {
      if (bySource(file)) counts.set(file.ext, (counts.get(file.ext) ?? 0) + 1);
    }
    for (const ext of formatFilter) if (!counts.has(ext)) counts.set(ext, 0);
    return [...counts].sort(
      ([a], [b]) => formatRank(a) - formatRank(b) || a.localeCompare(b),
    );
  });
  let originalsCount = $derived(
    files.filter((file) => !file.copy && bySource(file) && byFormat(file)).length,
  );
  let visible = $derived.by(() => {
    const text = query.trim().toLocaleLowerCase();
    return text
      ? inFilter.filter((file) => `${file.folder}/${file.name}`.toLocaleLowerCase().includes(text))
      : inFilter;
  });
  let sourceBase = $derived(base.filter(byFormat));
  let localCount = $derived(sourceBase.filter((file) => file.source === 'local').length);
  let downloadCount = $derived(sourceBase.length - localCount);
  let chosen = $derived(files.filter((file) => selected[file.id]));
  // Lo marcado que la búsqueda deja fuera sigue contando para las acciones; se avisa.
  let chosenVisible = $derived(visible.filter((file) => selected[file.id]).length);
  let hidden = $derived(chosen.length - chosenVisible);
  let hasFilter = $derived(sourceFilter !== 'all' || formatFilter.length > 0 || originalsOnly);
  let filtered = $derived(query.trim() !== '' || hasFilter);
  let outsideOf = $derived(
    query.trim() !== '' && hasFilter
      ? 'de la búsqueda o del filtro'
      : hasFilter
        ? 'del filtro'
        : 'de la búsqueda',
  );
  let anyAudio = $derived(chosen.some((file) => file.kind === 'audio'));
  let videoBlocked = $derived(anyAudio && VIDEO_FORMATS.some((ext) => ext === format));
  let targetValid = $derived(target !== null && target >= -30 && target <= -5);
  let manual = $derived(volumeMode === 'manual');
  let factor = $derived(manual ? dbToFactor(gainDb) : 1);
  let volumeValid = $derived(manual || targetValid);
  let preview = $derived(chosen.length === 1 ? chosen[0] : null);
  let previewId = $derived(preview?.id ?? null);
  let previewUrl = $derived(
    preview
      ? `/api/${preview.source === 'download' ? 'tracks' : 'local'}/${encodeURIComponent(preview.id)}/media`
      : '',
  );
  let waveData = $derived(loaded && loaded.id === previewId ? loaded.data : null);

  onMount(() => {
    void load();
    void getSettings()
      .then((settings) => (target = settings.target_lufs))
      .catch(() => {
        // queda el valor por defecto
      });
  });

  onDestroy(() => {
    gone = true;
    clearTimeout(progressTimer);
  });

  // Tras exportar, la lista se actualiza sola: lo exportado aparece y la descarga original se oculta.
  // Se relee al terminar cada trabajo y, durante uno largo, como mucho cada PROGRESS_MS.
  const PROGRESS_MS = 5000;
  let exportStates = $derived(
    queue.jobs
      .flatMap((job) => [job, ...(job.retries ?? [])])
      .filter((job) => job.type === 'export')
      .map((job) => ({ key: `${job.id}:${job.done}`, ended: !isActiveStatus(job.status), done: job.done })),
  );
  let seen: Set<string> | null = null;
  let progressTimer: ReturnType<typeof setTimeout> | undefined;
  $effect(() => {
    let ended = false;
    let advanced = false;
    const known = seen ?? new Set<string>();
    for (const state of exportStates) {
      const key = `${state.key}:${state.ended}`;
      if (known.has(key)) continue;
      known.add(key);
      if (state.ended) ended = true;
      else if (state.done > 0) advanced = true;
    }
    const first = seen === null;
    seen = known;
    if (first) return; // lo que ya había al entrar lo trae la primera carga
    if (ended) {
      clearTimeout(progressTimer);
      progressTimer = undefined;
      untrack(() => void load());
    } else if (advanced && progressTimer === undefined) {
      progressTimer = setTimeout(() => {
        progressTimer = undefined;
        void load();
      }, PROGRESS_MS);
    }
  });

  $effect(() => {
    const id = previewId;
    const source = untrack(() => preview?.source);
    waveError = null;
    if (!id) return;
    let active = true;
    (source === 'download' ? getPeaks(id) : getLocalPeaks(id))
      .then((data) => {
        if (active) loaded = { id, data };
      })
      .catch((cause) => {
        if (active) waveError = errorMessage(cause);
      });
    return () => {
      active = false;
    };
  });

  $effect(() => {
    const host = localWaveHost;
    const media = localPlayer;
    const data = waveData;
    if (!host || !media || !data) return;
    const instance = WaveSurfer.create({
      container: host,
      media,
      url: new URL(untrack(() => previewUrl), location.href).href,
      peaks: [data.peaks],
      duration: data.duration,
      height: 96,
      normalize: false,
      barHeight: untrack(() => factor),
      barWidth: 2,
      waveColor: '#6f6685',
      progressColor: '#39ff88',
      cursorColor: '#ffffff',
    });
    localWave = instance;
    return () => {
      media.pause();
      instance.destroy();
      localWave = null;
    };
  });

  // La altura de la onda sigue a la ganancia.
  $effect(() => {
    const barHeight = factor;
    localWave?.setOptions({ barHeight });
  });

  let reading = false;
  let stale = false;

  /** Nunca dos cargas a la vez: lo que cambie durante una se lee con otra más al final. */
  async function load(): Promise<void> {
    stale = true;
    if (reading) return;
    reading = true;
    loading = true;
    while (stale && !gone) {
      stale = false;
      try {
        const next = await listFiles();
        listing = next;
        error = null;
        // Se mira lo marcado ahora: lo que se marcó durante la carga no se pierde.
        const known = new Set(next.files.map((file) => file.id));
        selected = Object.fromEntries(
          Object.entries(selected).filter(([id, value]) => value && known.has(id)),
        );
      } catch (cause) {
        error = errorMessage(cause);
      }
    }
    reading = false;
    loading = false;
  }

  /** Casilla de la cabecera: marca o quita solo lo que se ve (lo que pasa la búsqueda). */
  function markAll(value: boolean): void {
    selected = { ...selected, ...Object.fromEntries(visible.map((file) => [file.id, value])) };
    lastPicked = null;
  }

  function pickFile(file: FileEntry, event: MouseEvent & { currentTarget: HTMLInputElement }): void {
    selected = pickRange(
      visible,
      selected,
      lastPicked,
      file.id,
      event.currentTarget.checked,
      event.shiftKey,
    );
    lastPicked = file.id;
  }

  async function measure(file: FileEntry): Promise<void> {
    measuring = file.id;
    delete failed[file.id];
    try {
      const result = file.source === 'download' ? await measureTrack(file.id) : await measureLocal(file.id);
      measured[file.id] = result.lufs;
    } catch (cause) {
      failed[file.id] = errorMessage(cause);
    } finally {
      measuring = null;
    }
  }

  async function showFile(file: FileEntry): Promise<void> {
    try {
      const result = await showInFolder(file.source === 'download' ? 'track' : 'local', file.id);
      notice = result.opened ? null : `No se pudo abrir la carpeta. Ruta: ${result.path}`;
    } catch (cause) {
      notice = errorMessage(cause);
    }
  }

  async function measureChosen(): Promise<void> {
    measuringAll = true;
    const list = [...chosen];
    measureTotal = list.length;
    measureDone = 0;
    try {
      for (const file of list) {
        // "Detener" o salir de la pantalla cortan el lote.
        if (!measuringAll || gone) {
          break;
        }
        measureName = file.name;
        await measure(file);
        measureDone += 1;
      }
    } finally {
      measureName = null;
      measuringAll = false;
    }
  }

  /** Formato de una descarga al «Conservar formato»: el suyo, o uno equivalente si no es exportable. */
  function keepFormat(file: FileEntry): ExportFormat {
    const known = [...AUDIO_FORMATS, ...VIDEO_FORMATS] as readonly string[];
    if (known.includes(file.ext)) return file.ext as ExportFormat;
    return file.kind === 'video' ? 'mp4' : 'm4a';
  }

  /** Lo ya enviado se desmarca: si el envío falla a medias, reintentar manda solo lo que falta. */
  function unmark(ids: string[]): void {
    const next = { ...selected };
    for (const id of ids) delete next[id];
    selected = next;
  }

  async function send(): Promise<void> {
    if (!volumeValid) {
      sendError = 'El objetivo debe estar entre -30 y -5 LUFS.';
      return;
    }
    sending = true;
    sendError = null;
    const total = chosen.length;
    const volume =
      volumeMode === 'manual'
        ? { mode: 'manual' as const, gain_db: gainDb }
        : { mode: 'auto' as const, target_lufs: target as number };
    // Cada paso es una petición; la lista se arma antes para poder decir cuánto falta.
    const steps: Array<{ ids: string[]; run: () => Promise<unknown> }> = [];
    const own = chosen.filter((file) => file.source === 'local').map((file) => file.id);
    for (let start = 0; start < own.length; start += BATCH) {
      const ids = own.slice(start, start + BATCH);
      const body: LocalExportRequest = { files: ids, format, ...volume };
      steps.push({ ids, run: () => createLocalExport(body) });
    }
    const downloads = chosen.filter((file) => file.source === 'download');
    const byFormat = new Map<ExportFormat, string[]>();
    for (const file of downloads) {
      const fmt = format === 'keep' ? keepFormat(file) : format;
      byFormat.set(fmt, [...(byFormat.get(fmt) ?? []), file.id]);
    }
    for (const [fmt, all] of byFormat) {
      for (let start = 0; start < all.length; start += BATCH) {
        const ids = all.slice(start, start + BATCH);
        steps.push({
          ids,
          run: () =>
            createExport({
              tracks: ids.map((track_id) => ({ track_id })),
              formats: [fmt],
              loudness: { enabled: true, ...volume },
              cover: true,
            }),
        });
      }
    }
    let sent = 0;
    try {
      for (const step of steps) {
        await step.run();
        sent += step.ids.length;
        unmark(step.ids);
      }
      void queue.refresh();
      onQueued();
    } catch (cause) {
      if (sent > 0) {
        void queue.refresh();
        sendError = `Se enviaron ${sent} de ${total}. ${errorMessage(cause)} Los que faltan siguen marcados: pulsa de nuevo para enviarlos.`;
      } else {
        sendError = errorMessage(cause);
      }
    } finally {
      sending = false;
    }
  }
</script>

<section class="screen fit" use:fit>
  <header class="screen-head">
    <h1>Mis archivos</h1>
    <p>Tu música y tus descargas, juntas. Las copias van a tu carpeta de música y no reemplazan nada.</p>
  </header>

  {#if error}
    <div class="banner banner-danger" role="alert">
      <p>{error}</p>
      <div>
        <button class="btn btn-small" type="button" onclick={() => void load()}>
          <Icon name="reload" />Volver a cargar
        </button>
      </div>
    </div>
  {/if}
  {#if notice}
    <div class="banner banner-warn" role="status">{notice}</div>
  {/if}

  {#if listing?.truncated}
    <div class="banner banner-warn" role="status">
      <p>La carpeta es muy grande: solo se muestra una parte ({files.length} archivos).</p>
    </div>
  {/if}

  <div class="local-grid fill">
    <section class="list-panel panel" aria-labelledby="files-heading">
      <div class="list-bar">
        <h2 id="files-heading" class="sr-only">Archivos</h2>
        <div class="search-box">
          <label class="sr-only" for="local-search">Buscar en mis archivos</label>
          <span class="search-ico" aria-hidden="true"><Icon name="search" /></span>
          <input
            id="local-search"
            class="input search"
            type="search"
            placeholder="Nombre o carpeta"
            bind:value={query}
          />
        </div>
        <button use:tip={"Recargar lista: vuelve a leer la carpeta de música"} class="btn btn-small btn-icon" type="button" aria-label="Recargar lista" onclick={() => void load()} disabled={loading}>
          <Icon name={loading ? 'spinner' : 'reload'} />
        </button>
        <p class="count muted" aria-live="polite">
          {visible.length} {visible.length === 1 ? 'archivo' : 'archivos'}
        </p>
      </div>

      <fieldset class="source-filter">
        <legend class="sr-only">Mostrar</legend>
        {#each [['all', 'Todo', sourceBase.length], ['local', 'Mi música', localCount], ['download', 'Descargadas', downloadCount]] as const as [value, label, count] (value)}
          <label class="filter-chip" class:on={sourceFilter === value}>
            <input type="radio" name="local-source" {value} bind:group={sourceFilter} />
            <span>{label}</span>
            <span class="filter-count mono faint">{count}</span>
          </label>
        {/each}
        <label class="filter-chip" class:on={originalsOnly}>
          <input
            type="checkbox"
            checked={originalsOnly}
            onchange={(event) => setOriginals(event.currentTarget.checked)}
          />
          <span>Solo originales</span>
          <span class="filter-count mono faint">{originalsCount}</span>
        </label>
      </fieldset>

      {#if formatChips.length > 1 || formatFilter.length > 0}
        <fieldset class="source-filter format-filter">
          <legend class="sr-only">Formato</legend>
          <label class="filter-chip" class:on={formatFilter.length === 0}>
            <input
              type="checkbox"
              checked={formatFilter.length === 0}
              onchange={() => (formatFilter = [])}
            />
            <span>Todos</span>
          </label>
          {#each formatChips as [ext, count] (ext)}
            <label class="filter-chip" class:on={formatSet.has(ext)}>
              <input type="checkbox" checked={formatSet.has(ext)} onchange={() => toggleFormat(ext)} />
              <span>{ext.toUpperCase()}</span>
              <span class="filter-count mono faint">{count}</span>
            </label>
          {/each}
        </fieldset>
      {/if}

      {#if visible.length > 0}
        <div class="list-sel">
          <SelectAll
            total={visible.length}
            count={chosenVisible}
            {filtered}
            hint={filtered
              ? 'Marca o quita los archivos que se ven con la búsqueda y el filtro'
              : 'Marca o quita todos los archivos de la lista'}
            onToggle={markAll}
          />
          <p class="sel-count muted" aria-live="polite">
            {chosen.length} {chosen.length === 1 ? 'marcado' : 'marcados'}{hidden > 0
              ? ` (${hidden} fuera ${outsideOf})`
              : ''}
          </p>
        </div>
      {/if}

      <div class="list-scroll scroll-y" data-scroll-main>
      {#if listing && !listing.exists}
        <div class="list-state">
          <Icon name="folder" size={48} />
          <h3>No existe la carpeta de música</h3>
          <p class="muted">Créala o revisa dónde está en Ajustes.</p>
          {#if onOpenSettings}
            <button class="btn btn-small" type="button" onclick={onOpenSettings}><Icon name="settings" />Abrir Ajustes</button>
          {/if}
        </div>
      {:else if visible.length === 0}
        <div class="list-state">
          {#if loading && !listing}
            <p class="muted"><Icon name="spinner" size={16} /> Buscando…</p>
          {:else if query.trim() || (listing && files.length > 0 && hasFilter)}
            <Icon name="search" size={48} />
            <h3>Sin resultados</h3>
            <p class="muted">Prueba otra búsqueda o cambia el filtro.</p>
          {:else if listing}
            <Icon name="music" size={48} />
            <h3>Todavía no hay archivos</h3>
            <p class="muted">Copia música a tu carpeta o descarga algo en Link, y recarga la lista.</p>
          {/if}
        </div>
      {:else}
        <ul class="files rows">
          {#each visible as file (file.id)}
            <li class="file row row-flat">
              <label class="check row-check">
                <input
                  type="checkbox"
                  checked={Boolean(selected[file.id])}
                  onclick={(event) => pickFile(file, event)}
                  use:tip={"Marca este archivo. Mayús+clic marca un tramo"}
                  aria-label={`Seleccionar ${file.name}`}
                />
              </label>
              <div class="row-name">
                <p class="row-title" title={file.name}>{file.name}</p>
                <p class="row-sub muted">
                  {#if file.source === 'download'}
                    <span class="chip chip-done badge" use:tip={"Viene de tu Biblioteca. Si exportas una copia, aquí saldrá solo la copia"}>Descargada</span>
                    {file.channel ?? 'Biblioteca'}
                  {:else}
                    {file.folder || 'Carpeta principal'}
                  {/if}
                </p>
              </div>
              <div class="row-tags">
                <span class="chip row-kind">{file.ext.toUpperCase()}</span>
                <span class="row-num mono faint">{formatBytes(file.size)}</span>
                <span class="lufs-cell">
                  {#if file.id in measured}
                    <span class="lufs mono">
                      {measured[file.id] === null ? 'Silencio' : `${measured[file.id]} LUFS`}
                    </span>
                  {:else}
                    <button use:tip={"Calcula el volumen de este archivo"}
                      class="btn btn-small"
                      type="button"
                      onclick={() => void measure(file)}
                      disabled={measuring !== null || measuringAll}
                      aria-label={`Medir volumen de ${file.name}`}
                    >
                      <Icon name={measuring === file.id ? 'spinner' : 'speed'} />{measuring === file.id ? 'Midiendo…' : 'Medir'}
                    </button>
                  {/if}
                </span>
              </div>
              <div class="row-actions">
                <button
                  class="btn btn-icon"
                  type="button"
                  use:tip={"Abre la carpeta donde está este archivo"}
                  aria-label={`Mostrar en carpeta ${file.name}`}
                  onclick={() => void showFile(file)}
                >
                  <Icon name="folder" />
                </button>
              </div>
              {#if failed[file.id]}
                <p class="error-text row-wide" role="alert">{failed[file.id]}</p>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
      </div>
    </section>

    <aside class="side panel" aria-labelledby="level-heading">
      <h2 id="level-heading"><Icon name="volume" />Volumen</h2>
      <p class="muted">
        {chosen.length} {chosen.length === 1 ? 'archivo marcado' : 'archivos marcados'}
      </p>

      {#if measuringAll}
        <button class="btn btn-small" type="button" onclick={() => (measuringAll = false)}>
          <Icon name="stop" />Detener medición
        </button>
        <div class="measure-progress">
          <EnergyBar value={measureTotal > 0 ? measureDone / measureTotal : null} label="Progreso de la medición" />
          <p class="muted" aria-live="polite">Midiendo {Math.min(measureDone + 1, measureTotal)} de {measureTotal}{#if measureName}: <span class="measure-name">{measureName}</span>{/if}</p>
        </div>
      {:else}
        <button use:tip={"Calcula el volumen de los archivos marcados"}
          class="btn btn-small"
          type="button"
          onclick={() => void measureChosen()}
          disabled={chosen.length === 0 || measuring !== null}
        >
          <Icon name="speed" />Medir marcados
        </button>
      {/if}

      {#if preview}
        {#key preview.id}
          <p class="muted preview-name">Vista previa: {preview.name}</p>
          <!-- svelte-ignore a11y_media_has_caption -->
          <audio
            class="local-preview"
            controls
            preload="metadata"
            bind:this={localPlayer}
            use:previewGain={{ factor, onBlocked: (value) => (gainBlocked = value) }}
            src={previewUrl}
          ></audio>
          {#if gainBlocked}
            <p class="banner banner-warn" role="status">
              La escucha previa no puede subir el volumen en este navegador. La exportación sí aplica la ganancia.
            </p>
          {/if}
          {#if waveError}
            <p class="banner banner-warn" role="status">Sin onda: {waveError}</p>
          {:else}
            <div class="wave-wrap">
              <div class="wave" bind:this={localWaveHost} role="img" aria-label="Onda de audio"></div>
              {#if manual && waveData}
                <VolumeLine bind:gainDb />
              {/if}
            </div>
            {#if !waveData}
              <p class="muted"><Icon name="spinner" size={16} /> Calculando la onda…</p>
            {/if}
          {/if}
        {/key}
      {:else if chosen.length > 1}
        <p class="muted">Vista previa disponible con un solo archivo marcado.</p>
      {/if}

      <fieldset class="volume-mode">
        <legend>Modo de volumen</legend>
        <label class="check">
          <input type="radio" name="local-volume-mode" value="auto" bind:group={volumeMode} />
          <span>Automático (igualar a LUFS)</span>
        </label>
        <label class="check">
          <input type="radio" name="local-volume-mode" value="manual" bind:group={volumeMode} />
          <span>Manual (dB)</span>
        </label>
      </fieldset>

      {#if volumeMode === 'auto'}
        <div class="field">
          <label for="local-target">Objetivo (LUFS)</label>
          <input
            id="local-target"
            class="input"
            type="number"
            min="-30"
            max="-5"
            step="0.5"
            bind:value={target}
          />
        </div>
      {:else}
        <GainField id="local-gain" bind:gainDb peakDb={waveData?.peak_db ?? null} />
        {#if gainDb > 0 && chosen.length > 1}
          <p class="banner banner-warn" role="status">
            No se revisó el pico de los marcados: con ganancia positiva pueden saturar.
          </p>
        {/if}
      {/if}

      <div class="field">
        <label for="local-format">Formato</label>
        <select id="local-format" class="select" bind:value={format}>
          <option value="keep">Conservar el formato</option>
          <optgroup label="Audio">
            {#each AUDIO_FORMATS as ext (ext)}
              <option value={ext}>{ext.toUpperCase()}</option>
            {/each}
          </optgroup>
          <optgroup label="Video">
            {#each VIDEO_FORMATS as ext (ext)}
              <option value={ext} disabled={anyAudio}>{ext.toUpperCase()}</option>
            {/each}
          </optgroup>
        </select>
      </div>

      <p class="faint hint">
        Las copias van junto al original si es tuyo, o a la carpeta principal si es una descarga.
        Nunca reemplazan un archivo: si el nombre existe, se agrega (2).
        {#if chosen.length > BATCH}Se enviarán en lotes de {BATCH}.{/if}
      </p>
      {#if videoBlocked}
        <p class="error-text">Hay archivos de audio marcados: no se pueden pasar a video.</p>
      {/if}

      <div class="side-foot">
      <button use:tip={"Ajusta el volumen de los archivos marcados y crea copias nuevas"}
        class="btn btn-primary"
        type="button"
        onclick={() => void send()}
        disabled={chosen.length === 0 || sending || videoBlocked || !volumeValid}
      >
        <Icon name={sending ? 'spinner' : 'volume'} />
        {#if sending}
          Enviando…
        {:else if chosen.length > 0}
          Igualar {chosen.length} {chosen.length === 1 ? 'archivo' : 'archivos'}
        {:else}
          Igualar volumen
        {/if}
      </button>

      {#if sendError}
        <p class="error-text" role="alert">{sendError}</p>
      {/if}
      </div>
    </aside>
  </div>
</section>

<style>
  .local-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 22rem;
    gap: 1.25rem;
    align-items: start;
  }

  .list-state {
    padding: 2rem 1.25rem;
    display: grid;
    gap: 0.35rem;
    justify-items: start;
  }

  .list-state h3,
  .side h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  /* casilla | nombre | tipo | tamaño | LUFS | acciones */
  .file {
    --cols: auto minmax(0, 1fr) 4.2rem 4.6rem 6.5rem 2.25rem;
    /* Miles de filas: solo se dibujan las visibles. */
    content-visibility: auto;
    contain-intrinsic-block-size: auto 3.8rem;
  }

  .source-filter {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    border: 0;
    margin: 0;
    padding: 0.75rem 1rem 0.6rem;
  }

  .filter-chip {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    min-height: 2.25rem;
    padding: 0 0.7rem;
    border: 2px solid var(--line-soft);
    background: var(--bg-raised);
    cursor: pointer;
    font-size: var(--fs-sm);
  }

  /* Táctil: objetivo de 44 px (el radio invisible cubre todo el chip). */
  @media (pointer: coarse) {
    .filter-chip {
      min-height: 2.75rem;
    }
  }

  .filter-chip.on {
    border-color: var(--ok);
    color: var(--ok);
  }

  /* El radio queda en el árbol de accesibilidad y recibe el foco; el borde lo muestra. */
  .filter-chip input {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    margin: 0;
    opacity: 0;
    cursor: pointer;
  }

  .filter-chip:has(input:focus-visible) {
    outline: 3px solid var(--ok);
    outline-offset: 2px;
  }

  .format-filter {
    padding-top: 0;
  }

  .filter-count {
    font-size: var(--fs-xs);
  }

  .badge {
    margin-inline-end: 0.4rem;
  }

  .lufs-cell {
    display: flex;
    justify-content: flex-end;
    min-width: 0;
  }

  span.lufs {
    color: var(--ok);
    font-size: var(--fs-sm);
    white-space: nowrap;
  }

  .side {
    display: grid;
    gap: 0.75rem;
    padding: 1rem 1rem 0;
    position: sticky;
    top: calc(var(--header-h) + var(--subnav-h) + 1.25rem);
    max-height: calc(
      100dvh - var(--header-h) - var(--subnav-h) - var(--dock-h) - 2.5rem
    );
    overflow-y: auto;
    overscroll-behavior: contain;
    scroll-padding-block: 0.75rem 5rem;
  }

  .side .select {
    width: 100%;
  }

  .local-preview {
    width: 100%;
  }

  .preview-name {
    font-size: var(--fs-xs);
    overflow-wrap: anywhere;
  }

  .measure-progress {
    display: grid;
    gap: 0.35rem;
    margin-top: 0.5rem;
  }

  .measure-progress p {
    margin: 0;
  }

  .measure-name {
    overflow-wrap: anywhere;
  }

  .wave-wrap {
    position: relative;
    isolation: isolate;
  }

  .wave {
    min-height: 96px;
    background: var(--bg-raised);
    border: 2px solid var(--line-soft);
  }

  .volume-mode {
    display: grid;
    gap: 0.45rem;
    border: 1px solid var(--line-soft);
    padding: 0.65rem;
  }

  .hint {
    font-size: var(--fs-xs);
  }

  /* Escritorio: la cuadrícula ocupa el alto libre; solo se desplaza la lista (con su
     cabecera fija) y, aparte, el panel de volumen. */
  @media (min-width: 1181px) {
    .local-grid {
      min-height: 14rem;
      align-items: stretch;
    }

    .list-panel {
      display: flex;
      flex-direction: column;
      min-height: 0;
      overflow: hidden;
    }

    .list-panel > .list-bar,
    .list-panel > .list-sel {
      flex: none;
    }

    .list-scroll {
      flex: 1 1 0;
      min-height: 0;
    }

    .side {
      position: static;
      max-height: none;
      min-height: 0;
    }
  }

  @media (max-width: 1180px) {
    .local-grid {
      grid-template-columns: minmax(0, 1fr);
    }

    .side {
      position: static;
      max-height: none;
      overflow-y: visible;
    }
  }
</style>
