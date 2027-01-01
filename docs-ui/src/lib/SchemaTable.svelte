<script lang="ts">
  import { extractFields } from "./schema";
  import type { JsonSchema } from "./types";
  import Panel from "./ui/Panel.svelte";

  interface Props {
    title: string;
    schema: JsonSchema | null | undefined;
  }

  let { title, schema }: Props = $props();
  let fields = $derived(extractFields(schema));
</script>

<Panel {title} subtitle={schema?.title ?? (fields.length === 0 ? schema?.type : undefined)}>
  {#if fields.length > 0}
    <div class="divide-y divide-[var(--pm-border)]">
      {#each fields as field}
        <div class="px-3.5 py-2 flex flex-col sm:flex-row sm:items-baseline gap-1 sm:gap-4 text-xs">
          <div class="sm:w-44 shrink-0 flex items-center gap-1.5">
            <span class="font-mono font-medium text-[var(--pm-text)]">{field.name}</span>
            {#if field.required}
              <span class="text-[10px] text-[var(--pm-accent)] font-bold" title="Required">*</span>
            {:else}
              <span class="text-[10px] text-[var(--pm-muted)]">opt</span>
            {/if}
          </div>
          <div class="flex-1 space-y-1">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="font-mono text-[11px] px-1.5 py-0.5 rounded bg-[var(--pm-elevated)] text-sky-600 dark:text-sky-300 border border-[var(--pm-border)]">
                {field.typeLabel}
              </span>
              {#each field.constraints as c}
                <span class="font-mono text-[10px] px-1.5 py-0.5 rounded bg-[var(--pm-elevated)] text-[var(--pm-muted)]">
                  {c}
                </span>
              {/each}
              {#if field.defaultValue !== undefined}
                <span class="font-mono text-[10px] text-[var(--pm-muted)]">
                  default={JSON.stringify(field.defaultValue)}
                </span>
              {/if}
            </div>
            {#if field.enumValues}
              <div class="flex items-center gap-1 flex-wrap">
                {#each field.enumValues as val}
                  <span class="font-mono text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300">
                    {JSON.stringify(val)}
                  </span>
                {/each}
              </div>
            {/if}
            {#if field.description}
              <p class="text-[var(--pm-muted)]">{field.description}</p>
            {/if}
          </div>
        </div>
      {/each}
    </div>
  {:else if schema?.type}
    <div class="px-3.5 py-2.5 text-xs font-mono text-[var(--pm-muted)]">
      Type: <span class="text-sky-500 dark:text-sky-300">{schema.type}</span>
    </div>
  {:else}
    <div class="px-3.5 py-2.5 text-xs text-[var(--pm-muted)]">No parameters</div>
  {/if}
</Panel>
