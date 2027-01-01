import type { CustomHeader, JsonSchema } from "./types";

export interface FieldInfo {
  name: string;
  typeLabel: string;
  baseType: "string" | "number" | "integer" | "boolean" | "object" | "array" | "any";
  required: boolean;
  nullable: boolean;
  enumValues?: unknown[];
  defaultValue?: unknown;
  description?: string;
  constraints: string[];
  schema: JsonSchema;
}

export function resolveRef(schema: JsonSchema, root: JsonSchema): JsonSchema {
  if (!schema.$ref) return schema;
  const ref = schema.$ref;
  if (ref.startsWith("#/$defs/")) {
    const key = ref.slice("#/$defs/".length);
    const target = root.$defs?.[key];
    if (target) return { ...target, ...schema, $ref: undefined };
  }
  return schema;
}

function unwrapNullable(raw: JsonSchema, root: JsonSchema): { schema: JsonSchema; nullable: boolean } {
  const resolved = resolveRef(raw, root);
  if (resolved.anyOf && resolved.anyOf.length > 0) {
    const hasNull = resolved.anyOf.some((s) => s.type === "null");
    const nonNull = resolved.anyOf.filter((s) => s.type !== "null");
    if (nonNull.length === 1) {
      const inner = resolveRef(nonNull[0], root);
      return {
        schema: {
          ...inner,
          description: resolved.description ?? inner.description,
          default: resolved.default ?? inner.default,
        },
        nullable: hasNull,
      };
    }
  }
  return { schema: resolved, nullable: false };
}

export function extractFields(root: JsonSchema | null | undefined): FieldInfo[] {
  if (!root || !root.properties) return [];
  const reqSet = new Set(root.required ?? []);
  const fields: FieldInfo[] = [];

  for (const [name, rawProp] of Object.entries(root.properties)) {
    const { schema, nullable } = unwrapNullable(rawProp, root);
    const constraints: string[] = [];

    if (schema.minLength !== undefined) constraints.push(`minLen ${schema.minLength}`);
    if (schema.maxLength !== undefined) constraints.push(`maxLen ${schema.maxLength}`);
    if (schema.minimum !== undefined) constraints.push(`>= ${schema.minimum}`);
    if (schema.maximum !== undefined) constraints.push(`<= ${schema.maximum}`);
    if (schema.exclusiveMinimum !== undefined) constraints.push(`> ${schema.exclusiveMinimum}`);
    if (schema.exclusiveMaximum !== undefined) constraints.push(`< ${schema.exclusiveMaximum}`);
    if (schema.pattern) constraints.push(`/${schema.pattern}/`);
    if (schema.format) constraints.push(schema.format);

    let baseType: FieldInfo["baseType"] = "any";
    let typeLabel = schema.type ?? "any";
    if (schema.enum) {
      baseType = "string";
      typeLabel = "enum";
    } else if (schema.type === "string") {
      baseType = "string";
    } else if (schema.type === "integer") {
      baseType = "integer";
    } else if (schema.type === "number") {
      baseType = "number";
    } else if (schema.type === "boolean") {
      baseType = "boolean";
    } else if (schema.type === "array") {
      baseType = "array";
      const itemType = schema.items ? resolveRef(schema.items, root).type ?? "any" : "any";
      typeLabel = `array<${itemType}>`;
    } else if (schema.type === "object" || schema.properties) {
      baseType = "object";
      typeLabel = schema.title ?? "object";
    }
    if (nullable) typeLabel += " | null";

    fields.push({
      name,
      typeLabel,
      baseType,
      required: reqSet.has(name),
      nullable,
      enumValues: schema.enum,
      defaultValue: schema.default,
      description: schema.description,
      constraints,
      schema,
    });
  }
  return fields;
}

export function buildSamplePayload(root: JsonSchema | null | undefined): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const field of extractFields(root)) {
    if (field.defaultValue !== undefined) {
      out[field.name] = field.defaultValue;
    } else if (field.enumValues && field.enumValues.length > 0) {
      out[field.name] = field.enumValues[0];
    } else if (field.baseType === "integer" || field.baseType === "number") {
      const min = field.schema.minimum ?? (field.schema.exclusiveMinimum !== undefined ? field.schema.exclusiveMinimum + 1 : 1);
      out[field.name] = min;
    } else if (field.baseType === "boolean") {
      out[field.name] = false;
    } else if (field.baseType === "array") {
      out[field.name] = [];
    } else if (field.baseType === "object") {
      out[field.name] = field.schema.properties ? buildSamplePayload(field.schema) : {};
    } else if (field.schema.format === "uuid") {
      out[field.name] = "550e8400-e29b-41d4-a716-446655440000";
    } else if (field.name.toLowerCase().includes("email")) {
      out[field.name] = "user@example.com";
    } else {
      out[field.name] = "";
    }
  }
  return out;
}

export function buildCodeSnippet(
  lang: "curl" | "ts" | "python",
  action: string,
  payloadJson: string,
  authHeader: string,
  customHeaders: CustomHeader[]
): string {
  const origin = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8000";
  let parsed: unknown = {};
  try {
    parsed = payloadJson.trim() ? JSON.parse(payloadJson) : {};
  } catch {
    parsed = {};
  }
  const rpcBody = { id: "req-1", action, data: parsed };
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (authHeader.trim()) headers["Authorization"] = authHeader.trim();
  for (const h of customHeaders) {
    if (h.key.trim()) headers[h.key.trim()] = h.value;
  }

  if (lang === "curl") {
    const hdrFlags = Object.entries(headers)
      .map(([k, v]) => `  -H '${k}: ${v}'`)
      .join(" \\\n");
    return `curl -X POST '${origin}/rpc' \\\n${hdrFlags} \\\n  -d '${JSON.stringify(rpcBody)}'`;
  }

  if (lang === "ts") {
    return `const res = await fetch("${origin}/rpc", {\n  method: "POST",\n  headers: ${JSON.stringify(headers, null, 2).replace(/\n/g, "\n  ")},\n  body: JSON.stringify(${JSON.stringify(rpcBody, null, 2).replace(/\n/g, "\n  ")}),\n});\nconst result = await res.json();`;
  }

  return `import urllib.request, json\n\nreq = urllib.request.Request(\n    "${origin}/rpc",\n    data=json.dumps(${JSON.stringify(rpcBody, null, 2)}).encode(),\n    headers=${JSON.stringify(headers, null, 2)},\n    method="POST",\n)\nwith urllib.request.urlopen(req) as resp:\n    print(json.loads(resp.read()))`;
}
