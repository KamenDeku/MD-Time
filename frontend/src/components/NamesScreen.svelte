<script module lang="ts">
  // Lo escrito y marcado a mano se conserva al cambiar de pestaña.
  const typed = $state<Record<string, string>>({});
  const marks = $state<Record<string, boolean>>({});
  let analyzed = false;
  // Última tanda de identificación cuyos resultados ya se cargaron.
  let loadedRun: string | null = null;
</script>

<script lang="ts">
  import Icon from './Icon.svelte';
  import { fit } from '../lib/fit';
  import { tip } from '../lib/tooltip';
  import { onMount, tick, untrack } from 'svelte';
  import {
    analyzeNames,
    applyNames,
    cancelAiNames,
    cancelIdentify,
    identifyNames,
    rememberOrigin,
    getAi,
    getRules,
    DEFAULT_FORMAT,
    putRules,
    safeHttpUrl,
    errorMessage,
    lastRename,
    undoNames,
    showInFolder,
    type AiNameResult,
    type AiSettings,
    type NameAnalysis,
    type NameFile,
    type RenameResult,
    type UndoInfo,
  } from '../lib/api';
  import { formatDate, nameStatusHint } from '../lib/format';
  import { formatPercent } from '../lib/format';
  import { queue } from '../lib/queue.svelte';
  import Dialog from './Dialog.svelte';

  const PAGE = 100; // filas dibujadas a la vez; los filtros actúan sobre todas
  const STATUS = { segura: 'Segura', probable: 'Probable', revisar: 'Por revisar' } as const;
  const CHIP = { segura: 'chip-done', probable: 'chip-running', revisar: 'chip-queued' } as const;

  // raw: son miles de objetos que no cambian uno a uno.
  let data = $state.raw<NameAnalysis | null>(null);
  let undo = $state<UndoInfo | null>(null);
  let busy = $state<'analyze' | 'apply' | 'undo' | null>(null);
  let error = $state<string | null>(null);
  let confirming = $state<'undo' | null>(null);
  // Aviso con «Deshacer» tras aplicar: unos segundos y desaparece.
  let undoToast = $state<number | null>(null);
  let toastTimer: ReturnType<typeof setTimeout> | undefined;
  const TOAST_MS = 10_000;
  // Orden fijado al analizar: lo dudoso y lo repetido arriba, sin saltos mientras se escribe.
  let ranks = $state.raw<Map<string, number>>(new Map());
  let lastPicked: string | null = null;
  let outcome = $state.raw<{ title: string; renamed: number; skipped: string[] } | null>(null);
  let notice = $state<string | null>(null);
  let identifying = $state.raw<string[] | null>(null); // ids pendientes de confirmar
  let remembered = $state<string[]>([]);
  let dedupe = $state<boolean | null>(null);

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

  let query = $state('');
  let statusFilter = $state('all');
  let originFilter = $state('all');
  let onlyChanges = $state(false);
  let page = $state(0);

  // Alto de la barra de acciones fija: lo usa el scroll-padding de app.css.
  let barHeight = $state(0);

  $effect(() => {
    const root = document.documentElement;
    root.style.setProperty('--names-bar-h', `${barHeight}px`);
    return () => root.style.removeProperty('--names-bar-h');
  });

  let files = $derived(data?.files ?? []);

  const nameOf = (file: NameFile): string =>
    typed[file.id] ?? aiNames[file.id]?.name ?? file.proposed;
  const aiShown = (file: NameFile): { name: string; provider: string } | null =>
    typed[file.id] === undefined ? (aiNames[file.id] ?? null) : null;
  const changed = (file: NameFile): boolean => {
    const name = nameOf(file).trim();
    return name !== '' && name !== file.name;
  };

  /** Mismo criterio que el servidor, pero con lo que se ha escrito. */
  let conflicts = $derived.by(() => {
    const key = (file: NameFile, name: string) =>
      `${file.folder}/${`${name}.${file.ext}`.normalize('NFC').toLowerCase()}`;
    // Cuántos archivos hay ya con cada clave: en Linux dos pueden diferir solo en mayúsculas.
    const current = new Map<string, number>();
    for (const file of files) {
      const own = key(file, file.name);
      current.set(own, (current.get(own) ?? 0) + 1);
    }
    const wanted = new Map<string, number>();
    for (const file of files) {
      if (changed(file)) {
        const target = key(file, nameOf(file).trim());
        wanted.set(target, (wanted.get(target) ?? 0) + 1);
      }
    }
    return new Set(
      files
        .filter((file) => {
          const target = key(file, nameOf(file).trim());
          const others = (current.get(target) ?? 0) - (target === key(file, file.name) ? 1 : 0);
          return changed(file) && (others > 0 || (wanted.get(target) ?? 0) > 1);
        })
        .map((file) => file.id),
    );
  });

  const marked = (file: NameFile): boolean =>
    changed(file) &&
    aiNames[file.id] === undefined &&
    (marks[file.id] ??
      ((file.status === 'segura' || (file.status === 'probable' && !file.link)) &&
        !conflicts.has(file.id)));

  let chosen = $derived(files.filter(marked));
  let aiTargets = $derived(
    (chosen.length > 0 ? chosen : files.filter((file) => file.proposed !== ''))
      .slice(0, AI_MAX)
      .map((file) => file.id),
  );
  let counts = $derived.by(() => {
    const total = { segura: 0, probable: 0, revisar: 0 };
    for (const file of files) {
      total[file.status] += 1;
    }
    return total;
  });
  let origins = $derived(
    [...new Set(files.flatMap((file) => file.origin ?? []))].sort((a, b) => a.localeCompare(b)),
  );
  let visible = $derived.by(() => {
    const text = query.trim().toLocaleLowerCase();
    const found = files.filter(
      (file) =>
        (statusFilter === 'all' ||
          (statusFilter === 'conflict' ? conflicts.has(file.id) : file.status === statusFilter)) &&
        (originFilter === 'all' || (file.origin ?? '') === originFilter) &&
        (!onlyChanges || changed(file)) &&
        (!text ||
          `${file.folder}/${file.name}.${file.ext} ${file.proposed}`
            .toLocaleLowerCase()
            .includes(text)),
    );
    // Primero lo dudoso («Por revisar») y lo repetido; el resto conserva su orden.
    const first = found.filter((file) => ranks.get(file.id) === 0);
    return first.length === 0 || first.length === found.length
      ? found
      : [...first, ...found.filter((file) => ranks.get(file.id) !== 0)];
  });
  const flagged = (file: NameFile): boolean =>
    file.status === 'revisar' || conflicts.has(file.id);
  // «Probable» con sugerencia de YouTube: se avisa, no se marca sola.
  let unmarkedProbable = $derived(
    visible.filter(
      (file) => file.status === 'probable' && file.link && changed(file) && !marked(file),
    ),
  );
  let pages = $derived(Math.max(1, Math.ceil(visible.length / PAGE)));
  let shownPage = $derived(Math.min(page, pages - 1));
  let shown = $derived(visible.slice(shownPage * PAGE, (shownPage + 1) * PAGE));

  const IDENTIFY_MAX = 500; // límite del servidor por tanda

  let running = $derived(queue.identify?.status === 'running');
  let pending = $derived(
    files.filter((file) => file.status === 'revisar' && !file.searched).map((file) => file.id),
  );

  // Al terminar (o cortarse) una tanda hay que volver a analizar para ver las sugerencias.
  $effect(() => {
    const state = queue.identify;
    if (data && state?.operation_id && state.status !== 'running' && busy === null) {
      untrack(() => {
        if (loadedRun !== state.operation_id) {
          loadedRun = state.operation_id;
          void analyze();
        }
      });
    }
  });

  async function identify(): Promise<void> {
    const ids = identifying ?? [];
    identifying = null;
    error = null;
    // Lo que se manda identificar no queda marcado solo.
    for (const id of ids) {
      delete marks[id];
    }
    try {
      queue.identify = await identifyNames(ids);
    } catch (cause) {
      error = errorMessage(cause);
    }
  }

  async function stopIdentify(): Promise<void> {
    try {
      await cancelIdentify();
    } catch (cause) {
      error = errorMessage(cause);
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

  function ingestAi(results: AiNameResult[]): void {
    for (const result of results) {
      const key = `${result.id}\0${result.ai_name ?? ''}\0${result.ai_error ?? ''}`;
      if (aiSeen.has(key)) {
        continue;
      }
      aiSeen.add(key);
      marks[result.id] = false;
      if (result.ai_name) {
        aiNames[result.id] = { name: result.ai_name, provider: result.provider };
        delete typed[result.id];
        delete aiFailed[result.id];
      } else {
        delete aiNames[result.id];
        delete typed[result.id];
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
    error = null;
    for (const id of ids) {
      delete aiFailed[id];
      delete aiNames[id];
      marks[id] = false;
    }
    try {
      const started = await queue.startAiNames({ files: ids });
      trackAi(started.operation_id);
    } catch (cause) {
      error = errorMessage(cause);
    }
  }

  async function stopAi(): Promise<void> {
    try {
      queue.applyAiNames(await cancelAiNames());
    } catch (cause) {
      error = errorMessage(cause);
    }
  }

  async function remember(origin: string): Promise<void> {
    try {
      await rememberOrigin(origin);
      remembered = [...remembered, origin];
    } catch (cause) {
      notice = errorMessage(cause);
    }
  }

  let format = $state(DEFAULT_FORMAT);
  const formatLabel = $derived(format.replaceAll('{titulo}', '{título}').replace(/[{}]/g, ''));

  async function setDedupe(value: boolean): Promise<void> {
    try {
      const { rules, warning } = await getRules();
      if (warning) {
        notice = warning;
        return;
      }
      await putRules({ ...rules, quitar_repetidos: value });
      dedupe = value;
      await analyze();
    } catch (cause) {
      notice = errorMessage(cause);
    }
  }

  onMount(() => {
    void getAi()
      .then((settings) => (ai = settings))
      .catch(() => {});
    void getRules()
      .then((info) => {
        dedupe = info.rules.quitar_repetidos;
        format = info.rules.formato;
      })
      .catch(() => {});
    if (analyzed) {
      void analyze();
    } else {
      void lastRename()
        .then((last) => (undo = last.undo))
        .catch((cause) => (error = errorMessage(cause)));
    }
    return () => clearTimeout(toastTimer);
  });

  async function load(): Promise<void> {
    data = await analyzeNames();
    undo = data.undo;
    analyzed = true;
    ranks = new Map(files.filter(flagged).map((file) => [file.id, 0]));
    if (queue.identify && queue.identify.status !== 'running') {
      loadedRun = queue.identify.operation_id;
    }
    if (originFilter !== 'all' && !data.files.some((file) => file.origin === originFilter)) {
      originFilter = 'all';
    }
  }

  async function analyze(reset = false): Promise<void> {
    busy = 'analyze';
    error = null;
    try {
      if (reset) {
        // Vuelve a las marcas por defecto; lo escrito a mano se conserva.
        for (const id of Object.keys(marks)) {
          delete marks[id];
        }
      }
      await load();
    } catch (cause) {
      error = errorMessage(cause);
    } finally {
      busy = null;
    }
  }

  function forget(results: RenameResult[]): void {
    for (const result of results) {
      if (result.status === 'renamed') {
        delete typed[result.id];
        delete marks[result.id];
        delete aiNames[result.id];
        delete aiFailed[result.id];
      }
    }
  }

  function hideToast(): void {
    clearTimeout(toastTimer);
    undoToast = null;
  }

  async function focusAfterApply(): Promise<void> {
    await tick();
    const target =
      document.querySelector<HTMLElement>('[data-undo-focus]') ??
      document.querySelector<HTMLElement>('[data-outcome]');
    target?.focus();
  }

  async function run(action: 'apply' | 'undo'): Promise<void> {
    busy = action;
    error = null;
    outcome = null;
    hideToast();
    const label = new Map(files.map((file) => [file.id, `${file.name}.${file.ext}`]));
    try {
      const { results } =
        action === 'apply'
          ? await applyNames(chosen.map((file) => ({ id: file.id, name: nameOf(file).trim() })))
          : await undoNames();
      outcome = {
        title: action === 'apply' ? 'Renombrado terminado' : 'Deshacer terminado',
        renamed: results.filter((result) => result.status === 'renamed').length,
        skipped: results
          .filter((result) => result.status === 'skipped')
          .map((result) =>
            action === 'apply'
              ? `${label.get(result.id) ?? result.id}: ${result.reason}`
              : (result.reason ?? result.id),
          ),
      };
      forget(results);
      const renamed = results.filter((result) => result.status === 'renamed').length;
      if (action === 'apply' && renamed > 0) {
        undoToast = renamed;
        toastTimer = setTimeout(hideToast, TOAST_MS);
      }
      // Los ids cambian al renombrar: hay que volver a mirar la carpeta.
      if (data) {
        await load();
      } else {
        undo = (await lastRename()).undo;
      }
    } catch (cause) {
      error = errorMessage(cause);
    } finally {
      busy = null;
      confirming = null;
    }
    if (action === 'apply') {
      await focusAfterApply();
    }
  }

  function markSafe(): void {
    for (const file of files) {
      if (changed(file) && file.status === 'segura' && !conflicts.has(file.id)) {
        marks[file.id] = true;
      }
    }
  }

  function markUnmarkedProbable(): void {
    const list = unmarkedProbable;
    for (const file of list) {
      marks[file.id] = true;
    }
  }

  /** Mayús+clic marca o desmarca todo el tramo entre el último clic y este. */
  function pick(file: NameFile, event: MouseEvent & { currentTarget: HTMLInputElement }): void {
    const value = event.currentTarget.checked;
    const list = visible;
    const from = event.shiftKey && lastPicked !== null ? list.findIndex((f) => f.id === lastPicked) : -1;
    if (from >= 0) {
      const to = list.findIndex((f) => f.id === file.id);
      for (const other of list.slice(Math.min(from, to), Math.max(from, to) + 1)) {
        if (changed(other)) {
          marks[other.id] = value;
        }
      }
    } else {
      marks[file.id] = value;
    }
    lastPicked = file.id;
  }

  function markVisible(value: boolean): void {
    for (const file of visible) {
      if (changed(file)) {
        marks[file.id] = value;
      }
    }
  }

  async function showFile(file: NameFile): Promise<void> {
    try {
      const result = await showInFolder('rename', file.id);
      notice = result.opened ? null : `No se pudo abrir la carpeta. Ruta: ${result.path}`;
    } catch (cause) {
      notice = errorMessage(cause);
    }
  }
</script>

<section class="screen fit" use:fit>
  <header class="screen-head">
    <h1>Ordenar nombres</h1>
    <p>Propone «{formatLabel}» para tu música. No cambia nada hasta que lo apliques; el último lote se deshace.</p>
  </header>

  <div class="actions">
    <button use:tip={"Propone un nombre limpio para cada archivo; no cambia nada todavía"}
      class="btn btn-primary"
      type="button"
      onclick={() => void analyze(true)}
      disabled={busy !== null}
    >
      <Icon name={busy === 'analyze' ? 'spinner' : 'label'} />{busy === 'analyze' ? 'Poniendo nombres…' : 'Poner nombres'}
    </button>
    {#if aiOn}
      <button
        use:tip={"Pide nombres a la IA para los archivos marcados o con propuesta. No marca nada para aplicar"}
        class="btn"
        type="button"
        onclick={() => void suggestAi()}
        disabled={aiTargets.length === 0 || aiRunning || busy !== null}
      >
        <Icon name={aiRunning ? 'spinner' : 'sparkles'} />{aiRunning ? 'Sugiriendo…' : 'Sugerir con IA'}
      </button>
    {/if}
    {#if undo}
      <button use:tip={"Devuelve los archivos del último lote a sus nombres anteriores"}
        class="btn"
        type="button"
        onclick={() => (confirming = 'undo')}
        disabled={busy !== null}
      >
        <Icon name="undo" />Deshacer el último lote ({undo.count})
      </button>
      <span class="faint">del {formatDate(undo.created_at)}</span>
    {/if}
    {#if dedupe !== null}
      <label class="check">
        <input
          type="checkbox"
          checked={dedupe}
          disabled={busy !== null}
          onchange={(event) => void setDedupe(event.currentTarget.checked)}
        />
        <span>Quitar repetidos del título</span>
      </label>
    {/if}
  </div>

  {#if data?.exists}
    <div class="actions">
      <button use:tip={"Busca en YouTube el origen de los archivos que faltan por revisar"}
        class="btn"
        type="button"
        onclick={() => (identifying = pending.slice(0, IDENTIFY_MAX))}
        disabled={running || busy !== null || pending.length === 0}
      >
        <Icon name="search" />Identificar en YouTube los por revisar ({pending.length})
      </button>
      <button use:tip={"Busca en YouTube el origen de los archivos marcados"}
        class="btn"
        type="button"
        onclick={() => (identifying = chosen.slice(0, IDENTIFY_MAX).map((file) => file.id))}
        disabled={running || busy !== null || chosen.length === 0}
      >
        <Icon name="search" />Identificar en YouTube los marcados ({chosen.length})
      </button>
    </div>
  {/if}

  {#if queue.identify && queue.identify.status !== 'idle'}
    {@const state = queue.identify}
    <div
      class={`banner ${state.status === 'running' ? 'banner-running' : state.status === 'done' ? 'banner-ok' : 'banner-warn'}`}
      role="group"
      aria-live="polite"
      aria-label="Identificación"
    >
      <p>
        {state.status === 'running'
          ? 'Buscando en YouTube'
          : state.status === 'done'
            ? 'Identificación terminada'
            : state.status === 'cancelled'
              ? 'Identificación cancelada'
              : 'Identificación detenida'}:
        {state.done} de {state.total} · {formatPercent(state.progress)} · {state.found} con sugerencia
      </p>
      {#if state.message}<p>{state.message}</p>{/if}
      {#if state.status === 'running'}
        <button class="btn btn-small" type="button" onclick={() => void stopIdentify()}>
          <Icon name="close" />Cancelar búsqueda
        </button>
      {/if}
    </div>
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
    <div class="banner banner-danger" role="alert"><p>{error}</p></div>
  {/if}
  {#if queue.nameProgress}
    <div class="banner banner-running" role="status">
      {queue.nameProgress.operation === 'analyze'
        ? 'Analizando'
        : queue.nameProgress.operation === 'apply'
          ? 'Renombrando'
          : 'Deshaciendo'}
      : {queue.nameProgress.done} de {queue.nameProgress.total} ·
      {formatPercent(queue.nameProgress.progress)}
    </div>
  {/if}
  {#if notice}
    <div class="banner banner-warn" role="status">{notice}</div>
  {/if}
  {#if data?.warning}
    <div class="banner banner-warn" role="status"><p>{data.warning}</p></div>
  {/if}
  {#if data?.truncated}
    <div class="banner banner-warn" role="status">
      <p>La carpeta es muy grande: solo se muestra una parte ({files.length} archivos).</p>
    </div>
  {/if}

  {#if outcome}
    <section class="banner banner-ok" aria-label="Resultado" tabindex="-1" data-outcome>
      <p class="banner-title" role="status">
        {outcome.title}: {outcome.renamed} renombrados, {outcome.skipped.length} omitidos
        <span class="faint">({outcome.renamed + outcome.skipped.length} de {outcome.renamed + outcome.skipped.length} · 100 %)</span>.
      </p>
      {#if outcome.skipped.length > 0}
        <ul class="skipped">
          {#each outcome.skipped as line, index (index)}
            <li>{line}</li>
          {/each}
        </ul>
      {/if}
    </section>
  {/if}

  {#if data && !data.exists}
    <p class="muted">No existe la carpeta de música.</p>
  {:else if data}
    <section class="panel proposals fill" aria-label="Propuestas">
      <div class="toolbar">
        <input
          class="input search"
          type="search"
          aria-label="Buscar propuestas"
          placeholder="Nombre o carpeta"
          bind:value={query}
          oninput={() => (page = 0)}
        />
        <select
          class="select"
          aria-label="Filtrar por estado"
          bind:value={statusFilter}
          onchange={() => (page = 0)}
        >
          <option value="all">Todos los estados ({files.length})</option>
          {#each Object.entries(STATUS) as [value, label] (value)}
            <option {value}>{label} ({counts[value as keyof typeof STATUS]})</option>
          {/each}
          <option value="conflict">Con conflicto ({conflicts.size})</option>
        </select>
        <select
          class="select origin-filter"
          aria-label="Filtrar por origen"
          bind:value={originFilter}
          onchange={() => (page = 0)}
        >
          <option value="all">Todos los orígenes</option>
          <option value="">Sin origen</option>
          {#each origins as origin (origin)}
            <option value={origin}>{origin}</option>
          {/each}
        </select>
        <label class="check">
          <input type="checkbox" bind:checked={onlyChanges} onchange={() => (page = 0)} />
          <span>Solo con cambios</span>
        </label>
      </div>
      <div class="toolbar toolbar-fixed" bind:clientHeight={barHeight}>
        <button use:tip={"Marca los cambios de nombre sin riesgo"} class="btn btn-small" type="button" onclick={markSafe}><Icon name="checkbox-on" />Marcar seguras</button>
        <button class="btn btn-small" type="button" onclick={() => markVisible(true)}>
          <Icon name="checkbox-on" />Marcar lo filtrado
        </button>
        <button class="btn btn-small" type="button" onclick={() => markVisible(false)}>
          <Icon name="checkbox" />Desmarcar lo filtrado
        </button>
        <p class="count muted" aria-live="polite">
          {visible.length} de {files.length} · {chosen.length} marcados
        </p>
        {#if unmarkedProbable.length > 0}
          <p class="count muted" role="status">
            {unmarkedProbable.length}
            {unmarkedProbable.length === 1 ? 'probable' : 'probables'} sin marcar
          </p>
          <button use:tip={"Marca también los cambios probables que faltan"} class="btn btn-small" type="button" onclick={markUnmarkedProbable}>
            <Icon name="checkbox-on" />Marcar también estas
          </button>
        {/if}
        <button use:tip={"Cambia los nombres de los archivos marcados; el último lote se puede deshacer"}
          class="btn btn-primary"
          type="button"
          onclick={() => void run('apply')}
          disabled={chosen.length === 0 || busy !== null}
        >
          <Icon name="check" />Aplicar {chosen.length}
        </button>
      </div>

      {#if visible.length === 0}
        <p class="list-state muted">No hay archivos con estos filtros.</p>
      {:else}
        <div class="list-scroll scroll-y" data-scroll-main>
        <ul class="rows">
          {#each shown as file (file.id)}
            {@const aiRow = aiShown(file)}
            <li class="row" class:flag={flagged(file)}>
              <label class="check">
                <input
                  type="checkbox"
                  aria-label={`Marcar ${file.name}.${file.ext}`}
                  checked={marked(file)}
                  disabled={!changed(file)}
                  onclick={(event) => pick(file, event)}
                />
              </label>
              <div class="names">
                <p class="current">
                  {file.name}.{file.ext}
                  {#if file.folder}<span class="faint">· {file.folder}</span>{/if}
                </p>
                <input
                  class="input"
                  class:input-ai={aiRow !== null}
                  maxlength="300"
                  aria-label={`Nombre nuevo para ${file.name}.${file.ext}`}
                  value={nameOf(file)}
                  aria-describedby={aiRow
                    ? `ai-hint-${file.id}`
                    : aiFailed[file.id]
                      ? `ai-fail-${file.id}`
                      : undefined}
                  oninput={(event) => {
                    typed[file.id] = event.currentTarget.value;
                    delete aiNames[file.id];
                    delete aiFailed[file.id];
                  }}
                />
                <p class="meta">
                  <span class={`chip ${CHIP[file.status]}`} use:tip={nameStatusHint(file.status)}>{STATUS[file.status]}</span>
                  {#if aiRow}
                    <span class="chip chip-ai">IA · {aiLabel(aiRow.provider)}</span>
                    <span class="sr-only" id={`ai-hint-${file.id}`}>
                      Sugerido por IA ({aiLabel(aiRow.provider)}), revísalo
                    </span>
                  {:else if aiFailed[file.id]}
                    <span class="chip chip-warn" role="status" id={`ai-fail-${file.id}`}>
                      La IA no dio nombre: queda el de reglas
                    </span>
                  {/if}
                  {#if file.origin}<span class="chip" use:tip={"De dónde viene el nombre propuesto"}>{file.origin}</span>{/if}
                  {#if file.status === 'probable' && file.link}
                    <span class="chip chip-warn" use:tip={"El nombre sale de una búsqueda en YouTube y puede no ser exacto"}>Sugerencia de YouTube: revísala</span>
                  {/if}
                  {#if conflicts.has(file.id)}
                    <span class="chip chip-failed" use:tip={"Otro archivo quedaría con el mismo nombre"}>Nombre repetido</span>
                  {/if}
                  <span class="faint">{file.reason}</span>
                  {#if aiNames[file.id] || aiFailed[file.id] || (typed[file.id] !== undefined && typed[file.id] !== file.proposed)}
                    <button use:tip={"Vuelve a los valores de siempre"}
                      class="btn btn-small"
                      type="button"
                      aria-label={`Restablecer ${file.name}.${file.ext}`}
                      onclick={() => {
                        delete typed[file.id];
                        delete aiNames[file.id];
                        delete aiFailed[file.id];
                        delete marks[file.id];
                      }}
                    >
                      <Icon name="undo" />Restablecer
                    </button>
                  {/if}
                  {#if safeHttpUrl(file.link)}
                    <a href={safeHttpUrl(file.link)} target="_blank" rel="noopener noreferrer">
                      Ver resultado
                    </a>
                  {/if}
                  {#if file.link && file.origin}
                    <button use:tip={"Guarda el origen de este archivo en las reglas"}
                      class="btn btn-small"
                      type="button"
                      onclick={() => void remember(file.origin ?? '')}
                      disabled={remembered.includes(file.origin)}
                    >
                      <Icon name={remembered.includes(file.origin) ? 'check' : 'star'} />{remembered.includes(file.origin) ? 'Origen recordado' : 'Recordar este origen'}
                    </button>
                  {/if}
                  <button use:tip={"Abre la carpeta donde está este archivo"} class="btn btn-small" type="button" onclick={() => void showFile(file)}>
                    <Icon name="folder" />Mostrar en carpeta
                  </button>
                </p>
              </div>
            </li>
          {/each}
        </ul>
        </div>
        {#if pages > 1}
          <nav class="toolbar pager" aria-label="Páginas">
            <button
              class="btn btn-small"
              type="button"
              onclick={() => (page = shownPage - 1)}
              disabled={shownPage === 0}
            >
              <Icon name="arrow-left" />Anterior
            </button>
            <span class="muted">Página {shownPage + 1} de {pages}</span>
            <button
              class="btn btn-small"
              type="button"
              onclick={() => (page = shownPage + 1)}
              disabled={shownPage >= pages - 1}
            >
              Siguiente<Icon name="arrow-right" />
            </button>
          </nav>
        {/if}
      {/if}
    </section>
  {:else if busy !== 'analyze' && !error}
    <section class="panel empty-names" aria-label="Sin propuestas todavía">
      <h2>Todavía no hay nombres propuestos</h2>
      <Icon name="label" size={48} />
      <p>Pulsa <strong>Poner nombres</strong>: se propone un nombre limpio, con el formato «{formatLabel}».</p>
      <p class="muted">Revisa, corrige y marca. Nada cambia hasta que pulses <strong>Aplicar</strong>.</p>
    </section>
  {/if}
</section>

<Dialog
  open={identifying !== null}
  title="Identificar en YouTube"
  onClose={() => (identifying = null)}
>
  {#if identifying}
    <p>
      Se buscarán en YouTube {identifying.length}
      {identifying.length === 1 ? 'archivo' : 'archivos'}, de uno en uno.
    </p>
    <p><Icon name="shield" size={16} />Solo se envía el nombre limpio: ni rutas ni contenido. No se descarga ni renombra nada.</p>
  {/if}
  <div class="dialog-actions">
    <button class="btn" type="button" onclick={() => (identifying = null)}><Icon name="close" />Cancelar</button>
    <button class="btn btn-primary" type="button" onclick={() => void identify()}><Icon name="search" />Buscar</button>
  </div>
</Dialog>

<Dialog
  open={confirming !== null}
  title="Deshacer el último lote"
  onClose={() => busy === null && (confirming = null)}
>
  {#if confirming === 'undo' && undo}
    <p>
      {undo.count} {undo.count === 1 ? 'archivo volverá' : 'archivos volverán'} a su nombre
      anterior.
    </p>
  {/if}
  <div class="dialog-actions">
    <button class="btn" type="button" onclick={() => (confirming = null)} disabled={busy !== null}>
      <Icon name="close" />Cancelar
    </button>
    <button use:tip={"Devuelve los archivos a sus nombres anteriores"}
      class="btn btn-primary"
      type="button"
      onclick={() => confirming && void run(confirming)}
      disabled={busy !== null}
    >
      <Icon name={busy ? 'spinner' : 'undo'} />{busy ? 'Deshaciendo…' : 'Deshacer'}
    </button>
  </div>
</Dialog>

{#if undoToast !== null}
  <div class="undo-toast" role="status">
    <span>{undoToast} {undoToast === 1 ? 'archivo renombrado' : 'archivos renombrados'}.</span>
    <button use:tip={"Devuelve los archivos a sus nombres anteriores"} class="btn btn-small" type="button" onclick={() => void run('undo')} disabled={busy !== null} data-undo-focus>
      <Icon name="undo" />Deshacer
    </button>
    <button class="btn-link" type="button" onclick={hideToast}><Icon name="close" size={16} />Cerrar</button>
  </div>
{/if}

<style>
  .actions,
  .toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.6rem;
  }

  .toolbar {
    padding: 0.7rem 1rem;
    border-bottom: 1px solid var(--line-soft);
  }

  /* Marcados, contador y Aplicar siempre a la vista al bajar por la lista. */
  .toolbar-fixed {
    position: sticky;
    top: calc(var(--header-h) + var(--subnav-h));
    z-index: 10;
    background: var(--panel);
  }

  .search {
    flex: 1;
    width: auto;
    min-width: 12rem;
  }

  .origin-filter {
    max-width: 100%;
  }

  .count {
    margin-left: auto;
    font-size: var(--fs-xs);
  }

  .skipped {
    max-height: 12rem;
    overflow-y: auto;
    overflow-wrap: anywhere;
  }

  .empty-names {
    display: grid;
    gap: 0.6rem;
    padding: 1.5rem;
  }

  .empty-names h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  .list-state {
    padding: 2rem 1.25rem;
  }

  .rows {
    list-style: none;
    margin: 0;
    padding: 0;
  }

  .row {
    display: flex;
    gap: 0.65rem;
    padding: 0.6rem 1rem;
    border-bottom: 1px solid var(--line-soft);
    content-visibility: auto;
    contain-intrinsic-block-size: auto 7rem;
  }

  .row.flag {
    box-shadow: inset 4px 0 0 var(--warn);
    background: var(--panel-strong);
  }

  .undo-toast {
    position: fixed;
    inset: auto 1rem 1rem;
    margin-inline: auto;
    width: fit-content;
    max-width: calc(100% - 2rem);
    z-index: 30;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.75rem;
    padding: 0.7rem 1rem;
    background: var(--panel);
    border: 2px solid var(--ok);
    box-shadow: 0 4px 0 #000;
  }

  .names {
    flex: 1;
    min-width: 0;
    display: grid;
    gap: 0.35rem;
    padding: 0.25rem;
  }

  .current {
    font-weight: 600;
    overflow-wrap: anywhere;
  }

  .meta {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    align-items: center;
    font-size: var(--fs-xs);
  }

  .pager {
    justify-content: center;
    border-bottom: 0;
  }

  /* Escritorio: el panel ocupa el alto libre; la barra de acciones (con «Aplicar») y la
     paginación quedan fijas y solo se desplaza la lista de propuestas. */
  @media (min-width: 1181px) {
    .screen.fit > .proposals {
      display: flex;
      flex-direction: column;
      min-height: 14rem;
      overflow: hidden;
    }

    .proposals > :not(.list-scroll) {
      flex: none;
    }

    .list-scroll {
      flex: 1 1 0;
      min-height: 0;
    }

    .toolbar-fixed {
      position: static;
    }
  }

  .dialog-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.6rem;
  }
</style>
