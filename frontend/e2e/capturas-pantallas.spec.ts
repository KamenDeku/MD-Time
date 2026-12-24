import { test, type Page } from '@playwright/test';

// Capturas de todas las pantallas. Solo con CAPTURAS_DIR=<carpeta> y CAPTURAS_PREFIJO=antes|despues.
const DIR = process.env.CAPTURAS_DIR;
const PRE = process.env.CAPTURAS_PREFIJO ?? 'despues';

const nav = (page: Page, name: string) =>
  page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name }).first();

async function shot(page: Page, name: string, width: number) {
  await page.waitForTimeout(350);
  await page.screenshot({ path: `${DIR}/${PRE}-${name}-${width}.png`, fullPage: true });
}

for (const width of [360, 768, 1440]) {
  test(`capturas ${width}`, async ({ page }) => {
    test.skip(!DIR, 'solo con CAPTURAS_DIR');
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height: 900 });
    await page.route((url) => url.hostname !== '127.0.0.1', (route) => route.abort());
    await page.goto('/');
    await shot(page, 'link-vacio', width);

    const id = `cap${width}`;
    await page.getByLabel('Link del video o de la lista').fill(`https://www.youtube.com/watch?v=${id}`);
    await page.getByRole('button', { name: /^Analizar/ }).click();
    await page.getByRole('heading', { name: `Canción ${id}` }).waitFor();
    await shot(page, 'link-video', width);
    await page.getByRole('region', { name: 'Descarga' }).getByRole('button', { name: /^Descargar/ }).click();
    await page.waitForTimeout(1500);
    await shot(page, 'cola', width);

    await nav(page, 'Link').click();
    await page.getByLabel('Link del video o de la lista').fill('https://www.youtube.com/watch?v=x&list=abc');
    await page.getByRole('button', { name: /^Analizar/ }).click();
    await page.waitForTimeout(1200);
    await shot(page, 'link-lista', width);

    await nav(page, 'Biblioteca').click();
    await page.waitForTimeout(500);
    await shot(page, 'biblioteca', width);
    const more = page.getByRole('button', { name: /^Más acciones de / }).first();
    if (await more.count()) {
      await more.click();
      await shot(page, 'biblioteca-menu', width);
      await page.keyboard.press('Escape');
    }
    const edit = page.getByRole('button', { name: /^Editar/ }).first();
    if (await edit.count()) {
      await edit.click();
      await page.getByRole('heading', { name: 'Editor', level: 1 }).waitFor();
      await page.waitForTimeout(1200);
      await shot(page, 'editor', width);
    }

    await nav(page, 'Archivos').click();
    for (const view of ['Volumen', 'FLAC', 'nombres', 'Reglas']) {
      await page.getByRole('tab', { name: new RegExp(view, 'i') }).click();
      await page.waitForTimeout(700);
      await shot(page, `archivos-${view.toLowerCase()}`, width);
    }

    await nav(page, 'Ajustes').click();
    await page.waitForTimeout(700);
    await shot(page, 'ajustes', width);

    await page.route('**/api/desktop', (route) =>
      route.fulfill({ json: { desktop: true, version: '1.0.3', update_available: false } }),
    );
    await page.goto('/');
    await nav(page, 'Ajustes').click();
    await page.waitForTimeout(700);
    await shot(page, 'ajustes-escritorio', width);
  });
}

// Patrones nuevos: barra de acciones y hoja (Biblioteca), menú ⋯ (Cola), carrusel (Link).
for (const width of [360, 768, 1440]) {
  test(`capturas patrones ${width}`, async ({ page }) => {
    test.skip(!DIR, 'solo con CAPTURAS_DIR');
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height: 900 });
    await page.route((url) => url.hostname !== '127.0.0.1', (route) => route.abort());
    await page.goto('/');
    const id = `pat${width}`;
    await page.getByLabel('Link del video o de la lista').fill(`https://www.youtube.com/watch?v=${id}`);
    await page.getByRole('button', { name: /^Analizar/ }).click();
    await page.getByRole('heading', { name: `Canción ${id}` }).waitFor();
    for (let n = 1; n <= 8; n++) {
      await page.getByPlaceholder('Nombre', { exact: true }).fill(`Acceso rápido número ${n}`);
      await page.getByRole('button', { name: 'Guardar link' }).click();
      await page.waitForTimeout(250);
    }
    await shot(page, 'patron-carrusel', width);
    await page.getByRole('region', { name: 'Descarga' }).getByRole('button', { name: /^Descargar/ }).click();
    await page.waitForTimeout(1500);
    await shot(page, 'patron-cola', width);
    const menu = page.getByRole('button', { name: /^Más acciones de la descarga/ }).first();
    if (await menu.count()) {
      await menu.click();
      await shot(page, 'patron-cola-menu', width);
      await page.keyboard.press('Escape');
    }
    await nav(page, 'Biblioteca').click();
    await page.waitForTimeout(500);
    await page.getByRole('checkbox', { name: /^Seleccionar Canción/ }).first().check();
    await shot(page, 'patron-biblioteca-barra', width);
    const exportar = page.getByRole('button', { name: 'Exportar', exact: true });
    const more = page.getByRole('button', { name: 'Más acciones de la selección' });
    if (await more.count()) {
      await more.click();
      await shot(page, 'patron-biblioteca-mas', width);
      await page.keyboard.press('Escape');
      await exportar.click();
      await page.waitForTimeout(400);
      await shot(page, 'patron-biblioteca-hoja', width);
    } else {
      await shot(page, 'patron-biblioteca-panel', width);
    }
  });
}
