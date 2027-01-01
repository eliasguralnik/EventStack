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

export interface RpcResponse {
  id: string;
  success: boolean;
  data: unknown;
  error: string | null;
  status: number | null;
  code: string | null;
  details: unknown;
}
