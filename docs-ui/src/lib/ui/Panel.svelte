<script lang="ts">
  import type { Snippet } from "svelte";

  interface Props {
    title?: string;
    subtitle?: string;
    actions?: Snippet;
    children: Snippet;
  }

  let { title, subtitle, actions, children }: Props = $props();
</script>

<div class="rounded-md border border-[var(--pm-border)] bg-[var(--pm-surface)] overflow-hidden">
  {#if title || actions}
    <div class="px-3.5 py-2 border-b border-[var(--pm-border)] bg-[var(--pm-elevated)]/60 flex items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0">
        {#if title}
          <span class="text-[11px] font-semibold uppercase tracking-wider text-[var(--pm-muted)]">
            {title}
          </span>
        {/if}
        {#if subtitle}
          <span class="text-[11px] font-mono text-[var(--pm-accent)] truncate">{subtitle}</span>
        {/if}
      </div>
      {#if actions}
        <div class="flex items-center gap-2 shrink-0">
          {@render actions()}
        </div>
      {/if}
    </div>
  {/if}
  <div>
    {@render children()}
  </div>
</div>
