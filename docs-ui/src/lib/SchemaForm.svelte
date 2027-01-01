<script lang="ts">
  import { extractFields } from "./schema";
  import type { JsonSchema } from "./types";

  interface Props {
    schema: JsonSchema | null | undefined;
    payloadText: string;
    mode?: "form" | "json";
    onChange: (nextJson: string) => void;
  }

  let { schema, payloadText, mode = "form", onChange }: Props = $props();
  let fields = $derived(extractFields(schema));

  function parseObject(): Record<string, unknown> {
    try {
      const val = payloadText.trim() ? JSON.parse(payloadText) : {};
      return val && typeof val === "object" && !Array.isArray(val) ? val : {};
    } catch {
      return {};
    }
  }

  function updateField(name: string, value: unknown) {
    const obj = parseObject();
    obj[name] = value;
    onChange(JSON.stringify(obj, null, 2));
  }

  let parsed = $derived(parseObject());
</script>

{#if mode === "form" && fields.length > 0}
  <div class="rounded-md border border-[var(--pm-border)] bg-[var(--pm-surface)] overflow-hidden divide-y divide-[var(--pm-border)]">
    <div class="grid grid-cols-12 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--pm-muted)] bg-[var(--pm-elevated)]/60">
      <div class="col-span-4">Key</div>
      <div class="col-span-6">Value</div>
      <div class="col-span-2 text-right">Type</div>
    </div>
    {#each fields as field}
      <div class="grid grid-cols-12 items-center gap-2 px-3 py-2 text-xs">
        <label class="col-span-4 font-mono text-[var(--pm-text)] truncate" for={"field-" + field.name}>
          {field.name}{#if field.required}<span class="text-[var(--pm-accent)] font-bold">*</span>{/if}
        </label>
        <div class="col-span-6">
          {#if field.enumValues && field.enumValues.length > 0}
            <select
              id={"field-" + field.name}
              value={String(parsed[field.name] ?? field.enumValues[0])}
              onchange={(e) => updateField(field.name, e.currentTarget.value)}
              class="w-full px-2.5 py-1 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] focus:outline-none focus:border-[var(--pm-accent)]"
            >
              {#each field.enumValues as opt}
                <option value={String(opt)}>{String(opt)}</option>
              {/each}
            </select>
          {:else if field.baseType === "boolean"}
            <label class="inline-flex items-center gap-2 text-xs font-mono text-[var(--pm-text)] cursor-pointer">
              <input
                id={"field-" + field.name}
                type="checkbox"
                checked={Boolean(parsed[field.name])}
                onchange={(e) => updateField(field.name, e.currentTarget.checked)}
                class="accent-[var(--pm-accent)]"
              />
              <span>{Boolean(parsed[field.name]) ? "true" : "false"}</span>
            </label>
          {:else if field.baseType === "integer" || field.baseType === "number"}
            <input
              id={"field-" + field.name}
              type="number"
              step={field.baseType === "integer" ? "1" : "any"}
              value={parsed[field.name] === undefined || parsed[field.name] === null ? "" : String(parsed[field.name])}
              oninput={(e) => {
                const raw = e.currentTarget.value;
                if (raw === "") {
                  updateField(field.name, field.nullable ? null : "");
                } else {
                  updateField(field.name, field.baseType === "integer" ? parseInt(raw, 10) : parseFloat(raw));
                }
              }}
              class="w-full px-2.5 py-1 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] focus:outline-none focus:border-[var(--pm-accent)]"
            />
          {:else if field.baseType === "object" || field.baseType === "array"}
            <textarea
              id={"field-" + field.name}
              rows="2"
              spellcheck="false"
              value={JSON.stringify(parsed[field.name] ?? (field.baseType === "array" ? [] : {}), null, 2)}
              oninput={(e) => {
                try {
                  updateField(field.name, JSON.parse(e.currentTarget.value));
                } catch {
                  // wait for valid JSON
                }
              }}
              class="w-full px-2.5 py-1 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] focus:outline-none focus:border-[var(--pm-accent)]"
            ></textarea>
          {:else}
            <input
              id={"field-" + field.name}
              type={field.name.toLowerCase().includes("password") ? "password" : "text"}
              value={parsed[field.name] === undefined || parsed[field.name] === null ? "" : String(parsed[field.name])}
              placeholder={field.description ?? "value"}
              oninput={(e) => updateField(field.name, e.currentTarget.value)}
              class="w-full px-2.5 py-1 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] placeholder:text-[var(--pm-muted)] focus:outline-none focus:border-[var(--pm-accent)]"
            />
          {/if}
        </div>
        <div class="col-span-2 text-right font-mono text-[10px] text-[var(--pm-muted)] truncate">
          {field.typeLabel}
        </div>
      </div>
    {/each}
  </div>
{:else}
  <textarea
    value={payloadText}
    oninput={(e) => onChange(e.currentTarget.value)}
    rows="9"
    spellcheck="false"
    class="w-full p-3 rounded-md bg-[var(--pm-input)] border border-[var(--pm-border)] font-mono text-xs text-[var(--pm-text)] focus:outline-none focus:border-[var(--pm-accent)] leading-relaxed"
  ></textarea>
{/if}
