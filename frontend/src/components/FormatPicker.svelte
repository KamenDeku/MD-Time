<script lang="ts">
  import Icon from './Icon.svelte';
  import { AUDIO_FORMATS, VIDEO_FORMATS, type ExportFormat } from '../lib/api';

  interface Props {
    formats: Record<string, boolean>;
    /** Hay pistas de solo audio: el video no se puede pedir. */
    audioOnly: boolean;
  }

  let { formats = $bindable(), audioOnly }: Props = $props();

  const LABELS: Record<ExportFormat, string> = {
    mp3: 'MP3',
    m4a: 'M4A',
    opus: 'Opus',
    ogg: 'OGG',
    flac: 'FLAC',
    wav: 'WAV',
    mp4: 'MP4',
    mkv: 'MKV',
    webm: 'WebM',
  };
  const GROUPS = [
    { name: 'Audio', list: AUDIO_FORMATS, video: false },
    { name: 'Video', list: VIDEO_FORMATS, video: true },
  ] as const;
</script>

<fieldset class="formats">
  <legend>Formatos</legend>
  {#each GROUPS as group (group.name)}
    {@const disabled = group.video && audioOnly}
    <span class="format-group-label"><Icon name={group.video ? 'video' : 'headphone'} size={16} />{group.name}</span>
    {#each group.list as format (format)}
      <label class="check format-check" class:is-disabled={disabled}>
        <input
          type="checkbox"
          checked={Boolean(formats[format]) && !disabled}
          {disabled}
          onchange={(event) => (formats = { ...formats, [format]: event.currentTarget.checked })}
        />
        <span>{LABELS[format]}</span>
      </label>
    {/each}
  {/each}
</fieldset>

{#if audioOnly}
  <p class="faint hint">Las pistas de audio no se pueden exportar a video.</p>
{/if}

<style>
  .formats {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.35rem 0.5rem;
    margin: 0;
    padding: 0;
    border: 0;
  }

  .formats legend {
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--text-muted);
    margin-bottom: 0.3rem;
  }

  .format-group-label {
    grid-column: 1 / -1;
    font-size: var(--fs-xs);
    font-weight: 700;
    color: var(--text-faint);
    margin-top: 0.25rem;
  }

  .format-check {
    font-size: var(--fs-sm);
    gap: 0.4rem;
  }

  .format-check input {
    width: 0.95rem;
    height: 0.95rem;
    margin-top: 0.1rem;
  }

  .hint {
    font-size: var(--fs-xs);
  }
</style>
