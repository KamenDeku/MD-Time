<script lang="ts">
  import Icon from './Icon.svelte';
  import { tip } from '../lib/tooltip';
  import { onMount } from 'svelte';
  import {
    RULE_GROUPS,
    addRule,
    errorMessage,
    getRuleSuggestions,
    ignoreSuggestion,
    type RuleGroup,
    type RuleSuggestion,
    type RulesInfo,
  } from '../lib/api';

  let {
    titles,
    blocked,
    onadd,
    onignore,
  }: {
    titles: Record<RuleGroup, string>;
    /** `reglas.json` tiene errores: no se puede escribir. */
    blocked: boolean;
    onadd: (info: RulesInfo, group: RuleGroup) => void;
    onignore: (info: RulesInfo) => void;
  } = $props();

  let list = $state.raw<RuleSuggestion[] | null>(null);
  let draft = $state<{
    of: string; // nombre sugerido que se está editando
    nombre: string;
    alias: string;
    grupo: RuleGroup;
  } | null>(null);
  let busy = $state(false);
  let error = $state<string | null>(null);
  let notice = $state('');

  onMount(() => {
    void getRuleSuggestions()
      .then((next) => (list = next.suggestions))
      .catch((cause) => (error = errorMessage(cause)));
  });

  function title(source: RuleSuggestion): string {
    if (!source.posible_origen) {
      return source.nombre;
    }
    const more = source.alias.length - 3;
    const names = source.alias.slice(0, 3).join(', ') + (more > 0 ? ` y ${more} más` : '');
    return `Posible origen: ${names}`;
  }

  function edit(source: RuleSuggestion): void {
    error = null;
    draft = {
      of: source.nombre,
      nombre: source.regla ?? (source.posible_origen ? '' : source.nombre),
      // Con otro nombre para la regla, lo encontrado tiene que quedar como alias.
      alias: (source.regla && !source.posible_origen
        ? [source.nombre, ...source.alias]
        : source.alias
      ).join(', '),
      grupo: source.grupo,
    };
  }

  async function run(source: RuleSuggestion, action: () => Promise<string>): Promise<void> {
    busy = true;
    error = null;
    notice = '';
    try {
      notice = await action();
      list = (list ?? []).filter((item) => item !== source);
      draft = null;
    } catch (cause) {
      error = errorMessage(cause);
    } finally {
      busy = false;
    }
  }

  function confirm(event: SubmitEvent, source: RuleSuggestion): void {
    event.preventDefault();
    if (!draft) {
      return;
    }
    const { grupo } = draft;
    const nombre = draft.nombre.trim();
    const alias = draft.alias
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
    void run(source, async () => {
      onadd(await addRule(grupo, nombre, alias), grupo);
      return source.regla === nombre
        ? `Alias añadidos a «${nombre}», en ${titles[grupo]}.`
        : `«${nombre}» añadida en ${titles[grupo]}.`;
    });
  }

  function ignore(source: RuleSuggestion): void {
    void run(source, async () => {
      onignore(await ignoreSuggestion(source.nombre, source.posible_origen ? source.alias : []));
      return `«${title(source)}» no se volverá a sugerir.`;
    });
  }
</script>

<section class="panel suggestions" aria-labelledby="suggestions-title">
  <h2 id="suggestions-title">Sugerencias</h2>
  <p class="muted">Palabras que se repiten en tu carpeta y que ninguna regla reconoce.</p>

  {#if error}
    <p class="error-text" role="alert">{error}</p>
  {/if}
  <p class="notice" role="status">{notice}</p>

  {#if list === null}
    {#if !error}
      <p class="muted">Revisando tu carpeta…</p>
    {/if}
  {:else if list.length === 0}
    <p class="muted">No hay sugerencias: nada sin regla se repite en 3 archivos o más.</p>
  {:else}
    <ul>
      {#each list as item (item.nombre)}
        <li aria-label={title(item)}>
          <div class="head">
            <h3>{title(item)}</h3>
            <span class="chip chip-warn" use:tip={"Archivos que cambiarían con esta regla"}>{item.archivos} archivos</span>
            <span class="muted">{titles[item.grupo]}</span>
          </div>
          {#if item.posible_origen}
            <p class="muted small">
              {item.regla
                ? `Salen con «${item.regla}»: añádelos como alias para reconocerlos solos.`
                : 'Suelen salir juntos: escribe de qué origen son.'}
              Nombres: {item.alias.join(', ')}
            </p>
          {:else if item.regla}
            <p class="muted small">Parece parte de «{item.regla}», que ya es una regla.</p>
          {:else if item.alias.length > 0}
            <p class="muted small">También escrita: {item.alias.join(', ')}</p>
          {/if}
          <ul class="files mono">
            {#each item.ejemplos as example, index (index)}
              <li>{example}</li>
            {/each}
          </ul>

          {#if draft?.of === item.nombre}
            <form class="editor" onsubmit={(event) => confirm(event, item)}>
              <div class="field">
                <label for="suggestion-name">Nombre</label>
                <input
                  id="suggestion-name"
                  class="input"
                  maxlength="80"
                  required
                  autocomplete="off"
                  bind:value={draft.nombre}
                />
              </div>
              <div class="field">
                <label for="suggestion-alias">Alias, separados por comas</label>
                <input id="suggestion-alias" class="input" autocomplete="off" bind:value={draft.alias} />
              </div>
              <div class="field">
                <label for="suggestion-group">Grupo</label>
                <select id="suggestion-group" class="select" bind:value={draft.grupo}>
                  {#each RULE_GROUPS as group (group)}
                    <option value={group}>{titles[group]}</option>
                  {/each}
                </select>
              </div>
              <div class="actions">
                <button use:tip={"Guarda la regla sugerida"} class="btn btn-primary btn-small" type="submit" disabled={busy}>
                  <Icon name={busy ? 'spinner' : 'check'} />{busy ? 'Añadiendo…' : 'Confirmar regla'}
                </button>
                <button class="btn btn-small" type="button" onclick={() => (draft = null)}>
                  <Icon name="close" />Cancelar
                </button>
              </div>
            </form>
          {:else}
            <div class="actions">
              <button use:tip={"Añade esta sugerencia a las reglas"}
                class="btn btn-small"
                type="button"
                disabled={busy || blocked}
                onclick={() => edit(item)}
              >
                <Icon name="plus" />{item.regla ? `Añadir como alias de ${item.regla}` : 'Añadir como regla'}
              </button>
              <button
                class="btn btn-small"
                type="button"
                disabled={busy || blocked}
                onclick={() => ignore(item)}
              >
                <Icon name="eye-off" />Ignorar
              </button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .suggestions {
    display: grid;
    gap: 0.6rem;
    min-width: 0;
    padding: 1rem;
  }

  h2 {
    font-family: var(--font-display);
    font-size: var(--fs-lg);
  }

  h3 {
    font-size: var(--fs-md);
    overflow-wrap: anywhere;
  }

  ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  /* Hasta 50: con desplazamiento propio para no alejar las reglas. */
  .suggestions > ul {
    max-height: 26rem;
    overflow-y: auto;
    padding-right: 0.5rem;
  }

  /* Escritorio: ya está dentro de la zona con scroll de la pantalla, sin segundo scroll. */
  @media (min-width: 1181px) {
    .suggestions > ul {
      max-height: none;
      overflow-y: visible;
    }
  }

  .suggestions > ul > li {
    display: grid;
    gap: 0.4rem;
    padding: 0.75rem 0.25rem;
    border-top: 1px solid var(--line-soft);
  }

  .head,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
  }

  .small,
  .files {
    font-size: var(--fs-xs);
    overflow-wrap: anywhere;
  }

  .files {
    color: var(--text-faint);
  }

  .editor {
    display: grid;
    gap: 0.6rem;
  }

  .editor .select {
    justify-self: start;
  }

  .notice:empty {
    display: none;
  }
</style>
