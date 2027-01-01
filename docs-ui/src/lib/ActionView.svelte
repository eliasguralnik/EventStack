<script lang="ts">
  import ProtocolBadge from "./ProtocolBadge.svelte";
  import SchemaForm from "./SchemaForm.svelte";
  import SchemaTable from "./SchemaTable.svelte";
  import { buildCodeSnippet, buildSamplePayload } from "./schema";
  import type { ActionSchema, CustomHeader, HistoryEntry, StudioSession } from "./types";
  import Badge from "./ui/Badge.svelte";
  import Button from "./ui/Button.svelte";
  import JsonView from "./ui/JsonView.svelte";
  import Panel from "./ui/Panel.svelte";

  interface Props {
    actionName: string;
    action: ActionSchema;
    authHeader: string;
    customHeaders: CustomHeader[];
    studioSession: StudioSession;
    history: HistoryEntry[];
    onRecordHistory: (entry: HistoryEntry) => void;
    onApplyToken: (token: string) => void;
    onOpenAuth: () => void;
  }

  let {
    actionName,
    action,
    authHeader,
    customHeaders,
    studioSession,
    history,
    onRecordHistory,
    onApplyToken,
    onOpenAuth,
  }: Props = $props();

  let subTab = $state<"form" | "json" | "schema" | "code" | "history">("form");
  let payloadText = $state("{}");
  let useStudioAuth = $state(true);
  let sending = $state(false);
  let responseStatus = $state<number | null>(null);
  let responseDurationMs = $state<number | null>(null);
  let responseBody = $state<string | null>(null);
  let extractedToken = $state<string | null>(null);
  let codeLang = $state<"curl" | "ts" | "python">("curl");
  let copied = $state(false);

  let isGuarded = $derived(!action.public && (action.guards.length > 0 || action.roles.length > 0));
  let actionHistory = $derived(history.filter((h) => h.action === actionName).slice(0, 12));
  let snippet = $derived(
    buildCodeSnippet(codeLang, actionName, payloadText, authHeader, customHeaders)
  );

  $effect(() => {
    const _name = actionName;
    payloadText = JSON.stringify(buildSamplePayload(action.input), null, 2);
    responseStatus = null;
    responseDurationMs = null;
    responseBody = null;
    extractedToken = null;
  });

  function findToken(obj: unknown): string | null {
    if (!obj || typeof obj !== "object") return null;
    const rec = obj as Record<string, unknown>;
    for (const key of ["token", "access_token", "jwt"]) {
      if (typeof rec[key] === "string" && rec[key]) return rec[key] as string;
    }
    if (rec.data && typeof rec.data === "object") {
      return findToken(rec.data);
    }
    return null;
  }

  async function sendRequest() {
    sending = true;
    responseBody = null;
    extractedToken = null;
    const start = performance.now();
    try {
      const parsed = payloadText.trim() ? JSON.parse(payloadText) : {};
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        "X-Studio-Auth": useStudioAuth ? "1" : "0",
      };
      if (useStudioAuth && authHeader.trim()) {
        headers["Authorization"] = authHeader.trim();
      }
      for (const h of customHeaders) {
        if (h.key.trim()) headers[h.key.trim()] = h.value;
      }

      const res = await fetch("/rpc", {
        method: "POST",
        credentials: "same-origin",
        headers,
        body: JSON.stringify({
          id: Math.random().toString(36).slice(2, 10),
          action: actionName,
          data: parsed,
        }),
      });
      const durationMs = Math.round(performance.now() - start);
      const text = await res.text();
      let formatted = text;
      try {
        const jsonObj = JSON.parse(text);
        formatted = JSON.stringify(jsonObj, null, 2);
        extractedToken = findToken(jsonObj);
      } catch {
        // non-JSON
      }
      responseStatus = res.status;
      responseDurationMs = durationMs;
      responseBody = formatted;

      onRecordHistory({
        id: Math.random().toString(36).slice(2, 10),
        action: actionName,
        payload: payloadText,
        status: res.status,
        durationMs,
        response: formatted,
        timestamp: new Date().toLocaleTimeString(),
      });
    } catch (err) {
      responseStatus = 0;
      responseDurationMs = Math.round(performance.now() - start);
      responseBody = err instanceof Error ? err.message : String(err);
    } finally {
      sending = false;
    }
  }

  async function copySnippet() {
    try {
      await navigator.clipboard.writeText(snippet);
      copied = true;
      setTimeout(() => (copied = false), 1400);
    } catch {
      // ignore
    }
  }
</script>

<div class="space-y-4 max-w-6xl">
  <!-- Postman Request Bar -->
  <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
    <div class="flex-1 flex items-center gap-2 px-3 py-2 rounded-md border border-[var(--pm-border)] bg-[var(--pm-input)] min-w-0">
      <div class="flex items-center gap-1.5 shrink-0">
        {#each action.protocols as proto}
          <ProtocolBadge protocol={proto} size="sm" />
        {/each}
      </div>
      <span class="text-[var(--pm-border-strong)] select-none">|</span>
      <span class="font-mono text-sm font-semibold text-[var(--pm-text)] truncate">{actionName}</span>
    </div>

    <div class="flex items-center gap-2 shrink-0">
      {#if isGuarded}
        {#if studioSession.authenticated || authHeader.trim()}
          <Button
            variant={useStudioAuth ? "secondary" : "ghost"}
            size="md"
            onclick={() => (useStudioAuth = !useStudioAuth)}
            title="Toggle Studio cookie/token auth for this request"
          >
            <span class="w-2 h-2 rounded-full {useStudioAuth ? 'bg-emerald-500' : 'bg-zinc-500'}"></span>
            <span class="font-mono">
              {useStudioAuth
                ? `Auth ON${studioSession.user?.role ? ` (${studioSession.user.role})` : ""}`
                : "Auth OFF"}
            </span>
          </Button>
        {:else}
          <Button variant="secondary" size="md" onclick={onOpenAuth}>
            + Generate Token
          </Button>
        {/if}
      {/if}
      <Button variant="primary" size="md" disabled={sending} onclick={sendRequest}>
        {sending ? "Sending..." : "Send"}
      </Button>
    </div>
  </div>

  <!-- Guard, Roles & Description Strip -->
  <div class="flex items-center gap-1.5 flex-wrap">
    {#if action.public}
      <Badge tone="success" size="sm">PUBLIC · Guards bypassed</Badge>
    {:else if isGuarded}
      <Badge tone="warning" size="sm">GUARDED</Badge>
    {:else}
      <Badge tone="neutral" size="sm">NO GUARD · Open</Badge>
    {/if}
    {#each action.guards as guard}
      <Badge tone="neutral" size="sm">guard:{guard}</Badge>
    {/each}
    {#each action.roles as role}
      <Badge tone="danger" size="sm">role:{role}</Badge>
    {/each}
    {#each action.middleware as mw}
      <Badge tone="neutral" size="sm">mw:{mw}</Badge>
    {/each}
    {#if action.transport}
      <Badge tone="info" size="sm">transport:{action.transport}</Badge>
    {/if}
  </div>

  {#if action.description}
    <p class="text-xs text-[var(--pm-muted)] leading-relaxed">{action.description}</p>
  {/if}

  <!-- Postman Horizontal Tabs -->
  <div class="border-b border-[var(--pm-border)] flex items-center gap-1 overflow-x-auto">
    {#each [
      ["form", "Body (Form)"],
      ["json", "Body (JSON)"],
      ["schema", "Schema"],
      ["code", "Code"],
      ["history", `History (${actionHistory.length})`],
    ] as [id, label]}
      <button
        type="button"
        onclick={() => (subTab = id as typeof subTab)}
        class="px-3 py-2 text-xs font-medium border-b-2 transition cursor-pointer whitespace-nowrap {subTab === id
          ? 'border-[var(--pm-accent)] text-[var(--pm-text)]'
          : 'border-transparent text-[var(--pm-muted)] hover:text-[var(--pm-text)]'}"
      >
        {label}
      </button>
    {/each}
  </div>

  <!-- Request Tab Body -->
  <div>
    {#if subTab === "form"}
      <SchemaForm schema={action.input} {payloadText} mode="form" onChange={(next) => (payloadText = next)} />
    {:else if subTab === "json"}
      <SchemaForm schema={action.input} {payloadText} mode="json" onChange={(next) => (payloadText = next)} />
    {:else if subTab === "schema"}
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <SchemaTable title="Input Parameters" schema={action.input} />
        <SchemaTable title="Output Schema" schema={action.output} />
      </div>
    {:else if subTab === "code"}
      <Panel title="Code Snippet">
        {#snippet actions()}
          <div class="flex items-center gap-1">
            {#each [["curl", "cURL"], ["ts", "TypeScript"], ["python", "Python"]] as [id, label]}
              <button
                type="button"
                onclick={() => (codeLang = id as "curl" | "ts" | "python")}
                class="px-2 py-0.5 rounded text-[11px] font-medium cursor-pointer {codeLang === id
                  ? 'bg-[var(--pm-accent-soft)] text-[var(--pm-accent)]'
                  : 'text-[var(--pm-muted)] hover:text-[var(--pm-text)]'}"
              >
                {label}
              </button>
            {/each}
            <Button variant="secondary" size="xs" onclick={copySnippet}>
              {copied ? "Copied!" : "Copy"}
            </Button>
          </div>
        {/snippet}
        <pre class="p-3.5 text-xs font-mono text-[var(--pm-text)] bg-[var(--pm-input)] overflow-x-auto leading-relaxed">{snippet}</pre>
      </Panel>
    {:else if subTab === "history"}
      <Panel title="Recent Calls">
        {#if actionHistory.length === 0}
          <div class="p-4 text-xs text-[var(--pm-muted)]">No calls yet for this action.</div>
        {:else}
          <div class="divide-y divide-[var(--pm-border)]">
            {#each actionHistory as item}
              <button
                type="button"
                onclick={() => {
                  payloadText = item.payload;
                  responseStatus = item.status;
                  responseDurationMs = item.durationMs;
                  responseBody = item.response;
                  subTab = "json";
                }}
                class="w-full px-3.5 py-2 flex items-center justify-between text-xs hover:bg-[var(--pm-elevated)] cursor-pointer transition"
              >
                <div class="flex items-center gap-2">
                  <Badge tone={item.status >= 200 && item.status < 300 ? "success" : "danger"}>
                    {item.status}
                  </Badge>
                  <span class="font-mono text-[var(--pm-muted)] tabular-nums">{item.durationMs} ms</span>
                </div>
                <span class="font-mono text-[11px] text-[var(--pm-muted)]">{item.timestamp}</span>
              </button>
            {/each}
          </div>
        {/if}
      </Panel>
    {/if}
  </div>

  <!-- Postman Response Pane -->
  <Panel title="Response">
    {#snippet actions()}
      {#if responseStatus !== null}
        <Badge tone={responseStatus >= 200 && responseStatus < 300 ? "success" : "danger"} size="sm">
          Status: {responseStatus}
        </Badge>
      {/if}
      {#if responseDurationMs !== null}
        <span class="text-[11px] font-mono text-[var(--pm-muted)] tabular-nums">
          Time: {responseDurationMs} ms
        </span>
      {/if}
      {#if extractedToken}
        <Button variant="success" size="xs" onclick={() => onApplyToken(`Bearer ${extractedToken}`)}>
          Use as Bearer Token
        </Button>
      {/if}
    {/snippet}

    <div class="p-3">
      {#if responseBody !== null}
        <JsonView content={responseBody} />
      {:else}
        <div class="py-8 text-center text-xs text-[var(--pm-muted)]">
          Click <strong class="text-[var(--pm-accent)]">Send</strong> to execute <code class="font-mono">{actionName}</code> and inspect the response.
        </div>
      {/if}
    </div>
  </Panel>
</div>
