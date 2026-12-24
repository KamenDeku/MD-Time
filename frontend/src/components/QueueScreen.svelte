<script lang="ts">
  import Icon from './Icon.svelte';
  import { fit } from '../lib/fit';
  import { tip } from '../lib/tooltip';
  import { onMount } from 'svelte';
  import MenuButton, { type MenuItem } from './MenuButton.svelte';

  interface Props {
    /** Lleva a la pantalla Link. */
    onGoLink: () => void;
    /** Lleva a Ajustes → «Tus carpetas». */
    onOpenSettings?: () => void;
  }

  let { onGoLink, onOpenSettings }: Props = $props();
  import { errorMessage, showInFolder, type JobSummary } from '../lib/api';
  import {
    formatDate,
    formatEta,
    formatPercent,
    formatSpeed,
    isActiveStatus,
    itemStatusHint,
    itemStatusLabel,
    jobChipClass,
    jobStatusHint,
    jobStatusLabel,
    stageLabel,
  } from '../lib/format';
  import { queue, type ItemView } from '../lib/queue.svelte';
  import { recommend } from '../lib/recommend.svelte';
  import ChannelBadge from './ChannelBadge.svelte';
  import EnergyBar from './EnergyBar.svelte';

  let expanded = $state<Record<string, boolean>>({});
  let busy = $state<Record<string, boolean>>({});
  let actionErrors = $state<Record<string, string>>({});
  let actionMessages = $state<Record<string, string>>({});
  let retriesOpen = $state<Record<string, boolean>>({});
  let dayOpen = $state<Record<string, boolean>>({});
  let confirmAll = $state(false);
  let listBusy = $state(false);
  let listError = $state<string | null>(null);
  let errorsBusy = $state(false);
  let errorsError = $state<string | null>(null);
  let errorsMessage = $state<string | null>(null);

  const activeJobs = $derived(queue.jobs.filter((job) => isActiveStatus(job.status)));
  const finishedJobs = $derived(queue.jobs.filter((job) => !isActiveStatus(job.status)));

  /** Terminados agrupados por día (hora local), del más reciente al más antiguo. */
  interface DayGroup {
    key: string;
    label: string;
    start: Date;
    jobs: JobSummary[];
  }

  function dayKey(date: Date): string {
    return `${date.getFullYear()}-${date.getMonth() + 1}-${date.getDate()}`;
  }

  function dayLabel(date: Date): string {
    const today = new Date();
    if (dayKey(date) === dayKey(today)) {
      return 'Hoy';
    }
    const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
    if (dayKey(date) === dayKey(yesterday)) {
      return 'Ayer';
    }
    return new Intl.DateTimeFormat('es', { day: 'numeric', month: 'short', year: 'numeric' })
      .format(date)
      .replace('.', '');
  }

  const dayGroups = $derived.by(() => {
    const groups: DayGroup[] = [];
    for (const job of finishedJobs) {
      const created = new Date(job.created_at);
      const key = Number.isNaN(created.getTime()) ? 'sin-fecha' : dayKey(created);
      let group = groups.find((entry) => entry.key === key);
      if (!group) {
        const start = Number.isNaN(created.getTime())
          ? new Date(0)
          : new Date(created.getFullYear(), created.getMonth(), created.getDate());
        group = { key, label: key === 'sin-fecha' ? 'Sin fecha' : dayLabel(start), start, jobs: [] };
        groups.push(group);
      }
      group.jobs.push(job);
    }
    return groups;
  });

  /** Familia del trabajo: el raíz y sus reintentos. */
  function family(job: JobSummary): JobSummary[] {
    return [job, ...(job.retries ?? [])];
  }

  const errorRows = $derived.by(() => {
    const rows: Array<{ job: JobSummary; item: ItemView }> = [];
    for (const root of queue.jobs) {
      if (root.failed === 0) {
        continue;
      }
      for (const job of family(root)) {
        for (const item of queue.mergedItems(job.id)) {
          if (item.status === 'failed' && !item.dismissed) {
            rows.push({ job: { ...job, type: root.type }, item });
          }
        }
      }
    }
    return rows;
  });
  const unavailableRows = $derived(errorRows.filter((row) => row.item.error_kind === 'unavailable'));
  const errorSummary = $derived.by(() => {
    const counts = { bot_check: 0, login_required: 0, unavailable: 0, forbidden: 0, music_folder: 0, other: 0 };
    for (const { item } of errorRows) {
      counts[item.error_kind] = (counts[item.error_kind] ?? 0) + 1;
    }
    const parts: string[] = [];
    if (counts.bot_check > 0) {
      parts.push(`${counts.bot_check} por verificación anti-bots de YouTube`);
    }
    if (counts.login_required > 0) {
      parts.push(`${counts.login_required} piden iniciar sesión`);
    }
    if (counts.unavailable > 0) {
      parts.push(`${counts.unavailable} no disponible${counts.unavailable === 1 ? '' : 's'}`);
    }
    if (counts.forbidden > 0) {
      parts.push(`${counts.forbidden} rechazado${counts.forbidden === 1 ? '' : 's'} (403)`);
    }
    if (counts.music_folder > 0) {
      parts.push(`${counts.music_folder} sin carpeta de música`);
    }
    if (counts.other > 0) {
      parts.push(`${counts.other} otro${counts.other === 1 ? '' : 's'} error${counts.other === 1 ? '' : 'es'}`);
    }
    return parts.join(' · ');
  });

  /** Móvil y tableta (< 900 px): una acción visible y el resto en el menú ⋯. */
  let mobile = $state(false);

  onMount(() => {
    void queue.refresh();
    const query = window.matchMedia('(max-width: 899px)');
    mobile = query.matches;
    const onChange = (event: MediaQueryListEvent) => (mobile = event.matches);
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  });

  function jobMenu(job: JobSummary): MenuItem[] {
    const items: MenuItem[] = [];
    if (job.type === 'download' && job.done > 0) {
      items.push({
        id: 'recommend',
        label: 'Recomendar parecidas',
        icon: 'sparkles',
        title: 'Busca en YouTube música parecida a esta descarga. Solo muestra links: no descarga nada.',
        onSelect: () =>
          recommend.request({
            scope: 'job',
            id: job.id,
            label: `la descarga del ${formatDate(job.created_at)}`,
          }),
      });
    }
    items.push({
      id: 'hide',
      label: 'Quitar de la lista',
      icon: 'trash',
      title: 'Quita este trabajo de la lista. No borra canciones ni archivos.',
      onSelect: () => void hide(job),
    });
    return items;
  }

  function toggle(jobId: string): void {
    const open = !expanded[jobId];
    expanded = { ...expanded, [jobId]: open };
    if (open) {
      void queue.loadDetail(jobId).catch((cause) => {
        setError(jobId, errorMessage(cause));
      });
    }
  }

  function retriesShown(job: JobSummary): boolean {
    if (job.id in retriesOpen) {
      return retriesOpen[job.id];
    }
    return (job.retries ?? []).some((retry) => isActiveStatus(retry.status));
  }

  function toggleRetries(job: JobSummary): void {
    const open = !retriesShown(job);
    retriesOpen = { ...retriesOpen, [job.id]: open };
    if (open) {
      for (const retry of job.retries ?? []) {
        void queue.loadDetail(retry.id).catch((cause) => setError(job.id, errorMessage(cause)));
      }
    }
  }

  function dayShown(group: DayGroup): boolean {
    return (
      dayOpen[group.key] ??
      (group.key === dayKey(new Date()) ||
        activeJobs.some((job) => dayKey(new Date(job.created_at)) === group.key))
    );
  }

  function toggleDay(group: DayGroup): void {
    dayOpen = { ...dayOpen, [group.key]: !dayShown(group) };
  }

  /** ISO UTC sin milisegundos, como `created_at` del servidor. */
  function isoSeconds(date: Date): string {
    return date.toISOString().replace(/\.\d{3}Z$/, 'Z');
  }

  async function hide(job: JobSummary): Promise<void> {
    listBusy = true;
    listError = null;
    try {
      await queue.hide(job.id);
    } catch (cause) {
      listError = errorMessage(cause);
    } finally {
      listBusy = false;
    }
  }

  async function clearFinished(group?: DayGroup): Promise<void> {
    listBusy = true;
    listError = null;
    confirmAll = false;
    try {
      if (group) {
        const next = new Date(group.start.getFullYear(), group.start.getMonth(), group.start.getDate() + 1);
        await queue.hideFinished({ after: isoSeconds(group.start), before: isoSeconds(next) });
      } else {
        await queue.hideFinished();
      }
    } catch (cause) {
      listError = errorMessage(cause);
    } finally {
      listBusy = false;
    }
  }

  function setError(jobId: string, message: string): void {
    actionErrors = { ...actionErrors, [jobId]: message };
  }

  function setErrorsError(message: string): void {
    errorsError = message;
    errorsMessage = null;
  }

  async function cancel(jobId: string): Promise<void> {
    busy = { ...busy, [jobId]: true };
    actionErrors = { ...actionErrors, [jobId]: '' };
    try {
      await queue.cancel(jobId);
    } catch (cause) {
      setError(jobId, errorMessage(cause));
    } finally {
      busy = { ...busy, [jobId]: false };
    }
  }

  /** Agrupa los errores visibles por trabajo: un solo reintento por trabajo. */
  function groupByJob(rows: Array<{ job: JobSummary; item: ItemView }>): Map<string, number[]> {
    const groups = new Map<string, number[]>();
    for (const { job, item } of rows) {
      const ids = groups.get(job.id) ?? [];
      ids.push(item.id);
      groups.set(job.id, ids);
    }
    return groups;
  }

  async function retryRows(rows: Array<{ job: JobSummary; item: ItemView }>): Promise<void> {
    errorsBusy = true;
    errorsError = null;
    errorsMessage = null;
    try {
      let jobs = 0;
      for (const [jobId, itemIds] of groupByJob(rows)) {
        await queue.retry(jobId, itemIds);
        jobs += 1;
      }
      errorsMessage =
        jobs === 1
          ? 'Se creó un trabajo nuevo con los elementos que fallaron.'
          : `Se crearon ${jobs} trabajos nuevos con los elementos que fallaron.`;
    } catch (cause) {
      setErrorsError(errorMessage(cause));
    } finally {
      errorsBusy = false;
    }
  }

  async function dismissRows(rows: Array<{ job: JobSummary; item: ItemView }>): Promise<void> {
    errorsBusy = true;
    errorsError = null;
    errorsMessage = null;
    try {
      let count = 0;
      for (const [jobId, itemIds] of groupByJob(rows)) {
        count += await queue.dismiss(jobId, itemIds);
      }
      errorsMessage = `Se quitaron ${count} ${count === 1 ? 'error' : 'errores'} de la lista.`;
    } catch (cause) {
      setErrorsError(errorMessage(cause));
    } finally {
      errorsBusy = false;
    }
  }

  function progressDetail(item: ItemView): string {
    const parts: string[] = [];
    if (item.stage) {
      parts.push(stageLabel(item.stage));
    }

    if (item.progress !== null) {
      parts.push(formatPercent(item.progress));
    }
    if (item.speed !== null) {
      parts.push(formatSpeed(item.speed));
    }
    if (item.eta !== null) {
      parts.push(`quedan ${formatEta(item.eta)}`);
    }
    if (item.message) {
      parts.push(item.message);
    }
    return parts.join(' · ');
  }

  async function showExport(jobId: string, item: ItemView): Promise<void> {
    if (!item.output_name) return;
    try {
      const result = await showInFolder('export', `${jobId}:${item.id}`);
      if (!result.opened) {
        actionMessages = { ...actionMessages, [jobId]: `Ruta: ${result.path}` };
      }
    } catch (cause) {
      actionErrors = { ...actionErrors, [jobId]: errorMessage(cause) };
    }
  }
</script>

{#snippet itemList(job: JobSummary, type: string)}
  {@const items = queue.mergedItems(job.id)}
  {#if !queue.details[job.id]}
    <p class="muted body-note">Cargando elementos…</p>
  {:else if items.length === 0}
    <p class="muted body-note">Este trabajo no tiene elementos.</p>
  {:else}
    <ul class="items">
      {#each items as item (item.id)}
        <li class="item">
          <div class="item-row">
            <span class="item-label">{item.label}</span>
            {#if type === 'export' && item.format}
              <span class="chip item-format">{item.format.toUpperCase()}</span>
            {/if}
            <span class="chip chip-{item.status}" use:tip={itemStatusHint(item.status)}>{item.format === 'flac' && item.status === 'skipped' ? 'Omitido' : itemStatusLabel(item.status)}</span>
            {#if item.channel || item.channel_url}
              <ChannelBadge
                stacked
                name={item.channel}
                avatar={item.channel_avatar}
                url={item.channel_url}
              />
            {/if}
          </div>

          {#if item.status === 'running'}
            <div class="item-progress">
              <EnergyBar value={item.progress} label={`Progreso de ${item.label}`} />
              <span class="item-data faint mono">{progressDetail(item)}</span>
            </div>
          {:else if item.status === 'failed' && item.error}
            <p class="error-text item-error">{item.error}</p>
            {#if item.error_kind === 'music_folder' && onOpenSettings}
              <button class="btn btn-small" type="button" onclick={onOpenSettings}><Icon name="settings" />Abrir Ajustes</button>
            {/if}
            {#if item.error_detail && item.error_detail !== item.error}
              <details class="error-details">
                <summary>Detalles</summary>
                <p class="error-original mono">{item.error_detail}</p>
              </details>
            {/if}
          {:else if item.status === 'done' && item.output_name}
            <div class="item-output">
              <span class="faint mono">{item.output_name}</span>
              <button use:tip={"Abre la carpeta donde está este archivo"} class="btn btn-small" type="button" onclick={() => void showExport(job.id, item)}>
                <Icon name="folder" />Mostrar en carpeta
              </button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
{/snippet}

{#snippet jobCard(job: JobSummary)}
  {@const active = isActiveStatus(job.status)}
  {@const open = active || Boolean(expanded[job.id])}
  {@const retries = job.retries ?? []}
  {@const showRetries = retries.length > 0 && retriesShown(job)}
  <li>
    <article class="job panel" data-job={job.id}>
      <header class="job-head">
        <div class="job-title">
          <h2>
            {job.type === 'download' ? 'Descarga' : 'Exportación'}
            <span class="faint job-total">· {job.total} {job.total === 1 ? 'archivo' : 'archivos'}</span>
          </h2>
          <p class="job-meta muted">
            {formatDate(job.created_at)} · {job.done} de {job.total} listos · {formatPercent(job.done / Math.max(job.total, 1))}{#if job.failed > 0},
              {job.failed} con error{/if}
          </p>
        </div>

        <span class="chip {jobChipClass(job.status, job.failed)}" use:tip={jobStatusHint(job.status, job.failed)}>
          <span class="dot" aria-hidden="true"></span>
          {jobStatusLabel(job.status, job.failed)}
        </span>

        <div class="job-actions">
          {#if active}
            <button
              class="btn btn-small"
              type="button"
              onclick={() => cancel(job.id)}
              disabled={Boolean(busy[job.id])}
            >
              <Icon name={busy[job.id] ? 'spinner' : 'close'} />{busy[job.id] ? 'Cancelando…' : 'Cancelar'}
            </button>
          {:else}
            <button class="btn btn-small" type="button" onclick={() => toggle(job.id)}>
              <Icon name={open ? 'chevron-up' : 'chevron-down'} />{open ? 'Ocultar canciones' : 'Ver canciones'}
            </button>
            {#if mobile}
              <MenuButton label={`Más acciones de la descarga del ${formatDate(job.created_at)}`} title="Recomendar parecidas o quitar de la lista" items={jobMenu(job)} />
            {:else}
            {#if job.type === 'download' && job.done > 0}
              <button
                class="btn btn-small"
                type="button"
                use:tip={"Busca en YouTube música parecida a esta descarga. Solo muestra links: no descarga nada."}
                onclick={() =>
                  recommend.request({
                    scope: 'job',
                    id: job.id,
                    label: `la descarga del ${formatDate(job.created_at)}`,
                  })}
              >
                <Icon name="sparkles" />Recomendar parecidas
              </button>
            {/if}
            <button
              class="btn btn-small"
              type="button"
              use:tip={"Quita este trabajo de la lista. No borra canciones ni archivos."}
              onclick={() => void hide(job)}
              disabled={listBusy}
            >
              <Icon name="trash" />Quitar de la lista
            </button>
            {/if}
          {/if}
        </div>
      </header>

      {#if active}
        <div class="job-bar">
          <EnergyBar
            value={job.done / Math.max(job.total, 1)}
            label="Progreso general del trabajo"
          />
        </div>
      {/if}

      {#if actionErrors[job.id]}
        <div class="job-alert">
          <p class="banner banner-danger" role="alert">{actionErrors[job.id]}</p>
        </div>
      {/if}
      {#if actionMessages[job.id]}
        <div class="job-alert">
          <p class="banner banner-ok" role="status">{actionMessages[job.id]}</p>
        </div>
      {/if}

      {#if open}
        <div class="job-body">
          {@render itemList(job, job.type)}
        </div>
      {/if}

      {#if retries.length > 0}
        <div class="job-retries">
          <button
            class="btn btn-small"
            type="button"
            aria-expanded={showRetries}
            use:tip={"Muestra los intentos que se hicieron con lo que había fallado."}
            onclick={() => toggleRetries(job)}
          >
            <Icon name="repeat" />Reintentos: {retries.length}
          </button>
          {#if showRetries}
            <ul class="retries">
              {#each retries as retry (retry.id)}
                <li class="retry" data-retry={retry.id}>
                  <div class="retry-head">
                    <span class="muted">{formatDate(retry.created_at)} · {retry.done} de {retry.total} listos</span>
                    <span class="chip {jobChipClass(retry.status, retry.failed)}" use:tip={jobStatusHint(retry.status, retry.failed)}>
                      <span class="dot" aria-hidden="true"></span>
                      {jobStatusLabel(retry.status, retry.failed)}
                    </span>
                  </div>
                  {@render itemList(retry, job.type)}
                </li>
              {/each}
            </ul>
          {/if}
        </div>
      {/if}
    </article>
  </li>
{/snippet}

<section class="screen fit" use:fit>
  <header class="screen-head">
    <h1>Cola</h1>
    <p>
      Descargas y exportaciones, de una en una, con el avance en vivo.
    </p>
  </header>

  {#if queue.connectionLost}
    <div class="banner banner-warn" role="status">
      <p class="banner-title">Sin conexión con el progreso en vivo</p>
      <p>Los trabajos siguen en el servidor. Se reintenta sola.</p>
      <div>
        <button use:tip={"Vuelve a intentar sin esperar"} class="btn btn-small" type="button" onclick={() => queue.reconnect()}>
          <Icon name="reload" />Reintentar ahora
        </button>
      </div>
    </div>
  {:else if queue.connected}
    <p class="live-ok"><Icon name="wifi" size={16} /> Progreso en vivo conectado.</p>
  {:else}
    <p class="faint"><Icon name="spinner" size={16} /> Conectando…</p>
  {/if}

  {#if queue.error}
    <div class="banner banner-danger" role="alert">
      <p>{queue.error}</p>
      <div>
        <button class="btn btn-small" type="button" onclick={() => void queue.refresh()}>
          <Icon name="reload" />Volver a cargar
        </button>
      </div>
    </div>
  {/if}

  {#if queue.jobs.length === 0}
    {#if queue.loading}
      <p class="muted">Cargando trabajos…</p>
    {:else if !queue.error}
      <div class="empty panel">
        <Icon name="queue" size={48} />
        <h2>No hay trabajos todavía</h2>
        <p class="muted">Pega un link para empezar una descarga.</p>
        <div>
          <button class="btn btn-primary" type="button" onclick={onGoLink}><Icon name="link" />Ir a Link</button>
        </div>
      </div>
    {/if}
  {:else}
    {#if activeJobs.length > 0 || errorRows.length > 0}
      <nav class="queue-summary" aria-label="Resumen de la cola">
        {#if activeJobs.length > 0}
          <a href="#cola-en-curso">{activeJobs.length} en curso</a>
        {/if}
        {#if activeJobs.length > 0 && errorRows.length > 0}
          <span aria-hidden="true">·</span>
        {/if}
        {#if errorRows.length > 0}
          <a class="summary-error" href="#cola-errores">{errorRows.length} con error</a>
        {/if}
      </nav>
    {/if}

    <div class="queue-body fill scroll-y" data-scroll-main>
    {#if errorRows.length > 0}
      <section class="errors panel" id="cola-errores" aria-labelledby="errores-title">
        <header class="errors-head">
          <h2 id="errores-title">
            Con errores <span class="faint">· {errorRows.length}</span>
          </h2>
          <div class="errors-actions">
            <button
              class="btn btn-small"
              type="button"
              onclick={() => void retryRows(errorRows)}
              disabled={errorsBusy}
            >
              <Icon name="reload" />Reintentar todos ({errorRows.length})
            </button>
            {#if unavailableRows.length > 0}
              <button use:tip={"Quita de la lista los elementos que YouTube ya no ofrece"}
                class="btn btn-small"
                type="button"
                onclick={() => void dismissRows(unavailableRows)}
                disabled={errorsBusy}
              >
                <Icon name="eye-off" />Quitar los no disponibles
              </button>
            {/if}
            <button use:tip={"Quita de la lista todos los elementos con error"}
              class="btn btn-small"
              type="button"
              onclick={() => void dismissRows(errorRows)}
              disabled={errorsBusy}
            >
              <Icon name="trash" />Quitar todos
            </button>
          </div>
        </header>

        {#if errorSummary}
          <p class="errors-summary">{errorSummary}</p>
        {/if}
        {#if errorsError}
          <p class="banner banner-danger errors-alert" role="alert">{errorsError}</p>
        {/if}
        {#if errorsMessage}
          <p class="banner banner-ok errors-alert" role="status">{errorsMessage}</p>
        {/if}

        <ul class="error-list">
          {#each errorRows as row (row.item.id)}
            <li class="error-row" data-job={row.job.id} data-item={row.item.id}>
              <div class="error-info">
                <span class="error-label">{row.item.label}</span>
                <span class="faint error-origin">
                  {row.job.type === 'download' ? 'Descarga' : 'Exportación'} · {formatDate(row.job.created_at)}
                </span>
              </div>
              <p class="error-text">{row.item.error ?? 'Error desconocido'}</p>
              {#if row.item.error_detail && row.item.error_detail !== row.item.error}
                <details class="error-details">
                  <summary>Detalles</summary>
                  <p class="error-original mono">{row.item.error_detail}</p>
                </details>
              {/if}
              <div class="error-actions">
                {#if row.item.error_kind === 'music_folder' && onOpenSettings}
                  <button class="btn btn-small" type="button" onclick={onOpenSettings}>
                    <Icon name="settings" />Abrir Ajustes
                  </button>
                {/if}
                <button
                  class="btn btn-small"
                  type="button"
                  aria-label={`Reintentar ${row.item.label}`}
                  onclick={() => void retryRows([row])}
                  disabled={errorsBusy}
                >
                  <Icon name="reload" />Reintentar
                </button>
                <button use:tip={"Quita este elemento de la lista; no borra archivos"}
                  class="btn btn-small"
                  type="button"
                  aria-label={`Quitar ${row.item.label}`}
                  onclick={() => void dismissRows([row])}
                  disabled={errorsBusy}
                >
                  <Icon name="trash" />Quitar
                </button>
              </div>
            </li>
          {/each}
        </ul>
      </section>
    {/if}

    {#if activeJobs.length > 0}
      <section class="group" id="cola-en-curso" aria-labelledby="en-curso-title">
        <h2 class="group-title" id="en-curso-title">En curso</h2>
        <ul class="jobs">
          {#each activeJobs as job (job.id)}
            {@render jobCard(job)}
          {/each}
        </ul>
      </section>
    {/if}

    {#if finishedJobs.length > 0}
      <section class="group" id="cola-terminados" aria-labelledby="terminados-title">
        <header class="group-head">
          <h2 class="group-title" id="terminados-title">Terminados</h2>
          {#if confirmAll}
            <span class="confirm" role="alertdialog" aria-label="Confirmar limpieza">
              <span>¿Quitar de la lista los terminados? No se borra música.</span>
              <button use:tip={"Confirma: quita los elementos con error de la lista"} class="btn btn-small" type="button" onclick={() => void clearFinished()} disabled={listBusy}>
                <Icon name="check" />Sí, quitar
              </button>
              <button class="btn btn-small" type="button" onclick={() => (confirmAll = false)}>
                <Icon name="close" />No
              </button>
            </span>
          {:else}
            <button
              class="btn btn-small"
              type="button"
              use:tip={"Quita de la lista todos los trabajos terminados. No borra canciones ni archivos."}
              onclick={() => (confirmAll = true)}
              disabled={listBusy}
            >
              <Icon name="trash" />Limpiar terminados
            </button>
          {/if}
        </header>
        {#if listError}
          <p class="banner banner-danger" role="alert">{listError}</p>
        {/if}

        {#each dayGroups as group (group.key)}
          {@const shown = dayShown(group)}
          <section class="day" data-day={group.key}>
            <div class="day-head">
              <button
                class="day-toggle"
                type="button"
                aria-expanded={shown}
                onclick={() => toggleDay(group)}
              >
                <Icon name={shown ? 'chevron-down' : 'chevron-right'} size={16} />
                {group.label}
                <span class="faint">· {group.jobs.length} {group.jobs.length === 1 ? 'trabajo' : 'trabajos'}</span>
              </button>
              {#if dayGroups.length > 1}
              <button
                class="btn btn-small"
                type="button"
                aria-label={`Limpiar terminados de ${group.label}`}
                use:tip={"Quita de la lista los trabajos terminados de este día. No borra canciones ni archivos."}
                onclick={() => void clearFinished(group)}
                disabled={listBusy || group.key === 'sin-fecha'}
              >
                <Icon name="trash" />Limpiar terminados
              </button>
              {/if}
            </div>
            {#if shown}
              <ul class="jobs">
                {#each group.jobs as job (job.id)}
                  {@render jobCard(job)}
                {/each}
              </ul>
            {/if}
          </section>
        {/each}
      </section>
    {/if}
    </div>
  {/if}
</section>

<style>
  .live-ok {
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    color: var(--ok);
    font-size: var(--fs-sm);
    font-weight: 600;
    margin-top: -0.5rem;
  }

  /* Siempre a la vista: cuántos trabajos siguen y cuántos errores esperan. */
  .queue-summary {
    position: sticky;
    top: var(--header-h);
    z-index: 10;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
    margin: 0 0 1rem;
    padding: 0.55rem 0.9rem;
    background: var(--panel-strong);
    border: 1px solid var(--line-soft);
    border-left: 3px solid var(--accent);
    font-size: var(--fs-sm);
    font-weight: 600;
  }

  .queue-summary a {
    color: var(--text);
    text-decoration: underline;
    text-underline-offset: 2px;
  }

  .queue-summary .summary-error {
    color: var(--danger);
  }

  .errors {
    margin-bottom: 1.25rem;
    border-left: 3px solid var(--danger);
  }

  .errors-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.6rem;
    padding: 0.9rem 1.25rem;
    border-bottom: 1px solid var(--line-soft);
  }

  .errors-head h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  .errors-actions,
  .error-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
  }

  .errors-summary {
    margin: 0.65rem 1.25rem 0;
    color: var(--text-muted);
    font-size: var(--fs-sm);
  }

  .errors-alert {
    margin: 0.75rem 1.25rem 0;
  }

  .error-details {
    margin-top: 0.2rem;
    font-size: var(--fs-xs);
    color: var(--text-muted);
  }

  .error-details summary {
    cursor: pointer;
    width: fit-content;
  }

  .error-original {
    margin-top: 0.25rem;
    max-width: 70ch;
    overflow-wrap: anywhere;
    white-space: pre-wrap;
    font-size: var(--fs-xs);
    color: var(--text-faint);
  }

  .error-list {
    list-style: none;
    margin: 0;
    padding: 0;
  }

  .error-row {
    display: grid;
    gap: 0.3rem;
    padding: 0.75rem 1.25rem;
    border-top: 1px solid var(--line-soft);
  }

  .error-row:first-child {
    border-top: 0;
  }

  .error-info {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 0.6rem;
  }

  .error-label {
    overflow-wrap: anywhere;
    font-size: var(--fs-sm);
  }

  .error-origin {
    font-size: var(--fs-xs);
  }

  .error-actions {
    margin-top: 0.15rem;
  }

  .group + .group {
    margin-top: 1.5rem;
  }

  .group-title {
    font-family: var(--font-display);
    font-size: var(--fs-md);
    margin-bottom: 0.6rem;
  }

  .group-head,
  .day-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.6rem;
    margin-bottom: 0.6rem;
  }

  .group-head .group-title {
    margin-bottom: 0;
  }

  .confirm {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.45rem;
    font-size: var(--fs-sm);
  }

  .day {
    margin-top: 1rem;
  }

  .day-head {
    padding-bottom: 0.35rem;
    border-bottom: 1px solid var(--line-soft);
  }

  .day-toggle {
    background: none;
    border: 0;
    padding: 0.2rem 0;
    color: var(--text);
    font: inherit;
    font-weight: 700;
    cursor: pointer;
  }

  @media (pointer: coarse) {
    .day-toggle {
      min-height: 2.75rem;
    }
  }

  .job-retries {
    padding: 0.7rem 1.25rem 1rem;
    border-top: 1px solid var(--line-soft);
  }

  .retries {
    list-style: none;
    margin: 0.7rem 0 0;
    padding: 0;
    display: grid;
    gap: 0.7rem;
  }

  .retry {
    padding-left: 0.8rem;
    border-left: 2px solid var(--line);
  }

  .retry-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    font-size: var(--fs-xs);
  }

  .jobs {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: 1rem;
  }

  .job {
    overflow: hidden;
  }

  .job-head {
    display: grid;
    grid-template-columns: minmax(10rem, 1fr) auto minmax(0, max-content);
    align-items: center;
    gap: 0.9rem;
    padding: 1rem 1.25rem;
  }

  .job-title {
    min-width: 0;
  }

  .job-head > .chip {
    justify-self: start;
  }

  .job-title h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
    overflow-wrap: anywhere;
  }

  .job-total {
    font-family: var(--font-ui);
    font-size: var(--fs-sm);
    font-weight: 400;
  }

  .job-meta {
    font-size: var(--fs-xs);
  }

  .job-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    justify-content: flex-end;
  }

  .job-bar {
    padding: 0 1.25rem 0.9rem;
  }

  .job-alert {
    padding: 0 1.25rem 0.9rem;
  }

  .job-alert .banner {
    margin: 0;
  }

  .job-body {
    border-top: 1px solid var(--line-soft);
    padding: 0.5rem 1.25rem 1rem;
  }

  .body-note {
    padding: 0.6rem 0;
  }

  .items {
    list-style: none;
    margin: 0;
    padding: 0;
  }

  .item {
    padding: 0.65rem 0;
    border-top: 1px solid var(--line-soft);
  }

  .item:first-child {
    border-top: 0;
  }

  .item-row {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    flex-wrap: wrap;
  }

  .item-label {
    flex: 1;
    min-width: 12rem;
    overflow-wrap: anywhere;
    font-size: var(--fs-sm);
  }

  .item-format {
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    color: var(--text-muted);
  }

  .item-progress {
    display: grid;
    gap: 0.3rem;
    margin-top: 0.4rem;
    max-width: 38rem;
  }

  .item-data {
    font-size: var(--fs-xs);
  }

  .item-error {
    margin-top: 0.35rem;
    max-width: 70ch;
  }

  .item-output {
    margin-top: 0.25rem;
    font-size: var(--fs-xs);
    overflow-wrap: anywhere;
  }

  .empty {
    padding: 2rem 1.5rem;
    display: grid;
    gap: 0.4rem;
    justify-items: start;
  }

  .empty h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  @media (max-width: 1100px) {
    .job-head {
      grid-template-columns: minmax(0, 1fr);
      align-items: start;
    }

    .job-actions {
      justify-content: flex-start;
    }
  }

  /* Escritorio: solo se desplazan los trabajos; el resumen queda fijo encima. El relleno
     lateral deja ver el marco de los paneles, que si no el scroll recortaría. */
  @media (min-width: 1181px) {
    .queue-summary {
      position: static;
      margin: 0;
    }

    .queue-body {
      margin-inline: -4px;
      padding: 4px;
    }
  }
</style>
