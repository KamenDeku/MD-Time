<script lang="ts">
  // Letras propias de 5x7 píxeles; la fila extra de arriba queda vacía.
  const GLYPHS = [
    ['.....', '10001', '11011', '10101', '10001', '10001', '10001', '10001'],
    ['.....', '11110', '10001', '10001', '10001', '10001', '10001', '11110'],
    ['.....', '00000', '00000', '00000', '11111', '00000', '00000', '00000'],
    ['.....', '11111', '00100', '00100', '00100', '00100', '00100', '00100'],
    ['.....', '11111', '00100', '00100', '00100', '00100', '00100', '11111'],
    ['.....', '10001', '11011', '10101', '10001', '10001', '10001', '10001'],
    ['.....', '11111', '10000', '10000', '11110', '10000', '10000', '11111'],
  ];
  const path = GLYPHS.flatMap((rows, letter) =>
    rows.flatMap((row, y) =>
      [...row].map((cell, x) => (cell === '1' ? `M${letter * 6 + x} ${y}h1v1h-1z` : '')),
    ),
  ).join('');
</script>

<div class="brand" role="img" aria-label="MD-Time">
  <img class="app-icon" src="/icon-192.png" alt="" width="32" height="32" />
  <svg class="logo" viewBox="0 0 42 9" aria-hidden="true" shape-rendering="crispEdges">
    <path d={path} transform="translate(1 1)" fill="var(--accent)" />
    <path d={path} fill="#fff" />
  </svg>
</div>

<style>
  .brand {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    /* Nunca se aplasta: si no cabe el nombre, se quita entero (ver más abajo). */
    flex: none;
  }

  .app-icon {
    display: block;
    flex: none;
    width: 2rem;
    height: 2rem;
    image-rendering: pixelated;
  }

  /* 8.5rem eran 36 unidades de ancho: 42 unidades dan 9.92rem. */
  .logo {
    display: block;
    flex: none;
    width: 9.92rem;
    height: auto;
  }

  /* En pantallas angostas el logo se reduce; nunca se esconde. */
  @media (max-width: 900px) {
    .logo {
      width: clamp(3.4rem, 18vw, 9.92rem);
    }
  }

  @media (max-width: 520px) {
    .app-icon {
      width: 1.8rem;
      height: 1.8rem;
    }
  }

  /* Con la navegación al lado no cabe el nombre: queda solo el icono, entero.
     En Windows la navegación lleva además el botón de apagar y pide más sitio. */
  @media (max-width: 410px) {
    .logo {
      display: none;
    }
  }

  @media (max-width: 570px) {
    :global(.app-header-inner:has(.power-button)) .logo {
      display: none;
    }
  }

  @media (max-width: 360px) {
    .app-icon {
      width: 1.7rem;
      height: 1.7rem;
    }
  }
</style>
