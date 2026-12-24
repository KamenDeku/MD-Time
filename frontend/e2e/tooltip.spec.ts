import { readFileSync } from 'node:fs';
import ts from 'typescript';
import { expect, test } from '@playwright/test';

// Se prueba el módulo real: src/lib/tooltip.ts se transpila y se carga como módulo en una página vacía.
const source = readFileSync(new URL('../src/lib/tooltip.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
}).outputText;

test('tooltip: el último destruido retira globo, nodos y oyentes; destruir dos veces no descuenta doble', async ({
  page,
}) => {
  await page.setContent(`
    <button id="a">A</button><button id="b">B</button><button id="c">C</button>
    <script type="module">${js}
    window.__tip = tip;</script>`);

  // Registra los oyentes globales del tooltip: Escape (keydown, captura) y scroll (captura).
  await page.evaluate(() => {
    const w = window as any;
    w.__listeners = [] as { target: string; type: string; fn: string; capture: boolean }[];
    const names = ['onKey', 'hide'];
    const targetName = (t: EventTarget) => (t === document ? 'document' : t === window ? 'window' : '');
    const captureOf = (o: boolean | AddEventListenerOptions | EventListenerOptions | undefined) =>
      Boolean(typeof o === 'boolean' ? o : o?.capture);
    const add = EventTarget.prototype.addEventListener;
    const remove = EventTarget.prototype.removeEventListener;
    EventTarget.prototype.addEventListener = function (type, fn, options) {
      const target = targetName(this);
      if (target && typeof fn === 'function' && names.includes(fn.name)) {
        w.__listeners.push({ target, type, fn: fn.name, capture: captureOf(options) });
      }
      return add.call(this, type, fn, options);
    };
    EventTarget.prototype.removeEventListener = function (type, fn, options) {
      const target = targetName(this);
      const index = w.__listeners.findIndex(
        (l: any) =>
          l.target === target && l.type === type && l.fn === (fn as any)?.name && l.capture === captureOf(options),
      );
      if (index >= 0) {
        w.__listeners.splice(index, 1);
      }
      return remove.call(this, type, fn, options);
    };
    w.__actions = {
      a: w.__tip(document.getElementById('a'), 'Uno'),
      b: w.__tip(document.getElementById('b'), 'Dos'),
    };
  });

  const counts = () =>
    page.evaluate(() => ({
      listeners: (window as any).__listeners.length,
      bubbles: document.querySelectorAll('.tip-bubble').length,
      descriptions: document.querySelectorAll('[id^="tip-"]').length,
    }));

  // Dos tooltips vivos: un solo globo y un solo juego de oyentes.
  expect(await counts()).toEqual({ listeners: 4, bubbles: 1, descriptions: 2 });

  // Destruir A dos veces: B sigue vivo, así que los oyentes y el globo se quedan.
  await page.evaluate(() => {
    const w = window as any;
    w.__actions.a.destroy();
    w.__actions.a.destroy();
  });
  expect(await counts()).toEqual({ listeners: 4, bubbles: 1, descriptions: 1 });

  // Con el último (B) se retira todo: globo, nodo oculto y oyentes.
  await page.evaluate(() => (window as any).__actions.b.destroy());
  expect(await counts()).toEqual({ listeners: 0, bubbles: 0, descriptions: 0 });

  // Vuelve a aparecer un tooltip: se recrean globo y oyentes, y el ratón lo muestra.
  await page.evaluate(() => {
    const w = window as any;
    w.__actions.c = w.__tip(document.getElementById('c'), 'Tres');
  });
  expect(await counts()).toEqual({ listeners: 4, bubbles: 1, descriptions: 1 });
  await page.locator('#c').hover();
  await expect(page.getByRole('tooltip')).toHaveText('Tres');

  // Al destruir el último de nuevo, desaparece el globo.
  await page.evaluate(() => (window as any).__actions.c.destroy());
  expect(await counts()).toEqual({ listeners: 0, bubbles: 0, descriptions: 0 });
  await expect(page.getByRole('tooltip')).toHaveCount(0);
});

test('tooltip: si el botón desaparece antes del retraso, no queda un globo pegado arriba', async ({ page }) => {
  await page.setContent(`
    <header class="app-header" style="height:60px">barra</header>
    <button id="a" style="margin-top:200px">A</button>
    <script type="module">${js}
    window.__tip = tip;
    const a = document.getElementById('a');
    window.__action = tip(a, 'Texto largo de ayuda');</script>`);
  await page.hover('#a');
  await page.evaluate(() => {
    const w = window as any;
    w.__action.destroy();
    document.getElementById('a')!.remove();
  });
  await page.waitForTimeout(700);
  await expect(page.locator('.tip-bubble:not([hidden])')).toHaveCount(0);
});

test('tooltip: con el dedo no se abre y nunca queda bajo la barra superior', async ({ page }) => {
  await page.setContent(`
    <header class="app-header" style="position:fixed;top:0;left:0;right:0;height:60px">barra</header>
    <button id="a" style="position:fixed;top:2px;left:10px">A</button>
    <script type="module">${js}
    window.__tip = tip;
    tip(document.getElementById('a'), 'Ayuda');</script>`);
  await page.hover('#a');
  const bubble = page.locator('.tip-bubble:not([hidden])');
  await expect(bubble).toHaveCount(1);
  const top = await bubble.evaluate((el) => parseFloat((el as HTMLElement).style.top));
  expect(top).toBeGreaterThanOrEqual(60);
  // Pulsar en cualquier sitio lo cierra.
  await page.mouse.down();
  await expect(bubble).toHaveCount(0);
  await page.mouse.up();
});
