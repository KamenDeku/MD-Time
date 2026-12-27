<script lang="ts">
  import Icon from './Icon.svelte';
  import { fit } from '../lib/fit';
  import { tip } from '../lib/tooltip';
  import { onDestroy, onMount, untrack } from 'svelte';
  import {
    AUDIO_FORMATS,
    VIDEO_FORMATS,
    cancelAiNames,
    createExport,
    deleteTrack as removeTrack,
    MAX_JOB_ITEMS,
    errorMessage,
    fillGenres,
    getAi,
    listTracks,
    patchTrack,
    proposeNames,
    showInFolder,
    type AiNameResult,
    type AiSettings,
    type ExportFormat,
    type ExportRequest,
    type GenresFillResult,
    type Track,
    type TrackKind,
    type TrackProposal,
  } from '../lib/api';
  import { formatDate, formatDuration, formatPercent } from '../lib/format';
  import { queue } from '../lib/queue.svelte';
  import { recommend } from '../lib/recommend.svelte';
  import ChannelBadge from './ChannelBadge.svelte';
  import Dialog from './Dialog.svelte';
  import FormatPicker from './FormatPicker.svelte';
  import MediaControls from './MediaControls.svelte';
  import MenuButton, { type MenuItem } from './MenuButton.svelte';
  import RememberChannel from './RememberChannel.svelte';
  import SelectAll from './SelectAll.svelte';
  import { pickRange } from '../lib/select';

  interface Props {
    onQueued: () => void;
    onEdit: (trackId: string) => void;
  }

  let { onQueued, onEdit }: Props = $props();

  /** Valor del filtro para las pistas sin género (no puede chocar con un género real). */
  const NO_GENRE = '::sin-genero::';
  const ALL_FORMATS: readonly ExportFormat[] = [...AUDIO_FORMATS, ...VIDEO_FORMATS];

  let tracks = $state<Track[]>([]);
  let loading = $state(false);
  let error = $state<string | null>(null);
  let query = $state('');
  let kind = $state<'all' | TrackKind>('all');
  /** Filtro de género: '' = todos, NO_GENRE = las que no tienen. Se aplica aquí, en el cliente. */
  let genre = $state('');
  let selected = $state<Record<string, boolean>>({});
  let current = $state<Track | null>(null);
  let mediaElement = $state<HTMLMediaElement | null>(null);
  let listenVolume = $state(1);
  let notice = $state<string | null>(null);
  /** El reproductor de la derecha está sonando: la portada de esa fila muestra pausa. */
  let playing = $state(false);

  let renameTarget = $state<Track | null>(null);
  let renameTitle = $state('');
  let renameArtist = $state('');
  let renameAlbum = $state('');
  let renameBusy = $state(false);
  let renameError = $state<string | null>(null);

  let deleteTarget = $state<Track | null>(null);
  let deleteBusy = $state(false);
  let deleteError = $state<string | null>(null);

  let formats = $state<Record<string, boolean>>({ mp3: true });
  let loudness = $state(false);
  let exporting = $state(false);
  let exportError = $state<string | null>(null);

  let fillOpen = $state(false);
  let fillForce = $state(false);
  let fillBusy = $state(false);
  let fillError = $state<string | null>(null);
  let fillResult = $state<GenresFillResult | null>(null);

  let proposals = $state<Record<string, TrackProposal>>({});
  /** Solo lo que escribió el usuario; el resto sigue la propuesta. */
  let typedNames = $state<Record<string, string>>({});
  let proposing = $state(false);

  const AI_MAX = 40; // límite del servidor por operación
  let ai = $state<AiSettings | null>(null);
  let aiNames = $state<Record<string, { name: string; provider: string }>>({});
  let aiFailed = $state<Record<string, boolean>>({});
  // Operación de IA que sigue esta pantalla (la lanzó aquí o la vio en marcha). Es estado porque
  // decide el aviso: una tanda terminada de otra sesión no debe quedarse puesta para siempre.
  let aiTrackedOp = $state<string | null>(null);
  let aiSeen = new Set<string>();
  let aiOn = $derived(Boolean(ai?.enabled));
  let aiRunning = $derived(queue.aiNames?.status === 'running');

  let lastPicked: string | null = null;
  let barHeight = $state(0);
  let barElement = $state<HTMLElement | null>(null);

  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let noticeTimer: ReturnType<typeof setTimeout> | null = null;
  let lastRevision = 0;

  /**
   * El género se filtra en el cliente: `GET /tracks` no lo admite y la lista ya llega entera
   * (con la búsqueda y el tipo aplicados por el servidor). Todo lo demás (casillas, «Seleccionar
   * todo», conteos, exportar, proponer nombres, rellenar) parte de `visible`, no de `tracks`.
   */
  let visible = $derived(
    genre === ''
      ? tracks
      : tracks.filter((track) =>
          genre === NO_GENRE ? track.genres.length === 0 : track.genres.includes(genre),
        ),
  );
  let genreOptions = $derived.by(() => {
    const counts = new Map<string, number>();
    let none = 0;
    for (const track of tracks) {
      if (track.genres.length === 0) {
        none += 1;
      }
      for (const name of track.genres) {
        counts.set(name, (counts.get(name) ?? 0) + 1);
      }
    }
    if (genre !== '' && genre !== NO_GENRE && !counts.has(genre)) {
      counts.set(genre, 0);
    }
    return {
      named: [...counts.entries()].sort((a, b) => a[0].localeCompare(b[0], 'es')),
      none,
    };
  });
  let selectedTracks = $derived(visible.filter((track) => selected[track.id]));
  let selectedCount = $derived(selectedTracks.length);
  /** A qué se aplica «Exportar»: las marcadas o, sin marcas, la pista que suena. */
  let exportTracks = $derived<Track[]>(
    selectedCount > 0 ? selectedTracks : current ? [current] : [],
  );
  let exportCount = $derived(exportTracks.length);
  let selectedAudio = $derived(exportTracks.some((track) => track.kind === 'audio'));
  let chosenFormats = $derived(
    ALL_FORMATS.filter(
      (format) => formats[format] && !(selectedAudio && VIDEO_FORMATS.some((v) => v === format)),
    ),
  );
  let filtered = $derived(query.trim() !== '' || kind !== 'all' || genre !== '');
  let canExport = $derived(exportCount > 0 && chosenFormats.length > 0 && !exporting);
  let exportLabel = $derived(
    selectedCount > 0
      ? `Exportar ${selectedCount} ${selectedCount === 1 ? 'pista' : 'pistas'}`
      : current
        ? 'Exportar esta pista'
        : 'Exportar',
  );
  /** Por qué no se puede exportar todavía (sale bajo el botón). */
  let exportWhy = $derived(
    exportCount === 0
      ? 'Marca pistas o pon una a sonar para exportarla.'
      : chosenFormats.length === 0
        ? 'Elige al menos un formato.'
        : '',
  );
  let aiTargets = $derived(
    (selectedCount > 0
      ? selectedTracks.map((track) => track.id)
      : Object.keys(proposals).filter((id) => tracks.some((track) => track.id === id))
    ).slice(0, AI_MAX),
  );

  /** En pantallas estrechas caben menos chips de género por fila. */
  let narrow = $state(false);
  /** Móvil y tableta (≤ 1180 px): barra de acciones abajo y hoja para exportar. */
  let mobile = $state(false);
  let exportOpen = $state(false);
  let actionBarHeight = $state(0);

  onMount(() => {
    void load();
    void getAi()
      .then((settings) => (ai = settings))
      .catch(() => {});
    const query = window.matchMedia('(max-width: 600px)');
    narrow = query.matches;
    const onChange = (event: MediaQueryListEvent) => (narrow = event.matches);
    query.addEventListener('change', onChange);
    const wide = window.matchMedia('(max-width: 1180px)');
    mobile = wide.matches;
    const onWide = (event: MediaQueryListEvent) => (mobile = event.matches);
    wide.addEventListener('change', onWide);
    return () => {
      query.removeEventListener('change', onChange);
      wide.removeEventListener('change', onWide);
    };
  });

  // Alto de la barra fija: lo usa el scroll-padding de app.css.
  $effect(() => {
    const root = document.documentElement;
    // En móvil la barra no es fija: no hay nada que reservar.
    const fixed = barElement !== null && getComputedStyle(barElement).position === 'sticky';
    root.style.setProperty('--names-bar-h', `${fixed && visible.length > 0 ? barHeight : 0}px`);
    return () => root.style.removeProperty('--names-bar-h');
  });

  // La barra de acciones fija reserva su alto (como la consola de descarga) para no tapar la lista.
  $effect(() => {
    const root = document.documentElement;
    if (mobile && selectedCount > 0 && actionBarHeight > 0) {
      root.style.setProperty('--dock-h', `${actionBarHeight}px`);
      return () => root.style.removeProperty('--dock-h');
    }
  });

  // Sin pistas marcadas no hay nada que exportar: la hoja se cierra sola.
  $effect(() => {
    if (selectedCount === 0) exportOpen = false;
  });

  /** Escritorio: con 2 o más pistas marcadas la tarjeta es solo para exportar. */
  let showNow = $derived(mobile || selectedCount < 2);

  function closePlayer(): void {
    current = null;
    playing = false;
  }

  $effect(() => {
    if (!showNow && current) closePlayer();
  });

  async function proposeAndReview(): Promise<void> {
    await propose(selectedTracks.map((track) => track.id));
    exportOpen = true;
  }

  let moreItems = $derived<MenuItem[]>([
    {
      id: 'fill',
      label: 'Rellenar géneros',
      icon: 'label' as const,
      title: 'Calcula los géneros con los datos ya guardados. Con pistas marcadas, solo esas',
      onSelect: openFill,
    },
    {
      id: 'similar',
      label: 'Parecidas a mi biblioteca',
      icon: 'sparkles' as const,
      title: 'Busca en YouTube música parecida. Solo muestra links: no descarga nada',
      onSelect: () => recommend.request({ scope: 'library', id: null, label: 'toda la biblioteca' }),
    },
    ...(aiOn
      ? [
          {
            id: 'ai',
            label: 'Sugerir con IA',
            icon: 'sparkles' as const,
            title: 'Pide nombres a la IA para las pistas marcadas o con propuesta',
            onSelect: () => void suggestAi(),
          },
        ]
      : []),
  ]);

  onDestroy(() => {
    if (searchTimer !== null) {
      clearTimeout(searchTimer);
    }
    if (noticeTimer !== null) {
      clearTimeout(noticeTimer);
    }
  });

  // Una descarga terminada recarga la biblioteca sin recargar la página.
  $effect(() => {
    const revision = queue.revision;
    if (revision !== lastRevision) {
      lastRevision = revision;
      void load();
    }
  });

  $effect(() => {
    const element = mediaElement;
    const trackId = current?.id;
    if (element && trackId) {
      void element.play().catch(() => {
        // el navegador puede exigir otro clic; los controles siguen ahí
      });
    }
  });

  // Volumen de escucha de los controles propios (no cambia los archivos).
  $effect(() => {
    if (mediaElement) mediaElement.volume = listenVolume;
  });

  async function load(): Promise<void> {
    loading = true;
    error = null;
    try {
      const data = await listTracks(
        query.trim() || undefined,
        kind === 'all' ? undefined : kind,
      );
      tracks = data;
      pruneSelection();
      if (current && !data.some((track) => track.id === current?.id)) {
        current = null;
      }
    } catch (cause) {
      error = errorMessage(cause);
    } finally {
      loading = false;
    }
  }

  /** La selección solo conserva lo que se ve: lo oculto por búsqueda, tipo o género no se marca ni se actúa. */
  function pruneSelection(): void {
    const shown = new Set(visible.map((track) => track.id));
    selected = Object.fromEntries(
      Object.entries(selected).filter(([id, value]) => value && shown.has(id)),
    );
    lastPicked = null;
  }

  function onGenreChange(event: Event): void {
    genre = (event.currentTarget as HTMLSelectElement).value;
    pruneSelection();
  }

  function onSearchInput(event: Event): void {
    query = (event.currentTarget as HTMLInputElement).value;
    if (searchTimer !== null) {
      clearTimeout(searchTimer);
    }
    searchTimer = setTimeout(() => {
      searchTimer = null;
      void load();
    }, 250);
  }

  function onKindChange(event: Event): void {
    kind = (event.currentTarget as HTMLSelectElement).value as 'all' | TrackKind;
    void load();
  }

  function showNotice(text: string): void {
    notice = text;
    if (noticeTimer !== null) {
      clearTimeout(noticeTimer);
    }
    noticeTimer = setTimeout(() => {
      notice = null;
      noticeTimer = null;
    }, 5000);
  }

  async function showTrack(track: Track): Promise<void> {
    try {
      const result = await showInFolder('track', track.id);
      if (!result.opened) {
        showNotice(`No se pudo abrir la carpeta. Ruta: ${result.path}`);
      }
    } catch (cause) {
      showNotice(errorMessage(cause));
    }
  }

  /** Mayús+clic marca o desmarca todo el tramo entre el último clic y este. */
  function pickTrack(track: Track, event: MouseEvent & { currentTarget: HTMLInputElement }): void {
    selected = pickRange(
      visible,
      selected,
      lastPicked,
      track.id,
      event.currentTarget.checked,
      event.shiftKey,
    );
    lastPicked = track.id;
  }

  /** Marca o quita todo lo que pasa la búsqueda y el filtro, no solo lo visible en pantalla. */
  function toggleAll(checked: boolean): void {
    selected = checked ? Object.fromEntries(visible.map((track) => [track.id, true])) : {};
    lastPicked = null;
  }

  /** Portada: reproduce la pista; si ya es la actual, alterna reproducir y pausa. */
  function togglePlay(track: Track): void {
    if (current?.id === track.id && mediaElement) {
      if (mediaElement.paused) {
        void mediaElement.play().catch(() => {});
      } else {
        mediaElement.pause();
      }
      return;
    }
    if (!showNow) {
      showNotice('Con 2 o más pistas marcadas no se reproduce: quita marcas para escuchar.');
      return;
    }
    playing = false;
    current = track;
  }

  /** Canal y artista iguales (o «Artista - Topic» de YouTube): basta el logo del canal. */
  function sameChannel(track: Track): boolean {
    const normal = (value: string | null) =>
      (value ?? '').replace(/\s+-\s+Topic$/i, '').trim().toLocaleLowerCase();
    const channel = normal(track.channel);
    return channel !== '' && channel === normal(track.artist);
  }

  function playLabel(track: Track): string {
    if (current?.id === track.id && playing) {
      return `Pausar ${track.title}`;
    }
    return `${track.kind === 'audio' ? 'Reproducir' : 'Ver'} ${track.title}`;
  }

  function menuItems(track: Track): MenuItem[] {
    return [
      {
        id: 'rename',
        label: 'Renombrar',
        icon: 'rename',
        onSelect: () => openRename(track),
      },
      {
        id: 'recommend',
        label: 'Recomendar parecidas',
        icon: 'sparkles',
        title: 'Busca en YouTube música parecida. Solo muestra links: no descarga nada',
        onSelect: () =>
          recommend.request({ scope: 'track', id: track.id, label: `«${track.title}»` }),
      },
      {
        id: 'folder',
        label: 'Mostrar en carpeta',
        icon: 'folder',
        title: 'Abre la carpeta donde está este archivo',
        onSelect: () => void showTrack(track),
      },
      {
        id: 'delete',
        label: 'Borrar',
        icon: 'trash',
        danger: true,
        title: 'Quita la pista de la biblioteca y borra su archivo',
        onSelect: () => openDelete(track),
      },
    ];
  }

  function openRename(track: Track): void {
    renameTarget = track;
    renameTitle = track.title;
    renameArtist = track.artist ?? '';
    renameAlbum = track.album ?? '';
    renameError = null;
  }

  async function saveRename(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!renameTarget) {
      return;
    }
    const title = renameTitle.trim();
    if (!title) {
      renameError = 'El título no puede quedar vacío.';
      return;
    }
    renameBusy = true;
    renameError = null;
    try {
      const updated = await patchTrack(renameTarget.id, {
        title,
        artist: renameArtist.trim(),
        album: renameAlbum.trim(),
      });
      const changes = { title: updated.title, artist: updated.artist, album: updated.album };
      tracks = tracks.map((track) => (track.id === updated.id ? { ...track, ...changes } : track));
      if (current?.id === updated.id) {
        current = { ...current, ...changes };
      }
      renameTarget = null;
      showNotice('Metadatos guardados.');
    } catch (cause) {
      renameError = errorMessage(cause);
    } finally {
      renameBusy = false;
    }
  }

  function openDelete(track: Track): void {
    deleteTarget = track;
    deleteError = null;
  }

  async function confirmDelete(): Promise<void> {
    if (!deleteTarget) {
      return;
    }
    deleteBusy = true;
    deleteError = null;
    try {
      await removeTrack(deleteTarget.id);
      const removedId = deleteTarget.id;
      tracks = tracks.filter((track) => track.id !== removedId);
      const nextSelected = { ...selected };
      delete nextSelected[removedId];
      selected = nextSelected;
      if (current?.id === removedId) {
        current = null;
      }
      deleteTarget = null;
      showNotice('Pista borrada de la biblioteca.');
    } catch (cause) {
      deleteError = errorMessage(cause);
    } finally {
      deleteBusy = false;
    }
  }

  function openFill(): void {
    fillOpen = true;
    fillForce = false;
    fillError = null;
    fillResult = null;
  }

  async function runFill(): Promise<void> {
    fillBusy = true;
    fillError = null;
    fillResult = null;
    try {
      // Con casillas marcadas, solo esas; sin ninguna, toda la biblioteca (no solo lo filtrado).
      const ids = selectedCount > 0 ? selectedTracks.map((track) => track.id) : null;
      fillResult = await fillGenres(ids, fillForce);
      await load();
    } catch (cause) {
      fillError = errorMessage(cause);
    } finally {
      fillBusy = false;
    }
  }

  function aiLabel(provider: string): string {
    const found = ai?.providers.find((item) => item.id === provider);
    if (found) {
      return found.label;
    }
    return provider === 'claude'
      ? 'Claude Code'
      : provider === 'copilot'
        ? 'GitHub Copilot CLI'
        : provider;
  }

  /** Sugerencia de IA visible: si el usuario escribió, el valor ya es suyo. */
  function aiShown(trackId: string): { name: string; provider: string } | null {
    return typedNames[trackId] === undefined ? (aiNames[trackId] ?? null) : null;
  }

  function fileName(trackId: string): string {
    const proposal = proposals[trackId];
    return (
      typedNames[trackId] ??
      aiNames[trackId]?.name ??
      (proposal?.origin ? proposal.proposed : '')
    );
  }

  function ingestAi(results: AiNameResult[]): void {
    for (const result of results) {
      const key = `${result.id}\0${result.ai_name ?? ''}\0${result.ai_error ?? ''}`;
      if (aiSeen.has(key)) {
        continue;
      }
      aiSeen.add(key);
      if (result.ai_name) {
        aiNames[result.id] = { name: result.ai_name, provider: result.provider };
        delete aiFailed[result.id];
        delete typedNames[result.id];
      } else {
        delete aiNames[result.id];
        delete typedNames[result.id];
        aiFailed[result.id] = true;
      }
    }
  }

  function trackAi(operationId: string | null): void {
    if (!operationId || aiTrackedOp === operationId) {
      return;
    }
    aiTrackedOp = operationId;
    aiSeen = new Set();
    const current = queue.aiNames;
    if (current?.operation_id === operationId) {
      ingestAi(current.results);
    }
  }

  // Resultados de la operación en curso: se procesan una vez aunque el SSE y el POST se crucen.
  $effect(() => {
    const state = queue.aiNames;
    if (!state?.operation_id) {
      return;
    }
    untrack(() => {
      if (state.operation_id !== aiTrackedOp) {
        if (state.status !== 'running') {
          return;
        }
        aiTrackedOp = state.operation_id;
        aiSeen = new Set();
      }
      ingestAi(state.results);
    });
  });

  async function suggestAi(): Promise<void> {
    const ids = aiTargets;
    if (ids.length === 0) {
      return;
    }
    exportError = null;
    for (const id of ids) {
      delete aiFailed[id];
      delete aiNames[id];
    }
    try {
      const started = await queue.startAiNames({ tracks: ids });
      trackAi(started.operation_id);
    } catch (cause) {
      exportError = errorMessage(cause);
    }
  }

  async function stopAi(): Promise<void> {
    try {
      queue.applyAiNames(await cancelAiNames());
    } catch (cause) {
      exportError = errorMessage(cause);
    }
  }

  async function propose(ids: string[]): Promise<void> {
    exportError = null;
    proposing = true;
    // Las propuestas de las tandas que ya llegaron se conservan aunque falle una posterior.
    let received = 0;
    try {
      for (let start = 0; start < ids.length; start += MAX_JOB_ITEMS) {
        const { proposals: found } = await proposeNames(ids.slice(start, start + MAX_JOB_ITEMS));
        proposals = {
          ...proposals,
          ...Object.fromEntries(found.map((proposal) => [proposal.track_id, proposal])),
        };
        received += found.length;
      }
    } catch (cause) {
      exportError =
        received > 0
          ? `Se propusieron nombres para ${received} de ${ids.length} pistas; el resto falló: ${errorMessage(cause)}`
          : errorMessage(cause);
    } finally {
      proposing = false;
    }
  }

  async function exportSelection(): Promise<void> {
    exportError = null;
    if (exportCount === 0) {
      exportError = 'Marca al menos una pista.';
      return;
    }
    if (chosenFormats.length === 0) {
      exportError = 'Elige al menos un formato.';
      return;
    }
    exporting = true;
    // El servidor limita pistas × formatos por trabajo: si hay más, se envían por tandas.
    const perJob = Math.max(1, Math.floor(MAX_JOB_ITEMS / chosenFormats.length));
    const all = exportTracks.map((track) => ({
      track_id: track.id,
      file_name: fileName(track.id).trim() || undefined,
    }));
    const batches: (typeof all)[] = [];
    for (let start = 0; start < all.length; start += perJob) {
      batches.push(all.slice(start, start + perJob));
    }
    let sent = 0;
    try {
      for (const batch of batches) {
        const body: ExportRequest = {
          tracks: batch,
          formats: chosenFormats,
          loudness: { enabled: loudness },
        };
        await createExport(body);
        sent += 1;
      }
      if (batches.length > 1) {
        showNotice(`Eran muchas pistas: se enviaron en ${batches.length} trabajos.`);
      }
      void queue.refresh();
      onQueued();
    } catch (cause) {
      exportError =
        sent > 0
          ? `Se enviaron ${sent} de ${batches.length} trabajos antes del fallo: ${errorMessage(cause)}`
          : errorMessage(cause);
      if (sent > 0) {
        void queue.refresh();
      }
    } finally {
      exporting = false;
    }
  }

  function mediaUrl(track: Track): string {
    return `/api/tracks/${encodeURIComponent(track.id)}/media`;
  }

  function coverUrl(track: Track): string {
    return `/api/tracks/${encodeURIComponent(track.id)}/cover`;
  }
</script>

{#snippet exportBody()}
        <p class="muted count-line">
          {#if selectedCount === 0 && current}
            Se exportará la pista que suena.
          {:else}
            {selectedCount} {selectedCount === 1 ? 'pista marcada' : 'pistas marcadas'}
          {/if}
        </p>

        <FormatPicker bind:formats audioOnly={selectedAudio} />

        <label class="check loudness">
          <input type="checkbox" bind:checked={loudness} />
          <span>Igualar volumen (-14 LUFS)</span>
        </label>

        <p class="faint hint">
          {mobile ? '' : 'Marca pistas o pon una a sonar y pulsa Exportar. '}Las copias van a tu carpeta de música y nunca
          reemplazan un archivo.
        </p>

        {#if exportTracks.some((track) => proposals[track.id] || aiNames[track.id] || aiFailed[track.id])}
          <ul class="names">
            {#each exportTracks.filter((track) => proposals[track.id] || aiNames[track.id] || aiFailed[track.id]) as track (track.id)}
              {@const shown = aiShown(track.id)}
              <li>
                <div class="field">
                  <label for={`name-${track.id}`}>Nombre para «{track.title}»</label>
                  <input
                    id={`name-${track.id}`}
                    class="input"
                    class:input-ai={shown !== null}
                    maxlength="300"
                    placeholder="Sin propuesta: nombre de siempre"
                    value={fileName(track.id)}
                    aria-describedby={shown
                      ? `ai-hint-${track.id}`
                      : aiFailed[track.id]
                        ? `ai-fail-${track.id}`
                        : undefined}
                    oninput={(event) => {
                      typedNames[track.id] = event.currentTarget.value;
                      delete aiNames[track.id];
                      delete aiFailed[track.id];
                    }}
                  />
                  {#if shown}
                    <div class="ai-meta">
                      <span class="chip chip-ai">IA · {aiLabel(shown.provider)}</span>
                      <span class="sr-only" id={`ai-hint-${track.id}`}>
                        Sugerido por IA ({aiLabel(shown.provider)}), revísalo
                      </span>
                    </div>
                  {:else if aiFailed[track.id]}
                    <div class="ai-meta">
                      <span class="chip chip-warn" role="status" id={`ai-fail-${track.id}`}>
                        La IA no dio nombre: queda el de reglas
                      </span>
                    </div>
                  {/if}
                </div>
                {#if proposals[track.id]}
                  <RememberChannel
                    source={proposals[track.id]}
                    onSaved={() => void propose(Object.keys(proposals))}
                  />
                {/if}
              </li>
            {/each}
          </ul>
        {/if}

        <p class="faint hint">
          Una sola codificación desde el original; los originales no cambian.
        </p>

        {#if exportError}
          <p class="error-text" role="alert">{exportError}</p>
        {/if}
{/snippet}

<section class="screen fit" use:fit>
  <header class="screen-head">
    <h1>Biblioteca</h1>
    <p>Tus descargas: escúchalas, edítalas y expórtalas.</p>
  </header>

  {#if notice}
    <div class="banner banner-ok" role="status">{notice}</div>
  {/if}

  {#if queue.aiNames && (queue.aiNames.status === 'running' || (queue.aiNames.status !== 'idle' && queue.aiNames.operation_id === aiTrackedOp))}
    {@const state = queue.aiNames}
    <div
      class={`banner ${state.status === 'running' ? 'banner-running' : state.status === 'done' ? 'banner-ok' : 'banner-warn'}`}
      role="group"
      aria-live="polite"
      aria-label="Sugerencias con IA"
    >
      <p>
        {state.status === 'running'
          ? 'Sugiriendo nombres con IA'
          : state.status === 'done'
            ? 'Sugerencias con IA terminadas'
            : state.status === 'cancelled'
              ? 'Sugerencias con IA canceladas'
              : 'Sugerencias con IA detenidas'}:
        {state.done} de {state.total} · {formatPercent(state.progress)}{#if state.ok}
          · {state.ok} con nombre{/if}
      </p>
      {#if state.message}<p>{state.message}</p>{/if}
      {#if state.status === 'running'}
        <button class="btn btn-small" type="button" onclick={() => void stopAi()}>
          <Icon name="close" />Cancelar sugerencias
        </button>
      {/if}
    </div>
  {/if}

  {#if error}
    <div class="banner banner-danger" role="alert">
      <p>{error}</p>
      <div>
        <button
          class="btn btn-small"
          type="button"
         
          onclick={() => void load()}
        >
          <Icon name="reload" />Volver a cargar
        </button>
      </div>
    </div>
  {/if}

  <div class="library-grid fill">
    <section class="list-panel panel" aria-labelledby="tracks-heading">
      <div class="list-bar">
        <h2 id="tracks-heading" class="sr-only">Pistas</h2>
        <form
          class="search-box"
          onsubmit={(event) => {
            event.preventDefault();
            if (searchTimer !== null) {
              clearTimeout(searchTimer);
              searchTimer = null;
            }
            void load();
          }}
        >
          <label class="sr-only" for="library-search">Buscar en la biblioteca</label>
          <span class="search-ico" aria-hidden="true"><Icon name="search" /></span>
          <input
            id="library-search"
            class="input search"
            type="search"
            placeholder="Título, artista o álbum"
            value={query}
            oninput={onSearchInput}
          />
        </form>
        <label class="sr-only" for="library-kind">Filtrar por tipo</label>
        <select id="library-kind" class="select" value={kind} onchange={onKindChange}>
          <option value="all">Todo</option>
          <option value="audio">Solo audio</option>
          <option value="video">Solo video</option>
        </select>
        <label class="sr-only" for="library-genre">Filtrar por género</label>
        <select id="library-genre" class="select genre-select" value={genre} onchange={onGenreChange}>
          <option value="">Todos los géneros</option>
          {#each genreOptions.named as [name, count] (name)}
            <option value={name}>{name} ({count})</option>
          {/each}
          <option value={NO_GENRE}>Sin género ({genreOptions.none})</option>
        </select>
        <button
          class="btn btn-small btn-icon"
          type="button"
          use:tip={"Recargar lista: vuelve a leer la biblioteca desde el disco"}
          aria-label="Recargar lista"
          onclick={() => void load()}
          disabled={loading}
        >
          <Icon name={loading ? 'spinner' : 'reload'} />
        </button>
        <p class="count muted" aria-live="polite">
          {visible.length} {visible.length === 1 ? 'pista' : 'pistas'}
        </p>
      </div>

      {#if visible.length > 0}
        <div class="list-sel toolbar-fixed" bind:clientHeight={barHeight} bind:this={barElement}>
          <SelectAll
            total={visible.length}
            count={selectedCount}
            {filtered}
            hint={filtered
              ? 'Marca o quita todas las pistas que pasan la búsqueda y los filtros'
              : 'Marca o quita todas las pistas de la biblioteca'}
            onToggle={toggleAll}
          />
          <p class="sel-count muted" aria-live="polite">
            {selectedCount} de {visible.length} marcadas
          </p>
          {#if !mobile}
          <div class="sel-actions" role="group" aria-label="Acciones de las pistas marcadas">
            <button
              class="btn btn-small"
              type="button"
              use:tip={"Calcula los géneros con los datos de YouTube ya guardados, sin internet. Si hay pistas marcadas, solo esas; si no, toda la biblioteca"}
              onclick={openFill}
            >
              <Icon name="label" />Rellenar géneros
            </button>
            <button
              class="btn btn-small"
              type="button"
              use:tip={"Busca en YouTube música parecida a toda la biblioteca. Solo muestra links: no descarga nada"}
              aria-label="Parecidas a mi biblioteca"
              onclick={() =>
                recommend.request({ scope: 'library', id: null, label: 'toda la biblioteca' })}
            >
              <Icon name="sparkles" />Parecidas
            </button>
            <button
              class="btn btn-small"
              type="button"
              use:tip={"Busca un nombre de archivo para cada pista marcada"}
              onclick={() => void propose(exportTracks.map((track) => track.id))}
              disabled={exportCount === 0 || proposing}
            >
              <Icon name={proposing ? 'spinner' : 'rename'} />{proposing ? 'Proponiendo…' : 'Proponer nombres'}
            </button>
            {#if aiOn}
              <button
                class="btn btn-small"
                type="button"
                use:tip={"Pide nombres a la IA para las pistas marcadas o con propuesta. Revísalos antes de exportar"}
                onclick={() => void suggestAi()}
                disabled={aiTargets.length === 0 || aiRunning}
              >
                <Icon name={aiRunning ? 'spinner' : 'sparkles'} />{aiRunning ? 'Sugiriendo…' : 'Sugerir con IA'}
              </button>
            {/if}
          </div>
          {:else if selectedCount === 0}
            <div class="sel-actions">
              <MenuButton label="Más acciones de la biblioteca" title="Rellenar géneros, buscar parecidas" items={moreItems} />
            </div>
          {/if}
        </div>
      {/if}

      <div class="list-scroll" data-scroll-main>
      {#if loading && tracks.length === 0}
        <p class="list-state muted"><Icon name="spinner" size={16} /> Cargando…</p>
      {:else if visible.length === 0}
        <div class="list-state">
          {#if filtered}
            <Icon name="search" size={48} />
            <h3>Sin resultados</h3>
            <p class="muted">Prueba otra búsqueda o quita los filtros.</p>
          {:else}
            <Icon name="music" size={48} />
            <h3>Tu biblioteca está vacía</h3>
            <p class="muted">Descarga una canción en Link y aparecerá aquí.</p>
          {/if}
        </div>
      {:else}
        <ul class="tracks rows">
          {#each visible as track (track.id)}
            <li class="track row" class:playing={current?.id === track.id}>
              <label class="check track-check row-check">
                <input
                  type="checkbox"
                  checked={Boolean(selected[track.id])}
                  onclick={(event) => pickTrack(track, event)}
                  use:tip={"Marca esta pista. Mayús+clic marca un tramo"}
                  aria-label={`Seleccionar ${track.title}`}
                />
              </label>

              <button
                class="thumb"
                class:active={current?.id === track.id}
                type="button"
                use:tip={track.kind === 'audio'
                  ? 'Escucha la pista aquí mismo'
                  : 'Mira el video aquí mismo'}
                aria-label={playLabel(track)}
                onclick={() => togglePlay(track)}
              >
                {#if track.has_cover}
                  <img src={coverUrl(track)} alt="" loading="lazy" />
                {:else}
                  <span class="thumb-note" aria-hidden="true">♪</span>
                {/if}
                <span class="thumb-play">
                  <Icon name={current?.id === track.id && playing ? 'pause' : 'play'} />
                </span>
              </button>

              <div class="track-info row-name" data-full={track.title}>
                <!-- Enfocable: con teclado el título completo aparece sobre la fila. -->
                <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
                <p class="track-title row-title" title={track.title} tabindex="0">{track.title}</p>
                <div class="track-sub">
                  <p class="track-meta row-sub muted">
                    {[track.artist, track.album].filter(Boolean).join(' · ') || 'Sin artista'}
                  </p>
                  {#if track.genres.length > 0}
                    {@const shown = track.genres.slice(0, narrow ? 1 : 2)}
                    {@const rest = track.genres.slice(shown.length)}
                    <ul class="genres" aria-label="Géneros">
                      {#each shown as name (name)}
                        <li class="chip genre-chip" title={name}>{name}</li>
                      {/each}
                      {#if rest.length > 0}
                        <li class="genre-more-item">
                          <button
                            type="button"
                            class="chip genre-chip genre-more"
                            use:tip={rest.join(', ')}
                            aria-label={`Más géneros: ${rest.join(', ')}`}
                          >
                            +{rest.length}
                          </button>
                        </li>
                      {/if}
                    </ul>
                  {/if}
                </div>
              </div>

              <div class="track-tags row-tags">
                <span
                  class="track-channel"
                  class:logo-only={sameChannel(track)}
                  title={track.channel ?? 'Sin canal'}
                >
                  <ChannelBadge
                    name={track.channel}
                    avatar={track.channel_avatar}
                    url={track.channel_url}
                  />
                </span>

                <span
                  class="chip track-kind row-kind"
                  use:tip={track.kind === 'audio'
                    ? 'Archivo de solo audio'
                    : 'Archivo de video, con su altura en píxeles'}
                >
                  <Icon name={track.kind === 'audio' ? 'headphone' : 'video'} size={16} />
                  {track.kind === 'audio'
                    ? 'Audio'
                    : `Video${track.height ? ` ${track.height}p` : ''}`}
                </span>
                <span class="track-duration row-num mono muted">{formatDuration(track.duration)}</span>
              </div>

              <div class="row-actions">
                <button
                  class="btn btn-icon"
                  type="button"
                  use:tip={"Cambia título, artista, álbum y portada"}
                  aria-label={`Editar ${track.title}`}
                  onclick={() => onEdit(track.id)}
                >
                  <Icon name="edit" />
                </button>
                <MenuButton
                  label={`Más acciones de ${track.title}`}
                  title="Renombrar, recomendar parecidas, mostrar en carpeta o borrar"
                  items={menuItems(track)}
                />
              </div>
            </li>
          {/each}
        </ul>
      {/if}
      </div>
    </section>

    <aside class="side panel" aria-label="Reproductor y exportación">
     <div class="side-scroll">
      {#if showNow}
      <section class="now" class:idle={!current} aria-labelledby="now-heading">
        <div class="now-head">
          <h2 id="now-heading"><Icon name="headphone" />Ahora suena</h2>
          {#if current}
            <button
              class="btn btn-icon btn-small now-close"
              type="button"
              aria-label="Cerrar reproductor"
              use:tip={"Cierra el reproductor y detiene la pista"}
              onclick={closePlayer}
            >
              <Icon name="close" />
            </button>
          {/if}
        </div>
        {#if current}
          <!-- Audio: portada cuadrada. Video: el propio video en 16:9. Ocupa el ancho del panel
               y solo se achica si no cabe en alto. -->
          <div class="now-stage" class:is-video={current.kind === 'video'}>
            {#key current.id}
              {#if current.kind === 'video'}
                <!-- Los archivos son locales y no traen pistas de subtítulos. -->
                <!-- svelte-ignore a11y_media_has_caption -->
                <video
                  class="now-art media"
                  preload="metadata"
                  bind:this={mediaElement}
                  src={mediaUrl(current)}
                  onplay={() => (playing = true)}
                  onpause={() => (playing = false)}
                ></video>
              {:else}
                {#if current.has_cover}
                  <img class="now-art" src={coverUrl(current)} alt="" />
                {:else}
                  <div class="now-art now-cover-empty" aria-hidden="true">♪</div>
                {/if}
                <audio
                  class="media-hidden"
                  preload="metadata"
                  bind:this={mediaElement}
                  src={mediaUrl(current)}
                  onplay={() => (playing = true)}
                  onpause={() => (playing = false)}
                ></audio>
              {/if}
            {/key}
          </div>
          <div class="now-info">
            <h3>{current.title}</h3>
            <p class="muted">
              {[current.artist, current.album].filter(Boolean).join(' · ') || 'Sin artista'}
            </p>
            <p class="faint mono">
              {current.kind === 'audio' ? 'Audio' : 'Video'} · {formatDuration(current.duration)}
              · {current.container.toUpperCase()} · {formatDate(current.created_at)}
            </p>
          </div>
          <MediaControls
            media={mediaElement}
            duration={current.duration ?? 0}
            bind:volume={listenVolume}
            compact
            label={current.kind === 'video' ? 'el video' : 'la canción'}
          />
          <div class="now-actions">
            <button
              class="btn btn-icon"
              type="button"
              aria-label="Renombrar"
              use:tip={"Cambia título, artista y álbum de la pista"}
              onclick={() => openRename(current as Track)}
            >
              <Icon name="text-cursor" />
            </button>
            <button
              class="btn btn-icon"
              type="button"
              aria-label="Mostrar en carpeta"
              use:tip={"Abre la carpeta donde está este archivo"}
              onclick={() => void showTrack(current as Track)}
            >
              <Icon name="folder" />
            </button>
            <button
              class="btn btn-icon btn-danger"
              type="button"
              aria-label={`Borrar ${current.title}`}
              use:tip={"Quita la pista de la biblioteca y borra su archivo"}
              onclick={() => openDelete(current as Track)}
            >
              <Icon name="trash" />
            </button>
          </div>
        {:else}
          <p class="now-empty muted"><Icon name="music" size={24} />Elige una pista para escucharla.</p>
        {/if}
      </section>
      {/if}

      {#if !mobile}
      {#if showNow}<div class="side-divider" aria-hidden="true"></div>{/if}
      <section class="export" aria-labelledby="export-heading">
        <h2 id="export-heading"><Icon name="upload" />Exportar selección</h2>
        {@render exportBody()}
      </section>
      <div class="export-foot">
        <button
          class="btn btn-primary export-go"
          type="button"
          use:tip={"Convierte a los formatos elegidos y guarda las copias en tu carpeta de música: las pistas marcadas o, sin marcas, la que suena"}
          onclick={() => void exportSelection()}
          disabled={!canExport}
        >
          <Icon name={exporting ? 'spinner' : 'upload'} />{exporting ? 'Enviando…' : exportLabel}
        </button>
        {#if exportWhy}
          <p class="faint hint" data-export-why>{exportWhy}</p>
        {/if}
      </div>
      {/if}
     </div>
    </aside>
  </div>
</section>

{#if mobile && selectedCount > 0}
  <div class="action-bar" role="toolbar" aria-label="Acciones de las pistas marcadas" bind:clientHeight={actionBarHeight}>
    <p class="action-count" aria-live="polite">{selectedCount} <span>{selectedCount === 1 ? 'marcada' : 'marcadas'}</span></p>
    <button
      class="btn btn-primary"
      type="button"
      use:tip={"Elige formatos y exporta las pistas marcadas"}
      onclick={() => (exportOpen = true)}
    >
      <Icon name="upload" />Exportar
    </button>
    <button
      class="btn"
      type="button"
      aria-label="Proponer nombres"
      use:tip={"Busca un nombre de archivo para cada pista marcada"}
      onclick={() => void proposeAndReview()}
      disabled={proposing}
    >
      <Icon name={proposing ? 'spinner' : 'rename'} />Nombres
    </button>
    <MenuButton label="Más acciones de la selección" title="Más acciones" items={moreItems} />
  </div>
{/if}

<Dialog
  open={mobile && exportOpen}
  sheet
  title="Exportar selección"
  onClose={() => (exportOpen = false)}
>
  <!-- Solo en móvil: en escritorio el cuerpo ya está en la columna y una segunda copia
       oculta duplicaría ids (name-*, ai-hint-*) y textos. -->
  {#if mobile}{@render exportBody()}{/if}
  <div class="dialog-actions">
    <button class="btn" type="button" onclick={() => (exportOpen = false)}><Icon name="close" />Cancelar</button>
    <button class="btn btn-primary" type="button" onclick={() => void exportSelection()} disabled={!canExport}>
      <Icon name={exporting ? 'spinner' : 'upload'} />{exporting
        ? 'Enviando…'
        : selectedCount > 0 && chosenFormats.length > 0
          ? `Exportar ${selectedCount * chosenFormats.length} ${selectedCount * chosenFormats.length === 1 ? 'archivo' : 'archivos'}`
          : 'Exportar'}
    </button>
  </div>
</Dialog>

<Dialog open={renameTarget !== null} title="Renombrar pista" onClose={() => (renameTarget = null)}>
  {#if renameTarget}
    <form class="dialog-form" onsubmit={(event) => void saveRename(event)}>
      <div class="field">
        <label for="rename-title">Título</label>
        <input id="rename-title" class="input" bind:value={renameTitle} maxlength="300" />
      </div>
      <div class="field">
        <label for="rename-artist">Artista</label>
        <input id="rename-artist" class="input" bind:value={renameArtist} maxlength="300" />
      </div>
      <div class="field">
        <label for="rename-album">Álbum</label>
        <input id="rename-album" class="input" bind:value={renameAlbum} maxlength="300" />
      </div>
      {#if renameError}
        <p class="error-text" role="alert">{renameError}</p>
      {/if}
      <div class="dialog-actions">
        <button
          class="btn"
          type="button"
          onclick={() => (renameTarget = null)}
          disabled={renameBusy}
        >
          <Icon name="close" />Cancelar
        </button>
        <button use:tip={"Guarda título, artista y álbum"} class="btn btn-primary" type="submit" disabled={renameBusy}>
          <Icon name={renameBusy ? 'spinner' : 'save'} />{renameBusy ? 'Guardando…' : 'Guardar'}
        </button>
      </div>
    </form>
  {/if}
</Dialog>

<Dialog open={fillOpen} title="Rellenar géneros" onClose={() => (fillOpen = false)}>
  <p>
    {#if selectedCount > 0}
      Se calcularán los géneros de las <strong>{selectedCount}
      {selectedCount === 1 ? 'pista marcada' : 'pistas marcadas'}</strong>.
    {:else}
      Se calcularán los géneros de <strong>toda la biblioteca</strong>, aunque ahora veas solo una parte.
    {/if}
  </p>
  <p class="muted">
    Usa los datos de YouTube ya guardados, sin internet. Los géneros que pusiste a mano no se tocan.
  </p>
  <label class="check">
    <input type="checkbox" bind:checked={fillForce} disabled={fillBusy} />
    <span>Volver a calcular también las que ya tienen géneros automáticos</span>
  </label>
  {#if fillError}
    <p class="error-text" role="alert">{fillError}</p>
  {/if}
  {#if fillResult}
    <div class="banner banner-ok" role="status" data-fill-result>
      <p>
        {fillResult.total} {fillResult.total === 1 ? 'pista revisada' : 'pistas revisadas'}:
        {fillResult.updated} {fillResult.updated === 1 ? 'cambió' : 'cambiaron'}.
      </p>
      <p>
        {#if fillResult.without_genre > 0}
          {fillResult.without_genre}
          {fillResult.without_genre === 1 ? 'sigue sin género' : 'siguen sin género'} porque YouTube
          no lo indica.
        {:else}
          Todas las revisadas tienen género.
        {/if}
      </p>
    </div>
  {/if}
  <div class="dialog-actions">
    <button class="btn" type="button" onclick={() => (fillOpen = false)}>
      <Icon name="close" />{fillResult ? 'Cerrar' : 'Cancelar'}
    </button>
    <button class="btn btn-primary" type="button" onclick={() => void runFill()} disabled={fillBusy}>
      <Icon name={fillBusy ? 'spinner' : 'label'} />{fillBusy ? 'Rellenando…' : fillResult ? 'Rellenar otra vez' : 'Rellenar géneros'}
    </button>
  </div>
</Dialog>

<Dialog
  open={deleteTarget !== null}
  title="Borrar de la biblioteca"
  onClose={() => (deleteTarget = null)}
>
  {#if deleteTarget}
    <p>¿Borrar «{deleteTarget.title}»?</p>
    <p class="muted">
      Se elimina el archivo original y su portada. Las copias ya exportadas no se tocan.
    </p>
    {#if deleteError}
      <p class="error-text" role="alert">{deleteError}</p>
    {/if}
    <div class="dialog-actions">
      <button
        class="btn"
        type="button"
        onclick={() => (deleteTarget = null)}
        disabled={deleteBusy}
      >
        <Icon name="close" />Cancelar
      </button>
      <button use:tip={"Quita la pista de la biblioteca y borra su archivo"}
        class="btn btn-danger"
        type="button"
        onclick={() => void confirmDelete()}
        disabled={deleteBusy}
      >
        <Icon name={deleteBusy ? 'spinner' : 'trash'} />{deleteBusy ? 'Borrando…' : 'Borrar pista'}
      </button>
    </div>
  {/if}
</Dialog>

<style>
  .library-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 26rem;
    gap: 1.25rem;
    align-items: start;
  }

  .toolbar-fixed {
    background: var(--panel);
  }

  /* Escritorio: la página no hace scroll. La cuadrícula ocupa el alto que queda bajo
     cabecera, título y dock; solo se desplaza la lista, con su cabecera fija arriba. */
  @media (min-width: 1181px) {
    .library-grid {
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
      overflow-y: auto;
      overscroll-behavior: contain;
    }
  }

  .list-state {
    padding: 2rem 1.25rem;
    display: grid;
    gap: 0.35rem;
    justify-items: start;
  }

  .list-state h3 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  /* Una sola línea en escritorio, con las columnas de app.css (.row):
     casilla | portada | nombre | canal | tipo | duración | acciones.
     Todo es ancho fijo salvo el nombre, que se lleva el sobrante. */
  .track {
    --cols: auto 3rem minmax(0, 1fr) 6rem 5.8rem 3.4rem 4.85rem;
  }

  .track.playing {
    background: var(--panel-strong);
    box-shadow: inset 3px 0 var(--accent);
  }

  .track-check {
    flex: none;
  }

  .thumb {
    position: relative;
    width: 3rem;
    height: 3rem;
    padding: 0;
    display: grid;
    place-items: center;
    overflow: hidden;
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
    border-radius: 0;
    color: var(--text-faint);
  }

  .thumb:hover {
    border-color: #fff;
  }

  .thumb:focus-visible {
    outline-offset: 2px;
  }

  .thumb img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }

  /* Velo con el icono: aparece al pasar el ratón y al enfocar con teclado. */
  .thumb-play {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    background: rgb(8 7 12 / 0.68);
    color: var(--text);
    opacity: 0;
    transition: opacity 120ms linear;
  }

  .thumb:hover .thumb-play,
  .thumb:focus-visible .thumb-play,
  .thumb.active .thumb-play {
    opacity: 1;
  }

  .thumb.active .thumb-play {
    color: var(--ok);
  }

  /* Sin ratón no hay hover: el icono se queda a la vista. */
  @media (hover: none), (pointer: coarse) {
    .thumb-play {
      opacity: 1;
      background: rgb(8 7 12 / 0.45);
    }
  }

  .track-info {
    position: relative;
    min-width: 0;
  }

  /* Con foco de teclado el título completo se ve sobre la fila (con ratón, el title). */
  .track-info:has(.track-title:focus-visible)::after {
    content: attr(data-full);
    position: absolute;
    top: -0.2rem;
    left: -0.5rem;
    z-index: 6;
    width: max-content;
    max-width: min(34rem, 80vw);
    padding: 0.2rem 0.5rem;
    background: var(--panel-strong);
    box-shadow: 0 0 0 2px var(--ok);
    font-weight: 600;
    overflow-wrap: anywhere;
  }

  /* Un género larguísimo no ensancha el filtro ni lo saca de la barra. */
  .genre-select {
    min-width: 0;
    max-width: min(14rem, 100%);
    text-overflow: ellipsis;
  }

  /* Artista y géneros comparten la segunda línea: la fila nunca crece. */
  .track-sub {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    min-width: 0;
  }

  .track-sub .track-meta {
    flex: 0 1 auto;
    min-width: 3ch;
  }

  .genres {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex: 0 1 auto;
    flex-wrap: nowrap;
    gap: 0.3rem;
    min-width: 0;
    overflow: hidden;
  }

  .genre-chip {
    padding-inline: 0.4rem;
    border-color: var(--line-soft);
    font-size: 0.72rem;
    font-weight: 600;
    line-height: 1;
    padding-block: 0.1rem;
    color: var(--text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 8rem;
    min-width: 0;
  }

  .genre-more-item {
    display: flex;
    flex: none;
  }

  /* Es un botón (para llegar con teclado): se iguala al chip para no crecer la fila. */
  .genre-more {
    min-height: 0;
    height: auto;
    padding-block: 0.1rem;
    padding-inline: 0.4rem;
    background: transparent;
    color: var(--text-muted);
    font-size: 0.72rem;
    font-weight: 600;
    line-height: 1;
    cursor: help;
  }

  .track-channel {
    min-width: 0;
    font-size: var(--fs-xs);
    color: var(--text-muted);
  }

  .track-channel :global(.name) {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* Escritorio: si el canal repite al artista, queda solo su logo (el nombre sigue
     disponible para lectores de pantalla y en el title). La columna conserva su ancho
     para que todo siga alineado entre filas. */
  @media (min-width: 601px) {
    .track-channel.logo-only {
      position: relative;
    }

    .track-channel.logo-only :global(.name) {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip: rect(0 0 0 0);
      white-space: nowrap;
    }
  }

  /* Columna derecha: «Ahora suena» se lleva casi todo el alto; «Exportar» queda
     compacto debajo, con scroll propio si no cabe. */
  /* Una sola tarjeta con dos secciones (Ahora suena y Exportar) y un solo scroll. */
  .side {
    min-height: 0;
    padding: 0;
  }

  .side-scroll {
    display: flex;
    flex-direction: column;
    gap: 0.7rem;
    height: 100%;
    padding: 1rem;
    overflow-y: auto;
    overscroll-behavior: contain;
    /* El botón Exportar fijo abajo no debe tapar lo que recibe el foco. */
    scroll-padding-bottom: 6rem;
  }

  .now {
    display: flex;
    flex-direction: column;
    gap: 0.7rem;
  }

  .now > * {
    flex: none;
  }

  /* Divisor Ex-Aid: filo plateado con segmentos verdes de HUD. */
  .side-divider {
    flex: none;
    height: 6px;
    margin-block: 0.3rem;
    background: repeating-linear-gradient(90deg, var(--ok) 0 10px, transparent 10px 14px);
    border-top: 2px solid var(--silver-lo);
    padding-top: 2px;
  }

  /* Portada (audio, cuadrada) o video (16:9): todo el ancho del panel. */
  .now-stage {
    display: grid;
    place-items: center;
  }

  .now-art {
    width: 100%;
    aspect-ratio: 1;
    object-fit: cover;
    background: var(--bg-raised);
    border: 1px solid var(--line-soft);
  }

  .is-video .now-art {
    aspect-ratio: 16 / 9;
    object-fit: contain;
    background: #000;
  }

  .media-hidden {
    display: none;
  }

  /* Escritorio: la tarjeta ocupa el alto de la cuadrícula; portada o video, como mucho
     el 38 % de ese alto (cqh), y solo se achican si no caben a lo ancho. */
  @media (min-width: 1181px) {
    .side {
      container-type: size;
    }

    .now-art {
      width: min(100%, 38cqh);
    }

    .is-video .now-art {
      width: min(100%, 38cqh * 16 / 9);
    }
  }

  .now-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
  }

  .now-close {
    flex: none;
  }

  /* Exportar: siempre a la vista al pie de la tarjeta, aunque la tarjeta haga scroll. */
  .export-foot {
    position: sticky;
    /* -1rem: absorbe el relleno inferior del contenedor para que nada asome por debajo. */
    bottom: -1rem;
    z-index: 2;
    display: grid;
    gap: 0.4rem;
    margin: auto -1rem -1rem;
    padding: 0.75rem 1rem 1rem;
    background: var(--panel);
    border-top: 2px solid var(--line);
  }

  .export-go {
    width: 100%;
  }

  .now h2,
  .export h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  .now-cover-empty {
    display: grid;
    place-items: center;
    background: var(--bg-raised);
    color: var(--text-faint);
    font-size: 2.5rem;
  }

  .now-info {
    display: grid;
    gap: 0.2rem;
  }

  .now-info h3 {
    font-size: var(--fs-md);
    overflow-wrap: anywhere;
  }

  .now-info p {
    font-size: var(--fs-sm);
  }

  .now-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.45rem;
  }

  .now-empty {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }

  .export {
    display: grid;
    gap: 0.75rem;
  }

  .count-line {
    font-size: var(--fs-sm);
    margin-top: -0.35rem;
  }

  .loudness {
    font-size: var(--fs-sm);
  }

  .hint {
    font-size: var(--fs-xs);
  }

  .names {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: 0.75rem;
    max-height: 18rem;
    overflow-y: auto;
  }

  .names li {
    display: grid;
    gap: 0.35rem;
    padding: 0.25rem;
  }

  .dialog-form {
    display: grid;
    gap: 0.85rem;
  }

  .dialog-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.6rem;
    margin-top: 0.2rem;
  }

  /* Ventana muy baja (sin ajuste de alto): la tarjeta vuelve a su alto natural. */
  :global(.fit[data-fit-off]) .side {
    container-type: normal;
  }

  :global(.fit[data-fit-off]) .side-scroll {
    height: auto;
    overflow: visible;
  }

  :global(.fit[data-fit-off]) .list-panel {
    overflow: visible;
  }

  :global(.fit[data-fit-off]) .now-art {
    width: min(100%, 24rem);
  }

  @media (max-width: 1180px) {
    .library-grid {
      grid-template-columns: minmax(0, 1fr);
    }

    /* El panel va debajo de la lista, a su alto natural. */
    /* Tableta: la barra de selección sigue fija al bajar, como antes. */
    .toolbar-fixed {
      position: sticky;
      top: calc(var(--header-h) + var(--subnav-h));
      z-index: 10;
    }

    .list-panel {
      overflow: clip;
    }

    .side-scroll {
      height: auto;
      overflow: visible;
    }
  }

  /* Móvil: dos líneas. Título y acciones arriba; canal, tipo y duración debajo. */
  @media (max-width: 600px) {
    .genre-select {
      max-width: 100%;
    }

    .track {
      grid-template-columns: auto 3rem minmax(0, 1fr) auto;
      grid-template-areas:
        'check thumb info actions'
        'check thumb tags tags';
      gap: 0.2rem 0.6rem;
      padding: 0.6rem 0.75rem;
    }

    .thumb {
      grid-area: thumb;
      align-self: start;
    }

    .track-info {
      grid-area: info;
    }

    .row-actions {
      grid-area: actions;
    }

    /* Una línea: el canal cede espacio (con «…») y el tipo y la duración se quedan. */
    .track-tags {
      grid-area: tags;
      display: flex;
      align-items: center;
      min-width: 0;
      gap: 0.5rem;
    }

    .track-channel {
      flex: 1 1 0;
    }

    .track-kind {
      flex: none;
    }

    .track-channel :global(.avatar) {
      width: 24px;
      height: 24px;
    }

    .track-check {
      grid-area: check;
      align-self: start;
      padding-top: 0.55rem;
    }

    /* La barra de selección ocupa tres líneas: aquí sigue el scroll normal. */
    .toolbar-fixed {
      position: static;
    }

  }

  /* Móvil y tableta: barra de acciones fija abajo (como la consola de Link). */
  .action-bar {
    position: fixed;
    inset: auto 0 0;
    z-index: 15;
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.6rem 0.75rem calc(0.6rem + env(safe-area-inset-bottom));
    background: var(--panel);
    border-top: 4px solid var(--accent);
    box-shadow: 0 -4px 0 #000;
  }

  .action-count {
    margin-right: auto;
    font-family: var(--font-mono);
    font-weight: 700;
    color: var(--ok);
    line-height: 1.1;
  }

  .action-bar .btn {
    padding-inline: 0.65rem;
    min-width: 0;
  }

  @media (max-width: 480px) {
    /* El recuento queda como número; «marcadas» solo para lectores de pantalla. */
    .action-count span {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip: rect(0 0 0 0);
    }
  }

  .action-count span {
    display: block;
    font-family: var(--font-ui);
    font-size: var(--fs-xs);
    font-weight: 400;
    color: var(--text-muted);
  }

  .ai-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
    font-size: var(--fs-xs);
  }
</style>
