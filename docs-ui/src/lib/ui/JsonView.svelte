<script lang="ts">
  interface Props {
    content: string;
    maxHeight?: string;
  }

  let { content, maxHeight = "max-h-96" }: Props = $props();
  let copied = $state(false);

  function escapeHtml(text: string): string {
    return text
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function highlightJson(raw: string): string {
    const escaped = escapeHtml(raw);
    return escaped.replace(
      /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)/g,
      (match) => {
        if (/^"/.test(match)) {
          if (/:$/.test(match)) {
            return `<span class="text-sky-600 dark:text-sky-300">${match}</span>`;
          }
          return `<span class="text-emerald-700 dark:text-emerald-300">${match}</span>`;
        }
        if (/true|false/.test(match)) {
          return `<span class="text-amber-600 dark:text-amber-300">${match}</span>`;
        }
        if (/null/.test(match)) {
          return `<span class="text-rose-500 dark:text-rose-400">${match}</span>`;
        }
        return `<span class="text-orange-600 dark:text-orange-300">${match}</span>`;
      }
    );
  }

  let highlighted = $derived(highlightJson(content));

  async function copy() {
    try {
      await navigator.clipboard.writeText(content);
      copied = true;
      setTimeout(() => (copied = false), 1400);
    } catch {
      // ignore
    }
  }
</script>

<div class="relative group rounded-md border border-[var(--pm-border)] bg-[var(--pm-input)] overflow-hidden">
  <button
    type="button"
    onclick={copy}
    class="absolute top-2 right-2 text-[10px] font-mono px-2 py-0.5 rounded bg-[var(--pm-elevated)] border border-[var(--pm-border)] text-[var(--pm-muted)] hover:text-[var(--pm-text)] opacity-80 group-hover:opacity-100 cursor-pointer transition"
  >
    {copied ? "Copied" : "Copy"}
  </button>
  <pre class="p-3 pr-16 font-mono text-xs leading-relaxed overflow-auto {maxHeight} text-[var(--pm-text)]">{@html highlighted}</pre>
</div>
