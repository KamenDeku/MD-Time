<script lang="ts">
  import Icon from './Icon.svelte';
  import { fit } from '../lib/fit';
  import { tip } from '../lib/tooltip';
  import { onMount, tick } from 'svelte';
  import {
    DEFAULT_FORMAT,
    FORMAT_VARIABLES,
    RULE_GROUPS,
    errorMessage,
    getRules,
    previewFormat,
    putRules,
    type FormatPreview,
    type RuleGroup,
    type Rules,
    type RulesInfo,
    type RuleSuggestion,
  } from '../lib/api';
  import RuleSuggestions from './RuleSuggestions.svelte';

  const TITLES: Record<RuleGroup, string> = {
    riders: 'Kamen Riders',
    sentai: 'Super Sentai',
    hololive: 'Hololive',
    origenes: 'Orígenes',
  };

  type Row = { name: string; value: string };
  /** `base`: regla de fábrica que amplía esta fila; sin ella, es una regla propia. */
  /** `fresh`: recién abierta con «Añadir alias»; vacía, no se guarda. */
  type EntryRow = Row & { base?: string; fresh?: boolean };
  type Section = RuleGroup | 'canales';

  let info = $state.raw<RulesInfo | null>(null);
  let clean = $state(false);
  let dedupe = $state(true);
  let format = $state(DEFAULT_FORMAT);
  let preview = $state.raw<FormatPreview>({ error: null, examples: [] });
  let formatInput = $state<HTMLInputElement>();
  let channels = $state<Row[]>([]);
  let groups = $state<Record<RuleGroup, EntryRow[]>>({
    riders: [],
    sentai: [],
    hololive: [],
    origenes: [],
  });
  let query = $state('');
  let opened = $state<Partial<Record<Section, boolean>>>({});
  let saves = $state(0); // cada guardado vuelve a buscar sugerencias
  let error = $state<string | null>(null);
  let notice = $state<string | null>(null);
  let saving = $state(false);

  onMount(() => {
    void getRules()
      .then((next) => {
        show(next);
        opened.canales = channels.length > 0;
        for (const group of RULE_GROUPS) {
          opened[group] = groups[group].length > 0;
        }
      })
      .catch((cause) => (error = errorMessage(cause)));
  });

  // La vista previa la arma el servidor: así no hay dos versiones de las reglas del formato.
  $effect(() => {
    let stale = false;
    previewFormat(format)
      .then((next) => {
        if (!stale) {
          preview = next;
        }
      })
      .catch((cause) => {
        if (!stale) {
          preview = { error: errorMessage(cause), examples: [] };
        }
      });
    return () => (stale = true);
  });

  async function insert(variable: string): Promise<void> {
    const start = formatInput?.selectionStart ?? format.length;
    const end = formatInput?.selectionEnd ?? start;
    const text = `{${variable}}`;
    format = format.slice(0, start) + text + format.slice(end);
    await tick();
    formatInput?.focus();
    formatInput?.setSelectionRange(start + text.length, start + text.length);
  }

  function show(next: RulesInfo): void {
    info = next;
    clean = next.rules.limpiar_titulo;
    dedupe = next.rules.quitar_repetidos;
    format = next.rules.formato;
    channels = Object.entries(next.rules.canales).map(([name, value]) => ({ name, value }));
    for (const group of RULE_GROUPS) {
      groups[group] = next.rules[group].map((_, index) => entryRow(next, group, index));
    }
  }

  function entryRow(from: RulesInfo, group: RuleGroup, index: number): EntryRow {
    const entry = from.rules[group][index];
    const rule = from.entries[group].find((item) => item.propias.includes(index));
    return {
      name: entry.nombre,
      value: entry.alias.join(', '),
      base: rule?.fabrica ? rule.nombre : undefined,
    };
  }

  /** Regla aceptada desde Sugerencias: se suma sin perder lo que haya a medio editar. */
  function added(next: RulesInfo, group: RuleGroup): void {
    info = next;
    groups[group].push(entryRow(next, group, next.rules[group].length - 1));
    opened[group] = true;
  }

  const needle = $derived(query.trim().toLocaleLowerCase());

  function matches(...texts: string[]): boolean {
    return !needle || texts.some((text) => text.toLocaleLowerCase().includes(needle));
  }

  // Una fila recién agregada (vacía) se ve aunque haya una búsqueda.
  const shown = (row: Row) => (!row.name && !row.value) || matches(row.name, row.value);

  const factory = $derived(
    Object.fromEntries(
      RULE_GROUPS.map((group) => [group, info?.entries[group].filter((rule) => rule.fabrica) ?? []]),
    ) as Record<RuleGroup, RulesInfo['entries'][RuleGroup]>,
  );

  function visible(group: RuleGroup) {
    return {
      own: groups[group].filter((row) => !row.base && shown(row)),
      factory: factory[group].filter((rule) => {
        const mine = groups[group].filter((row) => row.base === rule.nombre);
        return matches(rule.nombre, ...rule.alias, ...mine.map((row) => row.value));
      }),
    };
  }

  async function addAlias(group: RuleGroup, base: string): Promise<void> {
    groups[group].push({ name: base, value: '', base, fresh: true });
    await tick();
    document.querySelector<HTMLInputElement>(`[data-alias="${CSS.escape(`${group}:${base}`)}"]`)?.focus();
  }

  function remove(group: RuleGroup, row: EntryRow): void {
    groups[group].splice(groups[group].indexOf(row), 1);
  }

  // Mientras se busca, los grupos con resultados se abren solos y no se recuerda.
  function toggled(section: Section, open: boolean): void {
    if (!needle) {
      opened[section] = open;
    }
  }

  function collect(): Rules {
    const canales: Record<string, string> = {};
    for (const row of channels) {
      const key = row.name.trim();
      const origin = row.value.trim();
      if (!key && !origin) {
        continue;
      }
      if (!key || !origin) {
        throw new Error('Cada canal necesita su nombre o URL y un origen.');
      }
      if (Object.hasOwn(canales, key)) {
        throw new Error(`El canal «${key}» está repetido.`);
      }
      canales[key] = origin;
    }
    const entries = (group: RuleGroup) =>
      groups[group].flatMap((row) => {
        const nombre = row.name.trim();
        const alias = row.value
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean);
        if (!nombre && alias.length > 0) {
          throw new Error(`${TITLES[group]}: falta el nombre de «${alias.join(', ')}».`);
        }
        return nombre && !(row.fresh && alias.length === 0) ? [{ nombre, alias }] : [];
      });
    return {
      version: info?.rules.version ?? 1,
      limpiar_titulo: clean,
      quitar_repetidos: dedupe,
      canales,
      riders: entries('riders'),
      sentai: entries('sentai'),
      hololive: entries('hololive'),
      origenes: entries('origenes'),
      formato: format,
      ignoradas: info?.rules.ignoradas ?? [],
    };
  }

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    error = null;
    notice = null;
    saving = true;
    try {
      show(await putRules(collect()));
      notice = 'Reglas guardadas.';
      saves += 1;
    } catch (cause) {
      error = errorMessage(cause);
    } finally {
      saving = false;
    }
  }
</script>

<section class="screen fit" use:fit>
  <header class="screen-head">
    <h1>Reglas de nombres</h1>
    <p>Lo tuyo se suma a las reglas de fábrica. Los alias van separados por comas.</p>
  </header>

  {#if info?.warning}
    <div class="banner banner-warn" role="alert">
      <p>{info.warning}</p>
      <p>Corrige o borra el archivo para poder guardar desde aquí.</p>
    </div>
  {/if}

  {#if info}
    <!-- El formulario va vacío y aparte: RuleSuggestions trae el suyo y no se pueden anidar.
         Los campos y «Guardar reglas» se asocian a él con el atributo `form`. -->
    <form id="rules-form" onsubmit={(event) => void save(event)}></form>
    <div class="rules-layout fill">
      <div class="rules-left">
      <div class="field search">
        <label for="rule-search">Buscar en las reglas</label>
        <input
          id="rule-search"
          class="input"
          type="search"
          autocomplete="off"
          spellcheck="false"
          placeholder="Nombre, alias o canal…"
          bind:value={query}
          onkeydown={(event) => event.key === 'Enter' && event.preventDefault()}
        />
      </div>
      <div class="rules-main scroll-y" data-scroll-main>
        <div class="rules-sugg">
          {#key saves}
            <RuleSuggestions
              titles={TITLES}
              blocked={info.warning !== null}
              onadd={added}
              onignore={(next) => (info = next)}
            />
          {/key}
        </div>
        <div class="rules-groups">
          {@render channelSection()}
          {#each RULE_GROUPS as group (group)}
            {@render groupSection(group)}
          {/each}
        </div>
      </div>
      </div>

      <div class="rules-side">
        <fieldset class="panel">
          <legend>Formato de nombres</legend>
          <input
            bind:this={formatInput}
            class="input mono format"
            form="rules-form"
            maxlength="120"
            autocomplete="off"
            spellcheck="false"
            aria-label="Formato de nombres"
            aria-invalid={preview.error !== null}
            aria-describedby="format-help"
            bind:value={format}
          />
          <p id="format-help" class="muted">
            Una variable vacía se quita junto con su separador o sus paréntesis.
          </p>
          <div class="variables">
            {#each FORMAT_VARIABLES as variable (variable)}
              <button use:tip={"Inserta esta variable en el formato"}
                class="btn btn-small mono"
                type="button"
                aria-label={`Insertar {${variable}}`}
                onclick={() => void insert(variable)}
              >
                {`{${variable}}`}
              </button>
            {/each}
            <button use:tip={"Vuelve al formato de nombre de siempre"} class="btn btn-small" type="button" onclick={() => (format = DEFAULT_FORMAT)}>
              <Icon name="undo" />Por defecto
            </button>
          </div>
          {#if preview.error}
            <p class="error-text" role="alert">{preview.error}</p>
          {:else}
            {#if preview.warning}
              <p class="muted" role="status">Aviso: {preview.warning}</p>
            {/if}
            <dl class="examples" aria-live="polite" aria-label="Vista previa del formato">
              {#each preview.examples as example (example.label)}
                <dt class="muted">{example.label}</dt>
                <dd class="mono">{example.name}</dd>
              {/each}
            </dl>
          {/if}
        </fieldset>

        <label class="check">
          <input type="checkbox" bind:checked={clean} />
          <span>Limpiar el título (quita 【MV】, [Official], «- Topic»…)</span>
        </label>
        <label class="check">
          <input type="checkbox" bind:checked={dedupe} />
          <span>Quitar del título lo que repite el origen</span>
        </label>

      </div>
      <div class="rules-foot">
      {#if error}
        <p class="error-text" role="alert">{error}</p>
      {/if}
      {#if notice}
        <p class="banner banner-ok" role="status">{notice}</p>
      {/if}
      <div class="save-bar">
        <button
          class="btn btn-primary"
          type="submit"
          form="rules-form"
          disabled={saving || info.warning !== null || preview.error !== null}
        >
          <Icon name={saving ? 'spinner' : 'save'} />{saving ? 'Guardando…' : 'Guardar reglas'}
        </button>
      </div>
      </div>
    </div>
  {:else if error}
    <div class="banner banner-danger" role="alert"><p>{error}</p></div>
  {/if}
</section>

{#snippet channelSection()}
  {@const rows = channels.filter(shown)}
  {@const open = needle ? rows.length > 0 : (opened.canales ?? false)}
  <details class="panel group" {open} ontoggle={(e) => toggled('canales', e.currentTarget.open)}>
    <summary>
      <h2>Canales recordados</h2>
      <span class="count mono">{needle ? `${rows.length} de ${channels.length}` : channels.length}</span>
    </summary>
    {#if open}
      <div class="body">
        {#each rows as row (row)}
          {@const n = channels.indexOf(row) + 1}
          <div class="pair">
            <input
              class="input"
              maxlength="2048"
              aria-label={`Canal ${n}`}
              placeholder="URL o nombre del canal"
              bind:value={row.name}
            />
            <input
              class="input"
              maxlength="80"
              aria-label={`Origen del canal ${n}`}
              placeholder="Origen"
              bind:value={row.value}
            />
            <button
              class="btn btn-small btn-danger"
              type="button"
              aria-label={`Quitar canal ${n}`}
              onclick={() => channels.splice(n - 1, 1)}
            >
              <Icon name="trash" />Quitar
            </button>
          </div>
        {/each}
        <button
          class="btn btn-small"
          type="button"
          onclick={() => channels.push({ name: '', value: '' })}
        >
          <Icon name="plus" />Agregar canal
        </button>
      </div>
    {/if}
  </details>
{/snippet}

{#snippet groupSection(group: RuleGroup)}
  {@const list = visible(group)}
  {@const own = groups[group].filter((row) => !row.base)}
  {@const total = factory[group].length + own.length}
  {@const found = list.own.length + list.factory.length}
  {@const open = needle ? found > 0 : (opened[group] ?? false)}
  <details class="panel group" {open} ontoggle={(e) => toggled(group, e.currentTarget.open)}>
    <summary>
      <h2>{TITLES[group]}</h2>
      <span class="count mono">{needle ? `${found} de ${total}` : total}</span>
    </summary>
    {#if open}
      <div class="body">
        {#each list.own as row (row)}
          {@const n = own.indexOf(row) + 1}
          <div class="pair">
            <input
              class="input"
              maxlength="80"
              aria-label={`${TITLES[group]}: nombre ${n}`}
              placeholder="Nombre"
              bind:value={row.name}
            />
            <input
              class="input"
              aria-label={`${TITLES[group]}: alias ${n}`}
              placeholder="Alias, separados por comas"
              bind:value={row.value}
            />
            <span class="actions">
              <span class="chip chip-done" use:tip={"Regla que agregaste tú"}>Tuya</span>
              <button
                class="btn btn-small btn-danger"
                type="button"
                aria-label={`${TITLES[group]}: quitar ${n}`}
                onclick={() => remove(group, row)}
              >
                <Icon name="trash" />Quitar
              </button>
            </span>
          </div>
        {/each}
        <button
          class="btn btn-small"
          type="button"
          onclick={() => groups[group].push({ name: '', value: '' })}
        >
          <Icon name="plus" />Agregar en {TITLES[group]}
        </button>

        <ul class="factory">
          {#each list.factory as rule (rule.nombre)}
            {@const mine = groups[group].filter((row) => row.base === rule.nombre)}
            <li>
              <div class="rule">
                <span class="rule-name">{rule.nombre}</span>
                <span class="chip chip-skipped" use:tip={"Regla que viene con MD-Time"}>De fábrica</span>
                <span class="muted aliases">{rule.alias.join(', ')}</span>
                {#if mine.length === 0}
                  <button
                    class="btn btn-small"
                    type="button"
                    aria-label={`Añadir alias a ${rule.nombre}`}
                    onclick={() => void addAlias(group, rule.nombre)}
                  >
                    <Icon name="plus" />Añadir alias
                  </button>
                {/if}
              </div>
              {#each mine as row (row)}
                <div class="mine">
                  <input
                    class="input"
                    data-alias={`${group}:${rule.nombre}`}
                    aria-label={`Tus alias de ${rule.nombre}`}
                    placeholder="Tus alias, separados por comas"
                    bind:value={row.value}
                  />
                  <button
                    class="btn btn-small btn-danger"
                    type="button"
                    aria-label={`Quitar tus alias de ${rule.nombre}`}
                    onclick={() => remove(group, row)}
                  >
                    <Icon name="trash" />Quitar
                  </button>
                </div>
              {/each}
            </li>
          {/each}
        </ul>
      </div>
    {/if}
  </details>
{/snippet}

<style>
  /* Móvil y tableta: una columna en el orden de siempre (sugerencias, formato y ajustes,
     reglas). `.rules-main` se disuelve para que sus dos bloques se ordenen con el resto. */
  .rules-layout {
    display: flex;
    flex-direction: column;
    gap: 1.25rem;
    align-items: stretch;
  }

  .rules-left,
  .rules-main {
    display: contents;
  }

  .rules-left > .search {
    order: 3;
  }

  .rules-sugg {
    order: 1;
  }

  .rules-side {
    order: 2;
    display: grid;
    gap: 1.25rem;
    justify-items: start;
  }

  .rules-groups {
    order: 4;
    display: grid;
    gap: 1.25rem;
  }

  /* Escritorio: formato y «Guardar» fijos a un lado; solo se desplazan las reglas. */
  @media (min-width: 1181px) {
    .screen.fit > .rules-layout {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(20rem, 26rem);
      grid-template-rows: minmax(0, 1fr) auto;
      min-height: 18rem;
      align-items: stretch;
    }

    .rules-left {
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      grid-column: 1;
      grid-row: 1 / span 2;
      min-width: 0;
      min-height: 0;
    }

    .rules-left > .search {
      order: 0;
      flex: none;
      padding-inline: 0.25rem;
    }

    .rules-main {
      flex: 1 1 0;
      display: grid;
      align-content: start;
      gap: 1.25rem;
      min-width: 0;
      min-height: 0;
      /* Aire para el contorno de foco y el recorte del scroll. */
      padding: 0.25rem 0.5rem 0.5rem 0.25rem;
    }

    .rules-side {
      order: 0;
      grid-column: 2;
      grid-row: 1;
      align-content: start;
      min-height: 0;
      overflow-y: auto;
      overscroll-behavior: contain;
      padding: 0.25rem 0.5rem 0.5rem 0.25rem;
    }

    .rules-foot {
      grid-column: 2;
      grid-row: 2;
      position: static;
      padding-left: 0.25rem;
    }
  }

  :global(#rules-form) {
    display: none;
  }

  .search,
  .group,
  .rules-foot,
  .rules-side > fieldset {
    justify-self: stretch;
  }

  .group {
    min-width: 0;
  }

  summary {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    min-height: 3rem;
    padding: 0.5rem 1rem;
    cursor: pointer;
  }

  summary::before {
    content: '';
    border-block: 0.35rem solid transparent;
    border-left: 0.5rem solid var(--genm-light);
    transition: transform 120ms ease-out;
  }

  details[open] > summary::before {
    transform: rotate(90deg);
  }

  summary h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  .count {
    margin-left: auto;
    color: var(--text-muted);
  }

  .body {
    display: grid;
    gap: 0.6rem;
    justify-items: start;
    padding: 0 1rem 1rem;
  }

  .actions {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }

  .factory {
    justify-self: stretch;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .factory li {
    display: grid;
    gap: 0.4rem;
    padding: 0.45rem 0;
    border-top: 1px solid var(--line-soft);
    /* Cientos de filas: el navegador no dibuja las que no se ven. */
    content-visibility: auto;
    contain-intrinsic-size: auto 3rem;
  }

  .rule {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.35rem 0.75rem;
  }

  .rule-name {
    font-weight: 700;
    overflow-wrap: anywhere;
  }

  .aliases {
    flex: 1 1 12rem;
    min-width: 0;
    font-size: var(--fs-sm);
    overflow-wrap: anywhere;
  }

  .mine {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 0.5rem;
    /* Que el recorte de content-visibility no coma el contorno de foco. */
    padding: 0.45rem;
  }

  .rules-foot {
    order: 5;
    position: sticky;
    bottom: var(--dock-h);
    z-index: 5;
    display: grid;
    gap: 0.6rem;
    padding: 0.75rem 0;
    background: var(--bg);
  }

  fieldset {
    justify-self: stretch;
    display: grid;
    gap: 0.6rem;
    justify-items: start;
    min-width: 0;
    margin: 0;
    padding: 1rem;
    border: 0;
  }

  legend {
    float: left;
    width: 100%;
    padding: 0;
    font-family: var(--font-display);
    font-size: var(--fs-lg);
    font-weight: 700;
  }

  .format {
    justify-self: stretch;
  }

  .variables {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }

  .examples {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: 0.25rem 0.75rem;
    margin: 0;
  }

  .examples dd {
    margin: 0;
    overflow-wrap: anywhere;
  }

  .pair {
    justify-self: stretch;
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr) auto;
    gap: 0.5rem;
  }

  @media (max-width: 620px) {
    .pair {
      grid-template-columns: minmax(0, 1fr);
    }
  }
</style>
