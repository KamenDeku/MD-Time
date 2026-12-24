/** Selección de listas: un clic cambia una fila; Mayús+clic, el tramo desde el último clic. */
export function pickRange(
  order: ReadonlyArray<{ id: string }>,
  selected: Record<string, boolean>,
  anchor: string | null,
  id: string,
  value: boolean,
  shift: boolean,
): Record<string, boolean> {
  const from = shift && anchor !== null ? order.findIndex((item) => item.id === anchor) : -1;
  if (from < 0) {
    return { ...selected, [id]: value };
  }
  const to = order.findIndex((item) => item.id === id);
  if (to < 0) {
    return { ...selected, [id]: value };
  }
  const next = { ...selected };
  for (const item of order.slice(Math.min(from, to), Math.max(from, to) + 1)) {
    next[item.id] = value;
  }
  return next;
}
