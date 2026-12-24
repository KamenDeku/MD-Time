<script lang="ts" module>
  export interface MenuItem {
    id: string;
    label: string;
    icon?: import('../lib/icons').IconName;
    /** Tooltip: lo que hace la acción. */
    title?: string;
    danger?: boolean;
    onSelect: () => void;
  }
</script>

<script lang="ts">
  import Icon from './Icon.svelte';
  import { tip } from '../lib/tooltip';
  import { tick } from 'svelte';

  interface Props {
    /** Nombre accesible del botón, p. ej. «Más acciones de Canción». */
    label: string;
    items: MenuItem[];
    title?: string;
  }

  let { label, items, title }: Props = $props();

  const uid = $props.id();
  const GAP = 6;
  const MARGIN = 8;

  let open = $state(false);
  let trigger = $state<HTMLButtonElement | null>(null);
  let menu = $state<HTMLDivElement | null>(null);

  function itemButtons(): HTMLButtonElement[] {
    return menu ? [...menu.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')] : [];
  }

  /** Pone el menú junto al botón sin salirse de la ventana ni quedar bajo la consola. */
  function place(): void {
    if (!trigger || !menu) {
      return;
    }
    // Desde la esquina: así el ancho no depende de dónde cayó el botón.
    menu.style.left = '0px';
    menu.style.top = '0px';
    const anchor = trigger.getBoundingClientRect();
    const dock = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--dock-h')) || 0;
    const top = document.querySelector('.app-header')?.getBoundingClientRect().bottom ?? 0;
    const bottom = window.innerHeight - dock - MARGIN;
    const width = menu.offsetWidth;
    const height = menu.offsetHeight;

    let left = anchor.right - width;
    left = Math.max(MARGIN, Math.min(left, window.innerWidth - width - MARGIN));

    let y = anchor.bottom + GAP;
    if (y + height > bottom) {
      const above = anchor.top - GAP - height;
      if (above >= top + MARGIN) {
        y = above;
      } else {
        // Ni debajo ni encima cabe: se pone al lado del botón, sin taparlo.
        y = Math.max(top + MARGIN, Math.min(anchor.top, bottom - height));
        left = Math.max(MARGIN, anchor.left - GAP - width);
      }
    }
    menu.style.left = `${left}px`;
    menu.style.top = `${y}px`;
    menu.style.maxHeight = `${Math.max(bottom - top - MARGIN, 120)}px`;
  }

  async function show(focus: 'first' | 'last'): Promise<void> {
    open = true;
    await tick();
    if (!menu) {
      return;
    }
    menu.showPopover();
    place();
    const buttons = itemButtons();
    (focus === 'last' ? buttons.at(-1) : buttons[0])?.focus({ preventScroll: true });
  }

  function hide(returnFocus: boolean): void {
    if (!open) {
      return;
    }
    open = false;
    if (menu?.matches(':popover-open')) {
      menu.hidePopover();
    }
    if (returnFocus) {
      trigger?.focus();
    }
  }

  function onTriggerClick(): void {
    if (open) {
      hide(true);
    } else {
      void show('first');
    }
  }

  function onTriggerKey(event: KeyboardEvent): void {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!open) {
        void show(event.key === 'ArrowUp' ? 'last' : 'first');
      }
    }
  }

  function onMenuKey(event: KeyboardEvent): void {
    const buttons = itemButtons();
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
    let next: number | null = null;
    switch (event.key) {
      case 'ArrowDown':
        next = (index + 1) % buttons.length;
        break;
      case 'ArrowUp':
        next = (index - 1 + buttons.length) % buttons.length;
        break;
      case 'Home':
        next = 0;
        break;
      case 'End':
        next = buttons.length - 1;
        break;
      case 'Escape':
        event.preventDefault();
        event.stopPropagation();
        hide(true);
        return;
      case 'Tab':
        // El foco sigue su camino; el menú se cierra.
        hide(false);
        return;
      default:
        return;
    }
    event.preventDefault();
    buttons[next]?.focus({ preventScroll: true });
  }

  function choose(item: MenuItem): void {
    hide(true);
    item.onSelect();
  }

  // Clic fuera, scroll o cambio de tamaño cierran el menú.
  $effect(() => {
    if (!open) {
      return;
    }
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!menu?.contains(target) && !trigger?.contains(target)) {
        hide(false);
      }
    };
    const away = (event: Event) => {
      // El propio menú puede desplazarse; el resto de la página lo cierra.
      if (!(event.target instanceof Node && menu?.contains(event.target))) {
        hide(false);
      }
    };
    document.addEventListener('pointerdown', outside, true);
    window.addEventListener('scroll', away, true);
    window.addEventListener('resize', away);
    return () => {
      document.removeEventListener('pointerdown', outside, true);
      window.removeEventListener('scroll', away, true);
      window.removeEventListener('resize', away);
    };
  });
</script>

<span class="menu-wrap">
  <button
    bind:this={trigger}
    class="btn btn-icon"
    type="button"
    use:tip={title}
    aria-label={label}
    aria-haspopup="menu"
    aria-expanded={open}
    aria-controls={`${uid}-menu`}
    onclick={onTriggerClick}
    onkeydown={onTriggerKey}
  >
    <Icon name="more" />
  </button>

  {#if open}
    <div
      bind:this={menu}
      id={`${uid}-menu`}
      class="menu"
      role="menu"
      aria-label={label}
      tabindex="-1"
      popover="manual"
      onkeydown={onMenuKey}
    >
      {#each items as item (item.id)}
        <button
          class="menu-item"
          class:danger={item.danger}
          type="button"
          role="menuitem"
          tabindex="-1"
          use:tip={item.title}
          onclick={() => choose(item)}
        >
          {#if item.icon}
            <Icon name={item.icon} />
          {/if}
          <span>{item.label}</span>
        </button>
      {/each}
    </div>
  {/if}
</span>

<style>
  .menu-wrap {
    display: inline-flex;
  }

  /* popover="manual" va en la capa superior: ningún overflow del padre lo corta. */
  .menu {
    position: fixed;
    inset: auto;
    margin: 0;
    min-width: 13rem;
    max-width: calc(100vw - 1rem);
    overflow-y: auto;
    padding: 0.3rem;
    border: 2px solid var(--line);
    background: var(--panel-strong);
    color: var(--text);
    box-shadow: 4px 4px 0 #000;
  }

  .menu:popover-open {
    display: grid;
    gap: 0.15rem;
  }

  .menu-item {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    width: 100%;
    min-height: 2.5rem;
    padding: 0.35rem 0.7rem;
    border: 0;
    background: transparent;
    color: var(--text);
    font-weight: 600;
    font-size: var(--fs-sm);
    text-align: left;
  }

  .menu-item:hover,
  .menu-item:focus-visible {
    background: var(--accent);
    color: var(--accent-ink);
  }

  .menu-item:focus-visible {
    outline: 3px solid var(--ok);
    outline-offset: -3px;
  }

  .menu-item.danger {
    color: var(--danger);
  }

  .menu-item.danger:hover,
  .menu-item.danger:focus-visible {
    background: var(--danger);
    color: var(--accent-ink);
  }

  @media (pointer: coarse) {
    .menu-item {
      min-height: 2.75rem;
    }
  }
</style>
