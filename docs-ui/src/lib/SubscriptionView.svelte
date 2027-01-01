<script lang="ts">
  import ProtocolBadge from "./ProtocolBadge.svelte";
  import SchemaForm from "./SchemaForm.svelte";
  import SchemaTable from "./SchemaTable.svelte";
  import { buildSamplePayload } from "./schema";
  import type { SubscriptionSchema } from "./types";
  import Badge from "./ui/Badge.svelte";
  import Button from "./ui/Button.svelte";
  import JsonView from "./ui/JsonView.svelte";
  import Panel from "./ui/Panel.svelte";

  interface Props {
    subscription: SubscriptionSchema;
  }

  let { subscription }: Props = $props();

  let subTab = $state<"form" | "json" | "schema">("form");
  let payloadText = $state("{}");
  let emitting = $state(false);
  let emitOk = $state<boolean | null>(null);
  let emitDurationMs = $state<number | null>(null);
  let emitOutput = $state<string | null>(null);

  $effect(() => {
    const _key = `${subscription.broker}:${subscription.topic}`;
    payloadText = JSON.stringify(buildSamplePayload(subscription.input), null, 2);
    emitOk = null;
    emitDurationMs = null;
    emitOutput = null;
  });

  async function emitEvent() {
    emitting = true;
    emitOutput = null;
    const start = performance.now();
    try {
      const parsed = payloadText.trim() ? JSON.parse(payloadText) : {};
      const res = await fetch("/studio/emit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic: subscription.topic,
          broker: subscription.broker,
          data: parsed,
        }),
      });
      emitDurationMs = Math.round(performance.now() - start);
      const data = await res.json();
      emitOk = Boolean(data.ok);
      emitOutput = JSON.stringify(data, null, 2);
    } catch (err) {
      emitOk = false;
      emitDurationMs = Math.round(performance.now() - start);
      emitOutput = err instanceof Error ? err.message : String(err);
    } finally {
      emitting = false;
    }
  }
</script>

<div class="space-y-4 max-w-6xl">
  <!-- Postman-style Broker Bar -->
  <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
    <div class="flex-1 flex items-center gap-2 px-3 py-2 rounded-md border border-[var(--pm-border)] bg-[var(--pm-input)] min-w-0">
      <ProtocolBadge protocol={subscription.broker_type} size="sm" />
      <span class="text-[var(--pm-border-strong)] select-none">|</span>
      <span class="font-mono text-sm font-semibold text-[var(--pm-text)] truncate">{subscription.topic}</span>
    </div>
    <Button variant="primary" size="md" disabled={emitting} onclick={emitEvent}>
      {emitting ? "Emitting..." : "Emit Event"}
    </Button>
  </div>

  <div class="flex items-center gap-1.5 flex-wrap">
    <Badge tone="neutral" size="sm">broker:{subscription.broker}</Badge>
    {#if subscription.reply}
      <Badge tone="info" size="sm">reply:{subscription.reply}</Badge>
    {/if}
    <Badge tone="neutral" size="sm">retries:{subscription.retries}</Badge>
    {#if subscription.dlq}
      <Badge tone="danger" size="sm">dlq:{subscription.dlq}</Badge>
    {/if}
  </div>

  {#if subscription.description}
    <p class="text-xs text-[var(--pm-muted)]">{subscription.description}</p>
  {/if}

  <div class="border-b border-[var(--pm-border)] flex items-center gap-1">
    {#each [["form", "Payload (Form)"], ["json", "Payload (JSON)"], ["schema", "Schema"]] as [id, label]}
      <button
        type="button"
        onclick={() => (subTab = id as typeof subTab)}
        class="px-3 py-2 text-xs font-medium border-b-2 transition cursor-pointer {subTab === id
          ? 'border-[var(--pm-accent)] text-[var(--pm-text)]'
          : 'border-transparent text-[var(--pm-muted)] hover:text-[var(--pm-text)]'}"
      >
        {label}
      </button>
    {/each}
  </div>

  <div>
    {#if subTab === "form"}
      <SchemaForm schema={subscription.input} {payloadText} mode="form" onChange={(next) => (payloadText = next)} />
    {:else if subTab === "json"}
      <SchemaForm schema={subscription.input} {payloadText} mode="json" onChange={(next) => (payloadText = next)} />
    {:else}
      <SchemaTable title="Event Payload Schema" schema={subscription.input} />
    {/if}
  </div>

  <Panel title="Subscriber Result / Reply / DLQ">
    {#snippet actions()}
      {#if emitOk !== null}
        <Badge tone={emitOk ? "success" : "danger"} size="sm">{emitOk ? "OK" : "ERROR"}</Badge>
      {/if}
      {#if emitDurationMs !== null}
        <span class="text-[11px] font-mono text-[var(--pm-muted)] tabular-nums">Time: {emitDurationMs} ms</span>
      {/if}
    {/snippet}
    <div class="p-3">
      {#if emitOutput !== null}
        <JsonView content={emitOutput} />
      {:else}
        <div class="py-8 text-center text-xs text-[var(--pm-muted)]">
          Click <strong class="text-[var(--pm-accent)]">Emit Event</strong> to invoke this <code class="font-mono">@Subscribe</code> handler locally.
        </div>
      {/if}
    </div>
  </Panel>
</div>
