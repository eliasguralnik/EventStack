<script lang="ts">
  import type { Snippet } from "svelte";

  interface Props {
    variant?: "primary" | "secondary" | "success" | "danger" | "ghost";
    size?: "xs" | "sm" | "md";
    disabled?: boolean;
    title?: string;
    onclick?: () => void;
    children: Snippet;
  }

  let {
    variant = "secondary",
    size = "sm",
    disabled = false,
    title,
    onclick,
    children,
  }: Props = $props();

  const variantClasses: Record<NonNullable<Props["variant"]>, string> = {
    primary:
      "bg-[var(--pm-accent)] hover:bg-[var(--pm-accent-hover)] text-white border border-transparent font-semibold shadow-xs",
    secondary:
      "bg-[var(--pm-elevated)] hover:bg-[var(--pm-border)] text-[var(--pm-text)] border border-[var(--pm-border)] font-medium",
    success:
      "bg-emerald-600 hover:bg-emerald-500 text-white border border-transparent font-semibold",
    danger:
      "bg-rose-600/15 hover:bg-rose-600/25 text-rose-500 dark:text-rose-400 border border-rose-500/30 font-medium",
    ghost:
      "bg-transparent hover:bg-[var(--pm-elevated)] text-[var(--pm-muted)] hover:text-[var(--pm-text)] border border-transparent font-medium",
  };

  const sizeClasses: Record<NonNullable<Props["size"]>, string> = {
    xs: "text-[11px] px-2 py-1 rounded",
    sm: "text-xs px-3 py-1.5 rounded-md",
    md: "text-xs px-4 py-2 rounded-md",
  };
</script>

<button
  type="button"
  {disabled}
  {title}
  {onclick}
  class="inline-flex items-center justify-center gap-1.5 transition cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed {variantClasses[variant]} {sizeClasses[size]}"
>
  {@render children()}
</button>
