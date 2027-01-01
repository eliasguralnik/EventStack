<script lang="ts">
  interface Props {
    protocol: string;
    size?: "xs" | "sm";
  }

  let { protocol, size = "xs" }: Props = $props();

  const labelMap: Record<string, string> = {
    HTTP: "HTTP",
    WebSocket: "WS",
    GRPC: "gRPC",
    MQTT: "MQTT",
    Kafka: "KAFKA",
    RabbitMQ: "AMQP",
    Redis: "REDIS",
    NATS: "NATS",
    SSE: "SSE",
    RPC: "RPC",
  };

  // Postman-inspired bold protocol colors
  const colorMap: Record<string, string> = {
    HTTP: "text-emerald-600 dark:text-[#6bdd9a] bg-emerald-500/12 border-emerald-500/30",
    WebSocket: "text-violet-600 dark:text-violet-300 bg-violet-500/12 border-violet-500/30",
    GRPC: "text-sky-600 dark:text-sky-300 bg-sky-500/12 border-sky-500/30",
    MQTT: "text-teal-600 dark:text-teal-300 bg-teal-500/12 border-teal-500/30",
    Kafka: "text-orange-600 dark:text-[#ff9c66] bg-orange-500/15 border-orange-500/30",
    RabbitMQ: "text-amber-700 dark:text-[#ffe47e] bg-amber-500/15 border-amber-500/30",
    Redis: "text-rose-600 dark:text-[#f79a8e] bg-rose-500/15 border-rose-500/30",
    NATS: "text-cyan-600 dark:text-cyan-300 bg-cyan-500/12 border-cyan-500/30",
    SSE: "text-fuchsia-600 dark:text-fuchsia-300 bg-fuchsia-500/12 border-fuchsia-500/30",
    RPC: "text-[#ff6c37] bg-[#ff6c37]/15 border-[#ff6c37]/35",
  };

  let label = $derived(labelMap[protocol] ?? protocol.toUpperCase());
  let classes = $derived(
    colorMap[protocol] ?? "text-[var(--pm-muted)] bg-[var(--pm-elevated)] border-[var(--pm-border)]"
  );
  let sizeClass = $derived(size === "sm" ? "text-[11px] px-2 py-0.5" : "text-[10px] px-1.5 py-0.5");
</script>

<span class="inline-flex items-center font-mono font-bold tracking-wide rounded border leading-tight {sizeClass} {classes}">
  {label}
</span>
