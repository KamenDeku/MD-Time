<script lang="ts">
  import { PATHS, type IconName } from '../lib/icons';

  interface Props {
    name: IconName;
    /** 24 = tamaño natural de la cuadrícula (nítido); 16 solo en línea con texto pequeño; 48 = doble, para pantallas vacías. */
    size?: 16 | 24 | 48;
  }

  let { name, size = 24 }: Props = $props();
</script>

<svg
  class="icon"
  class:icon-spin={name === 'spinner'}
  viewBox="0 0 24 24"
  width={size}
  height={size}
  style:width="{size / 16}rem"
  style:height="{size / 16}rem"
  fill="currentColor"
  shape-rendering="crispEdges"
  aria-hidden="true"
  focusable="false"
>
  <path d={PATHS[name]} />
</svg>

<style>
  .icon {
    display: inline-block;
    vertical-align: middle;
    flex: none;
  }
</style>
