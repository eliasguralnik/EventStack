<script lang="ts">
  import { onDestroy } from "svelte";
  import ProtocolBadge from "./ProtocolBadge.svelte";
  import Button from "./ui/Button.svelte";
  import JsonView from "./ui/JsonView.svelte";
  import Panel from "./ui/Panel.svelte";

  interface Props {
    authHeader: string;
  }

  interface SseLogItem {
    id: string;
    event: string;
    data: string;
    time: string;
  }

  let { authHeader }: Props = $props();

  let channelsInput = $state("");
  let connected = $state(false);
  let statusMessage = $state<string | null>(null);
  let logs = $state<SseLogItem[]>([]);
  let controller: AbortController | null = null;

  let emitChannel = $state("");
  let emitEventName = $state("message");
  let emitPayload = $state('{\n  "hello": "world"\n}');
  let emitStatus = $state<string | null>(null);

  function disconnect() {
    if (controller) {
      controller.abort();
      controller = null;
    }
    connected = false;
  }

  async function connect() {
    disconnect();
    statusMessage = null;
    controller = new AbortController();

    const params = new URLSearchParams();
    for (const ch of channelsInput.split(",").map((s) => s.trim()).filter(Boolean)) {
      params.append("channel", ch);
    }
    const qs = params.toString();
    const url = qs ? `/events?${qs}` : "/events";

    const headers: Record<string, string> = {};
    if (authHeader.trim()) headers["Authorization"] = authHeader.trim();

    try {
      const res = await fetch(url, { headers, credentials: "same-origin", signal: controller.signal });
      if (!res.ok || !res.body) {
        statusMessage = `Connection rejected (${res.status})`;
        return;
      }
      connected = true;
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() ?? "";
        for (const block of blocks) {
          if (!block.trim() || block.startsWith(":")) continue;
          let eventName = "message";
          let eventId = Math.random().toString(36).slice(2, 8);
          const dataLines: string[] = [];
          for (const line of block.split("\n")) {
            if (line.startsWith("event:")) eventName = line.slice(6).trim();
            else if (line.startsWith("id:")) eventId = line.slice(3).trim();
            else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
          }
          const rawData = dataLines.join("\n");
          let formatted = rawData;
          try {
            formatted = JSON.stringify(JSON.parse(rawData), null, 2);
          } catch {
            // plain text
          }
          logs = [
            { id: eventId, event: eventName, data: formatted, time: new Date().toLocaleTimeString() },
            ...logs.slice(0, 99),
          ];
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        statusMessage = err instanceof Error ? err.message : String(err);
      }
    } finally {
      connected = false;
    }
  }

  async function sendTestEmit() {
    emitStatus = null;
    try {
      const parsed = emitPayload.trim() ? JSON.parse(emitPayload) : {};
      const res = await fetch("/studio/sse-emit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          channel: emitChannel.trim() || null,
          event: emitEventName.trim() || null,
          data: parsed,
        }),
      });
      const out = await res.json();
      emitStatus = out.ok ? `Delivered to ${out.delivered} listener(s)` : out.error;
    } catch (err) {
      emitStatus = err instanceof Error ? err.message : String(err);
    }
  }

  onDestroy(disconnect);
</script>

<div class="space-y-4 max-w-6xl">
  <!-- Postman-style SSE Connect Bar -->
  <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
    <div class="flex-1 flex items-center gap-2 px-3 py-1.5 rounded-md border border-[var(--pm-border)] bg-[var(--pm-input)]">
      <ProtocolBadge protocol="SSE" size="sm" />
      <span class="text-[var(--pm-border-strong)] select-none">|</span>
      <input
        type="text"
        bind:value={channelsInput}
        placeholder="Channels (e.g. user:7, news — empty for broadcast)"
        class="flex-1 text-xs font-mono bg-transparent text-[var(--pm-text)] placeholder:text-[var(--pm-muted)] focus:outline-none"
      />
    </div>
    {#if connected}
      <Button variant="danger" size="md" onclick={disconnect}>Disconnect</Button>
    {:else}
      <Button variant="primary" size="md" onclick={connect}>Connect</Button>
    {/if}
  </div>

  <div class="grid grid-cols-1 xl:grid-cols-12 gap-4">
    <div class="xl:col-span-7">
      <Panel title="Live Stream (/events)">
        {#snippet actions()}
          <div class="flex items-center gap-2 text-[11px]">
            <span class="w-2 h-2 rounded-full {connected ? 'bg-emerald-500 animate-pulse' : 'bg-zinc-500'}"></span>
            <span class="text-[var(--pm-muted)]">{connected ? "Connected" : "Disconnected"}</span>
            {#if statusMessage}
              <span class="text-rose-500 font-mono">{statusMessage}</span>
            {/if}
            {#if logs.length > 0}
              <Button variant="ghost" size="xs" onclick={() => (logs = [])}>Clear ({logs.length})</Button>
            {/if}
          </div>
        {/snippet}
        <div class="p-3 space-y-2 max-h-[28rem] overflow-y-auto">
          {#if logs.length === 0}
            <div class="py-10 text-center text-xs text-[var(--pm-muted)]">
              Click <strong class="text-[var(--pm-accent)]">Connect</strong> to inspect live Server-Sent Events.
            </div>
          {:else}
            {#each logs as item}
              <div class="space-y-1">
                <div class="flex items-center justify-between text-[11px] font-mono px-1">
                  <span class="text-fuchsia-500 dark:text-fuchsia-300 font-semibold">{item.event}</span>
                  <span class="text-[var(--pm-muted)] tabular-nums">{item.time}</span>
                </div>
                <JsonView content={item.data} maxHeight="max-h-48" />
              </div>
            {/each}
          {/if}
        </div>
      </Panel>
    </div>

    <div class="xl:col-span-5">
      <Panel title="Test SSE Emit">
        {#snippet actions()}
          <Button variant="primary" size="xs" onclick={sendTestEmit}>Emit SSE</Button>
        {/snippet}
        <div class="p-3 space-y-2.5">
          <div class="grid grid-cols-2 gap-2">
            <input
              type="text"
              bind:value={emitChannel}
              placeholder="channel (optional)"
              class="px-2.5 py-1.5 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] focus:outline-none focus:border-[var(--pm-accent)]"
            />
            <input
              type="text"
              bind:value={emitEventName}
              placeholder="event name"
              class="px-2.5 py-1.5 rounded text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] focus:outline-none focus:border-[var(--pm-accent)]"
            />
          </div>
          <textarea
            bind:value={emitPayload}
            rows="6"
            spellcheck="false"
            class="w-full p-2.5 rounded-md text-xs font-mono bg-[var(--pm-input)] border border-[var(--pm-border)] text-[var(--pm-text)] focus:outline-none focus:border-[var(--pm-accent)]"
          ></textarea>
          {#if emitStatus}
            <div class="text-xs font-mono text-[var(--pm-muted)]">{emitStatus}</div>
          {/if}
        </div>
      </Panel>
    </div>
  </div>
</div>
