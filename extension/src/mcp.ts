/**
 * The MCP server agents explain the joint through (ADR-0018): four tools,
 * all about looking, served over MCP's Streamable HTTP transport on
 * loopback. `evaluate`, `show` and `clear` are relayed to the bridge as
 * bridge commands, the way the Panel's requests are; `snapshot` is the
 * webview's. Nothing here decides anything about the joint (ADR-0005).
 *
 * shortcut: only the part of the transport a tool server needs - a JSON
 * response per POSTed request, no SSE stream, no sessions, no batches.
 * Bring in @modelcontextprotocol/sdk if a client ever needs more.
 */
import * as http from "http";
import { AddressInfo } from "net";
import * as vscode from "vscode";
import { Logger } from "./log";
import { AgentCommand } from "./pythonBridge";
import { VIEWER_HOST } from "./viewer";

/** What a tool call reaches: the bridge's agent commands, and the viewport. */
export interface McpTargets {
  agent(cmd: AgentCommand, body: Record<string, unknown>): Promise<Record<string, unknown>>;
  snapshot(): Promise<string>;
}

type Content = { type: "text"; text: string } | { type: "image"; data: string; mimeType: string };

const PROTOCOL_VERSION = "2025-06-18";
// Far above any expression or geometry an agent sends; a bound, not a limit anyone should meet.
const MAX_BODY_BYTES = 16 * 1024 * 1024;

const INSTRUCTIONS =
  "Explain a compas_timber Joint Module by drawing in the Joint Editor viewport the developer is looking at. " +
  "Coordinates are the Fixture's, in millimetres. Your drawings are your own layer: they stay through Runs until " +
  "you call clear(). Nothing here edits the module or its Fixture; leave fixing the joint to the developer.";

const TOOLS = [
  {
    name: "evaluate",
    description:
      "Evaluate a Python expression against the open Joint Module and its Fixture, with `self` the joint after " +
      "process_joinery() and the module's own names in scope. Each call builds a fresh model and runs the joint " +
      "once on it, so nothing the expression does reaches the developer's Run or file. Returns the value's repr; " +
      "when the value is COMPAS geometry it is also drawn, labelled with the expression. " +
      "Example: `self.main_beam.ref_sides[0]`.",
    inputSchema: {
      type: "object",
      properties: { expression: { type: "string", description: "A Python expression, e.g. `self.cross_beam.centerline`." } },
      required: ["expression"],
    },
  },
  {
    name: "show",
    description:
      "Draw COMPAS geometry in the viewport, given as its COMPAS JSON data, under a label. " +
      'Example geometry: {"dtype": "compas.geometry/Line", "data": {"start": [0, 0, 0], "end": [100, 0, 0]}}. ' +
      "A Plane or a Frame is drawn as a square patch at its point.",
    inputSchema: {
      type: "object",
      properties: {
        geometry: { type: "object", description: "COMPAS JSON: {dtype, data}." },
        label: { type: "string", description: "Shown beside the geometry." },
        color: { type: "string", description: "#rrggbb; omit for the agent layer's own colour." },
      },
      required: ["geometry", "label"],
    },
  },
  {
    name: "snapshot",
    description:
      "The viewport as a PNG image, to check a drawing shows what you mean before pointing the developer at it. " +
      "Labels are not part of the image.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "clear",
    description: "Remove everything you have drawn in the viewport.",
    inputSchema: { type: "object", properties: {} },
  },
];

export class McpServer implements vscode.Disposable {
  private server: http.Server | undefined;
  private starting: Promise<string> | undefined;
  private readonly changed = new vscode.EventEmitter<void>();
  /** Fires once the server is listening, for VS Code's provider to offer it. */
  readonly onDidStart = this.changed.event;
  url: string | undefined;

  constructor(
    private readonly targets: McpTargets,
    private readonly log: Logger,
  ) {}

  /**
   * Listens on `port` (0: the OS picks), on the first call; resolves to the server's URL.
   * A fixed port lets a `.mcp.json` name the URL; when another window holds it, the OS picks.
   */
  start(port = 0): Promise<string> {
    this.starting ??= new Promise<string>((resolve, reject) => {
      const server = http.createServer((request, response) => void this.serve(request, response));
      server.once("error", (error: NodeJS.ErrnoException) => {
        this.starting = undefined;
        if (error.code === "EADDRINUSE" && port !== 0) {
          this.log.warn(`MCP port ${port} is taken (another VS Code window?); using a port the OS picks`);
          this.start(0).then(resolve, reject);
          return;
        }
        reject(error);
      });
      server.listen(port, VIEWER_HOST, () => {
        const { port } = server.address() as AddressInfo;
        this.url = `http://${VIEWER_HOST}:${port}/mcp`;
        this.log.info(`MCP server listening on ${this.url}`);
        this.changed.fire();
        resolve(this.url);
      });
      this.server = server;
    });
    return this.starting;
  }

  dispose(): void {
    this.server?.close();
    this.changed.dispose();
  }

  private async serve(request: http.IncomingMessage, response: http.ServerResponse): Promise<void> {
    // A browser page must not reach a server that evaluates code: anything a page sends carries an
    // Origin, and a DNS-rebound one also carries a Host that is not ours. Agents send neither.
    const port = (this.server?.address() as AddressInfo | null)?.port;
    if (request.headers.origin || ![`${VIEWER_HOST}:${port}`, `localhost:${port}`].includes(request.headers.host ?? "")) {
      response.writeHead(403).end();
      return;
    }
    if (request.url !== "/mcp") {
      response.writeHead(404).end();
      return;
    }
    if (request.method !== "POST") {
      // No server-to-client stream: everything this server says is a response.
      response.writeHead(405, { Allow: "POST" }).end();
      return;
    }

    let message: { jsonrpc?: string; id?: number | string; method?: string; params?: Record<string, unknown> };
    try {
      message = JSON.parse(await readBody(request));
    } catch (error) {
      reply(response, 400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: (error as Error).message } });
      return;
    }
    if (message.id === undefined) {
      // A notification (`notifications/initialized`, a cancellation): nothing to answer.
      response.writeHead(202).end();
      return;
    }
    try {
      const result = await this.handle(message.method ?? "", message.params ?? {});
      reply(response, 200, { jsonrpc: "2.0", id: message.id, result });
    } catch (error) {
      reply(response, 200, { jsonrpc: "2.0", id: message.id, error: { code: -32601, message: (error as Error).message } });
    }
  }

  private async handle(method: string, params: Record<string, unknown>): Promise<unknown> {
    switch (method) {
      case "initialize":
        return {
          protocolVersion: typeof params.protocolVersion === "string" ? params.protocolVersion : PROTOCOL_VERSION,
          capabilities: { tools: {} },
          serverInfo: { name: "joint-editor", version: "0.1.0" },
          instructions: INSTRUCTIONS,
        };
      case "ping":
        return {};
      case "tools/list":
        return { tools: TOOLS };
      case "tools/call":
        return this.call(params.name as string, (params.arguments as Record<string, unknown> | undefined) ?? {});
      default:
        throw new Error(`method not found: ${method}`);
    }
  }

  /** One tool call, as MCP's result: a failure is the tool's answer (`isError`), not a protocol error. */
  private async call(name: string, args: Record<string, unknown>): Promise<{ content: Content[]; isError?: boolean }> {
    this.log.info(`agent: ${name} ${name === "show" ? String(args.label ?? "") : String(args.expression ?? "")}`);
    try {
      return { content: await this.run(name, args) };
    } catch (error) {
      return { content: [{ type: "text", text: (error as Error).message }], isError: true };
    }
  }

  private async run(name: string, args: Record<string, unknown>): Promise<Content[]> {
    switch (name) {
      case "evaluate": {
        const answer = await this.targets.agent("agent_evaluate", { expression: String(args.expression ?? "") });
        return [{ type: "text", text: `${answer.value}${answer.drawn ? "\n(drawn in the viewport)" : ""}` }];
      }
      case "show":
        await this.targets.agent("agent_show", { geometry: args.geometry, label: args.label, color: args.color ?? null });
        return [{ type: "text", text: "drawn" }];
      case "snapshot":
        return [{ type: "image", data: await this.targets.snapshot(), mimeType: "image/png" }];
      case "clear":
        await this.targets.agent("agent_clear", {});
        return [{ type: "text", text: "cleared" }];
      default:
        throw new Error(`unknown tool: ${name}`);
    }
  }
}

function readBody(request: http.IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let size = 0;
    request.on("data", (chunk: Buffer) => {
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        reject(new Error("request too large"));
        request.destroy();
        return;
      }
      chunks.push(chunk);
    });
    request.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    request.on("error", reject);
  });
}

function reply(response: http.ServerResponse, status: number, body: unknown): void {
  response.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(body));
}
