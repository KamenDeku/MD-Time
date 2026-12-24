import { expect, test, type Page } from '@playwright/test';

// Móvil táctil (360 px): todo lo que se pulsa mide al menos 44 px de alto y ancho.
// Firefox de escritorio no emula «pointer: coarse»: se reescribe esa condición del CSS para que valga
// siempre, así se miden exactamente las reglas táctiles de la app.
test.use({ viewport: { width: 360, height: 800 }, hasTouch: true });

const nav = (page: Page, name: string) =>
  page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name }).first();

async function small(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const sel = 'button, a[href], select, summary, [role="tab"], input:not([type="file"]), label.btn';
    for (const el of document.querySelectorAll<HTMLElement>(sel)) {
      const r = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      if (r.width < 2 || r.height < 2 || style.visibility === 'hidden' || style.display === 'none') continue;
      if (el.closest('[hidden], dialog:not([open])')) continue;
      // Casillas y radios: su etiqueta es el objetivo táctil.
      if (el instanceof HTMLInputElement && ['checkbox', 'radio'].includes(el.type)) {
        const box = (el.closest('label') ?? el).getBoundingClientRect();
        if (box.height >= 43.5) continue;
      }
      if (r.height < 43.5 || (r.width < 43.5 && !el.matches('a, summary'))) {
        out.push(`${el.tagName.toLowerCase()}.${el.className.toString().split(' ').slice(0, 2).join('.')} «${(el.getAttribute('aria-label') ?? el.textContent ?? '').trim().slice(0, 30)}» ${Math.round(r.width)}×${Math.round(r.height)}`);
      }
    }
    return out;
  });
}

test('objetivos táctiles ≥ 44 px en todas las pantallas', async ({ page, browserName }) => {
  test.skip(browserName !== 'firefox', 'se mide en Firefox con el CSS táctil forzado');
  test.setTimeout(75_000);
  await page.route('**/assets/*.css', async (route) => {
    const response = await route.fetch();
    const css = (await response.text()).replace(/\(pointer:\s*coarse\)/g, '(min-width:0px)');
    await route.fulfill({ response, body: css });
  });
  await page.goto('/');
  const found: Record<string, string[]> = {};
  const check = async (name: string) => {
    found[name] = await small(page);
    const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    if (over > 0) found[name].push(`desborda ${over}px a la derecha`);
  };
  await check('link');
  await page.getByLabel('Link del video o de la lista').fill('https://www.youtube.com/watch?v=tactil1');
  await page.getByRole('button', { name: /^Analizar/ }).click();
  await page.getByRole('heading', { name: 'Canción tactil1' }).waitFor();
  await check('link-video');
  await page.getByRole('region', { name: 'Descarga' }).getByRole('button', { name: /^Descargar/ }).click();
  await page.waitForTimeout(1500);
  await check('cola');
  await page.getByRole('button', { name: /^Más acciones de la descarga/ }).first().click();
  await check('cola-menu');
  await page.keyboard.press('Escape');
  await nav(page, 'Biblioteca').click();
  await page.waitForTimeout(500);
  await check('biblioteca');
  await page.getByRole('checkbox', { name: /^Seleccionar Canción/ }).first().check();
  await check('biblioteca-barra');
  await page.getByRole('button', { name: 'Exportar', exact: true }).click();
  await check('biblioteca-hoja');
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'Más acciones de la selección' }).click();
  await check('biblioteca-mas');
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: /^Editar/ }).first().click();
  await page.getByRole('heading', { name: 'Editor', level: 1 }).waitFor();
  await page.waitForTimeout(800);
  await check('editor');
  await nav(page, 'Archivos').click();
  for (const view of [/Volumen/, /FLAC/, /nombres/i, /Reglas/]) {
    await page.getByRole('tab', { name: view }).click();
    await page.waitForTimeout(500);
    await check(`archivos-${view.source}`);
  }
  await nav(page, 'Ajustes').click();
  await page.waitForTimeout(500);
  await check('ajustes');
  const bad = Object.entries(found).filter(([, list]) => list.length > 0);
  expect(bad, JSON.stringify(bad, null, 1)).toEqual([]);
});
