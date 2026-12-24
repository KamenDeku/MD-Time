<script lang="ts">
  import type { Snippet } from 'svelte';

  interface Props {
    open: boolean;
    title: string;
    /** Panel ancho para listas. */
    wide?: boolean;
    /** Hoja inferior en pantallas estrechas (< 900 px). */
    sheet?: boolean;
    onClose: () => void;
    children: Snippet;
  }

  let { open, title, wide = false, sheet = false, onClose, children }: Props = $props();
  let dialog = $state<HTMLDialogElement | null>(null);

  // <dialog> nativo: foco atrapado, Escape y backdrop los pone el navegador.
  $effect(() => {
    const element = dialog;
    if (!element) {
      return;
    }
    if (open && !element.open) {
      element.showModal();
    } else if (!open && element.open) {
      element.close();
    }
  });

  function onBackdropClick(event: MouseEvent): void {
    if (event.target === dialog) {
      onClose();
    }
  }
</script>

<dialog
  class:wide
  class:sheet
  bind:this={dialog}
  aria-label={title}
  onclick={onBackdropClick}
  oncancel={(event) => {
    event.preventDefault();
    onClose();
  }}
>
  <div class="dialog-panel">
    <h2>{title}</h2>
    {@render children()}
  </div>
</dialog>

<style>
  dialog {
    width: min(30rem, calc(100vw - 2rem));
    padding: 0;
    border: 1px solid var(--line);
    background: var(--panel);
    color: var(--text);
    box-shadow: 0 0 0 4px var(--accent);
  }

  dialog.wide {
    width: min(44rem, calc(100vw - 2rem));
  }

  @media (max-width: 899px) {
    dialog.sheet {
      width: 100vw;
      max-width: 100vw;
      max-height: 88dvh;
      margin: auto 0 0;
      border-width: 4px 0 0;
      border-color: var(--accent);
      box-shadow: none;
    }

    dialog.sheet .dialog-panel {
      padding-bottom: calc(1.5rem + env(safe-area-inset-bottom));
    }
  }

  dialog::backdrop {
    background: rgb(8 6 10 / 68%);
  }

  .dialog-panel {
    display: grid;
    gap: 1.1rem;
    padding: 1.5rem;
  }

  h2 {
    font-family: var(--font-display);
    font-size: var(--fs-xl);
  }
</style>
