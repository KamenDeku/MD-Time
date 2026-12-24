<script lang="ts">
  import Icon from './Icon.svelte';
  import { fit } from '../lib/fit';
  import { tip } from '../lib/tooltip';
  import { onMount, tick } from 'svelte';
  import {
    analyze,
    ApiError,
    addFavorito,
    createDownload,
    deleteFavorito,
    errorMessage,
    getFavoritos,
    getSettings,
    previewNames,
    safeHttpUrl,
    type AnalyzeResult,
    type DownloadItem,
    type Favorito,
    type NamePreview,
    type NamePreviewInput,
    type NameStatus,
    type PlaylistEntry,
    type PlaylistPreview,
    type TrackKind,
    type VideoPreview,
  } from '../lib/api';
  import { formatDuration, nameStatusHint } from '../lib/format';
  import { queue } from '../lib/queue.svelte';
  import ChannelBadge from './ChannelBadge.svelte';
  import DownloadDock from './DownloadDock.svelte';

  interface Props {
    onQueued: (jobId: string) => void;
  }

  let { onQueued }: Props = $props();

  let url = $state('');
  let analyzing = $state(false);
  let submitting = $state(false);
  let error = $state<string | null>(null);
  let submitError = $state<string | null>(null);
  // Sin proxies: con miles de filas, solo se reasignan enteros.
  let result = $state.raw<AnalyzeResult | null>(null);
  let selection = $state.raw<Record<number, boolean>>({});
  let mode = $state<TrackKind>('audio');
  let askPlaylist = $state(false);
  let pendingUrl = $state('');
  let favoritos = $state<Favorito[]>([]);
  // Carrusel de accesos rápidos: sin avance solo; flechas, deslizar y teclado.
  let strip = $state<HTMLElement | null>(null);
  let canPrev = $state(false);
  let canNext = $state(false);

  function measureStrip(): void {
    if (!strip) return;
    canPrev = strip.scrollLeft > 4;
    canNext = strip.scrollLeft + strip.clientWidth < strip.scrollWidth - 1;
  }

  function slide(direction: 1 | -1): void {
    strip?.scrollBy({
      left: direction * strip.clientWidth * 0.8,
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
    });
  }

  $effect(() => {
    void favoritos.length;
    if (!strip) return;
    measureStrip();
    const watch = new ResizeObserver(measureStrip);
    watch.observe(strip);
    return () => watch.disconnect();
  });
  let favoritosWarning = $state<string | null>(null);
  let favoritoName = $state('');
  let favoritosError = $state<string | null>(null);
  let savingFavorito = $state(false);

  // Listas largas: el servidor da bloques de 500; aquí se juntan al final de la lista.
  let loadingMore = $state(false);
  let loadingAll = $state(false);
  let moreError = $state<string | null>(null);
  let repeatsSkipped = $state(0);
  /** Ya se juntó algún bloque: el pie queda con el resultado («Lista completa»). */
  let joinedBlocks = $state(false);
  // Bloque siguiente (índice real). Las respuestas de otro análisis se descartan por su número.
  let nextStart = 1;
  let analysisId = 0;
  let loadedUrl = '';
  // Lo que llega después se marca como en el primer bloque, salvo tras «Desmarcar todo».
  let markNewRows = true;
  let controller: AbortController | null = null;
  let stopLoadAll = false;
  /** El usuario canceló la carga: arriba se deja a la vista el estado hasta la siguiente. */
  let cancelled = $state(false);
  // «Reintentar» tras un fallo en «Cargar todas» sigue cargando todas.
  let retryAll = false;

  // Más de 500 marcados: se envían trabajos de hasta 500, en orden, cada uno con su clave.
  const JOB_LIMIT = 500;
  interface Chunk {
    items: DownloadItem[];
    requestId: string;
    jobId: string | null;
  }
  interface Batch {
    mode: TrackKind;
    chunks: Chunk[];
  }
  let batch = $state.raw<Batch | null>(null);
  let pendingChunks = $derived(batch ? batch.chunks.filter((chunk) => chunk.jobId === null) : []);

  // Poner nombres → revisar → Aplicar. Las claves son el número del elemento (0 si es un video).
  const STATUS = { segura: 'Segura', probable: 'Probable', revisar: 'Por revisar' } as const;
  const CHIP = { segura: 'chip-done', probable: 'chip-running', revisar: 'chip-queued' } as const;
  let renameState = $state<'idle' | 'review' | 'applied'>('idle');
  let naming = $state(false);
  let drafts = $state<Record<number, string>>({});
  let proposals = $state.raw<Record<number, NamePreview>>({});
  let applied = $state.raw<Record<number, string>>({});
  // Orden fijado al abrir la revisión: lo dudoso arriba, sin saltos mientras se escribe.
  let ranks = $state.raw<Map<number, number>>(new Map());

  let playlist = $derived<PlaylistPreview | null>(
    result !== null && result.kind === 'playlist' ? result : null,
  );
  let video = $derived<VideoPreview | null>(
    result !== null && result.kind === 'video' ? result : null,
  );
  let thumbnail = $derived(video ? safeHttpUrl(video.thumbnail) : null);
  let availableEntries = $derived(playlist ? playlist.entries.filter((entry) => entry.available) : []);
  let selectedEntries = $derived(
    playlist ? playlist.entries.filter((entry) => entry.available && selection[entry.index]) : [],
  );
  let selectedCount = $derived(selectedEntries.length);
  let loaded = $derived(playlist ? playlist.entries.length : 0);
  let listTotal = $derived(playlist?.total ?? null);
  let hasMore = $derived(Boolean(playlist?.has_more));
  let jobsNeeded = $derived(Math.ceil(selectedCount / JOB_LIMIT));
  /** «500 de 1234» si se sabe el total; «500 cargadas» si no. */
  let loadedLabel = $derived(
    listTotal !== null && listTotal > 0 ? `${loaded} de ${listTotal}` : `${loaded} cargadas`,
  );
  let moreStatus = $derived.by(() => {
    if (!playlist) {
      return '';
    }
    const repeats =
      repeatsSkipped > 0
        ? ` · ${repeatsSkipped} ${repeatsSkipped === 1 ? 'repetida omitida' : 'repetidas omitidas'}`
        : '';
    if (loadingAll) {
      return `Cargando todas… ${loadedLabel}${repeats}`;
    }
    if (loadingMore) {
      return `Cargando el siguiente bloque… ${loadedLabel}${repeats}`;
    }
    if (hasMore) {
      return `${loadedLabel}${repeats}`;
    }
    if (playlist.limit_reached) {
      const max = playlist.max_items ?? loaded;
      const whole = listTotal !== null ? `; la lista tiene ${listTotal}` : '';
      return `${loaded} cargadas. Se alcanzó el máximo de ${max} canciones por lista${whole}.${repeats}`;
    }
    return `Lista completa: ${loaded} ${loaded === 1 ? 'canción' : 'canciones'}.${repeats}`;
  });
  let showMore = $derived(
    Boolean(playlist) &&
      (hasMore || loadingMore || joinedBlocks || Boolean(playlist?.limit_reached) || moreError !== null || repeatsSkipped > 0),
  );
  let alreadyOwned = $derived(
    selectedEntries.filter((entry) => entry.existing[mode] !== null).length,
  );
  let videoExisting = $derived(video ? video.existing[mode] : null);
  let markedCount = $derived(playlist ? selectedCount : video && videoExisting === null ? 1 : 0);

  /** Lo marcado, con los datos que el servidor necesita para proponer el nombre. */
  let targets = $derived.by((): { key: number; title: string; input: NamePreviewInput }[] => {
    if (playlist) {
      const list = playlist;
      return selectedEntries.map((entry) => ({
        key: entry.index,
        title: entry.title,
        input: {
          title: entry.title.slice(0, 300),
          channel: entry.channel?.slice(0, 300) ?? null,
          channel_url: entry.channel_url && entry.channel_url.length <= 2048 ? entry.channel_url : null,
          playlist: list.title.slice(0, 300),
          n: entry.index,
        },
      }));
    }
    if (video && markedCount === 1) {
      return [
        {
          key: 0,
          title: video.title,
          input: {
            title: video.title.slice(0, 300),
            channel: video.uploader?.slice(0, 300) ?? null,
            channel_url:
              video.channel_url && video.channel_url.length <= 2048 ? video.channel_url : null,
          },
        },
      ];
    }
    return [];
  });
  const sameName = (name: string): string => name.trim().normalize('NFC').toLowerCase();
  /** Nombres repetidos dentro de lo marcado (con lo escrito ahora). */
  let repeated = $derived.by(() => {
    const seen = new Map<string, number>();
    for (const target of targets) {
      const name = sameName(drafts[target.key] ?? '');
      if (name) {
        seen.set(name, (seen.get(name) ?? 0) + 1);
      }
    }
    return new Set(
      targets
        .filter((target) => (seen.get(sameName(drafts[target.key] ?? '')) ?? 0) > 1)
        .map((target) => target.key),
    );
  });
  let named = $derived(targets.filter((target) => applied[target.key]).length);
  // Los no disponibles (privados, borrados) no se pueden descargar: no se muestran.
  let hiddenCount = $derived(loaded - availableEntries.length);
  let listed = $derived(
    playlist && renameState !== 'idle'
      ? [...availableEntries].sort(
          (a, b) => (ranks.get(a.index) ?? 2) - (ranks.get(b.index) ?? 2) || a.index - b.index,
        )
      : availableEntries,
  );
  const flagged = (key: number): boolean =>
    renameState === 'review' && (proposals[key]?.status === 'revisar' || repeated.has(key));
  let dockNote = $derived.by(() => {
    if (!result) {
      return 'Analiza un link para elegir qué descargar.';
    }
    if (videoExisting) {
      return `Ya está en tu biblioteca como ${mode}.`;
    }
    if (renameState === 'review') {
      return 'Revisa los nombres, corrige los que estén mal y pulsa «Aplicar nombres». Todavía no se descarga nada.';
    }
    const quality =
      mode === 'video'
        ? 'Video en 720p; si no hay, 480p.'
        : 'Se extrae el audio original sin recodificar.';
    if (alreadyOwned === 0) {
      return splitNote ? `${quality} ${splitNote}` : quality;
    }
    const owned = alreadyOwned === 1 ? 'marcado ya está' : 'marcados ya están';
    const omitted = `${alreadyOwned} ${owned} en la biblioteca y se omitirán.`;
    return splitNote ? `${quality} ${omitted} ${splitNote}` : `${quality} ${omitted}`;
  });
  let splitNote = $derived(
    playlist && selectedCount > JOB_LIMIT
      ? `Son ${selectedCount} canciones: se crearán ${jobsNeeded} trabajos de hasta ${JOB_LIMIT}, en orden.`
      : '',
  );
  let canSubmit = $derived.by(() => {
    if (batch) {
      return !submitting && renameState !== 'review';
    }
    if (!result || submitting || renameState === 'review') {
      return false;
    }
    if (result.kind === 'playlist') {
      return selectedCount > 0;
    }
    return result.existing[mode] === null;
  });

  onMount(() => {
    void (async () => {
      try {
        const settings = await getSettings();
        mode = settings.default_mode;
      } catch {
        // sin ajustes se queda en audio, que es el valor por defecto del contrato
      }
      try {
        const data = await getFavoritos();
        favoritos = data.favoritos;
        favoritosWarning = data.warning;
      } catch (cause) {
        favoritosError = errorMessage(cause);
      }
    })();
  });

  function needsPlaylistChoice(raw: string): boolean {
    try {
      const parsed = new URL(raw);
      return parsed.searchParams.has('list') && parsed.searchParams.has('v');
    } catch {
      return false;
    }
  }

  function validateUrl(raw: string): string | null {
    const text = raw.trim();
    if (!text) {
      return 'Pega un link primero.';
    }
    try {
      const parsed = new URL(text);
      if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
        return 'Solo se aceptan links http o https.';
      }
    } catch {
      return 'El link no es una URL válida.';
    }
    return null;
  }

  function startAnalyze(): void {
    error = null;
    const text = url.trim();
    const problem = validateUrl(text);
    if (problem) {
      error = problem;
      return;
    }

    if (needsPlaylistChoice(text)) {
      pendingUrl = text;
      askPlaylist = true;
      return;
    }
    void runAnalyze(text, false);
  }

  function useFavorito(item: Favorito): void {
    url = item.url;
    startAnalyze();
  }

  async function saveFavorito(): Promise<void> {
    favoritosError = null;
    if (!result) {
      favoritosError = 'Analiza un link antes de guardarlo.';
      return;
    }
    if (!favoritoName.trim()) {
      favoritosError = 'Escribe un nombre para el acceso rápido.';
      return;
    }
    savingFavorito = true;
    try {
      const data = await addFavorito(favoritoName, url);
      favoritos = data.favoritos;
      favoritosWarning = data.warning;
      favoritoName = '';
    } catch (cause) {
      favoritosError = errorMessage(cause);
    } finally {
      savingFavorito = false;
    }
  }

  async function removeFavorito(index: number): Promise<void> {
    favoritosError = null;
    try {
      const data = await deleteFavorito(index);
      favoritos = data.favoritos;
      favoritosWarning = data.warning;
    } catch (cause) {
      favoritosError = errorMessage(cause);
    }
  }

  async function runAnalyze(target: string, asPlaylist: boolean): Promise<void> {
    // Lo que tarde de un análisis anterior ya no cuenta.
    const id = ++analysisId;
    controller?.abort();
    const own = new AbortController();
    controller = own;
    askPlaylist = false;
    analyzing = true;
    error = null;
    // Una descarga a medias no se pierde ni se mezcla con este link: sus trabajos siguen
    // congelados en `batch`, y el aviso dice cómo terminarla o quitarla.
    const leftover = pendingChunks.length;
    submitError =
      batch !== null && leftover > 0
        ? `Quedan ${leftover === 1 ? '1 trabajo' : `${leftover} trabajos`} sin crear de la descarga anterior. ` +
          '«Reintentar lo que falta» los crea; «Descartar lo pendiente» los quita.'
        : null;
    result = null;
    selection = {};
    loadingMore = false;
    loadingAll = false;
    moreError = null;
    cancelled = false;
    repeatsSkipped = 0;
    joinedBlocks = false;
    markNewRows = true;
    resetNames();
    try {
      const data = await analyze(target, asPlaylist, undefined, own.signal);
      if (id !== analysisId) {
        return;
      }
      url = target;
      loadedUrl = target;
      result = data;
      nextStart = data.kind === 'playlist' ? (data.start ?? 1) + data.count : 1;
      preselect(data);
    } catch (cause) {
      if (id === analysisId) {
        error = errorMessage(cause);
      }
    } finally {
      if (id === analysisId) {
        analyzing = false;
        controller = null;
      }
    }
  }

  /** Pide el bloque siguiente y lo junta a lo ya cargado. `ok` es false si falló o se canceló. */
  async function fetchNextBlock(): Promise<'ok' | 'error' | 'stopped'> {
    const id = analysisId;
    const current = playlist;
    if (!current || !current.has_more) {
      return 'stopped';
    }
    const own = new AbortController();
    controller = own;
    moreError = null;
    try {
      const data = await analyze(loadedUrl, true, nextStart, own.signal);
      if (id !== analysisId || own.signal.aborted) {
        return 'stopped';
      }
      if (data.kind !== 'playlist') {
        throw new Error('El servidor no devolvió una lista.');
      }
      mergeBlock(data);
      return 'ok';
    } catch (cause) {
      if (id !== analysisId || own.signal.aborted) {
        return 'stopped';
      }
      moreError = `No se pudo cargar desde la canción ${nextStart}: ${errorMessage(cause)} Lo ya cargado sigue aquí.`;
      return 'error';
    } finally {
      if (controller === own) {
        controller = null;
      }
    }
  }

  /**
   * Guarda dónde está la primera fila visible para mantenerla ahí mientras llegan bloques. En
   * escritorio la lista se desplaza dentro de su caja y filas de arriba aún sin pintar
   * (`content-visibility`) cambian de alto al pintarse sin que Firefox compense el scroll.
   * `restore` la devuelve a su sitio en cada cuadro, antes de pintarlo, durante un segundo;
   * `done` suelta todo un segundo después. Si la persona desplaza o toca algo, deja de corregir.
   */
  function keepPlace(): { restore: () => void; done: () => void } {
    const none = { restore: () => {}, done: () => {} };
    const list = document.querySelector<HTMLElement>('.entries');
    if (!list) {
      return none;
    }
    const scroller = ['auto', 'scroll'].includes(getComputedStyle(list).overflowY) ? list : null;
    const viewTop = scroller ? scroller.getBoundingClientRect().top : 0;
    const anchor = [...list.children].find((row) => row.getBoundingClientRect().bottom > viewTop);
    if (!anchor) {
      return none;
    }
    const top = anchor.getBoundingClientRect().top;
    const fix = () => {
      const shift = anchor.getBoundingClientRect().top - top;
      if (anchor.isConnected && Math.abs(shift) > 1) {
        if (scroller) {
          scroller.scrollTop += shift;
        } else {
          window.scrollBy(0, shift);
        }
      }
    };
    const inputs = ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const;
    let frame = 0;
    let timer = 0;
    let moved = false;
    const release = () => {
      cancelAnimationFrame(frame);
      clearTimeout(timer);
      for (const type of inputs) {
        window.removeEventListener(type, giveUp, true);
      }
    };
    function giveUp(): void {
      moved = true;
      release();
    }
    for (const type of inputs) {
      window.addEventListener(type, giveUp, { capture: true, passive: true });
    }
    return {
      restore: () => {
        if (moved) {
          return;
        }
        cancelAnimationFrame(frame);
        const until = performance.now() + 1000;
        const step = () => {
          fix();
          if (performance.now() < until) {
            frame = requestAnimationFrame(step);
          }
        };
        step();
      },
      done: () => {
        if (!moved) {
          timer = window.setTimeout(release, 1000);
        }
      },
    };
  }

  function mergeBlock(data: PlaylistPreview): void {
    const current = playlist;
    if (!current) {
      return;
    }
    // La lista pudo cambiar entre bloques: lo que ya está (por índice o por link) no se repite.
    const indices = new Set(current.entries.map((entry) => entry.index));
    const links = new Set(current.entries.flatMap((entry) => (entry.url ? [entry.url] : [])));
    const fresh = data.entries.filter(
      (entry) => !indices.has(entry.index) && !(entry.url && links.has(entry.url)),
    );
    repeatsSkipped += data.entries.length - fresh.length;
    joinedBlocks = true;
    if (markNewRows) {
      const next = { ...selection };
      for (const entry of fresh) {
        if (entry.available && entry.existing[mode] === null) {
          next[entry.index] = true;
        }
      }
      selection = next;
    }
    nextStart = (data.start ?? nextStart) + data.count;
    result = {
      ...current,
      entries: [...current.entries, ...fresh],
      count: current.entries.length + fresh.length,
      total: data.total ?? current.total ?? null,
      has_more: data.count > 0 && Boolean(data.has_more),
      limit_reached: Boolean(data.limit_reached),
      max_items: data.max_items ?? current.max_items,
      truncated: data.truncated,
    };
  }

  async function loadMore(all: boolean): Promise<void> {
    if (loadingMore || loadingAll || !playlist) {
      return;
    }
    const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const fromButton = active !== null && active.closest('.more:not(.more-top)') !== null;
    const fromTop = active !== null && active.closest('.more-top') !== null;
    const before = playlist.entries.length;
    // Se guarda antes de tocar nada: mostrar «Cargando…» ya puede mover la lista.
    const place = keepPlace();
    stopLoadAll = false;
    cancelled = false;
    loadingMore = !all;
    loadingAll = all;
    try {
      for (let blocks = 0; blocks < 20 && playlist?.has_more && !stopLoadAll; blocks += 1) {
        if ((await fetchNextBlock()) !== 'ok') {
          break;
        }
        void tick().then(place.restore);
        if (!all) {
          break;
        }
      }
    } finally {
      loadingMore = false;
      loadingAll = false;
      place.done();
    }
    retryAll = all && moreError !== null;
    // Quien navega con el teclado sigue por la primera fila nueva, no por el final.
    if (fromButton && playlist && playlist.entries.length > before) {
      await tick();
      const first = playlist.entries[before];
      document.querySelector<HTMLInputElement>(`input[data-index="${first.index}"]`)?.focus({ preventScroll: true });
    } else if (fromTop) {
      // Desde arriba el foco vuelve a la cabecera: ni el scroll ni el foco saltan al final de la lista.
      await tick();
      (
        document.querySelector<HTMLElement>('.more-top [data-more-primary]') ??
        document.querySelector<HTMLElement>('.more-top [data-more-status]')
      )?.focus({ preventScroll: true });
    }
  }

  function cancelLoad(): void {
    stopLoadAll = true;
    cancelled = true;
    controller?.abort();
  }

  function preselect(data: AnalyzeResult): void {
    if (data.kind === 'playlist') {
      const next: Record<number, boolean> = {};
      for (const entry of data.entries) {
        if (entry.available && entry.existing[mode] === null) {
          next[entry.index] = true;
        }
      }
      selection = next;
      return;
    }
    selection = {};
    // Si lo que ya existe es justo el modo elegido, se ofrece el otro.
    if (data.existing[mode] !== null) {
      const other: TrackKind = mode === 'audio' ? 'video' : 'audio';
      if (data.existing[other] === null) {
        mode = other;
      }
    }
  }

  function resetNames(): void {
    renameState = 'idle';
    drafts = {};
    proposals = {};
    applied = {};
    ranks = new Map();
  }

  /** «Poner nombres»: pide un nombre para cada marcado y abre la revisión. */
  async function startNames(): Promise<void> {
    submitError = null;
    const missing = targets.filter((target) => proposals[target.key] === undefined);
    naming = true;
    try {
      if (missing.length > 0) {
        const { previews } = await previewNames(missing.map((target) => target.input));
        const nextProposals = { ...proposals };
        const nextDrafts = { ...drafts };
        missing.forEach((target, position) => {
          const preview = previews[position];
          if (preview) {
            nextProposals[target.key] = preview;
            nextDrafts[target.key] = preview.proposed;
          }
        });
        proposals = nextProposals;
        drafts = nextDrafts;
      }
      // Lo dudoso y lo repetido primero, y luego lo ya nombrado.
      const next = new Map<number, number>();
      for (const target of targets) {
        next.set(target.key, proposals[target.key]?.status === 'revisar' || repeated.has(target.key) ? 0 : 1);
      }
      ranks = next;
      renameState = 'review';
    } catch (cause) {
      submitError = errorMessage(cause);
    } finally {
      naming = false;
    }
  }

  async function applyNames(): Promise<void> {
    const next: Record<number, string> = {};
    for (const target of targets) {
      const name = (drafts[target.key] ?? '').trim();
      if (name) {
        next[target.key] = name;
      }
    }
    applied = next;
    renameState = 'applied';
    // El foco no se queda en el botón que desaparece: va a «Editar nombres».
    await tick();
    document.querySelector<HTMLButtonElement>('[data-edit-names]')?.focus();
  }

  function cancelNames(): void {
    if (Object.keys(applied).length === 0) {
      resetNames();
      return;
    }
    drafts = { ...drafts, ...applied };
    renameState = 'applied';
  }

  function toggleEntry(entry: PlaylistEntry): void {
    selection = { ...selection, [entry.index]: !selection[entry.index] };
  }

  function setAll(value: boolean): void {
    if (!playlist) {
      return;
    }
    markNewRows = value;
    const next: Record<number, boolean> = {};
    if (value) {
      for (const entry of playlist.entries) {
        if (entry.available) {
          next[entry.index] = true;
        }
      }
    }
    selection = next;
  }

  const newKey = (): string =>
    (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}${Math.random()}`).replace(/[^A-Za-z0-9]/g, '');

  const numbers = (list: number[]): string =>
    list.length < 2 ? list.join('') : `${list.slice(0, -1).join(', ')} y ${list.at(-1)}`;

  function discardBatch(): void {
    batch = null;
    submitError = null;
  }

  async function submitDownload(): Promise<void> {
    if (submitting) {
      return;
    }
    submitError = null;
    if (batch === null) {
      if (!result) {
        return;
      }
      let items: DownloadItem[] = [];
      if (result.kind === 'playlist') {
        items = result.entries
          .filter((entry) => entry.available && entry.url !== null && selection[entry.index])
          .map((entry) => ({
            url: entry.url as string,
            title: entry.title,
            ...(renameState === 'applied' && applied[entry.index] ? { name: applied[entry.index] } : {}),
          }));
      } else {
        items = [
          {
            url: result.url,
            title: result.title,
            ...(renameState === 'applied' && applied[0] ? { name: applied[0] } : {}),
          },
        ];
      }
      if (items.length === 0) {
        submitError = 'Marca al menos un elemento de la lista.';
        return;
      }
      const key = newKey();
      const chunks: Chunk[] = [];
      for (let from = 0; from < items.length; from += JOB_LIMIT) {
        chunks.push({
          items: items.slice(from, from + JOB_LIMIT),
          requestId: `${key}-${chunks.length + 1}`,
          jobId: null,
        });
      }
      batch = { mode, chunks };
    }
    await sendBatch(batch);
  }

  /** Crea, en orden, los trabajos que faltan; los ya creados no se tocan. */
  async function sendBatch(current: Batch): Promise<void> {
    submitting = true;
    let failure: { cause: unknown; at: number } | null = null;
    try {
      for (const [at, chunk] of current.chunks.entries()) {
        if (chunk.jobId !== null) {
          continue;
        }
        try {
          const job = await createDownload({
            mode: current.mode,
            items: chunk.items,
            request_id: chunk.requestId,
          });
          chunk.jobId = job.job_id;
        } catch (cause) {
          failure = { cause, at };
          break;
        }
      }
    } finally {
      submitting = false;
    }
    const created = current.chunks.flatMap((chunk, at) => (chunk.jobId !== null ? [at + 1] : []));
    if (created.length > 0) {
      void queue.refresh();
    }
    if (failure === null) {
      batch = null;
      onQueued(current.chunks[0].jobId as string);
      return;
    }
    const total = current.chunks.length;
    const reason = errorMessage(failure.cause);
    // Un 4xx sin nada creado no dejó rastro: lo siguiente es una descarga nueva con lo marcado.
    const clean = created.length === 0 && failure.cause instanceof ApiError && failure.cause.status < 500;
    if (clean) {
      batch = null;
      submitError = reason;
      return;
    }
    batch = { ...current };
    const missing = current.chunks.flatMap((chunk, at) => (chunk.jobId === null ? [at + 1] : []));
    const songs = missing.reduce((sum, n) => sum + current.chunks[n - 1].items.length, 0);
    submitError =
      total === 1
        ? `${reason} Pulsa «Reintentar lo que falta» para volver a enviar la misma descarga.`
        : created.length === 0
          ? `No se creó ningún trabajo de ${total}: ${reason} Pulsa «Reintentar lo que falta».`
          : `Se ${created.length === 1 ? 'creó el trabajo' : 'crearon los trabajos'} ${numbers(created)} de ${total}. ` +
            `Falta${missing.length === 1 ? '' : 'n'} ${missing.length === 1 ? 'el' : 'los'} ${numbers(missing)} ` +
            `(${songs} canciones): ${reason} «Reintentar lo que falta» crea solo ${missing.length === 1 ? 'ese' : 'esos'}.`;
  }

  $effect(() => () => controller?.abort());
</script>

{#snippet renameBox(key: number, title: string)}
  {#if renameState !== 'idle' && proposals[key] !== undefined}
    {@const preview = proposals[key]}
    <div class="rename" class:flag={flagged(key)}>
      {#if renameState === 'review'}
        <label class="rename-field">
          <span class="sr-only">Nombre nuevo para {title}</span>
          <input
            class="input"
            maxlength="300"
            aria-label={`Nombre nuevo para ${title}`}
            bind:value={drafts[key]}
          />
        </label>
        <p class="rename-meta">
          <span class={`chip ${CHIP[preview.status as NameStatus]}`} use:tip={nameStatusHint(preview.status)}>{STATUS[preview.status as NameStatus]}</span>
          {#if preview.origin}<span class="chip" use:tip={"De dónde viene el nombre propuesto"}>{preview.origin}</span>{/if}
          {#if repeated.has(key)}<span class="chip chip-failed" use:tip={"Otro elemento tendría el mismo nombre de archivo"}>Nombre repetido</span>{/if}
          <span class="faint">{preview.reason}</span>
          {#if drafts[key] !== preview.proposed}
            <button use:tip={"Vuelve a los valores de siempre"}
              class="btn btn-small"
              type="button"
              aria-label={`Restablecer ${title}`}
              onclick={() => (drafts[key] = preview.proposed)}
            >
              Restablecer
            </button>
          {/if}
        </p>
      {:else if applied[key]}
        <p class="rename-applied"><span class="faint">Se guardará como</span> {applied[key]}</p>
      {/if}
    </div>
  {/if}
{/snippet}

<section class="screen fit" use:fit>
  <header class="screen-head">
    <h1>Pega un link</h1>
    <p>
      Un video o una lista. Se guarda en tu biblioteca; el original no se toca.
    </p>
  </header>

  <div class="link-top">
  <form
    class="link-form panel"
    onsubmit={(event) => {
      event.preventDefault();
      startAnalyze();
    }}
  >
    <div class="field">
      <label for="link">Link del video o de la lista</label>
      <div class="link-row">
        <input
          id="link"
          class="input link-input"
          type="text"
          inputmode="url"
          autocomplete="off"
          spellcheck="false"
          placeholder="https://www.youtube.com/watch?v=..."
          bind:value={url}
          disabled={analyzing}
        />
        <button use:tip={"Lee el link y muestra lo que se puede descargar"} class="btn btn-primary" type="submit" disabled={analyzing}>
          <Icon name={analyzing ? 'spinner' : 'search'} />
          {analyzing ? 'Analizando…' : 'Analizar'}
        </button>
      </div>
    </div>
    <p class="faint hint"><Icon name="shield" size={16} />Se comprueba el link antes de descargar.</p>
  </form>

  <section class="quick-links panel" aria-labelledby="quick-links-title">
      <header class="quick-links-head">
        <div>
          <h2 id="quick-links-title"><Icon name="star" />Accesos rápidos</h2>
          <p class="muted">Tus links guardados.</p>
        </div>
        {#if result}
          <form
            class="save-link"
            onsubmit={(event) => {
              event.preventDefault();
              void saveFavorito();
            }}
          >
            <label class="sr-only" for="quick-link-name">Nombre del acceso rápido</label>
            <input
              id="quick-link-name"
              class="input"
              placeholder="Nombre"
              maxlength="120"
              bind:value={favoritoName}
              disabled={savingFavorito}
            />
            <button class="btn btn-small btn-primary" type="submit" disabled={savingFavorito}>
              <Icon name="save" />Guardar link
            </button>
          </form>
        {/if}
      </header>
      {#if favoritos.length > 0}
        <div class="carousel">
          <button
            class="btn btn-icon carousel-arrow"
            type="button"
            aria-label="Accesos anteriores"
            use:tip={'Anteriores'}
            hidden={!canPrev}
            onclick={() => slide(-1)}
          >
            <Icon name="chevron-left" />
          </button>
          <!-- Enfocable: con el teclado, las flechas desplazan la fila. -->
          <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
          <ul
            class="quick-links-list"
            aria-label="Accesos rápidos guardados"
            tabindex="0"
            bind:this={strip}
            onscroll={measureStrip}
          >
          {#each favoritos as item, index (item.url + item.nombre)}
            <li>
              <button use:tip={"Carga este link guardado"} class="btn quick-link" type="button" onclick={() => useFavorito(item)}>
                <Icon name="link" size={16} />{item.nombre}
              </button>
              <button
                class="btn btn-icon remove-link"
                type="button"
                aria-label={`Quitar ${item.nombre}`}
                use:tip={'Quitar de accesos rápidos'}
                onclick={() => void removeFavorito(index)}
              >
                <Icon name="close" />
              </button>
            </li>
          {/each}
          </ul>
          <button
            class="btn btn-icon carousel-arrow"
            type="button"
            aria-label="Accesos siguientes"
            use:tip={'Siguientes'}
            hidden={!canNext}
            onclick={() => slide(1)}
          >
            <Icon name="chevron-right" />
          </button>
        </div>
      {/if}
      {#if favoritosWarning}
        <p class="banner banner-warn" role="alert">{favoritosWarning}</p>
      {/if}
      {#if favoritosError}
        <p class="banner banner-danger" role="alert">{favoritosError}</p>
      {/if}
  </section>
  </div>

  {#if error}
    <div class="banner banner-danger" role="alert">
      <p>{error}</p>
    </div>
  {/if}

  {#if askPlaylist}
    <section class="panel decision" aria-live="polite">
      <h2><Icon name="question" />Video dentro de una lista</h2>
      <p class="muted">¿Solo el video o toda la lista?</p>
      <div class="actions">
        <button use:tip={"Analiza solo este video, sin la lista"} class="btn btn-primary" type="button" onclick={() => void runAnalyze(pendingUrl, false)}>
          <Icon name="video" />Analizar el video
        </button>
        <button use:tip={"Analiza todos los videos de la lista"} class="btn" type="button" onclick={() => void runAnalyze(pendingUrl, true)}>
          <Icon name="list" />Analizar la lista completa
        </button>
        <button class="btn-link" type="button" onclick={() => (askPlaylist = false)}>
          <Icon name="close" size={16} />Cancelar
        </button>
      </div>
    </section>
  {/if}

  {#if video}
    <section class="preview panel" aria-labelledby="video-title">
      {#if thumbnail}
        <img class="cover" src={thumbnail} alt="" referrerpolicy="no-referrer" />
      {:else}
        <div class="cover cover-empty" aria-hidden="true">♪</div>
      {/if}
      <div class="preview-body">
        <h2 id="video-title">{video.title}</h2>
        <p class="muted">Duración {formatDuration(video.duration)}</p>
        {#if videoExisting}
          <p class="banner banner-warn owned">
            Ya en tu biblioteca ({mode === 'audio' ? 'audio' : 'video'}).
          </p>
        {/if}
      </div>
      <ChannelBadge
        stacked
        name={video.uploader}
        avatar={video.channel_avatar}
        url={video.channel_url}
      />
      <div class="preview-rename">{@render renameBox(0, video.title)}</div>
    </section>
  {/if}

{#snippet moreControls(top: boolean)}
  <!-- Una sola región viva (la de abajo): la de arriba es texto normal, sin aria-live ni alert, para no anunciar dos veces. -->
  <div class="more" class:more-top={top} role="group" aria-label={top ? 'Cargar más, cabecera de la lista' : 'Cargar más, final de la lista'}>
    {#if !top || loadingMore || loadingAll || moreError !== null || cancelled}
      <p
        class="more-status"
        data-more-status
        tabindex="-1"
        role={top ? undefined : 'status'}
        aria-live={top ? undefined : 'polite'}
      >{moreStatus}</p>
    {/if}
    {#if moreError}
      <p class="banner banner-danger" role={top ? undefined : 'alert'}>{moreError}</p>
    {/if}
    <div class="more-buttons">
    {#if loadingMore || loadingAll}
      <button class="btn btn-small" type="button" onclick={cancelLoad} aria-label={top ? 'Cancelar la carga, cabecera' : undefined}><Icon name="close" />Cancelar</button>
    {:else if hasMore}
      <button
        class="btn"
        type="button"
        data-more-primary
        aria-label={top ? `${moreError ? 'Reintentar' : 'Cargar más canciones'}, desde la cabecera` : undefined}
        use:tip={'Pide las siguientes 500 canciones de la lista'}
        onclick={() => void loadMore(moreError !== null && retryAll)}
      >
        <Icon name={moreError ? 'reload' : 'plus'} />{moreError ? 'Reintentar' : 'Cargar más canciones'}
      </button>
      <button
        class={top ? 'btn' : 'btn btn-small'}
        type="button"
        aria-label={top ? 'Cargar todas, desde la cabecera' : undefined}
        use:tip={'Pide todos los bloques seguidos; puedes cancelar y se queda lo cargado'}
        onclick={() => void loadMore(true)}
      >
        <Icon name="download-box" />Cargar todas
      </button>
    {/if}
    </div>
  </div>
{/snippet}

  {#if playlist}
    <section class="playlist panel fill" aria-labelledby="playlist-title">
      <header class="playlist-head">
        <div class="playlist-title-block">
          <h2 id="playlist-title">{playlist.title}</h2>
          <ChannelBadge
            name={playlist.uploader}
            avatar={playlist.channel_avatar}
            url={playlist.channel_url}
          />
          <div class="loaded-row">
            <p class="muted">
              {loaded} elementos cargados{#if listTotal !== null && listTotal > loaded}{' '}de {listTotal}{/if}{#if hiddenCount > 0}{' '}· {hiddenCount} no disponible{hiddenCount === 1 ? '' : 's'} oculto{hiddenCount === 1 ? '' : 's'}{/if}
            </p>
            {#if showMore}
              {@render moreControls(true)}
            {/if}
          </div>
          {#if hasMore || (listTotal !== null && listTotal > loaded)}
            <p class="scope faint" id="mark-scope">
              Marcar todo: solo las {loaded} cargadas{#if listTotal !== null}{' '}(la lista tiene {listTotal}){/if}.
            </p>
          {/if}
        </div>
        <div class="actions">
          <button
            class="btn btn-small"
            type="button"
            onclick={() => setAll(true)}
            use:tip={hasMore || (listTotal !== null && listTotal > loaded) ? `Solo las ${loaded} cargadas` : 'Marca todas las de la lista'}
            aria-describedby={hasMore ? 'mark-scope' : undefined}
            disabled={availableEntries.length === 0}
          >
            <Icon name="checkbox-on" />Marcar todo
          </button>
          <button
            class="btn btn-small"
            type="button"
            onclick={() => setAll(false)}
            disabled={selectedCount === 0}
          >
            <Icon name="checkbox" />Desmarcar todo
          </button>
        </div>
      </header>

      <ul class="entries scroll-y" data-scroll-main>
        {#each listed as entry (entry.index)}
          {@const thumb = safeHttpUrl(entry.thumbnail)}
          <li
            class:flag={Boolean(selection[entry.index]) && flagged(entry.index)}
            class:naming={renameState !== 'idle' && proposals[entry.index] !== undefined}
          >
            <label class="check entry-check">
              <input
                type="checkbox"
                checked={Boolean(selection[entry.index])}
                data-index={entry.index}
                onchange={() => toggleEntry(entry)}
                aria-label={`Elegir ${entry.title}`}
              />
              <span class="entry-index mono" aria-hidden="true">{entry.index}</span>
              <span class="entry-thumb">
                {#if thumb}
                  <img
                    src={thumb}
                    alt=""
                    width="96"
                    height="54"
                    loading="lazy"
                    decoding="async"
                    referrerpolicy="no-referrer"
                  />
                {/if}
              </span>
              <span class="entry-text">
                <span class="entry-title">{entry.title}</span>
                <span class="entry-meta muted">
                  {formatDuration(entry.duration)}
                  {#if entry.existing[mode]}
                    · Ya en biblioteca
                  {/if}
                </span>
              </span>
              <ChannelBadge stacked name={entry.channel} url={entry.channel_url} />
            </label>
            {#if selection[entry.index]}
              {@render renameBox(entry.index, entry.title)}
            {/if}
          </li>
        {/each}
      </ul>

      {#if showMore}
        {@render moreControls(false)}
      {/if}
    </section>
  {/if}

  <DownloadDock
    bind:mode
    count={markedCount}
    {canSubmit}
    {submitting}
    downloadLabel={batch ? `Reintentar lo que falta (${pendingChunks.length})` : 'Descargar'}
    onDiscard={batch ? discardBatch : undefined}
    note={dockNote}
    error={submitError}
    analyzed={result !== null || analyzing}
    {renameState}
    canName={markedCount > 0 && !submitting}
    {naming}
    {named}
    onName={() => void startNames()}
    onApply={() => void applyNames()}
    onCancelNames={cancelNames}
    onDownload={() => void submitDownload()}
    onShowQueue={onQueued}
  />
</section>

<style>
  /* Tableta y móvil: cada bloque en su fila, como antes. */
  .link-top {
    display: contents;
  }

  .link-form {
    display: grid;
    gap: 0.7rem;
    padding: 1.25rem;
  }

  .link-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 0.65rem;
  }

  .link-input {
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
  }

  .decision {
    display: grid;
    gap: 0.8rem;
    padding: 1.25rem;
  }

  .quick-links {
    display: grid;
    gap: 0.9rem;
    padding: 1.15rem 1.25rem;
  }

  .quick-links-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    flex-wrap: wrap;
  }

  .quick-links-head h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  .save-link {
    display: flex;
    gap: 0.5rem;
    align-items: center;
  }

  .save-link .input {
    width: 10rem;
  }

  .carousel {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    min-width: 0;
  }

  .quick-links-list:focus-visible {
    outline-offset: -3px;
  }

  .carousel-arrow[hidden] {
    display: none;
  }

  /* Fila deslizable con imán: cada acceso se detiene alineado; en táctil sobran las flechas. */
  .quick-links-list {
    flex: 1;
    min-width: 0;
    display: flex;
    gap: 0.55rem;
    list-style: none;
    margin: 0;
    padding: 0.35rem 0.2rem;
    overflow-x: auto;
    scroll-snap-type: x proximity;
    scroll-padding-inline: 0.2rem;
    scrollbar-width: none;
    overscroll-behavior-x: contain;
  }

  .quick-links-list::-webkit-scrollbar {
    display: none;
  }

  .quick-links-list li {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    scroll-snap-align: start;
  }

  @media (pointer: coarse) {
    .carousel-arrow {
      display: none;
    }
  }

  .quick-link {
    min-height: 2.2rem;
  }

  .remove-link {
    width: 2.2rem;
    min-height: 2.2rem;
  }

  .decision h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.65rem;
  }

  .preview {
    display: grid;
    grid-template-columns: minmax(8.75rem, 13.75rem) minmax(0, 1fr) auto;
    gap: 1.1rem;
    padding: 1rem;
    align-items: center;
  }

  .cover {
    width: 100%;
    aspect-ratio: 16 / 9;
    object-fit: cover;
    background: var(--bg-raised);
  }

  .cover-empty {
    display: grid;
    place-items: center;
    border: 1px dashed var(--line);
    color: var(--text-faint);
    font-size: 2rem;
  }

  .preview-body {
    display: grid;
    gap: 0.45rem;
    min-width: 0;
  }

  .preview-body h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
    overflow-wrap: anywhere;
  }

  .owned {
    margin-top: 0.2rem;
  }

  .preview-rename {
    grid-column: 1 / -1;
    min-width: 0;
  }

  .preview-rename:empty {
    display: none;
  }

  .rename {
    display: grid;
    gap: 0.35rem;
    padding: 0.2rem 1.25rem 0.7rem calc(1.25rem + 1.05rem + 0.6rem);
  }

  .preview-rename .rename {
    padding: 0;
  }

  .rename-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
    font-size: var(--fs-xs);
  }

  .rename-applied {
    overflow-wrap: anywhere;
    font-size: var(--fs-sm);
  }

  .entries li.flag {
    box-shadow: inset 4px 0 0 var(--warn);
    background: var(--panel-strong);
  }

  .preview-rename .rename.flag {
    box-shadow: inset 4px 0 0 var(--warn);
    padding-left: 0.75rem;
  }

  .playlist-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    padding: 1.15rem 1.25rem;
    flex-wrap: wrap;
    background: var(--panel);
  }

  /* Con sitio de sobra, el título y "Marcar todo" acompañan el scroll. */
  @media (min-width: 700px) and (min-height: 700px) {
    .playlist-head {
      position: sticky;
      top: var(--header-h);
      z-index: 5;
      border-bottom: 2px solid var(--line);
    }
  }

  .scope {
    font-size: var(--fs-xs);
  }

  .more {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.6rem 0.8rem;
    padding: 1rem 1.25rem;
    border-top: 2px solid var(--line);
    background: var(--panel);
  }

  .more-buttons {
    display: contents;
  }

  /* Arriba va en la cabecera, junto al «cargados de N»: sin borde ni fondo propios. */
  .loaded-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem 1rem;
  }

  .more-top {
    flex: 1 1 auto;
    padding: 0;
    border-top: 0;
    background: transparent;
  }

  .more-top .more-status {
    flex-basis: 100%;
  }

  .more-top .more-buttons {
    display: flex;
    flex-wrap: nowrap;
    gap: 0.6rem;
    align-items: stretch;
  }

  .more-top .more-buttons .btn {
    white-space: nowrap;
  }

  @media (max-width: 480px) {
    .more-top {
      flex-basis: 100%;
    }

    .more-top .more-buttons {
      width: 100%;
    }

    .playlist .more-buttons .btn {
      flex: 1 1 0;
      min-width: 0;
      white-space: normal;
    }
  }

  .more-status:focus-visible {
    outline: 3px solid var(--accent, currentColor);
    outline-offset: 2px;
  }

  .more-status {
    flex: 1 1 14rem;
    font-size: var(--fs-sm);
    font-weight: 700;
  }

  .more .banner {
    flex-basis: 100%;
  }

  .playlist-title-block {
    display: grid;
    gap: 0.45rem;
    min-width: 0;
  }

  .playlist-head h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
    overflow-wrap: anywhere;
  }

  .entries {
    list-style: none;
    margin: 0;
    padding: 0;
    border-top: 1px solid var(--line-soft);
  }

  .entries li {
    border-top: 1px solid var(--line-soft);
    content-visibility: auto;
    contain-intrinsic-size: auto 5.6rem;
  }

  /* Con el cuadro de nombre la fila mide casi el doble: con la reserva normal, las filas aún
     sin pintar crecerían al aparecer y la lista saltaría (p. ej. al «Cargar más»). */
  .entries li.naming {
    contain-intrinsic-size: auto 11.1rem;
  }

  .entries li:first-child {
    border-top: 0;
  }

  .entry-check {
    display: grid;
    grid-template-columns: 1.05rem 2.1rem 6rem minmax(0, 1fr) auto;
    align-items: center;
    gap: 0.6rem;
    width: 100%;
    padding: 0.6rem 1.25rem;
  }

  .entry-check:hover {
    background: var(--panel-strong);
  }

  .entry-index {
    color: var(--text-faint);
    font-size: var(--fs-xs);
    text-align: right;
    padding-top: 0.1rem;
  }

  .entry-thumb {
    width: 6rem;
    height: 3.375rem;
    background: var(--bg-raised);
  }

  .entry-thumb img {
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }

  .entries input:checked ~ .entry-thumb {
    outline: 2px solid var(--accent);
  }

  .entry-text {
    display: grid;
    gap: 0.1rem;
    min-width: 0;
  }

  .entry-title {
    overflow-wrap: anywhere;
  }

  .entry-meta {
    font-size: var(--fs-xs);
  }

  @media (max-width: 640px) {
    .link-row {
      grid-template-columns: minmax(0, 1fr);
    }

    .preview {
      grid-template-columns: minmax(0, 1fr);
    }

    .save-link {
      width: 100%;
    }

    .save-link .input {
      min-width: 0;
      flex: 1;
    }

    .cover {
      max-width: 220px;
    }

    .entry-check {
      grid-template-columns: 1.05rem 64px minmax(0, 1fr) auto;
      padding-inline: 0.8rem;
    }

    .entry-index {
      display: none;
    }

    .entry-thumb {
      width: 64px;
      height: 36px;
    }
  }

  /* Escritorio: el campo del link y los accesos rápidos van lado a lado y ganan alto
     para los resultados. */
  @media (min-width: 1181px) {
    .link-top {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 1rem;
      align-items: stretch;
    }
  }

  /* Escritorio: la lista de resultados es la zona que se desplaza; el título, «Marcar todo»
     y «Cargar más» quedan fijos arriba y abajo. */
  @media (min-width: 1181px) {
    .playlist {
      display: flex;
      flex-direction: column;
    }

    .playlist-head {
      position: static;
      flex: none;
      border-bottom: 2px solid var(--line);
    }

    .playlist .more {
      flex: none;
    }

    /* Mínimo de ~1 fila: si ni eso cabe (ventana muy baja), la página recupera su scroll. */
    .entries {
      flex: 1 1 0;
      min-height: 5.5rem;
    }

    /* Cabecera de la lista en una sola franja: título y canal a la izquierda, botones a la
       derecha; así cabe la lista bajo el link y los accesos rápidos en un portátil. */
    .playlist-head {
      align-items: center;
      padding: 0.7rem 1.25rem;
      gap: 0.4rem 1rem;
    }

    .playlist-head {
      display: grid;
      grid-template-columns: auto minmax(0, 1fr) auto;
    }

    /* Fila 1: título, canal y «Marcar todo»; fila 2: lo cargado y «Cargar más». */
    .playlist-title-block {
      display: contents;
    }

    .playlist-head > .actions {
      grid-column: 3;
      grid-row: 1;
    }

    .loaded-row {
      grid-column: 1 / -1;
      grid-row: 2;
    }

    .playlist-title-block h2 {
      font-size: var(--fs-lg);
    }

    /* El alcance de «Marcar todo» va en su tooltip; aquí queda para lectores de pantalla. */
    .scope {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }

    /* Arriba, los botones de «Cargar más» en tamaño pequeño, junto al «cargados». */
    .playlist .more-buttons .btn {
      min-height: 2rem;
      padding: 0.2rem 0.7rem;
      font-size: var(--fs-xs);
    }

    .more-top {
      flex: 0 1 auto;
    }

    /* Abajo, «Cargar más» en una franja baja. */
    .playlist .more:not(.more-top) {
      padding: 0.45rem 1.25rem;
    }

    /* Tarjetas de arriba más ceñidas. */
    .link-form,
    .quick-links {
      padding: 0.9rem 1.15rem;
      gap: 0.5rem;
    }

    .quick-links {
      grid-template-columns: minmax(0, 1fr);
    }

    .quick-links-head {
      flex-wrap: nowrap;
      align-items: center;
    }

    .quick-links-head h2 {
      white-space: nowrap;
    }

    .save-link {
      min-width: 0;
    }

    .save-link .input {
      width: auto;
      min-width: 5rem;
      flex: 0 1 10rem;
    }

    .save-link .btn {
      flex: none;
    }

    .link-form {
      align-content: center;
    }

    .link-form .hint,
    .quick-links-head p {
      display: none;
    }

    .screen.fit > .screen-head {
      max-width: none;
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      column-gap: 1.25rem;
    }
  
    /* Más filas a la vista: arriba todo más ceñido y cada fila en una línea baja. */
    .screen.fit > .screen-head {
      gap: 0 1rem;
    }

    .screen.fit > .screen-head h1 {
      font-size: 2rem;
    }

    .link-form,
    .quick-links {
      padding: 0.6rem 1rem;
    }

    /* La etiqueta del campo queda para lectores de pantalla; se ve el ejemplo del campo. */
    .link-form label {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }

    .playlist-head {
      padding: 0.5rem 1.25rem;
      gap: 0.25rem 1rem;
    }

    .playlist .more:not(.more-top) {
      padding: 0.3rem 1.25rem;
    }

    .entry-check {
      grid-template-columns: 1.05rem 2.1rem 4.5rem minmax(0, 1fr) 12rem;
      padding-block: 0.35rem;
    }

    .entry-thumb {
      width: 4.5rem;
      height: 2.53rem;
    }

    /* El canal, en una línea a la derecha (avatar pequeño y nombre), no en columna. */
    .entry-check :global(.channel.stacked) {
      flex-direction: row;
      width: auto;
      gap: 0.5rem;
      text-align: left;
    }

    .entry-check :global(.channel.stacked .avatar) {
      width: 1.75rem;
      height: 1.75rem;
      font-size: var(--fs-xs);
      line-height: 1;
    }

    .entry-check :global(.channel.stacked .name) {
      -webkit-line-clamp: 1;
      line-clamp: 1;
    }

    .entries li {
      contain-intrinsic-size: auto 3.65rem;
    }

    /* Poner nombres: el cuadro y su estado en una sola fila, bajo el título. */
    .entries .rename {
      grid-template-columns: minmax(0, 1fr) minmax(0, max-content);
      align-items: center;
      column-gap: 0.75rem;
      padding-top: 0;
      padding-bottom: 0.45rem;
    }

    .entries .rename .input {
      padding-block: 0.3rem;
    }

    .entries .rename-meta {
      max-width: 30rem;
    }

    .entries li.naming {
      contain-intrinsic-size: auto 6.55rem;
    }
  }
</style>
