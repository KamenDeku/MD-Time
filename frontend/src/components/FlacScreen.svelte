<script lang="ts">
  import Icon from './Icon.svelte';
  import { fit } from '../lib/fit';
  import { tip } from '../lib/tooltip';
  import { onDestroy, onMount } from 'svelte';
  import {
    cancelFlacSearch,
    cancelJob,
    createFlacJob,
    errorMessage,
    getFlacCandidates,
    getFlacSearch,
    getJob,
    listFlac,
    safeHttpUrl,
    searchFlac,
    uploadFlacCover,
    type FlacCandidate,
    type FlacFile,
    type FlacJobFile,
  } from '../lib/api';
  import { formatBytes } from '../lib/format';
  import { queue } from '../lib/queue.svelte';
  import { pickRange } from '../lib/select';
  import Dialog from './Dialog.svelte';
  import SelectAll from './SelectAll.svelte';

  const PAGE = 100;
  const CANDIDATE_PAGE = 20;
  const MAX_SEARCH = 500; // límite de /flac/search y /flac/candidates
  const MAX_APPLY = 2000; // límite de /flac/jobs
  const FORMATS = ['wav', 'mp3', 'm4a', 'flac'] as const;
  const FIELDS = [
    ['title', 'Título'],
    ['artist', 'Artista'],
    ['album', 'Álbum / origen'],
    ['album_artist', 'Artista del álbum / canal'],
    ['comment', 'Comentario / enlace'],
  ] as const;
  // Lo que rellena un candidato: origen, canal y enlace.
  const OWN_FIELDS = FIELDS.slice(2);
  type Field = (typeof FIELDS)[number][0];
  type Values = Record<Field, string>;
  interface Pick {
    video_id: string;
    values: Values;
    auto: Values; // lo que puso el candidato: solo eso se puede sustituir
  }
  const empty = (): Values => ({ title: '', artist: '', album: '', album_artist: '', comment: '' });

  let listing = $state<Awaited<ReturnType<typeof listFlac>> | null>(null);
  let query = $state('');
  let formatFilter = $state<string[]>([]);
  let selected = $state<Record<string, boolean>>({});
  let page = $state(0);
  let loading = $state(false);
  let error = $state<string | null>(null);
  let notice = $state<string | null>(null);
  let shared = $state<Values>(empty());
  let coverId = $state<string | null>(null);
  let candidates = $state<Record<string, { origin: string | null; items: FlacCandidate[] }>>({});
  let candidatePage = $state(0);
  let picks = $state<Record<string, Pick>>({});
  let searching = $state(false);
  let searchState = $state<Awaited<ReturnType<typeof getFlacSearch>> | null>(null);
  let applying = $state(false);
  let confirming = $state(false);
  let jobId = $state<string | null>(null);
  let jobProgress = $state<{ done: number; total: number; percent: number } | null>(null);
  let summary = $state<{
    converted: number;
    updated: number;
    cancelled: number;
    skipped: Array<{ label: string; reason: string }>;
    failed: Array<{ label: string; reason: string }>;
  } | null>(null);
  let uploadInput = $state<HTMLInputElement | null>(null);
  let loadRun = 0;
  let typing: ReturnType<typeof setTimeout> | undefined;
  let gone = false;
  let lastPicked: string | null = null;

  let files = $derived(listing?.files ?? []);
  let chosen = $derived(files.filter((file) => selected[file.id]));
  let filtered = $derived(query.trim() !== '' || formatFilter.length > 0);
  let converting = $derived(chosen.filter((file) => file.ext !== 'flac').length);
  let pages = $derived(Math.max(1, Math.ceil(files.length / PAGE)));
  let shownPage = $derived(Math.min(page, pages - 1));
  let shown = $derived(files.slice(shownPage * PAGE, (shownPage + 1) * PAGE));
  let searched = $derived(chosen.filter((file) => candidates[file.id]));
  let candidatePages = $derived(Math.max(1, Math.ceil(searched.length / CANDIDATE_PAGE)));
  let shownCandidatePage = $derived(Math.min(candidatePage, candidatePages - 1));
  let sharedSet = $derived(FIELDS.filter(([key]) => shared[key].trim()));
  let ownCovers = $derived(coverId ? 0 : chosen.filter((file) => picks[file.id]?.video_id).length);
  let percent = $derived(jobProgress?.percent ?? 0);

  async function load(): Promise<void> {
    const run = ++loadRun;
    loading = true;
    error = null;
    try {
      const result = await listFlac(query, formatFilter);
      if (run !== loadRun) return; // llegó tarde: ya hay otra búsqueda
      listing = result;
      // Lo que deja de verse se desmarca: nunca se aplica nada a archivos ocultos.
      const known = new Set(result.files.map((file) => file.id));
      selected = Object.fromEntries(
        Object.entries(selected).filter(([id, value]) => value && known.has(id)),
      );
      page = 0;
    } catch (cause) {
      if (run === loadRun) error = errorMessage(cause);
    } finally {
      if (run === loadRun) loading = false;
    }
  }

  function search(): void {
    clearTimeout(typing);
    loadRun += 1;
    loading = true;
    typing = setTimeout(() => void load(), 250);
  }

  function toggleFormat(ext: string): void {
    formatFilter = formatFilter.includes(ext)
      ? formatFilter.filter((value) => value !== ext)
      : [...formatFilter, ext];
    void load();
  }

  function mark(list: FlacFile[], value: boolean): void {
    selected = { ...selected, ...Object.fromEntries(list.map((file) => [file.id, value])) };
    lastPicked = null;
  }

  /** Mayús+clic marca el tramo dentro de la página que se ve. */
  function pickFile(file: FlacFile, event: MouseEvent & { currentTarget: HTMLInputElement }): void {
    selected = pickRange(
      shown,
      selected,
      lastPicked,
      file.id,
      event.currentTarget.checked,
      event.shiftKey,
    );
    lastPicked = file.id;
  }

  function clearMetadata(): void {
    shared = empty();
    coverId = null;
    picks = {};
    notice = null;
  }

  async function findCovers(): Promise<void> {
    const ids = chosen.map((file) => file.id);
    if (ids.length === 0 || ids.length > MAX_SEARCH) return;
    searching = true;
    error = null;
    notice = null;
    searchState = null;
    try {
      searchState = await searchFlac(ids);
      while (searchState.status === 'running' && !gone) {
        await new Promise((resolve) => setTimeout(resolve, 300));
        searchState = await getFlacSearch();
      }
      if (searchState.status !== 'done') notice = searchState.message;
      const result = await getFlacCandidates(ids);
      candidates = {
        ...candidates,
        ...Object.fromEntries(
          result.files
            .filter((file) => file.searched)
            .map((file) => [file.id, { origin: file.origin, items: file.candidates }]),
        ),
      };
      candidatePage = 0;
    } catch (cause) {
      error = errorMessage(cause);
    } finally {
      searching = false;
    }
  }

  async function stopSearch(): Promise<void> {
    try {
      await cancelFlacSearch();
    } catch (cause) {
      error = errorMessage(cause);
    }
  }

  /** Volver a pulsar el elegido lo quita. Lo escrito a mano se conserva siempre. */
  function chooseCandidate(file: FlacFile, candidate: FlacCandidate): void {
    const before = picks[file.id];
    const off = before?.video_id === candidate.video_id;
    const auto = empty();
    if (!off) {
      auto.album = candidates[file.id]?.origin ?? '';
      auto.album_artist = candidate.channel;
      auto.comment = candidate.url;
    }
    const values = empty();
    for (const [key] of OWN_FIELDS) {
      const typed = before && before.values[key] !== before.auto[key];
      values[key] = typed ? before.values[key] : auto[key];
    }
    picks = { ...picks, [file.id]: { video_id: off ? '' : candidate.video_id, values, auto } };
  }

  async function uploadCover(event: Event): Promise<void> {
    const file = (event.currentTarget as HTMLInputElement).files?.[0];
    if (!file) return;
    error = null;
    try {
      coverId = (await uploadFlacCover(file)).cover_id;
    } catch (cause) {
      error = errorMessage(cause);
    } finally {
      if (uploadInput) uploadInput.value = '';
    }
  }

  function makeSpecs(): FlacJobFile[] {
    return chosen.map((file) => {
      const spec: FlacJobFile = { id: file.id };
      const pick = picks[file.id];
      for (const [key] of FIELDS) {
        const value = shared[key].trim() || pick?.values[key].trim();
        if (value) spec[key] = value;
      }
      // Una sola portada por archivo: la imagen subida manda sobre la miniatura.
      if (coverId) spec.cover_id = coverId;
      else if (pick?.video_id) spec.video_id = pick.video_id;
      return spec;
    });
  }

  async function apply(): Promise<void> {
    const specs = makeSpecs();
    confirming = false;
    applying = true;
    error = null;
    summary = null;
    jobId = null;
    jobProgress = null;
    try {
      const job = await createFlacJob(specs);
      jobId = job.job_id;
      jobProgress = { done: 0, total: specs.length, percent: 0 };
      void queue.refresh();
      await pollJob(job.job_id);
    } catch (cause) {
      error = errorMessage(cause);
    } finally {
      applying = false;
    }
  }

  async function pollJob(id: string): Promise<void> {
    while (!gone) {
      const detail = await getJob(id);
      const by = (status: string) => detail.items.filter((item) => item.status === status);
      const done = detail.items.filter(
        (item) => item.status !== 'queued' && item.status !== 'running',
      ).length;
      jobProgress = {
        done,
        total: detail.total,
        percent: detail.total ? Math.round((done / detail.total) * 100) : 0,
      };
      if (['done', 'failed', 'cancelled'].includes(detail.status)) {
        const reasons = (status: string) =>
          by(status).map((item) => ({ label: item.label, reason: item.error ?? 'Sin detalle' }));
        const updated = by('done').filter((item) => /\.flac$/i.test(item.label)).length;
        summary = {
          converted: by('done').length - updated,
          updated,
          cancelled: by('cancelled').length,
          skipped: reasons('skipped'),
          failed: reasons('failed'),
        };
        // Lote terminado: la siguiente tanda empieza sin nada marcado ni escrito.
        if (detail.status === 'done') {
          selected = {};
          candidates = {};
          clearMetadata();
        }
        await load();
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 350));
    }
  }

  async function cancelConversion(): Promise<void> {
    if (!jobId) return;
    try {
      await cancelJob(jobId);
    } catch (cause) {
      error = errorMessage(cause);
    }
  }

  onMount(() => void load());
  onDestroy(() => {
    gone = true;
    clearTimeout(typing);
    if (searching) void cancelFlacSearch().catch(() => {});
  });
</script>

<section class="screen fit" use:fit>
  <header class="screen-head">
    <h1>FLAC y portadas</h1>
    <p>Pasa WAV, MP3 y M4A a FLAC y completa sus datos. Los MP4 no se tocan.</p>
  </header>

  {#if error}<div class="banner banner-danger" role="alert">{error}</div>{/if}
  {#if listing?.truncated}
    <div class="banner banner-warn" role="status">Carpeta muy grande: solo se muestra una parte.</div>
  {/if}
  {#if listing && !listing.exists}
    <div class="banner banner-warn" role="status">No existe la carpeta {listing.folder}.</div>
  {/if}

  <div class="flac-layout fill">
    <section class="panel flac-list" aria-labelledby="flac-files-heading">
      <div class="list-bar">
        <h2 id="flac-files-heading" class="sr-only">Archivos para convertir</h2>
        <div class="search-box">
          <label class="sr-only" for="flac-search">Buscar archivos</label>
          <span class="search-ico" aria-hidden="true"><Icon name="search" /></span>
          <input id="flac-search" class="input search" type="search" placeholder="Nombre o carpeta" bind:value={query} oninput={search} />
        </div>
        <p class="count muted" aria-live="polite">{files.length} {files.length === 1 ? 'resultado' : 'resultados'}</p>
      </div>
      <div class="list-filters" role="group" aria-label="Filtrar por formato">
        {#each FORMATS as ext}
          <button class="btn btn-small" class:btn-primary={formatFilter.includes(ext)} type="button" aria-pressed={formatFilter.includes(ext)} onclick={() => toggleFormat(ext)}>
            {ext.toUpperCase()} ({listing?.counts[ext] ?? 0})
          </button>
        {/each}
        <span class="faint"><Icon name="info" size={16} />Al filtrar se desmarca lo que no se ve.</span>
      </div>
      {#if files.length > 0}
        <div class="list-sel">
          <SelectAll
            total={files.length}
            count={chosen.length}
            {filtered}
            disabled={loading}
            hint={filtered
              ? `Marca o quita los ${files.length} archivos que pasan la búsqueda y el filtro, de todas las páginas`
              : `Marca o quita los ${files.length} archivos, de todas las páginas`}
            onToggle={(checked) => mark(files, checked)}
          />
          <p class="sel-count muted" aria-live="polite">{chosen.length} {chosen.length === 1 ? 'marcado' : 'marcados'}</p>
          <div class="sel-actions" role="group" aria-label="Marcar por páginas">
            <button class="btn btn-small" type="button" onclick={() => mark(shown, true)}><Icon name="checkbox-on" />Marcar página</button>
          </div>
        </div>
      {/if}
      {#if loading && !listing}
        <p class="list-state muted"><Icon name="spinner" size={16} /> Buscando…</p>
      {:else if shown.length === 0}
        <p class="list-state muted">No hay archivos con este filtro.</p>
      {:else}
        <div class="list-scroll scroll-y" data-scroll-main>
        <ul class="files rows">
          {#each shown as file (file.id)}
            <li class="file row row-flat">
              <label class="check row-check">
                <input type="checkbox" checked={Boolean(selected[file.id])} aria-label={`Seleccionar ${file.name}`} use:tip={"Marca este archivo. Mayús+clic marca un tramo"} onclick={(event) => pickFile(file, event)} />
              </label>
              <div class="row-name"><p class="row-title" title={file.name}>{file.name}</p><p class="row-sub muted">{file.folder || 'Carpeta principal'}</p></div>
              <div class="row-tags">
                <span class="chip row-kind">{file.ext.toUpperCase()}</span><span class="row-num mono faint">{formatBytes(file.size)}</span>
              </div>
            </li>
          {/each}
        </ul>
        </div>
        <nav class="pagination list-pages" aria-label="Páginas de archivos">
          <button class="btn btn-small" type="button" disabled={shownPage === 0} onclick={() => (page -= 1)}><Icon name="arrow-left" />Anterior</button>
          <span class="muted">Página {shownPage + 1} de {pages}</span>
          <button class="btn btn-small" type="button" disabled={shownPage >= pages - 1} onclick={() => (page += 1)}>Siguiente<Icon name="arrow-right" /></button>
        </nav>
      {/if}
    </section>

    <aside class="panel flac-side" aria-labelledby="flac-edit-heading">
      <h2 id="flac-edit-heading"><Icon name="image" />Portada y metadatos</h2>
      <p class="muted">{chosen.length} archivos marcados. Nada se aplica sin confirmar.</p>
      <p class="faint"><Icon name="globe" size={16} />Buscar envía a YouTube el nombre de cada archivo marcado.</p>
      <div class="action-row">
        {#if searching}
          <button class="btn btn-small btn-danger" type="button" onclick={() => void stopSearch()}><Icon name="close" />Cancelar búsqueda</button>
        {:else}
          <button use:tip={"Busca en YouTube la canción de cada archivo marcado para sacar su portada"} class="btn btn-small" type="button" onclick={() => void findCovers()} disabled={chosen.length === 0 || chosen.length > MAX_SEARCH}><Icon name="search" />Buscar en YouTube</button>
        {/if}
        <button use:tip={"Elige una imagen de tu equipo como portada"} class="btn btn-small" type="button" onclick={() => uploadInput?.click()}><Icon name="upload" />Subir imagen</button>
        <input class="sr-only" type="file" tabindex="-1" aria-label="Imagen de portada" accept="image/jpeg,image/png,image/webp" bind:this={uploadInput} onchange={(event) => void uploadCover(event)} />
      </div>
      {#if chosen.length > MAX_SEARCH}
        <p class="muted">La búsqueda admite hasta {MAX_SEARCH} archivos a la vez.</p>
      {/if}
      {#if searching && searchState}
        <p class="muted" role="status">Buscando {searchState.done} de {searchState.total} ({Math.round(searchState.progress * 100)}%)…</p>
      {/if}
      {#if coverId}
        <div class="own-cover">
          <img src={`/api/flac/cover/${coverId}`} alt="Portada subida" />
          <p class="muted">Se pondrá en todos los marcados, en lugar de las miniaturas.</p>
          <button class="btn btn-small" type="button" onclick={() => (coverId = null)}><Icon name="trash" />Quitar imagen</button>
        </div>
      {/if}
      {#if searched.length > 0}
        <div class="candidate-list">
          <h3>Candidatos</h3>
          {#each searched.slice(shownCandidatePage * CANDIDATE_PAGE, (shownCandidatePage + 1) * CANDIDATE_PAGE) as file (file.id)}
            <div class="candidate-file" role="group" aria-label={`Candidatos de ${file.name}`}>
              <h4>{file.name}</h4>
              {#each candidates[file.id].items as candidate (candidate.video_id)}
                {@const on = picks[file.id]?.video_id === candidate.video_id}
                <button use:tip={"Usa este video para la portada y los datos del archivo"} class="candidate" class:is-selected={on} aria-pressed={on} type="button" onclick={() => chooseCandidate(file, candidate)}>
                  {#if safeHttpUrl(candidate.thumbnail)}<img src={safeHttpUrl(candidate.thumbnail) ?? undefined} alt="" loading="lazy" />{/if}
                  <span><strong>{candidate.title}</strong><small>{candidate.channel}</small></span>
                </button>
              {:else}
                <p class="faint">Sin resultados.</p>
              {/each}
              {#if picks[file.id]}
                {#each OWN_FIELDS as [key, label] (key)}
                  <label class="field"><span class="field-label">{label}</span><input class="input" maxlength="300" bind:value={picks[file.id].values[key]} /></label>
                {/each}
              {/if}
            </div>
          {/each}
          {#if candidatePages > 1}
            <nav class="pagination" aria-label="Páginas de candidatos">
              <button class="btn btn-small" type="button" disabled={shownCandidatePage === 0} onclick={() => (candidatePage = shownCandidatePage - 1)}><Icon name="arrow-left" />Anteriores</button>
              <span class="muted">{shownCandidatePage + 1} de {candidatePages}</span>
              <button class="btn btn-small" type="button" disabled={shownCandidatePage >= candidatePages - 1} onclick={() => (candidatePage = shownCandidatePage + 1)}>Siguientes<Icon name="arrow-right" /></button>
            </nav>
          {/if}
        </div>
      {/if}
      <h3>Para todos los marcados</h3>
      <p class="faint">Se escribe igual en cada archivo. Vacío: el del candidato o el que ya tenga.</p>
      {#each FIELDS as [key, label] (key)}
        <div class="field"><label for={`flac-${key}`}>{label}</label><input id={`flac-${key}`} class="input" maxlength="300" bind:value={shared[key]} /></div>
      {/each}
      {#if notice}<p class="muted" role="status">{notice}</p>{/if}
      {#if jobProgress}
        <p role="status">Avance: {jobProgress.done} de {jobProgress.total} ({percent}%)</p>
        <progress max="100" value={percent} aria-label="Avance de conversión"></progress>
        {#if applying}<button class="btn btn-small btn-danger" type="button" onclick={() => void cancelConversion()}><Icon name="close" />Cancelar conversión</button>{/if}
      {/if}
      {#if summary}
        <div class="banner banner-ok" role="status">
          <strong>Resumen</strong>
          <span>{summary.converted} convertidos, {summary.skipped.length} omitidos{summary.updated ? `, ${summary.updated} actualizados` : ''}{summary.failed.length ? `, ${summary.failed.length} con error` : ''}{summary.cancelled ? `, ${summary.cancelled} cancelados` : ''}.</span>
          {#if summary.skipped.length || summary.failed.length}
            <ul>{#each [...summary.failed, ...summary.skipped] as item}<li>{item.label}: {item.reason}</li>{/each}</ul>
          {/if}
        </div>
      {/if}
      {#if chosen.length > MAX_APPLY}
        <p class="muted">Se pueden aplicar hasta {MAX_APPLY} archivos a la vez.</p>
      {/if}
      <div class="side-foot">
      <button use:tip={"Muestra lo que cambiará antes de aplicar"} class="btn btn-primary" type="button" onclick={() => (confirming = true)} disabled={chosen.length === 0 || chosen.length > MAX_APPLY || applying || loading || searching}><Icon name="check" />Revisar y aplicar</button>
      <button use:tip={"Borra título, artista y demás datos de los archivos marcados"} class="btn btn-small" type="button" onclick={clearMetadata} disabled={applying}><Icon name="eraser" />Limpiar metadatos</button>
      </div>
    </aside>
  </div>
</section>

<Dialog open={confirming} title="Confirmar conversión irreversible" onClose={() => (confirming = false)}>
  <p>Se convertirán {converting} archivos a FLAC. Los originales WAV/MP3/M4A SE ELIMINAN después de verificar el FLAC nuevo y no se puede deshacer.</p>
  {#if chosen.length > converting}
    <p>{chosen.length - converting} archivos ya son FLAC: no se recodifican, solo se cambian sus metadatos, y tampoco se puede deshacer.</p>
  {/if}
  <p>MP3 y M4A no sonarán mejor y ocuparán más espacio. Se perderán las puntuaciones (POPM) y los datos sin equivalente en FLAC.</p>
  {#if sharedSet.length}
    <div>
      <p>Se escribirá igual en los {chosen.length} archivos:</p>
      <ul class="shared">{#each sharedSet as [key, label] (key)}<li>{label}: {shared[key].trim()}</li>{/each}</ul>
    </div>
  {/if}
  {#if coverId}<p>La imagen subida se pondrá en los {chosen.length} archivos.</p>{/if}
  {#if ownCovers}<p>{ownCovers} archivos llevarán la miniatura que elegiste.</p>{/if}
  <p>Espacio libre: {formatBytes(listing?.free ?? 0)}.</p>
  <div class="dialog-actions">
    <!-- El primero recibe el foco: Enter no convierte. -->
    <button class="btn" type="button" onclick={() => (confirming = false)}><Icon name="close" />Cancelar</button>
    <button use:tip={"Convierte los archivos marcados a la calidad elegida"} class="btn btn-danger" type="button" onclick={() => void apply()}><Icon name="warn" />Confirmar conversión</button>
  </div>
</Dialog>

<style>
  .flac-layout { display: grid; grid-template-columns: minmax(0, 1fr) 24rem; gap: 1.25rem; align-items: start; }
  .flac-list, .flac-side { min-width: 0; }
  .action-row, .pagination, .dialog-actions { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; }
  /* casilla | nombre | tipo | tamaño */
  .file { --cols: auto minmax(0, 1fr) 4.2rem 4.6rem; }
  .list-pages { padding: .75rem 1rem; border-top: 1px solid var(--line-soft); }
  .flac-side { display: grid; gap: .75rem; padding: 1rem 1rem 0; position: sticky; top: calc(var(--header-h) + var(--subnav-h) + 1.25rem); max-height: calc(100dvh - var(--header-h) - var(--subnav-h) - var(--dock-h) - 2.5rem); overflow-y: auto; overscroll-behavior: contain; scroll-padding-block: .75rem 5rem; }
  .list-state { padding: 1.5rem 1rem; }
  .candidate-list { display: grid; gap: .4rem; }
  h3 { font-family: var(--font-display); }
  .candidate-file { display: grid; gap: .4rem; min-width: 0; }
  .candidate-file h4 { overflow-wrap: anywhere; }
  .own-cover { display: grid; gap: .4rem; justify-items: start; }
  .own-cover img { max-width: 8rem; max-height: 8rem; }
  .shared { margin: .4rem 0 0; overflow-wrap: anywhere; }
  .candidate { display: flex; gap: .55rem; width: 100%; padding: .35rem; border: 1px solid var(--line-soft); background: var(--bg-raised); color: var(--text); text-align: left; }
  .candidate:hover, .candidate.is-selected { border-color: var(--accent); }
  .candidate img { width: 4.5rem; height: 2.8rem; object-fit: cover; }
  .candidate span { display: grid; min-width: 0; }
  .candidate small { color: var(--text-muted); }
  progress { width: 100%; accent-color: var(--accent); }
  /* Escritorio: la rejilla ocupa el alto libre; solo se desplaza la lista (con su cabecera y su
     paginación fijas) y, aparte, el panel lateral con «Revisar y aplicar» fijo al pie. */
  @media (min-width: 1181px) {
    /* Más específico que `.screen.fit > .fill` (min-height: 0): lo mínimo que debe caber. */
    .screen.fit > .flac-layout { min-height: 20rem; align-items: stretch; }
    .flac-list { display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
    .flac-list > :not(.list-scroll) { flex: none; }
    .list-scroll { flex: 1 1 0; min-height: 0; }
    .flac-side { position: static; max-height: none; min-height: 0; align-content: start; }
  }
  @media (max-width: 1180px) { .flac-layout { grid-template-columns: minmax(0, 1fr); } .flac-side { position: static; max-height: none; } }
</style>
