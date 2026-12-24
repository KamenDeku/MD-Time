<script lang="ts">
  import Icon from './Icon.svelte';
  import { fit } from '../lib/fit';
  import { tip } from '../lib/tooltip';
  import { onMount, untrack } from 'svelte';
  import WaveSurfer from 'wavesurfer.js';
  import RegionsPlugin, { type Region } from 'wavesurfer.js/plugins/regions';
  import {
    AUDIO_FORMATS,
    VIDEO_FORMATS,
    createExport,
    proposeNames,
    type TrackProposal,
    deleteCover,
    errorMessage,
    getPeaks,
    getSettings,
    getTrack,
    patchTrack,
    putCover,
    type ExportRequest,
    type Peaks,
    type TrackDetail,
  } from '../lib/api';
  import { formatTime, defaultBaseName } from '../lib/format';
  import { queue } from '../lib/queue.svelte';
  import { dbToFactor, previewGain } from '../lib/volume';
  import ChannelBadge from './ChannelBadge.svelte';
  import FormatPicker from './FormatPicker.svelte';
  import GainField from './GainField.svelte';
  import MediaControls from './MediaControls.svelte';
  import RememberChannel from './RememberChannel.svelte';
  import TimeField from './TimeField.svelte';
  import VolumeLine from './VolumeLine.svelte';

  interface Props {
    trackId: string;
    onClose: () => void;
    onQueued: () => void;
  }

  let { trackId, onClose, onQueued }: Props = $props();

  const MIN_LENGTH = 0.1;
  const MAX_COVER = 5 * 1024 * 1024;

  let gainBlocked = $state(false);
  let track = $state<TrackDetail | null>(null);
  let peaks = $state<Peaks | null>(null);
  let loadError = $state<string | null>(null);
  let waveError = $state<string | null>(null);
  let mediaError = $state(false);

  let start = $state(0);
  let end = $state(0);
  let container = $state<HTMLElement | null>(null);
  let player = $state<HTMLMediaElement | null>(null);
  let playing = $state(false);
  let wave: WaveSurfer | null = null;
  let region: Region | null = null;
  /** Se está escuchando el recorte: hay que parar en `end`. */
  let auditioning = false;

  let title = $state('');
  let artist = $state('');
  let album = $state('');
  let saving = $state(false);
  let notice = $state<string | null>(null);
  let dataError = $state<string | null>(null);

  /** Géneros: borrador, entrada y estado propios (su propia petición y su propio error). */
  const MAX_GENRES = 5;
  const MAX_GENRE_LENGTH = 40;
  let genreDraft = $state<string[]>([]);
  let genreInput = $state('');
  let genreBusy = $state(false);
  let genreError = $state<string | null>(null);
  let genreNotice = $state<string | null>(null);

  let coverVersion = $state(0);
  let coverBusy = $state(false);

  let formats = $state<Record<string, boolean>>({ mp3: true });
  /** Original: sin cambio. Automático: igualar a LUFS. Manual: ganancia en dB. */
  let volumeMode = $state<'original' | 'auto' | 'manual'>('original');
  /** Volumen de escucha de los controles; no afecta a la exportación. */
  let listenVolume = $state(1);
  let gainDb = $state(0);
  let targetLufs = $state(-14);
  let includeCover = $state(true);
  let fileName = $state('');
  let proposal = $state<TrackProposal | null>(null);
  /** Lo que puso la app en el campo: solo eso se puede reemplazar solo. */
  let autoName = '';
  let exporting = $state(false);
  let exportError = $state<string | null>(null);

  let audioOnly = $derived(track?.kind !== 'video');
  let chosen = $derived(
    [...AUDIO_FORMATS, ...(audioOnly ? [] : VIDEO_FORMATS)].filter((format) => formats[format]),
  );
  let duration = $derived(track?.duration ?? 0);
  let trimmed = $derived(start > 0.001 || duration - end > 0.001);
  let mediaUrl = $derived(`/api/tracks/${encodeURIComponent(trackId)}/media`);
  let coverUrl = $derived(`/api/tracks/${encodeURIComponent(trackId)}/cover?v=${coverVersion}`);
  let manual = $derived(volumeMode === 'manual');
  let factor = $derived(manual ? dbToFactor(gainDb) : 1);

  onMount(() => {
    void (async () => {
      try {
        const data = await getTrack(trackId);
        track = data;
        end = data.duration;
        title = data.title;
        artist = data.artist ?? '';
        album = data.album ?? '';
        genreDraft = [...data.genres];
        void propose();
      } catch (cause) {
        loadError = errorMessage(cause);
        return;
      }
      try {
        peaks = await getPeaks(trackId);
      } catch (cause) {
        waveError = errorMessage(cause);
      }
    })();
    void getSettings()
      .then((settings) => (targetLufs = settings.target_lufs))
      .catch(() => {});
  });

  async function propose(): Promise<void> {
    try {
      const next = (await proposeNames([trackId])).proposals[0];
      proposal = next;
      if (fileName === autoName) {
        autoName = next.origin ? next.proposed : '';
        fileName = autoName;
      }
    } catch {
      // sin propuesta: el nombre de siempre
    }
  }

  // La onda usa los picos del servidor: el navegador no decodifica el archivo.
  $effect(() => {
    const host = container;
    const media = player;
    const data = peaks;
    if (!host || !media || !data) {
      return;
    }
    const regions = RegionsPlugin.create();
    const instance = WaveSurfer.create({
      container: host,
      media,
      // Absoluta, igual que media.currentSrc: así no vuelve a cargar el archivo.
      url: new URL(untrack(() => mediaUrl), location.href).href,
      peaks: [data.peaks],
      duration: untrack(() => duration),
      height: 128,
      normalize: false,
      barHeight: untrack(() => factor),
      barWidth: 2,
      barGap: 1,
      waveColor: '#6f6685',
      progressColor: '#39ff88',
      cursorColor: '#ffffff',
      cursorWidth: 2,
      plugins: [regions],
    });
    instance.on('ready', () => {
      region = regions.addRegion({
        start: untrack(() => start),
        end: untrack(() => end),
        color: 'rgba(255, 61, 151, 0.25)',
        minLength: MIN_LENGTH,
      });
    });
    const follow = (moved: Region) => {
      start = moved.start;
      end = moved.end;
    };
    regions.on('region-update', follow);
    regions.on('region-updated', follow);
    wave = instance;
    return () => {
      media.pause();
      instance.destroy();
      wave = null;
      region = null;
    };
  });

  // La altura de la onda sigue a la ganancia.
  $effect(() => {
    const barHeight = factor;
    wave?.setOptions({ barHeight });
  });

  // La parada es propia: wavesurfer.play(start, end) solo la anota cuando media.play()
  // resuelve. `timeupdate` sigue llegando en segundo plano; el temporizador afina.
  $effect(() => {
    const media = player;
    if (!media) {
      return;
    }
    let timer: ReturnType<typeof setTimeout> | undefined;
    const check = () => {
      clearTimeout(timer);
      if (!auditioning || media.paused) {
        return;
      }
      const left = end - media.currentTime;
      if (left > 0) {
        timer = setTimeout(check, (left * 1000) / media.playbackRate);
        return;
      }
      auditioning = false;
      media.pause();
      media.currentTime = end;
    };
    const onPause = () => {
      if (media.paused) {
        auditioning = false; // un "pause" atrasado no cancela una escucha nueva
      }
    };
    // Si el usuario salta fuera del recorte, sigue sonando sin parada.
    const onSeeking = () => {
      if (media.currentTime < start - 0.25 || media.currentTime > end) {
        auditioning = false;
      }
    };
    const events = { playing: check, timeupdate: check, pause: onPause, seeking: onSeeking };
    for (const [name, handler] of Object.entries(events)) {
      media.addEventListener(name, handler);
    }
    return () => {
      clearTimeout(timer);
      auditioning = false;
      for (const [name, handler] of Object.entries(events)) {
        media.removeEventListener(name, handler);
      }
    };
  });

  function clamp(value: number, low: number, high: number): number {
    return Math.round(Math.min(Math.max(value, low), high) * 1000) / 1000;
  }

  function setRange(nextStart: number, nextEnd: number): void {
    start = nextStart;
    end = nextEnd;
    region?.setOptions({ start, end });
  }

  function setStart(value: number): void {
    setRange(clamp(value, 0, Math.max(end - MIN_LENGTH, 0)), end);
  }

  function setEnd(value: number): void {
    setRange(start, clamp(value, Math.min(start + MIN_LENGTH, duration), duration));
  }

  function playSelection(): void {
    const media = player;
    if (!media) {
      return;
    }
    media.currentTime = start;
    auditioning = true;
    media.play().catch((cause: unknown) => {
      // AbortError: una pausa llegó antes de empezar; no es un fallo del archivo.
      if (!(cause instanceof DOMException && cause.name === 'AbortError')) {
        mediaError = true;
      }
    });
  }

  async function saveData(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    dataError = null;
    notice = null;
    if (!title.trim()) {
      dataError = 'El título no puede quedar vacío.';
      return;
    }
    saving = true;
    try {
      track = await patchTrack(trackId, {
        title: title.trim(),
        artist: artist.trim(),
        album: album.trim(),
      });
      notice = 'Datos guardados.';
      void propose();
    } catch (cause) {
      dataError = errorMessage(cause);
    } finally {
      saving = false;
    }
  }

  let genreDirty = $derived(
    track !== null &&
      (genreDraft.length !== track.genres.length ||
        genreDraft.some((name, index) => name !== track?.genres[index])),
  );

  /** Añade el texto escrito (separado por comas) sin repetir y sin pasar de 5. */
  function addGenres(): void {
    genreError = null;
    genreNotice = null;
    const pieces = genreInput
      .split(',')
      .map((piece) => piece.trim().replace(/\s+/g, ' '))
      .filter(Boolean);
    if (pieces.length === 0) {
      return;
    }
    const next = [...genreDraft];
    for (const piece of pieces) {
      if (piece.length > MAX_GENRE_LENGTH) {
        genreError = `Cada género admite hasta ${MAX_GENRE_LENGTH} caracteres.`;
        return;
      }
      if (next.some((name) => name.toLocaleLowerCase() === piece.toLocaleLowerCase())) {
        continue;
      }
      if (next.length >= MAX_GENRES) {
        genreError = `Máximo ${MAX_GENRES} géneros: quita alguno para añadir otro.`;
        genreDraft = next;
        genreInput = '';
        return;
      }
      next.push(piece);
    }
    genreDraft = next;
    genreInput = '';
  }

  function removeGenre(index: number): void {
    genreError = null;
    genreNotice = null;
    genreDraft = genreDraft.filter((_, at) => at !== index);
    const field = document.getElementById('edit-genres');
    field?.focus();
  }

  function onGenreKey(event: KeyboardEvent): void {
    if (event.key === 'Enter' || event.key === ',') {
      event.preventDefault(); // Enter añade el género; no envía el formulario
      addGenres();
    } else if (event.key === 'Backspace' && genreInput === '' && genreDraft.length > 0) {
      removeGenre(genreDraft.length - 1);
    }
  }

  async function saveGenres(genres: string[] | null, done: string): Promise<void> {
    genreError = null;
    genreNotice = null;
    if (genres !== null && genreInput.trim() !== '') {
      addGenres();
      if (genreError) {
        return;
      }
      genres = genreDraft;
    }
    genreBusy = true;
    try {
      track = await patchTrack(trackId, { genres });
      genreDraft = [...track.genres];
      genreNotice = done;
    } catch (cause) {
      genreError = errorMessage(cause);
    } finally {
      genreBusy = false;
    }
  }

  async function changeCover(action: () => Promise<TrackDetail>, done: string): Promise<void> {
    dataError = null;
    notice = null;
    coverBusy = true;
    try {
      track = await action();
      coverVersion += 1;
      notice = done;
    } catch (cause) {
      dataError = errorMessage(cause);
    } finally {
      coverBusy = false;
    }
  }

  function onCoverPicked(event: Event): void {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) {
      return;
    }
    if (file.size > MAX_COVER) {
      dataError = 'La imagen supera 5 MB.';
      return;
    }
    void changeCover(() => putCover(trackId, file), 'Portada actualizada.');
  }

  async function exportTrack(): Promise<void> {
    exportError = null;
    if (!title.trim()) {
      exportError = 'El título no puede quedar vacío.';
      return;
    }
    exporting = true;
    const body: ExportRequest = {
      tracks: [
        {
          track_id: trackId,
          trim: trimmed ? { start, end: Math.min(end, duration) } : undefined,
          metadata: { title: title.trim(), artist: artist.trim(), album: album.trim() },
          file_name: fileName.trim() || undefined,
        },
      ],
      formats: chosen,
      loudness:
        volumeMode === 'manual'
          ? { enabled: true, mode: 'manual', gain_db: gainDb }
          : volumeMode === 'auto'
            ? { enabled: true, mode: 'auto', target_lufs: targetLufs }
            : { enabled: false },
      cover: includeCover,
    };
    try {
      await createExport(body);
      void queue.refresh();
      onQueued();
    } catch (cause) {
      exportError = errorMessage(cause);
    } finally {
      exporting = false;
    }
  }
</script>

<section class="screen fit" use:fit>
  <header class="screen-head">
    <h1>Editor</h1>
    <p>Recorta, edita datos y exporta. El original no cambia.</p>
    <div>
      <button use:tip={"Regresa a la lista de pistas sin guardar el recorte"} class="btn btn-small" type="button" onclick={onClose}><Icon name="arrow-left" />Volver a la biblioteca</button>
    </div>
  </header>

  {#if loadError}
    <div class="banner banner-danger" role="alert"><p>{loadError}</p></div>
  {:else if !track}
    <p class="muted"><Icon name="spinner" size={16} /> Cargando…</p>
  {:else}
    <div class="editor-grid fill">
    <div class="col col-a scroll-y" data-scroll-main>
    <section class="panel block" aria-labelledby="trim-heading">
      <div class="block-head">
        <div class="head-title">
          <h2 id="trim-heading">{track.title}</h2>
          <p class="muted mono">
            {track.kind === 'audio' ? 'Audio' : 'Video'} · {formatTime(duration)}
          </p>
        </div>
        <ChannelBadge
          stacked
          name={track.channel}
          avatar={track.channel_avatar}
          url={track.channel_url}
        />
      </div>

      {#if track.kind === 'video'}
        <!-- Los archivos son locales y no traen pistas de subtítulos. -->
        <!-- svelte-ignore a11y_media_has_caption -->
        <video
          class="media"
          preload="metadata"
          src={mediaUrl}
          bind:this={player}
          use:previewGain={{ factor, listen: listenVolume, onBlocked: (value) => (gainBlocked = value) }}
          onplay={() => (playing = true)}
          onpause={() => (playing = false)}
          onerror={() => (mediaError = true)}
        ></video>
      {:else}
        <audio
          class="media"
          preload="metadata"
          src={mediaUrl}
          bind:this={player}
          use:previewGain={{ factor, listen: listenVolume, onBlocked: (value) => (gainBlocked = value) }}
          onplay={() => (playing = true)}
          onpause={() => (playing = false)}
          onerror={() => (mediaError = true)}
        ></audio>
      {/if}
      <MediaControls
        media={player}
        {duration}
        bind:volume={listenVolume}
        label={track.kind === 'video' ? 'el video' : 'la canción'}
      />
      {#if gainBlocked}
        <p class="banner banner-warn" role="status">
          La escucha previa no puede subir el volumen en este navegador. La exportación sí aplica la ganancia.
        </p>
      {/if}
      {#if mediaError}
        <p class="banner banner-warn" role="status">
          Este navegador no puede reproducir el archivo. Recortar y exportar funcionan igual.
        </p>
      {/if}

      {#if waveError}
        <p class="banner banner-warn" role="status">Sin onda: {waveError}</p>
      {:else}
        <div class="wave-wrap">
          <div class="wave" bind:this={container} role="img" aria-label="Onda de audio"></div>
          {#if manual && peaks}
            <VolumeLine bind:gainDb />
          {/if}
        </div>
        {#if !peaks}
          <p class="muted"><Icon name="spinner" size={16} /> Calculando la onda…</p>
        {/if}
      {/if}

      <div class="trim">
        <TimeField id="trim-start" label="Inicio" value={start} onChange={setStart} />
        <TimeField id="trim-end" label="Fin" value={end} onChange={setEnd} />
        <p class="muted mono length">Duración del recorte {formatTime(end - start)}</p>
      </div>
      <div class="actions">
        <button use:tip={"Reproduce solo el tramo entre inicio y fin"} class="btn btn-primary btn-small" type="button" onclick={playSelection} disabled={!peaks}>
          <Icon name="play" />Escuchar recorte
        </button>
        <button class="btn btn-small" type="button" onclick={() => player?.pause()} disabled={!playing}>
          <Icon name="pause" />Pausa
        </button>
        <button use:tip={"Usa la posición actual como inicio del recorte"} class="btn btn-small" type="button" onclick={() => setStart(player?.currentTime ?? 0)}>
          <Icon name="arrow-bar-left" />Inicio aquí
        </button>
        <button use:tip={"Usa la posición actual como fin del recorte"} class="btn btn-small" type="button" onclick={() => setEnd(player?.currentTime ?? 0)}>
          <Icon name="arrow-bar-right" />Fin aquí
        </button>
        <button use:tip={"Borra el inicio y el fin: se usará la pista completa"}
          class="btn-link"
          type="button"
          onclick={() => setRange(0, duration)}
          disabled={!trimmed}
        >
          <Icon name="scissors" size={16} />Quitar recorte
        </button>
      </div>
      <p class="faint hint"><Icon name="info" size={16} />Flechas: 0.1 s; con Mayús, 1 s.</p>
    </section>

    <section class="panel block" aria-labelledby="level-heading">
      <h2 id="level-heading"><Icon name="volume" />Volumen</h2>
      <fieldset class="volume-mode">
        <legend>Volumen de la canción</legend>
        <label class="check">
          <input type="radio" name="edit-volume-mode" value="original" bind:group={volumeMode} />
          <span>Original (sin cambio)</span>
        </label>
        <label class="check">
          <input type="radio" name="edit-volume-mode" value="auto" bind:group={volumeMode} />
          <span>Automático (igualar a LUFS)</span>
        </label>
        <label class="check">
          <input type="radio" name="edit-volume-mode" value="manual" bind:group={volumeMode} />
          <span>Manual (dB)</span>
        </label>
      </fieldset>
      {#if volumeMode === 'auto'}
        <div class="field">
          <label for="edit-lufs">Volumen objetivo (LUFS, de -30 a -5)</label>
          <input
            id="edit-lufs"
            class="input mono"
            type="number"
            min="-30"
            max="-5"
            step="0.5"
            bind:value={targetLufs}
          />
        </div>
      {:else if volumeMode === 'manual'}
        <GainField id="edit-gain" bind:gainDb peakDb={peaks?.peak_db ?? null} />
        <p class="faint hint">
          <Icon name="info" size={16} />Arrastra la línea sobre la onda o escribe los dB. La escucha de arriba ya suena con el cambio.
        </p>
      {:else}
        <p class="faint hint"><Icon name="info" size={16} />El archivo exportado conserva su volumen.</p>
      {/if}
    </section>

    </div>
    <div class="columns col scroll-y" data-scroll-main>
      <section class="panel block" aria-labelledby="data-heading">
        <h2 id="data-heading"><Icon name="notebook" />Datos y portada</h2>
        <form class="fields" onsubmit={(event) => void saveData(event)}>
          <div class="field">
            <label for="edit-title">Nombre</label>
            <input id="edit-title" class="input" bind:value={title} maxlength="300" />
          </div>
          <div class="field">
            <label for="edit-artist">Artista</label>
            <input id="edit-artist" class="input" bind:value={artist} maxlength="300" />
          </div>
          <div class="field">
            <label for="edit-album">Álbum</label>
            <input id="edit-album" class="input" bind:value={album} maxlength="300" />
          </div>
          <div>
            <button use:tip={"Guarda título, artista, álbum y portada en el archivo"} class="btn btn-small" type="submit" disabled={saving}>
              <Icon name={saving ? 'spinner' : 'save'} />{saving ? 'Guardando…' : 'Guardar datos'}
            </button>
          </div>
        </form>

        <div class="genre-block">
          <div class="field">
            <label for="edit-genres">Géneros</label>
            <div class="genre-field" class:invalid={Boolean(genreError)}>
              <ul class="genre-list" aria-label="Géneros de la pista">
                {#each genreDraft as name, index (name)}
                  <li class="chip genre-chip">
                    <span>{name}</span>
                    <button
                      type="button"
                      class="genre-x"
                      aria-label={`Quitar ${name}`}
                      disabled={genreBusy}
                      onclick={() => removeGenre(index)}>×</button
                    >
                  </li>
                {/each}
              </ul>
              <input
                id="edit-genres"
                class="input genre-input"
                bind:value={genreInput}
                maxlength="40"
                autocomplete="off"
                placeholder={genreDraft.length >= MAX_GENRES
                  ? 'Máximo alcanzado'
                  : 'Escribe un género y pulsa Enter'}
                aria-describedby="genre-help genre-state"
                aria-invalid={genreError ? 'true' : undefined}
                disabled={genreBusy}
                onkeydown={onGenreKey}
              />
            </div>
          </div>
          <p id="genre-state" class="genre-state" data-genre-source={track.genre_source ?? 'none'}>
            {#if track.genre_source === 'user'}
              <span class="chip">Puestos a mano</span> No se sobrescriben solos.
            {:else if track.genre_source === 'auto' && track.genres.length > 0}
              <span class="chip">Automáticos</span> De YouTube; al guardar cambios pasan a ser tuyos.
            {:else}
              <span class="chip">Sin géneros</span> YouTube no indicó ninguno.
            {/if}
          </p>
          <p id="genre-help" class="faint hint">
            Hasta {MAX_GENRES}. Enter o coma añaden; Retroceso borra el último.
          </p>
          {#if genreError}
            <p class="error-text" role="alert" data-genre-error>{genreError}</p>
          {/if}
          {#if genreNotice}
            <p class="banner banner-ok" role="status">{genreNotice}</p>
          {/if}
          <div class="genre-actions">
            <button
              class="btn btn-small"
              type="button"
              use:tip={"Guarda estos géneros como puestos a mano"}
              disabled={genreBusy || (!genreDirty && genreInput.trim() === '')}
              onclick={() => void saveGenres(genreDraft, 'Géneros guardados.')}
            >
              <Icon name={genreBusy ? 'spinner' : 'save'} />{genreBusy ? 'Guardando…' : 'Guardar géneros'}
            </button>
            {#if track.genre_source === 'user'}
              <button
                class="btn btn-small"
                type="button"
                use:tip={"Descarta los géneros que pusiste y recalcula los de YouTube"}
                disabled={genreBusy}
                onclick={() => void saveGenres(null, 'Géneros automáticos recalculados.')}
              >
                <Icon name="undo" />Volver a automático
              </button>
            {/if}
          </div>
        </div>

        <div class="cover-row">
          {#if track.has_cover}
            <img class="cover" src={coverUrl} alt="Portada actual" />
          {:else}
            <div class="cover cover-empty" aria-hidden="true">♪</div>
          {/if}
          <div class="fields">
            <div class="field">
              <label for="edit-cover"><Icon name="image" size={16} />Subir portada (JPG, PNG o WebP, 5 MB)</label>
              <input
                id="edit-cover"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                disabled={coverBusy}
                onchange={onCoverPicked}
              />
            </div>
            {#if track.has_user_cover}
              <div>
                <button use:tip={"Descarta la imagen que subiste y vuelve a la portada anterior"}
                  class="btn btn-small btn-danger"
                  type="button"
                  disabled={coverBusy}
                  onclick={() => void changeCover(() => deleteCover(trackId), 'Portada quitada.')}
                >
                  <Icon name="trash" />Quitar portada subida
                </button>
              </div>
            {/if}
          </div>
        </div>

        {#if notice}
          <p class="banner banner-ok" role="status">{notice}</p>
        {/if}
        {#if dataError}
          <p class="error-text" role="alert">{dataError}</p>
        {/if}
      </section>

      <section class="panel block has-foot" aria-labelledby="edit-export-heading">
        <h2 id="edit-export-heading"><Icon name="upload" />Exportar</h2>
        <FormatPicker bind:formats {audioOnly} />

        <p class="muted summary">
          <Icon name="volume" size={16} />Volumen:
          {#if volumeMode === 'manual'}
            manual, {gainDb > 0 ? '+' : ''}{gainDb.toFixed(1)} dB
          {:else if volumeMode === 'auto'}
            automático, {targetLufs} LUFS
          {:else}
            original
          {/if}
        </p>
        <label class="check">
          <input type="checkbox" bind:checked={includeCover} />
          <span>Incluir portada</span>
        </label>
        <div class="field">
          <label for="edit-file">Nombre del archivo (opcional)</label>
          <input
            id="edit-file"
            class="input"
            bind:value={fileName}
            maxlength="300"
            placeholder={defaultBaseName(artist.trim(), title.trim())}
          />
          {#if proposal?.origin && fileName !== proposal.proposed}
            <p class="faint suggestion">
              Propuesta: {proposal.proposed}
              <button use:tip={"Rellena el nombre con el que propone MD-Time"}
                class="btn-link"
                type="button"
                onclick={() => (fileName = autoName = proposal?.proposed ?? '')}
              >
                <Icon name="check" size={16} />Usar propuesta
              </button>
            </p>
          {/if}
        </div>
        {#if proposal}
          <RememberChannel source={proposal} onSaved={() => void propose()} />
        {/if}
        <div class="side-foot">
        <button use:tip={"Crea copias recortadas en los formatos elegidos y las guarda en tu carpeta de música; el original no cambia"}
          class="btn btn-primary"
          type="button"
          onclick={() => void exportTrack()}
          disabled={chosen.length === 0 || exporting}
        >
          <Icon name={exporting ? 'spinner' : 'upload'} />
          {#if exporting}
            Enviando…
          {:else if chosen.length > 0}
            Exportar {chosen.length} {chosen.length === 1 ? 'archivo' : 'archivos'}
          {:else}
            Exportar
          {/if}
        </button>
        {#if exportError}
          <p class="error-text" role="alert">{exportError}</p>
        {/if}
        </div>
      </section>
    </div>
    </div>
  {/if}
</section>

<style>
  .suggestion {
    font-size: var(--fs-xs);
    overflow-wrap: anywhere;
  }

  .block.has-foot {
    --pad: 1.15rem;
    padding-bottom: 0;
  }

  .block {
    display: grid;
    gap: 0.85rem;
    padding: 1.15rem;
    align-content: start;
    min-width: 0;
  }

  h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
    overflow-wrap: anywhere;
  }

  .block-head {
    display: flex;
    justify-content: space-between;
    align-items: start;
    gap: 1rem;
  }

  .head-title {
    min-width: 0;
  }

  .media {
    width: 100%;
    background: #000;
  }

  video.media {
    max-height: 24rem;
    aspect-ratio: 16 / 9;
  }

  .wave {
    min-height: 128px;
    min-width: 0;
    background: var(--bg-raised);
    border: 2px solid var(--line-soft);
  }

  .wave-wrap {
    position: relative;
    isolation: isolate;
    min-width: 0;
  }

  .summary {
    font-size: var(--fs-sm);
  }

  .volume-mode {
    display: grid;
    gap: 0.45rem;
    border: 1px solid var(--line-soft);
    padding: 0.65rem;
  }

  /* Tiradores de la región: visibles y fáciles de tomar. */
  .wave :global(::part(region-handle)) {
    width: 8px;
    background: var(--accent);
  }

  .trim {
    display: flex;
    flex-wrap: wrap;
    align-items: end;
    gap: 0.85rem;
  }

  .length {
    font-size: var(--fs-sm);
    padding-bottom: 0.5rem;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.6rem;
  }

  .hint {
    font-size: var(--fs-xs);
  }

  .columns {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1.25rem;
  }

  /* Tableta y móvil: las dos columnas se desenvuelven y todo sigue el flujo de la página. */
  .editor-grid,
  .col-a {
    display: contents;
  }

  /* Escritorio: dos columnas, cada una con su scroll. A la izquierda lo que se oye y se
     recorta (reproductor, línea de tiempo y volumen); a la derecha lo que se guarda
     (datos y portada, y exportar). La cabecera de la pantalla queda fija. */
  @media (min-width: 1181px) {
    .editor-grid {
      display: grid;
      grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
      grid-template-rows: minmax(0, 1fr);
      gap: 1.25rem;
    }

    .col {
      display: flex;
      flex-direction: column;
      gap: 1.25rem;
      min-height: 0;
      margin-inline: -4px;
      padding: 4px;
    }

    .col > :global(*) {
      flex: none;
    }

    .columns {
      display: flex;
    }
  }

  .genre-block {
    display: grid;
    gap: 0.5rem;
  }

  .genre-field {
    display: grid;
    gap: 0.4rem;
  }

  .genre-field.invalid .genre-input {
    border-color: var(--danger);
  }

  .genre-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
  }

  .genre-list:empty {
    display: none;
  }

  .genre-x {
    padding: 0 0.25rem;
    min-width: 1.5rem;
    min-height: 1.5rem;
    border: 0;
    background: transparent;
    color: inherit;
    font: inherit;
    cursor: pointer;
  }

  .genre-x:hover {
    color: var(--danger);
  }

  .genre-state {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
    font-size: var(--fs-sm);
  }

  .genre-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }

  .fields {
    display: grid;
    gap: 0.85rem;
    min-width: 0;
  }

  .cover-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.85rem;
  }

  /* El selector de archivo tiene ancho intrínseco (más en Chromium): no debe
     empujar la columna ni salirse de la pantalla. */
  .cover-row .fields {
    grid-template-columns: minmax(0, 1fr);
  }

  .cover-row .field {
    grid-template-columns: minmax(0, 1fr);
    min-width: 0;
  }

  .cover-row input[type='file'] {
    min-width: 0;
    max-width: 100%;
  }

  .cover {
    width: 8rem;
    height: 8rem;
    object-fit: cover;
    border: 1px solid var(--line-soft);
  }

  .cover-empty {
    display: grid;
    place-items: center;
    background: var(--bg-raised);
    color: var(--text-faint);
    font-size: 2.5rem;
  }

  @media (max-width: 820px) {
    .columns {
      grid-template-columns: minmax(0, 1fr);
    }
  }
</style>
