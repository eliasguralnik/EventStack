<script lang="ts">
  import type { Snippet } from "svelte";

  interface Props {
    tone?: "neutral" | "success" | "warning" | "danger" | "info" | "accent";
    size?: "xs" | "sm";
    children: Snippet;
  }

  let { tone = "neutral", size = "xs", children }: Props = $props();

  const tones: Record<NonNullable<Props["tone"]>, string> = {
    neutral: "bg-[var(--pm-elevated)] text-[var(--pm-muted)] border-[var(--pm-border)]",
    success: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30",
    warning: "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30",
    danger: "bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30",
    info: "bg-sky-500/15 text-sky-600 dark:text-sky-300 border-sky-500/30",
    accent: "bg-[var(--pm-accent-soft)] text-[var(--pm-accent)] border-[var(--pm-accent)]/35",
  };

  const sizes = {
    xs: "text-[10px] px-1.5 py-0.5",
    sm: "text-[11px] px-2 py-0.5",
  };
</script>

<span class="inline-flex items-center gap-1 font-mono font-semibold rounded border leading-tight {tones[tone]} {sizes[size]}">
  {@render children()}
</span>
