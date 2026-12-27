import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test';

// Biblioteca y Nombres: «Sugerir con IA» con el proveedor falso de server.py.
// Copilot está «instalado»; «IA-FALLA» en el título fuerza una fila fallida determinista.

function uniqueId(): string {
  const { project, testId, retry, repeatEachIndex } = test.info();
  return `${project.name}-${testId.slice(-6)}-${retry}-${repeatEachIndex}`;
}

function origin(): string {
  return new URL(test.info().project.use.baseURL!).origin;
}

async function setAi(page: Page, enabled: boolean, provider = 'copilot'): Promise<void> {
  const response = await page.request.put('/api/ai', {
    headers: { Origin: origin() },
    data: {
      enabled,
      provider,
      model: '',
      style_examples: true,
      runner: 'auto',
      wsl_distro: '',
    },
  });
  expect(response.status()).toBe(200);
}

async function apiDownload(page: Page, ids: string[]): Promise<void> {
  const created = await page.request.post('/api/downloads', {
    data: {
      mode: 'audio',
      items: ids.map((id) => ({ url: `https://www.youtube.com/watch?v=${id}`, title: `Pista ${id}` })),
    },
  });
  expect(created.status()).toBe(202);
  const { job_id } = await created.json();
  await expect
    .poll(async () => (await (await page.request.get(`/api/jobs/${job_id}`)).json()).status, {
      timeout: 10_000,
    })
    .not.toMatch(/queued|running/);
}

/** Crea archivos en la música TEMPORAL del servidor de pruebas y los borra al final. */
async function withMusic(
  request: APIRequestContext,
  names: string[],
  run: (folder: string) => Promise<void>,
): Promise<void> {
  const { data_dir } = await (await request.get('/api/settings')).json();
  expect(data_dir).toContain('musica-e2e-');
  const folder = join(data_dir, 'mi-musica', `nombres-${uniqueId()}`);
  mkdirSync(folder);
  try {
    names.forEach((name) => writeFileSync(join(folder, name), name));
    await run(folder);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}

async function openLibrary(page: Page): Promise<void> {
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Biblioteca' }).click();
}

async function openNames(page: Page): Promise<void> {
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Archivos' }).click();
  await page.getByRole('tab', { name: 'Ordenar nombres' }).click();
  await page.getByRole('button', { name: 'Poner nombres', exact: true }).click();
}

async function expectAiDescription(input: Locator): Promise<void> {
  const describedBy = await input.getAttribute('aria-describedby');
  expect(describedBy).toBeTruthy();
  const text = await input.evaluate((element) => {
    const id = element.getAttribute('aria-describedby');
    return id ? (document.getElementById(id)?.textContent ?? '') : '';
  });
  expect(text.trim()).toBe('Sugerido por IA (GitHub Copilot CLI), revísalo');
}

test.describe('Sugerencias con IA en Biblioteca y Nombres', () => {
  test.beforeEach(async ({ page }) => {
    await setAi(page, false);
  });

  test.afterEach(async ({ page }) => {
    await setAi(page, false);
  });

  test('Biblioteca: marca el campo, avisa la fila fallida y escribir quita la marca', async ({ page }) => {
    await setAi(page, true, 'copilot');
    const u = uniqueId();
    const okId = `OK-${u}`;
    const failId = `IA-FALLA-${u}`;
    await apiDownload(page, [okId, failId]);
    // Las reglas solo proponen nombre si conocen el origen del canal: no depender de otra prueba.
    // El servidor es de toda la suite: se devuelven las reglas como estaban al terminar.
    const { rules: savedRules } = await (await page.request.get('/api/rules')).json();
    const remembered = await page.request.post('/api/rules/channels', {
      headers: { Origin: origin() },
      data: { origin: 'KR W', channel: 'Canal de prueba', channel_url: null },
    });
    expect(remembered.status()).toBe(200);
    try {
      await libraryAiFlow(page, okId, failId, u);
    } finally {
      const restored = await page.request.put('/api/rules', {
        headers: { Origin: origin() },
        data: savedRules,
      });
      expect(restored.status()).toBe(200);
    }
  });

  async function libraryAiFlow(page: Page, okId: string, failId: string, u: string): Promise<void> {
    await openLibrary(page);
    await page.getByLabel('Buscar en la biblioteca').fill(u);

    const okRow = page.locator('li.track').filter({ hasText: `Pista ${okId}` });
    const failRow = page.locator('li.track').filter({ hasText: `Pista ${failId}` });
    await expect(okRow).toBeVisible();
    await expect(failRow).toBeVisible();
    await okRow.getByRole('checkbox').check();
    await failRow.getByRole('checkbox').check();

    await page.getByRole('button', { name: 'Proponer nombres' }).click();
    const okInput = page.getByLabel(`Nombre para «Pista ${okId}»`);
    const failInput = page.getByLabel(`Nombre para «Pista ${failId}»`);
    await expect(okInput).toBeVisible();
    await expect(failInput).toBeVisible();
    const failRule = await failInput.inputValue();
    expect(failRule).not.toBe('');

    await page.getByRole('button', { name: 'Sugerir con IA', exact: true }).click();

    await expect(page.getByText('IA · GitHub Copilot CLI', { exact: true })).toBeVisible();
    await expect(okInput).toHaveClass(/\binput-ai\b/);
    await expect(okInput).toHaveValue(`Pista ${okId} - IA`);
    await expectAiDescription(okInput);

    await expect(page.getByText('La IA no dio nombre: queda el de reglas')).toBeVisible();
    await expect(failInput).not.toHaveClass(/\binput-ai\b/);
    await expect(failInput).toHaveValue(failRule);

    await okInput.fill('Mi nombre a mano');
    await expect(okInput).not.toHaveClass(/\binput-ai\b/);
    expect(await okInput.getAttribute('aria-describedby')).toBeNull();
    await expect(page.getByText('IA · GitHub Copilot CLI', { exact: true })).toHaveCount(0);

    // El aviso de la tanda terminada es de esta visita: al volver a abrir no se queda puesto.
    const banner = page.getByRole('group', { name: 'Sugerencias con IA' });
    await expect(banner).toContainText('Sugerencias con IA terminadas');
    await openLibrary(page);
    await expect(page.locator('li.track').filter({ hasText: `Pista ${okId}` })).toBeVisible();
    await expect(banner).toHaveCount(0);
  }

  test('Biblioteca: con la IA apagada no aparece «Sugerir con IA»', async ({ page }) => {
    const id = `OK-${uniqueId()}`;
    await apiDownload(page, [id]);
    await openLibrary(page);
    await expect(page.locator('li.track').filter({ hasText: `Pista ${id}` })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Sugerir con IA' })).toHaveCount(0);
  });

  test('Nombres: marca el campo, no lo marca para aplicar y Restablecer vuelve a la regla', async ({
    page,
    request,
  }) => {
    await setAi(page, true, 'copilot');
    const u = uniqueId();
    const okName = `Rola ${u} - KR Ex-aid`;
    const failName = `Falla IA-FALLA-${u}`;
    await withMusic(request, [`${okName}.mp3`, `${failName}.mp3`], async () => {
      await openNames(page);
      await page.getByLabel('Buscar propuestas').fill(u);
      // Sin marcas, la sugerencia va sobre todo lo que tiene propuesta de reglas.
      await page.getByRole('button', { name: 'Desmarcar lo filtrado' }).click();

      const okInput = page.getByLabel(`Nombre nuevo para ${okName}.mp3`, { exact: true });
      const failInput = page.getByLabel(`Nombre nuevo para ${failName}.mp3`, { exact: true });
      await expect(okInput).toBeVisible();
      await expect(failInput).toBeVisible();
      const okRule = await okInput.inputValue();
      const failRule = await failInput.inputValue();

      await page.getByRole('button', { name: 'Sugerir con IA', exact: true }).click();

      await expect(page.getByText('IA · GitHub Copilot CLI', { exact: true })).toBeVisible();
      await expect(okInput).toHaveClass(/\binput-ai\b/);
      await expect(okInput).toHaveValue(`${okName} - IA`);
      await expectAiDescription(okInput);
      await expect(
        page.getByRole('checkbox', { name: `Marcar ${okName}.mp3`, exact: true }),
      ).not.toBeChecked();

      await expect(page.getByText('La IA no dio nombre: queda el de reglas')).toBeVisible();
      await expect(failInput).not.toHaveClass(/\binput-ai\b/);
      await expect(failInput).toHaveValue(failRule);

      await page.getByRole('button', { name: `Restablecer ${okName}.mp3`, exact: true }).click();
      await expect(okInput).toHaveValue(okRule);
      await expect(okInput).not.toHaveClass(/\binput-ai\b/);
      expect(await okInput.getAttribute('aria-describedby')).toBeNull();
      await expect(page.getByText('IA · GitHub Copilot CLI', { exact: true })).toHaveCount(0);

      await page.getByRole('button', { name: `Restablecer ${failName}.mp3`, exact: true }).click();
      await expect(failInput).toHaveValue(failRule);
      await expect(page.getByText('La IA no dio nombre: queda el de reglas')).toHaveCount(0);
    });
  });

  test('Nombres: con la IA apagada no aparece «Sugerir con IA»', async ({ page, request }) => {
    const u = uniqueId();
    await withMusic(request, [`Rola ${u} - KR Ex-aid.mp3`], async () => {
      await openNames(page);
      await expect(page.getByLabel(`Nombre nuevo para Rola ${u} - KR Ex-aid.mp3`, { exact: true })).toBeVisible();
      await expect(page.getByRole('button', { name: 'Sugerir con IA' })).toHaveCount(0);
    });
  });
});
