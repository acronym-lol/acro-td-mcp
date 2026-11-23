/**
 * Tool reply helpers: one place that decides how results are shaped for the model.
 */

export interface ToolReply {
  [key: string]: unknown;
  content: Array<{ type: "text"; text: string }>;
  isError?: boolean;
}

/** A plain-text reply. */
export function text(value: string): ToolReply {
  return { content: [{ type: "text", text: value }] };
}

/** A JSON reply, compact: indentation costs the model tokens and tells it nothing. */
export function ok(value: unknown): ToolReply {
  return text(JSON.stringify(value));
}

/** A reply the client shows as a failed tool call. */
export function fail(message: string): ToolReply {
  return { content: [{ type: "text", text: message }], isError: true };
}
