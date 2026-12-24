// Tooltip propio y accesible. Un solo globo compartido (role="tooltip") que aparece al pasar el ratón
// y al enfocar con teclado, se cierra con Escape y no tapa el resto. Cada elemento recibe
// aria-describedby hacia una descripción oculta, así los lectores de pantalla la leen aunque el
// globo no se vea. Se usa como acción: `use:tip={'Texto'}`.

const HOVER_DELAY_MS = 450;
const GAP_PX = 8;

let seq = 0;
let bubble: HTMLDivElement | null = null;
let store: HTMLDivElement | null = null;
let owner: HTMLElement | null = null;
// Nodo cuyo globo está en espera (retraso del ratón).
let pending: HTMLElement | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
let listening = false;
// Tooltips vivos (acciones creadas y no destruidas). Con el último se retiran globo, nodo oculto y oyentes.
let live = 0;

function hide(): void {
  clearTimeout(timer);
  owner = null;
  pending = null;
  if (bubble) {
    bubble.hidden = true;
  }
}

function onKey(event: KeyboardEvent): void {
  if (event.key === 'Escape' && owner) {
    hide();
  }
}

function teardown(): void {
  hide();
  bubble?.remove();
  store?.remove();
  bubble = null;
  store = null;
  if (listening) {
    listening = false;
    document.removeEventListener('keydown', onKey, true);
    window.removeEventListener('scroll', hide, { capture: true });
    document.removeEventListener('pointerdown', hide, true);
    window.removeEventListener('resize', hide);
  }
}

function ensure(): { bubble: HTMLDivElement; store: HTMLDivElement } {
  if (!bubble || !store || !bubble.isConnected) {
    bubble = document.createElement('div');
    bubble.className = 'tip-bubble';
    bubble.setAttribute('role', 'tooltip');
    bubble.hidden = true;
    store = document.createElement('div');
    store.hidden = true;
    document.body.append(bubble, store);
  }
  if (!listening) {
    listening = true;
    // En captura: Escape cierra el globo aunque un diálogo o un menú también lo escuche.
    document.addEventListener('keydown', onKey, true);
    window.addEventListener('scroll', hide, { passive: true, capture: true });
    // Tocar o pulsar en cualquier sitio, o girar/redimensionar, cierra el globo.
    document.addEventListener('pointerdown', hide, true);
    window.addEventListener('resize', hide);
  }
  return { bubble, store };
}

function place(node: HTMLElement, box: HTMLDivElement): void {
  const rect = node.getBoundingClientRect();
  box.style.left = '0px';
  box.style.top = '0px';
  const width = box.offsetWidth;
  const height = box.offsetHeight;
  const margin = 6;
  const left = Math.min(
    Math.max(rect.left + rect.width / 2 - width / 2, margin),
    Math.max(window.innerWidth - width - margin, margin),
  );
  // Debajo del elemento; si no cabe, encima.
  const below = rect.bottom + GAP_PX;
  const top = below + height + margin > window.innerHeight ? rect.top - height - GAP_PX : below;
  box.style.left = `${Math.round(left)}px`;
  // Nunca sobre la barra superior fija: el globo se queda por debajo de ella.
  const header = document.querySelector('.app-header')?.getBoundingClientRect().bottom ?? 0;
  box.style.top = `${Math.round(Math.max(top, margin, header + margin))}px`;
}

export function tip(node: HTMLElement, text: string | undefined) {
  let content = text;
  const id = `tip-${(seq += 1)}`;
  let description: HTMLSpanElement | null = null;
  let destroyed = false;
  live += 1;

  function sync(): void {
    if (!content) {
      description?.remove();
      description = null;
      node.removeAttribute('aria-describedby');
      if (owner === node) {
        hide();
      }
      return;
    }
    const { store } = ensure();
    if (!description) {
      description = document.createElement('span');
      description.id = id;
      store.append(description);
    }
    description.textContent = content;
    node.setAttribute('aria-describedby', id);
    if (owner === node && bubble) {
      bubble.textContent = content;
      place(node, bubble);
    }
  }

  function show(): void {
    // Un nodo que ya salió de la página no tiene dónde apuntar el globo (quedaba pegado arriba).
    if (!content || !node.isConnected) {
      return;
    }
    const { bubble: box } = ensure();
    owner = node;
    box.textContent = content;
    box.hidden = false;
    place(node, box);
  }

  const onEnter = (event: PointerEvent) => {
    // Con el dedo no hay «pasar por encima»: el globo solo aparecería pegado tras tocar.
    if (event.pointerType === 'touch') {
      return;
    }
    clearTimeout(timer);
    pending = node;
    timer = setTimeout(show, HOVER_DELAY_MS);
  };
  const onFocus = () => {
    // Solo con teclado: un clic con el ratón no debe abrir el globo encima del botón.
    if (node.matches(':focus-visible')) {
      clearTimeout(timer);
      show();
    }
  };
  const onLeave = () => {
    if (owner === node || timer) {
      hide();
    }
  };

  node.addEventListener('pointerenter', onEnter);
  node.addEventListener('pointerleave', onLeave);
  node.addEventListener('pointerdown', onLeave);
  node.addEventListener('focus', onFocus);
  node.addEventListener('blur', onLeave);
  sync();

  return {
    update(next: string | undefined) {
      content = next;
      sync();
    },
    destroy() {
      if (destroyed) {
        return;
      }
      destroyed = true;
      if (owner === node || pending === node) {
        hide();
      }
      description?.remove();
      node.removeEventListener('pointerenter', onEnter);
      node.removeEventListener('pointerleave', onLeave);
      node.removeEventListener('pointerdown', onLeave);
      node.removeEventListener('focus', onFocus);
      node.removeEventListener('blur', onLeave);
      live -= 1;
      if (live === 0) {
        teardown();
      }
    },
  };
}
