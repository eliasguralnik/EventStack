<script lang="ts">
  import { onMount } from "svelte";
  import ActionView from "./lib/ActionView.svelte";
  import HealthTransportsView from "./lib/HealthTransportsView.svelte";
  import ProtocolBadge from "./lib/ProtocolBadge.svelte";
  import SseView from "./lib/SseView.svelte";
  import SubscriptionView from "./lib/SubscriptionView.svelte";
  import type {
    ActiveTab,
    AppSchema,
    CustomHeader,
    HistoryEntry,
    LivenessResponse,
    ReadyResponse,
    StudioSession,
  } from "./lib/types";
  import Badge from "./lib/ui/Badge.svelte";
  import Button from "./lib/ui/Button.svelte";

  let schema = $state<AppSchema | null>(null);
  let loadError = $state<string | null>(null);
  let activeTab = $state<ActiveTab>({ kind: "health" });
  let searchQuery = $state("");
  let searchInputEl = $state<HTMLInputElement | null>(null);

  let darkMode = $state(true);
  let showAuthModal = $state(false);
  let authHeader = $state("");
  let customHeaders = $state<CustomHeader[]>([]);
  let history = $state<HistoryEntry[]>([]);
  let studioSession = $state<StudioSession>({ authenticated: false });
  let roleInput = $state("admin");
  let generatingToken = $state(false);
  let tokenError = $state<string | null>(null);

  let liveness = $state<LivenessResponse | null>(null);
  let readiness = $state<ReadyResponse | null>(null);

  let knownRoles = $derived.by(() => {
    if (!schema) return ["admin", "user"];
    const set = new Set<string>();
    for (const act of Object.values(schema.actions)) {
      for (const r of act.roles) set.add(r);
    }
    if (set.size === 0) {
      set.add("admin");
      set.add("user");
    }
    return Array.from(set);
  });

  let groupedActions = $derived.by(() => {
    if (!schema) return [] as Array<[string, string[]]>;
    const q = searchQuery.trim().toLowerCase();
    const groups = new Map<string, string[]>();
    for (const action of Object.keys(schema.actions)) {
      if (q && !action.toLowerCase().includes(q)) continue;
      const prefix = action.includes(".") ? action.split(".")[0] : "general";
      const list = groups.get(prefix) ?? [];
      list.push(action);
      groups.set(prefix, list);
    }
    return Array.from(groups.entries());
  });

  let filteredSubscriptions = $derived.by(() => {
    if (!schema) return [];
    const q = searchQuery.trim().toLowerCase();
    return schema.subscriptions.filter(
      (s) =>
        !q ||
        s.topic.toLowerCase().includes(q) ||
        s.broker.toLowerCase().includes(q) ||
        s.broker_type.toLowerCase().includes(q)
    );
  });

  let activeSubscription = $derived.by(() => {
    if (!schema || activeTab.kind !== "subscription") return null;
    const target = activeTab;
    return (
      schema.subscriptions.find(
        (s) => s.broker === target.broker && s.topic === target.topic
      ) ?? null
    );
  });

  function toggleTheme() {
    darkMode = !darkMode;
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem("es_studio_theme", darkMode ? "dark" : "light");
  }

  function saveAuth(nextAuth: string) {
    authHeader = nextAuth;
    localStorage.setItem("es_studio_auth", nextAuth);
  }

  function saveCustomHeaders(next: CustomHeader[]) {
    customHeaders = next;
    localStorage.setItem("es_studio_headers", JSON.stringify(next));
  }

  async function refreshStudioSession() {
    try {
      const res = await fetch("/studio/auth", { credentials: "same-origin" });
      if (res.ok) {
        studioSession = await res.json();
        if (studioSession.user?.role) {
          roleInput = studioSession.user.roles?.join(", ") || studioSession.user.role;
        }
      }
    } catch {
      // ignore outside StudioServer
    }
  }

  async function generateStudioToken(explicitRole?: string) {
    generatingToken = true;
    tokenError = null;
    const role = (explicitRole ?? roleInput).trim() || "user";
    if (explicitRole) roleInput = explicitRole;
    try {
      const res = await fetch("/studio/auth", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        tokenError = data.error ?? `Failed (${res.status})`;
        return;
      }
      studioSession = {
        authenticated: true,
        mode: data.mode,
        token: data.token,
        user: data.user,
      };
    } catch (err) {
      tokenError = err instanceof Error ? err.message : String(err);
    } finally {
      generatingToken = false;
    }
  }

  async function logoutStudioToken() {
    try {
      await fetch("/studio/auth/logout", { method: "POST", credentials: "same-origin" });
    } catch {
      // ignore
    }
    studioSession = { authenticated: false };
  }

  async function refreshHealth() {
    try {
      const [hRes, rRes] = await Promise.all([fetch("/health"), fetch("/ready")]);
      if (hRes.ok) liveness = await hRes.json();
      readiness = await rRes.json();
    } catch {
      // ignore
    }
  }

  function handleKeydown(e: KeyboardEvent) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      searchInputEl?.focus();
    }
    if (e.key === "Escape") {
      showAuthModal = false;
    }
  }

  onMount(async () => {
    const savedTheme = localStorage.getItem("es_studio_theme");
    if (savedTheme === "light") {
      darkMode = false;
      document.documentElement.classList.remove("dark");
    }
    authHeader = localStorage.getItem("es_studio_auth") ?? "";
    try {
      const rawHeaders = localStorage.getItem("es_studio_headers");
      if (rawHeaders) customHeaders = JSON.parse(rawHeaders);
    } catch {
      // ignore
    }

    try {
      const res = await fetch("/schema");
      if (!res.ok) throw new Error(`Failed to load /schema (${res.status})`);
      const data: AppSchema = await res.json();
      schema = data;
      const firstAction = Object.keys(data.actions)[0];
      if (firstAction) {
        activeTab = { kind: "action", name: firstAction };
      } else if (data.subscriptions.length > 0) {
        activeTab = {
          kind: "subscription",
          broker: data.subscriptions[0].broker,
          topic: data.subscriptions[0].topic,
        };
      }
    } catch (err) {
      loadError = err instanceof Error ? err.message : String(err);
    }

    await Promise.all([refreshHealth(), refreshStudioSession()]);
  });
</script>

<svelte:window onkeydown={handleKeydown} />

<div class="min-h-screen flex flex-col bg-[var(--pm-bg)] text-[var(--pm-text)]">
  <!-- Postman Topbar -->
  <header class="h-12 border-b border-[var(--pm-border)] px-3.5 flex items-center justify-between gap-3 bg-[var(--pm-sidebar)] sticky top-0 z-20">
    <div class="flex items-center gap-2">
      <div class="w-6 h-6 rounded bg-[var(--pm-accent)] flex items-center justify-center text-white font-bold text-xs shadow-xs">
        E
      </div>
      <span class="font-semibold tracking-tight text-sm text-[var(--pm-text)]">EventStack</span>
      <Badge tone="accent" size="xs">Studio</Badge>
    </div>

    <div class="flex-1 max-w-md">
      <input
        bind:this={searchInputEl}
        type="text"
        bind:value={searchQuery}
        placeholder="Search collections, actions, topics... (Ctrl+K)"
        class="w-full text-xs px-3 py-1.5 rounded bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] placeholder:text-[var(--pm-muted)] focus:outline-none focus:border-[var(--pm-accent)]"
      />
    </div>

    <div class="flex items-center gap-2">
      <Button variant="secondary" size="xs" onclick={() => (activeTab = { kind: "health" })}>
        <span
          class="w-2 h-2 rounded-full {readiness?.status === 'ok'
            ? 'bg-emerald-500'
            : readiness?.status === 'error'
              ? 'bg-rose-500'
              : 'bg-zinc-400'}"
        ></span>
        <span class="font-mono">
          {readiness?.status === "ok" ? "Ready" : readiness?.status === "error" ? "Degraded" : "Health"}
        </span>
      </Button>

      <Button
        variant={studioSession.authenticated || authHeader.trim() ? "secondary" : "primary"}
        size="xs"
        onclick={() => (showAuthModal = !showAuthModal)}
      >
        {#if studioSession.authenticated}
          <span class="w-2 h-2 rounded-full bg-emerald-500"></span>
          <span class="font-mono">Role: {studioSession.user?.role ?? "token"}</span>
        {:else if authHeader.trim()}
          <span class="w-2 h-2 rounded-full bg-emerald-500"></span>
          <span>Auth: Custom</span>
        {:else}
          <span>Auth & Roles</span>
        {/if}
      </Button>

      <Button variant="ghost" size="xs" onclick={toggleTheme} title="Toggle Theme">
        {darkMode ? "Light" : "Dark"}
      </Button>
    </div>
  </header>

  <!-- 1-Click Role Auth Modal Popup -->
  {#if showAuthModal}
    <div
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-[2px] p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Auth and Roles"
      tabindex="-1"
      onclick={(e) => {
        if (e.target === e.currentTarget) showAuthModal = false;
      }}
      onkeydown={(e) => {
        if (e.key === "Escape") showAuthModal = false;
      }}
    >
      <div class="w-full max-w-xl rounded-lg border border-[var(--pm-border-strong)] bg-[var(--pm-surface)] shadow-2xl overflow-hidden">
        <div class="px-4 py-3 border-b border-[var(--pm-border)] bg-[var(--pm-elevated)]/70 flex items-center justify-between">
          <div class="flex items-center gap-2">
            <span class="text-xs font-semibold uppercase tracking-wider text-[var(--pm-text)]">
              Auth & Role Token
            </span>
            <Badge tone="accent" size="xs">Cookie</Badge>
          </div>
          <Button variant="ghost" size="xs" onclick={() => (showAuthModal = false)}>✕</Button>
        </div>

        <div class="p-4 space-y-4 max-h-[80vh] overflow-y-auto">
          <div class="rounded-md border border-[var(--pm-border)] p-3 bg-[var(--pm-bg)] space-y-2.5">
            <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--pm-muted)]">
              1-Click Studio Token
            </div>
            <div class="flex items-center gap-2 flex-wrap">
              <input
                type="text"
                bind:value={roleInput}
                placeholder="Role(s), e.g. admin or admin, moderator"
                class="flex-1 min-w-44 px-3 py-1.5 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] focus:outline-none focus:border-[var(--pm-accent)]"
              />
              <Button variant="primary" size="sm" disabled={generatingToken} onclick={() => generateStudioToken()}>
                {generatingToken ? "Generating..." : "Generate Token"}
              </Button>
              {#if studioSession.authenticated}
                <Button variant="danger" size="sm" onclick={logoutStudioToken}>Clear</Button>
              {/if}
            </div>

            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="text-[11px] text-[var(--pm-muted)]">Quick roles:</span>
              {#each knownRoles as role}
                <button
                  type="button"
                  onclick={() => generateStudioToken(role)}
                  class="text-[11px] font-mono px-2 py-0.5 rounded border border-[var(--pm-border)] bg-[var(--pm-surface)] text-[var(--pm-text)] hover:border-[var(--pm-accent)] hover:text-[var(--pm-accent)] cursor-pointer transition"
                >
                  {role}
                </button>
              {/each}
            </div>

            {#if tokenError}
              <div class="text-xs font-mono text-rose-500">{tokenError}</div>
            {/if}

            {#if studioSession.authenticated && studioSession.token}
              <div class="text-[11px] font-mono text-emerald-600 dark:text-emerald-400 break-all bg-emerald-500/10 px-2.5 py-1.5 rounded border border-emerald-500/25">
                Active cookie ({studioSession.user?.roles?.join(", ") ?? studioSession.mode}): {studioSession.token.slice(0, 52)}...
              </div>
            {/if}
          </div>

          <div class="space-y-2 pt-2 border-t border-[var(--pm-border)]">
            <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--pm-muted)]">
              Manual Authorization & Custom Headers
            </div>
            <div class="flex items-center gap-2">
              <span class="text-xs font-mono text-[var(--pm-muted)] w-24 shrink-0">Authorization</span>
              <input
                type="text"
                value={authHeader}
                oninput={(e) => saveAuth(e.currentTarget.value)}
                placeholder="Optional manual Bearer token"
                class="flex-1 px-2.5 py-1.5 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] focus:outline-none focus:border-[var(--pm-accent)]"
              />
              {#if authHeader}
                <Button variant="danger" size="xs" onclick={() => saveAuth("")}>Clear</Button>
              {/if}
            </div>

            {#each customHeaders as hdr, i}
              <div class="flex items-center gap-2">
                <input
                  type="text"
                  value={hdr.key}
                  oninput={(e) => {
                    const next = [...customHeaders];
                    next[i] = { ...next[i], key: e.currentTarget.value };
                    saveCustomHeaders(next);
                  }}
                  placeholder="X-Tenant"
                  class="w-36 px-2.5 py-1 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)]"
                />
                <input
                  type="text"
                  value={hdr.value}
                  oninput={(e) => {
                    const next = [...customHeaders];
                    next[i] = { ...next[i], value: e.currentTarget.value };
                    saveCustomHeaders(next);
                  }}
                  placeholder="value"
                  class="flex-1 px-2.5 py-1 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)]"
                />
                <Button
                  variant="danger"
                  size="xs"
                  onclick={() => saveCustomHeaders(customHeaders.filter((_, idx) => idx !== i))}
                >
                  ×
                </Button>
              </div>
            {/each}

            <button
              type="button"
              onclick={() => saveCustomHeaders([...customHeaders, { key: "", value: "" }])}
              class="text-xs text-[var(--pm-accent)] hover:underline cursor-pointer"
            >
              + Add custom header
            </button>
          </div>
        </div>
      </div>
    </div>
  {/if}

  {#if loadError}
    <div class="p-8 text-rose-500 text-sm font-mono">{loadError}</div>
  {:else if !schema}
    <div class="p-8 text-[var(--pm-muted)] text-sm">Loading EventStack schema...</div>
  {:else}
    <div class="flex-1 flex min-h-0">
      <!-- Postman Collections Sidebar -->
      <aside class="w-72 shrink-0 border-r border-[var(--pm-border)] p-3 overflow-y-auto space-y-5 bg-[var(--pm-sidebar)]">
        <div class="space-y-2.5">
          <div class="px-1.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--pm-muted)]">
            RPC Collections ({Object.keys(schema.actions).length})
          </div>
          {#if groupedActions.length === 0}
            <div class="text-xs text-[var(--pm-muted)] px-2">No matching actions</div>
          {:else}
            {#each groupedActions as [group, actions]}
              <div class="space-y-0.5">
                <div class="px-1.5 py-1 text-[11px] font-mono font-semibold text-[var(--pm-muted)] flex items-center gap-1.5">
                  <span class="text-[var(--pm-accent)]">▸</span>
                  <span>{group}</span>
                </div>
                {#each actions as name}
                  <button
                    type="button"
                    onclick={() => (activeTab = { kind: "action", name })}
                    class="w-full text-left px-2 py-1.5 rounded-r border-l-2 transition flex items-center justify-between gap-1.5 cursor-pointer {activeTab.kind === 'action' && activeTab.name === name
                      ? 'border-[var(--pm-accent)] bg-[var(--pm-elevated)] text-[var(--pm-text)] font-medium'
                      : 'border-transparent text-[var(--pm-muted)] hover:bg-[var(--pm-elevated)]/60 hover:text-[var(--pm-text)]'}"
                  >
                    <span class="font-mono text-xs truncate">{name}</span>
                    <div class="flex items-center gap-1 shrink-0">
                      {#if schema.actions[name].public}
                        <Badge tone="success">PUB</Badge>
                      {:else if schema.actions[name].guards.length > 0 || schema.actions[name].roles.length > 0}
                        <Badge tone="warning">GRD</Badge>
                      {:else}
                        <Badge tone="neutral">OPEN</Badge>
                      {/if}
                      {#if schema.actions[name].protocols[0]}
                        <ProtocolBadge protocol={schema.actions[name].protocols[0]} />
                      {/if}
                    </div>
                  </button>
                {/each}
              </div>
            {/each}
          {/if}
        </div>

        {#if schema.subscriptions.length > 0}
          <div class="space-y-1.5">
            <div class="px-1.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--pm-muted)]">
              Broker Subscriptions ({schema.subscriptions.length})
            </div>
            {#each filteredSubscriptions as sub}
              <button
                type="button"
                onclick={() =>
                  (activeTab = { kind: "subscription", broker: sub.broker, topic: sub.topic })}
                class="w-full text-left px-2 py-1.5 rounded-r border-l-2 transition flex items-center justify-between gap-1.5 cursor-pointer {activeTab.kind === 'subscription' && activeTab.broker === sub.broker && activeTab.topic === sub.topic
                  ? 'border-[var(--pm-accent)] bg-[var(--pm-elevated)] text-[var(--pm-text)] font-medium'
                  : 'border-transparent text-[var(--pm-muted)] hover:bg-[var(--pm-elevated)]/60 hover:text-[var(--pm-text)]'}"
              >
                <span class="font-mono text-xs truncate">{sub.topic}</span>
                <ProtocolBadge protocol={sub.broker_type} />
              </button>
            {/each}
          </div>
        {/if}

        <div class="space-y-1 pt-3 border-t border-[var(--pm-border)]">
          <div class="px-1.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--pm-muted)] mb-1">
            Platform
          </div>
          <button
            type="button"
            onclick={() => (activeTab = { kind: "sse" })}
            class="w-full text-left px-2 py-1.5 rounded-r border-l-2 transition flex items-center justify-between text-xs cursor-pointer {activeTab.kind === 'sse'
              ? 'border-[var(--pm-accent)] bg-[var(--pm-elevated)] text-[var(--pm-text)] font-medium'
              : 'border-transparent text-[var(--pm-muted)] hover:bg-[var(--pm-elevated)]/60 hover:text-[var(--pm-text)]'}"
          >
            <span>Live Events</span>
            <ProtocolBadge protocol="SSE" />
          </button>
          <button
            type="button"
            onclick={() => (activeTab = { kind: "health" })}
            class="w-full text-left px-2 py-1.5 rounded-r border-l-2 transition flex items-center justify-between text-xs cursor-pointer {activeTab.kind === 'health'
              ? 'border-[var(--pm-accent)] bg-[var(--pm-elevated)] text-[var(--pm-text)] font-medium'
              : 'border-transparent text-[var(--pm-muted)] hover:bg-[var(--pm-elevated)]/60 hover:text-[var(--pm-text)]'}"
          >
            <span>Health & Transports</span>
            <span class="font-mono text-[10px] text-[var(--pm-muted)] tabular-nums">
              {Object.keys(schema.transports).length}
            </span>
          </button>
        </div>
      </aside>

      <!-- Main Postman Workbench -->
      <main class="flex-1 p-5 overflow-y-auto">
        {#if activeTab.kind === "action" && schema.actions[activeTab.name]}
          <ActionView
            actionName={activeTab.name}
            action={schema.actions[activeTab.name]}
            {authHeader}
            {customHeaders}
            {studioSession}
            {history}
            onRecordHistory={(entry) => (history = [entry, ...history.slice(0, 49)])}
            onApplyToken={saveAuth}
            onOpenAuth={() => (showAuthModal = true)}
          />
        {:else if activeTab.kind === "subscription" && activeSubscription}
          <SubscriptionView subscription={activeSubscription} />
        {:else if activeTab.kind === "sse"}
          <SseView {authHeader} />
        {:else}
          <HealthTransportsView
            {liveness}
            {readiness}
            transports={schema.transports}
            onRefreshHealth={refreshHealth}
          />
        {/if}
      </main>
    </div>
  {/if}
</div>
