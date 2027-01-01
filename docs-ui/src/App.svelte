<script lang="ts">
  import { onMount } from "svelte";
  import type { AppSchema } from "./lib/types";

  let schema = $state<AppSchema | null>(null);
  let loadError = $state<string | null>(null);
  let selectedAction = $state<string | null>(null);
  let payloadText = $state("{\n  \n}");
  let authHeader = $state("");
  let sending = $state(false);
  let responseStatus = $state<number | null>(null);
  let responseDurationMs = $state<number | null>(null);
  let responseBody = $state<string | null>(null);

  let actionNames = $derived(schema ? Object.keys(schema.actions) : []);
  let currentAction = $derived(
    schema && selectedAction ? schema.actions[selectedAction] : null
  );

  function sampleFromSchema(input: AppSchema["actions"][string]["input"]): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    const props = input?.properties ?? {};
    for (const [key, prop] of Object.entries(props)) {
      if (prop.default !== undefined) {
        out[key] = prop.default;
      } else if (prop.enum && prop.enum.length > 0) {
        out[key] = prop.enum[0];
      } else if (prop.type === "integer" || prop.type === "number") {
        out[key] = prop.minimum ?? 1;
      } else if (prop.type === "boolean") {
        out[key] = false;
      } else if (prop.type === "array") {
        out[key] = [];
      } else if (prop.type === "object") {
        out[key] = {};
      } else {
        out[key] = "";
      }
    }
    return out;
  }

  function selectAction(name: string) {
    selectedAction = name;
    responseStatus = null;
    responseDurationMs = null;
    responseBody = null;
    if (schema && schema.actions[name]) {
      payloadText = JSON.stringify(sampleFromSchema(schema.actions[name].input), null, 2);
    }
  }

  async function sendRequest() {
    if (!selectedAction) return;
    sending = true;
    responseBody = null;
    const start = performance.now();
    try {
      const parsed = payloadText.trim() ? JSON.parse(payloadText) : {};
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (authHeader.trim()) {
        headers["Authorization"] = authHeader.trim();
      }
      const res = await fetch("/rpc", {
        method: "POST",
        headers,
        body: JSON.stringify({
          id: Math.random().toString(36).slice(2, 10),
          action: selectedAction,
          data: parsed,
        }),
      });
      responseStatus = res.status;
      responseDurationMs = Math.round(performance.now() - start);
      const text = await res.text();
      try {
        responseBody = JSON.stringify(JSON.parse(text), null, 2);
      } catch {
        responseBody = text;
      }
    } catch (err) {
      responseStatus = 0;
      responseDurationMs = Math.round(performance.now() - start);
      responseBody = err instanceof Error ? err.message : String(err);
    } finally {
      sending = false;
    }
  }

  onMount(async () => {
    try {
      const res = await fetch("/schema");
      if (!res.ok) throw new Error(`Failed to load /schema (${res.status})`);
      const data: AppSchema = await res.json();
      schema = data;
      const first = Object.keys(data.actions)[0];
      if (first) selectAction(first);
    } catch (err) {
      loadError = err instanceof Error ? err.message : String(err);
    }
  });
</script>

<div class="min-h-screen flex flex-col bg-zinc-950 text-zinc-100">
  <header class="h-14 border-b border-zinc-800 px-5 flex items-center justify-between">
    <div class="flex items-center gap-3">
      <span class="font-semibold tracking-tight text-white">EventStack</span>
      <span class="text-xs px-2 py-0.5 rounded bg-zinc-800 text-zinc-400">Docs</span>
    </div>
    <input
      type="text"
      bind:value={authHeader}
      placeholder="Authorization (e.g. Bearer ...)"
      class="w-72 text-xs px-3 py-1.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-indigo-500"
    />
  </header>

  {#if loadError}
    <div class="p-8 text-red-400 text-sm">{loadError}</div>
  {:else if !schema}
    <div class="p-8 text-zinc-500 text-sm">Loading schema...</div>
  {:else}
    <div class="flex-1 flex min-h-0">
      <aside class="w-64 border-r border-zinc-800 p-4 overflow-y-auto space-y-6">
        <div>
          <div class="text-[11px] font-semibold uppercase tracking-wider text-zinc-500 mb-2">
            RPC Actions ({actionNames.length})
          </div>
          <ul class="space-y-1">
            {#each actionNames as name}
              <li>
                <button
                  type="button"
                  onclick={() => selectAction(name)}
                  class="w-full text-left px-2.5 py-1.5 rounded text-sm font-mono transition {selectedAction === name
                    ? 'bg-indigo-500/20 text-indigo-300'
                    : 'text-zinc-300 hover:bg-zinc-900'}"
                >
                  {name}
                </button>
              </li>
            {/each}
          </ul>
        </div>

        {#if schema.subscriptions.length > 0}
          <div>
            <div class="text-[11px] font-semibold uppercase tracking-wider text-zinc-500 mb-2">
              Subscriptions ({schema.subscriptions.length})
            </div>
            <ul class="space-y-1">
              {#each schema.subscriptions as sub}
                <li class="px-2.5 py-1.5 text-xs font-mono text-zinc-400">
                  {sub.topic}
                  <span class="text-zinc-600">({sub.broker_type})</span>
                </li>
              {/each}
            </ul>
          </div>
        {/if}
      </aside>

      <main class="flex-1 p-6 overflow-y-auto">
        {#if currentAction && selectedAction}
          <div class="max-w-3xl space-y-6">
            <div>
              <div class="flex items-center gap-2 flex-wrap">
                <h1 class="text-xl font-mono font-semibold text-white">{selectedAction}</h1>
                {#if currentAction.public}
                  <span class="text-[11px] px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300">PUBLIC</span>
                {/if}
                {#each currentAction.roles as role}
                  <span class="text-[11px] px-2 py-0.5 rounded bg-amber-500/15 text-amber-300">role:{role}</span>
                {/each}
                {#each currentAction.guards as guard}
                  <span class="text-[11px] px-2 py-0.5 rounded bg-zinc-800 text-zinc-300">{guard}</span>
                {/each}
              </div>
              {#if currentAction.description}
                <p class="text-sm text-zinc-400 mt-2">{currentAction.description}</p>
              {/if}
            </div>

            <div class="space-y-2">
              <div class="flex items-center justify-between">
                <span class="text-xs font-semibold uppercase tracking-wider text-zinc-500">Payload (JSON)</span>
                <button
                  type="button"
                  onclick={sendRequest}
                  disabled={sending}
                  class="px-4 py-1.5 rounded text-xs font-medium bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white cursor-pointer"
                >
                  {sending ? "Sending..." : "Send"}
                </button>
              </div>
              <textarea
                bind:value={payloadText}
                rows="8"
                spellcheck="false"
                class="w-full p-3 rounded bg-zinc-900 border border-zinc-800 font-mono text-xs text-zinc-100 focus:outline-none focus:border-indigo-500"
              ></textarea>
            </div>

            {#if responseBody !== null}
              <div class="space-y-2">
                <div class="flex items-center gap-3 text-xs">
                  <span class="font-semibold uppercase tracking-wider text-zinc-500">Response</span>
                  {#if responseStatus !== null}
                    <span
                      class="px-2 py-0.5 rounded font-mono {responseStatus >= 200 && responseStatus < 300
                        ? 'bg-emerald-500/15 text-emerald-300'
                        : 'bg-red-500/15 text-red-300'}"
                    >
                      {responseStatus}
                    </span>
                  {/if}
                  {#if responseDurationMs !== null}
                    <span class="text-zinc-500 font-mono">{responseDurationMs}ms</span>
                  {/if}
                </div>
                <pre class="p-3 rounded bg-zinc-900 border border-zinc-800 font-mono text-xs text-zinc-200 overflow-x-auto">{responseBody}</pre>
              </div>
            {/if}
          </div>
        {:else}
          <div class="text-zinc-500 text-sm">Select an action from the sidebar.</div>
        {/if}
      </main>
    </div>
  {/if}
</div>
