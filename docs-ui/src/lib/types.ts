export interface JsonSchema {
  type?: string;
  title?: string;
  description?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  items?: JsonSchema;
  enum?: unknown[];
  default?: unknown;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  minLength?: number;
  maxLength?: number;
  pattern?: string;
  format?: string;
  anyOf?: JsonSchema[];
  $defs?: Record<string, JsonSchema>;
  $ref?: string;
  additionalProperties?: boolean | JsonSchema;
}

export interface ActionSchema {
  description: string | null;
  public: boolean;
  guards: string[];
  roles: string[];
  middleware: string[];
  transport: string | null;
  protocols: string[];
  input: JsonSchema;
  output: JsonSchema | null;
}

export interface SubscriptionSchema {
  topic: string;
  broker: string;
  broker_type: string;
  description: string | null;
  reply: string | null;
  retries: number;
  dlq: string | null;
  input: JsonSchema;
}

export interface TransportSummary {
  type: string;
  host?: string;
  port?: number;
  sse?: boolean;
  health?: boolean;
  cors?: boolean;
  timeout?: number;
  retries?: number;
  dlq?: string;
}

export interface AppSchema {
  actions: Record<string, ActionSchema>;
  subscriptions: SubscriptionSchema[];
  transports: Record<string, TransportSummary>;
}

export interface HealthCheckEntry {
  status: "up" | "down";
  latency_ms: number;
  error?: string;
}

export interface ReadyResponse {
  status: "ok" | "error";
  reason?: string;
  checks: Record<string, HealthCheckEntry>;
}

export interface LivenessResponse {
  status: string;
  uptime_s: number;
}

export interface HistoryEntry {
  id: string;
  action: string;
  payload: string;
  status: number;
  durationMs: number;
  response: string;
  timestamp: string;
}

export interface CustomHeader {
  key: string;
  value: string;
}

export interface StudioSession {
  authenticated: boolean;
  mode?: "studio" | "app_token";
  token?: string;
  user?: {
    id: string;
    name: string;
    role: string;
    roles: string[];
  } | null;
}

export type ActiveTab =
  | { kind: "action"; name: string }
  | { kind: "subscription"; broker: string; topic: string }
  | { kind: "sse" }
  | { kind: "health" };
