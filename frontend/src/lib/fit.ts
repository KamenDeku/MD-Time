/**
 * Escritorio (>1180 px): hace que un contenedor ocupe el alto que queda de la ventana,
 * desde donde empieza hasta el borde inferior o el dock de descargas, para que la página
 * no tenga scroll completo y solo se desplacen las zonas largas (clase `.scroll-y`).
 *
 * Mide la posición real del elemento (getBoundingClientRect): `--header-h` y compañía están
 * en rem y no valen para sumar en píxeles. Publica el resultado en `--fit-h`; app.css
 * (`.fit`) lo aplica solo en escritorio. En móvil y tableta no hace nada.
 *
 * Uso: `<section class="screen fit" use:fit>`.
 */
const DESKTOP = '(min-width: 1181px)';
const GAP = 12; // aire bajo el contenedor, en px

export function fit(node: HTMLElement): { destroy: () => void } {
  const query = window.matchMedia(DESKTOP);
  let frame = 0;

  function measure(): void {
    frame = 0;
    if (!query.matches) {
      node.style.removeProperty('--fit-h');
      node.removeAttribute('data-fit-off');
      return;
    }
    const root = document.documentElement;
    const dock = parseFloat(getComputedStyle(root).getPropertyValue('--dock-h')) || 0;
    const top = node.getBoundingClientRect().top + window.scrollY;
    const available = Math.max(240, Math.round(root.clientHeight - top - dock - GAP));
    // Se prueba primero con el alto ajustado: si lo mínimo de cada zona no cabe (ventana
    // muy baja), el ajuste se apaga y la pantalla vuelve a su flujo normal con scroll de
    // página, en vez de aplastar zonas o anidar scrolls (ver `[data-fit-off]` en app.css).
    const wasOff = node.hasAttribute('data-fit-off');
    const scrollY = window.scrollY;
    node.removeAttribute('data-fit-off');
    node.style.setProperty('--fit-h', `${available}px`);
    const off = Math.ceil(node.scrollHeight) > available + 1;
    if (off) node.setAttribute('data-fit-off', '');
    // La prueba intermedia acorta la página y el navegador recorta el scroll: se devuelve.
    if ((wasOff || off) && window.scrollY !== scrollY) window.scrollTo(0, scrollY);
  }

  function schedule(): void {
    if (frame === 0) frame = requestAnimationFrame(measure);
  }

  // Cambia lo que hay encima (avisos, subnav) o el dock: la página cambia de alto.
  const observer = new ResizeObserver(schedule);
  observer.observe(document.documentElement);
  const shell = node.closest('.app-shell');
  if (shell) observer.observe(shell);
  // El dock publica su alto en `--dock-h` (atributo style de <html>).
  const styles = new MutationObserver(schedule);
  styles.observe(document.documentElement, { attributes: true, attributeFilter: ['style'] });
  // El contenido crece (un aviso, más filas): puede que ya no quepa y haya que dar más alto.
  // Lo que cambia dentro de una zona con scroll no cambia lo que necesita el contenedor
  // (y con miles de filas medirlo sería caro): solo cuentan los cambios fuera de ellas.
  const content = new MutationObserver((records) => {
    const outside = records.some((record) => {
      const target = record.target instanceof Element ? record.target : record.target.parentElement;
      return target?.closest('.scroll-y') == null;
    });
    if (outside) schedule();
  });
  content.observe(node, { childList: true, subtree: true });
  query.addEventListener('change', schedule);
  measure();

  return {
    destroy() {
      if (frame !== 0) cancelAnimationFrame(frame);
      observer.disconnect();
      styles.disconnect();
      content.disconnect();
      query.removeEventListener('change', schedule);
      node.style.removeProperty('--fit-h');
    },
  };
}

/**
 * Progreso de scroll (0 a 1) de la zona que se desplaza en la pantalla activa: el contenedor
 * marcado con `data-scroll-main` si de verdad hace scroll (escritorio) y, si no, la página
 * (móvil y tableta). Sin nada que desplazar, 0. Llega a 1 al final.
 */
export function scrollMainProgress(): number {
  // Con varias zonas (columnas), manda la primera que de verdad tenga algo que desplazar.
  const mains = [...document.querySelectorAll<HTMLElement>('[data-scroll-main]')].filter((el) =>
    ['auto', 'scroll'].includes(getComputedStyle(el).overflowY),
  );
  const main = mains.find((el) => el.scrollHeight - el.clientHeight > 1) ?? mains[0] ?? null;
  let top: number;
  let max: number;
  if (main) {
    top = main.scrollTop;
    max = main.scrollHeight - main.clientHeight;
  } else {
    top = window.scrollY;
    max = document.documentElement.scrollHeight - window.innerHeight;
  }
  if (max <= 0) return 0;
  // Con alturas fraccionarias el final cae a menos de 1 px del máximo: cuenta como 100 %.
  return top >= max - 1 ? 1 : Math.min(Math.max(top / max, 0), 1);
}

/** Avisa cuando cambia el progreso posible: scroll (de cualquier contenedor), tamaño o contenido. */
export function watchScrollMain(onChange: () => void): () => void {
  let frame = 0;
  const schedule = () => {
    if (frame === 0) {
      frame = requestAnimationFrame(() => {
        frame = 0;
        onChange();
      });
    }
  };
  // `scroll` no burbujea: en captura llega el de cualquier contenedor.
  document.addEventListener('scroll', schedule, { capture: true, passive: true });
  window.addEventListener('resize', schedule, { passive: true });
  // Cambia de pantalla, se filtra o se carga más: cambia el contenido y su alto.
  const mutations = new MutationObserver(schedule);
  mutations.observe(document.body, { childList: true, subtree: true });
  schedule();
  return () => {
    if (frame !== 0) cancelAnimationFrame(frame);
    document.removeEventListener('scroll', schedule, { capture: true });
    window.removeEventListener('resize', schedule);
    mutations.disconnect();
  };
}
