/**
 * Bytes of what the model reads when it connects: the server's instructions, plus each
 * tool's name, description and input schema. Titles, annotations and the SDK's $schema
 * and execution fields go to the client but not into the model's context, so they don't count.
 * The unit test's budget and the benchmark's gate both use this.
 */
export function modelBytes(
  instructions: string,
  tools: Array<{ name: string; description?: string; inputSchema: object }>,
): number {
  let bytes = Buffer.byteLength(instructions);
  for (const t of tools) {
    const { $schema: _, ...schema } = t.inputSchema as Record<string, unknown>;
    bytes += Buffer.byteLength(JSON.stringify({ name: t.name, description: t.description, input_schema: schema }));
  }
  return bytes;
}
