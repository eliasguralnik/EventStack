<script lang="ts">
  import ProtocolBadge from "./ProtocolBadge.svelte";
  import type { LivenessResponse, ReadyResponse, TransportSummary } from "./types";
  import Badge from "./ui/Badge.svelte";
  import Button from "./ui/Button.svelte";
  import Panel from "./ui/Panel.svelte";

  interface Props {
    liveness: LivenessResponse | null;
    readiness: ReadyResponse | null;
    transports: Record<string, TransportSummary>;
    onRefreshHealth: () => void;
  }

  let { liveness, readiness, transports, onRefreshHealth }: Props = $props();
  let transportEntries = $derived(Object.entries(transports));
  let checkEntries = $derived(readiness ? Object.entries(readiness.checks) : []);
</script>

<div class="space-y-5 max-w-6xl">
  <div class="flex items-center justify-between">
    <div>
      <h1 class="text-lg font-semibold text-[var(--pm-text)]">Health & Transports</h1>
      <p class="text-xs text-[var(--pm-muted)]">Live readiness checks and configured protocol listeners</p>
    </div>
    <Button variant="secondary" size="sm" onclick={onRefreshHealth}>Refresh</Button>
  </div>

  <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
    <Panel title="Liveness (/health)">
      <div class="p-4 flex items-center justify-between">
        <span class="text-lg font-mono font-bold text-emerald-500">
          {liveness ? liveness.status.toUpperCase() : "UNKNOWN"}
        </span>
        {#if liveness}
          <span class="text-xs font-mono text-[var(--pm-muted)] tabular-nums">uptime {liveness.uptime_s}s</span>
        {/if}
      </div>
    </Panel>

    <Panel title="Readiness (/ready)">
      <div class="p-4 flex items-center justify-between">
        <span
          class="text-lg font-mono font-bold {readiness?.status === 'ok'
            ? 'text-emerald-500'
            : 'text-rose-500'}"
        >
          {readiness ? readiness.status.toUpperCase() : "UNKNOWN"}
        </span>
        <span class="text-xs font-mono text-[var(--pm-muted)] tabular-nums">{checkEntries.length} check(s)</span>
      </div>
    </Panel>
  </div>

  {#if checkEntries.length > 0}
    <Panel title="@HealthCheck Probes">
      <div class="divide-y divide-[var(--pm-border)]">
        {#each checkEntries as [name, check]}
          <div class="px-4 py-2.5 flex items-center justify-between text-xs">
            <div class="flex items-center gap-2.5">
              <span class="w-2 h-2 rounded-full {check.status === 'up' ? 'bg-emerald-500' : 'bg-rose-500'}"></span>
              <span class="font-mono font-medium text-[var(--pm-text)]">{name}</span>
              {#if check.error}
                <span class="text-rose-500 font-mono">{check.error}</span>
              {/if}
            </div>
            <div class="flex items-center gap-3 font-mono">
              <span class="text-[var(--pm-muted)] tabular-nums">{check.latency_ms} ms</span>
              <Badge tone={check.status === "up" ? "success" : "danger"}>{check.status.toUpperCase()}</Badge>
            </div>
          </div>
        {/each}
      </div>
    </Panel>
  {/if}

  <Panel title={`Configured Transports (${transportEntries.length})`}>
    {#if transportEntries.length === 0}
      <div class="p-4 text-xs text-[var(--pm-muted)]">
        No transports configured in config.py yet. Run <code class="font-mono">eventstack add http</code>.
      </div>
    {:else}
      <div class="divide-y divide-[var(--pm-border)]">
        {#each transportEntries as [name, t]}
          <div class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div class="flex items-center gap-2.5">
              <ProtocolBadge protocol={t.type} size="sm" />
              <span class="font-mono font-semibold text-sm text-[var(--pm-text)]">{name}</span>
              {#if t.host && t.port}
                <span class="text-xs font-mono text-[var(--pm-muted)] tabular-nums">{t.host}:{t.port}</span>
              {/if}
            </div>
            <div class="flex items-center gap-1.5 flex-wrap">
              {#if t.cors}<Badge tone="success">CORS</Badge>{/if}
              {#if t.sse}<Badge tone="accent">SSE</Badge>{/if}
              {#if t.health}<Badge tone="info">/health</Badge>{/if}
              {#if t.timeout !== undefined}<Badge tone="neutral">timeout={t.timeout}s</Badge>{/if}
              {#if t.retries !== undefined && t.retries > 0}<Badge tone="neutral">retries={t.retries}</Badge>{/if}
              {#if t.dlq}<Badge tone="danger">dlq={t.dlq}</Badge>{/if}
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </Panel>
</div>
