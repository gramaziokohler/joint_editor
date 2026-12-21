/**
 * The extension's only line to `joint_editor`: a child process running
 * `python -m joint_editor.server`, spoken to over newline-delimited JSON on
 * its stdio (see that module's own docstring for the wire protocol). No
 * decision about a Run's outcome is made here - this class only relays
 * requests and responses; the Worker, the ghosting fuse, and diagnostics
 * formatting all live on the Python side (ADR-0005: no product logic in
 * the extension).
 */
import * as cp from "child_process";
import * as readline from "readline";
import * as vscode from "vscode";
import { Logger } from "./log";
import { PanelCommand } from "./viewer";

/** The bridge commands an agent's tools become (`joint_editor.server`). */
export type AgentCommand = "agent_evaluate" | "agent_show" | "agent_clear";

export interface RunRequest {
  modulePath: string;
  moduleSource: string;
  fixturePath: string;
  fuseSeconds: number;
}

export interface RunDiagnostic {
  message: string;
  severity: "error" | "warning";
  line: number | null;
}

export interface RunResponse {
  pushed: boolean;
  diagnostics: RunDiagnostic[];
}

/**
 * Which `compas_timber` the bridge's Runs import, as it announced on `ready`
 * (ADR-0016). Every field, the summary included, is the Python side's to
 * decide - this side only puts it where the developer can see it.
 */
export interface CompasTimberOrigin {
  kind: string;
  version: string | null;
  location: string | null;
  source: string | null;
  summary: string;
}

/** Where the cursor is, so the bridge can offer a Knob or a Probe for the variable it
 * is on. `line` is 1-based, as the wire protocol counts lines everywhere. */
export interface CursorRequest {
  modulePath: string;
  moduleSource: string;
  fixturePath: string;
  line: number;
}

/** One replacement in a Joint Module's buffer, sent by the bridge when a
 * Knob is dragged in the viewport. `line` is 1-based; `start` and `end` are
 * character offsets into it. */
export interface BufferEdit {
  path: string;
  line: number;
  start: number;
  end: number;
  text: string;
}

/**
 * What the bridge says without being asked. Most come from the viewport: the
 * developer is turning a slider or changing a step there, and nothing on this
 * side requested any of it.
 */
export interface BridgeEvents {
  onEdit(edit: BufferEdit): void;
  /** The timeline changed the module (ADR-0020): `source` is all of its text. */
  onRewrite(path: string, source: string): void;
  /** The selected step's lines, 1-based and inclusive; `null` for none. */
  onHighlight(path: string, lines: [number, number] | null): void;
  /** The viewport was put in expert mode (ADR-0022): the module's code is what is worked on. */
  onShowCode(path: string): void;
  /** What the panels around the view show. Passed on as it is. */
  onTimeline(state: unknown): void;
  onDiagnostics(path: string, diagnostics: RunDiagnostic[]): void;
  /**
   * The bridge died on its own - a crash, a killed process, a port it could
   * not have. Not called for a `dispose()`, which is this side's own doing.
   * Whoever holds the bridge has to let go of it here, or they hold a dead
   * one: nothing else ever says the process is gone.
   */
  onExit(): void;
}

interface PendingRequest {
  resolve: (message: Record<string, unknown>) => void;
  reject: (error: Error) => void;
}

/**
 * The server only announces `ready` once it has spawned the Worker, which
 * pays the slow geometry imports first - so this is a bound on a genuinely
 * slow startup, not on a fast handshake.
 */
const STARTUP_TIMEOUT_MS = 60_000;

export class PythonBridge implements vscode.Disposable {
  private readonly process: cp.ChildProcess;
  private readonly pending = new Map<number, PendingRequest>();
  private readonly ready: Promise<void>;
  private nextId = 1;
  private disposed = false;
  private announcedOrigin: CompasTimberOrigin | undefined;

  constructor(
    pythonPath: string,
    args: string[],
    cwd: string,
    private readonly log: Logger,
    private readonly events: BridgeEvents,
    env: NodeJS.ProcessEnv = process.env,
  ) {
    this.process = cp.spawn(pythonPath, ["-m", "joint_editor.server", ...args], { cwd, env });

    // `ready` must have a failure path for every way startup can fail, or a
    // bridge that never comes up leaves `waitUntilReady()` pending forever
    // and wedges the extension silently - no diagnostic, no log, no retry.
    let resolveReady!: () => void;
    let rejectReady!: (error: Error) => void;
    this.ready = new Promise((resolve, reject) => {
      resolveReady = resolve;
      rejectReady = reject;
    });

    const startupTimer = setTimeout(() => {
      rejectReady(
        new Error(`joint-editor bridge did not become ready within ${STARTUP_TIMEOUT_MS / 1000}s`),
      );
    }, STARTUP_TIMEOUT_MS);
    const settleReady = (): void => {
      clearTimeout(startupTimer);
      resolveReady();
    };

    if (this.process.stdout) {
      readline.createInterface({ input: this.process.stdout }).on("line", (line) => {
        this.handleLine(line, settleReady);
      });
    }

    // Everything the Python side says about itself arrives here, one line
    // at a time, into the same sinks as the extension's own lines.
    if (this.process.stderr) {
      this.log.attachBridgeStderr(this.process.stderr);
    }

    this.process.on("exit", (code, signal) => {
      this.log.warn(`bridge process exited (code=${code}, signal=${signal})`);
      clearTimeout(startupTimer);
      const error = new Error(
        `joint-editor bridge process exited (code=${code}, signal=${signal}). ` +
          `Is 'joint_editor' installed in ${pythonPath}?`,
      );
      // A no-op once `ready` has settled; the message only reaches anyone
      // when the process died before ever announcing itself.
      rejectReady(error);
      for (const request of this.pending.values()) {
        request.reject(error);
      }
      this.pending.clear();
      if (!this.disposed) {
        this.events.onExit();
      }
    });

    this.process.on("error", (error) => {
      this.log.error(`failed to start bridge: ${error.message}`);
      clearTimeout(startupTimer);
      rejectReady(error);
    });
  }

  private handleLine(line: string, resolveReady: () => void): void {
    if (!line.trim()) {
      return;
    }
    let message: Record<string, unknown>;
    try {
      message = JSON.parse(line);
    } catch {
      this.log.error(`malformed message from bridge: ${line}`);
      return;
    }

    if (message.event === "ready") {
      this.announcedOrigin = message.compas_timber as CompasTimberOrigin | undefined;
      resolveReady();
      return;
    }
    if (message.event === "edit") {
      this.events.onEdit(message as unknown as BufferEdit);
      return;
    }
    if (message.event === "rewrite") {
      this.events.onRewrite(message.path as string, message.source as string);
      return;
    }
    if (message.event === "highlight") {
      this.events.onHighlight(message.path as string, message.lines as [number, number] | null);
      return;
    }
    if (message.event === "show_code") {
      this.events.onShowCode(message.path as string);
      return;
    }
    if (message.event === "timeline") {
      this.events.onTimeline(message.state);
      return;
    }
    if (message.event === "diagnostics") {
      this.events.onDiagnostics(
        message.path as string,
        (message.diagnostics as RunDiagnostic[] | undefined) ?? [],
      );
      return;
    }

    const id = message.id as number | undefined;
    if (id === undefined) {
      return;
    }
    const request = this.pending.get(id);
    if (!request) {
      return;
    }
    this.pending.delete(id);

    if (message.ok) {
      request.resolve(message);
    } else {
      request.reject(new Error((message.error as string | undefined) ?? "unknown joint-editor bridge error"));
    }
  }

  async waitUntilReady(): Promise<void> {
    return this.ready;
  }

  /** What `ready` said about `compas_timber`; undefined until then, or from a
   * bridge too old to say. */
  get origin(): CompasTimberOrigin | undefined {
    return this.announcedOrigin;
  }

  async run(request: RunRequest): Promise<RunResponse> {
    const message = await this.send("run", {
      module_path: request.modulePath,
      module_source: request.moduleSource,
      fixture_path: request.fixturePath,
      fuse_seconds: request.fuseSeconds,
    });
    return {
      pushed: Boolean(message.pushed),
      diagnostics: (message.diagnostics as RunDiagnostic[] | undefined) ?? [],
    };
  }

  /**
   * Reports the cursor. Cheap on this side, and on the other it parses the
   * buffer and hands the panel a Knob or a Probe, or takes one away - which
   * is what lets it go on every settled cursor move rather than only when
   * something looks bindable, a judgement the extension is not allowed to
   * make (ADR-0005). The response says which of the two the bridge offered;
   * nothing here needs it, since both are drawn in the viewport.
   */
  async cursor(request: CursorRequest): Promise<void> {
    await this.send("cursor", {
      module_path: request.modulePath,
      module_source: request.moduleSource,
      fixture_path: request.fixturePath,
      line: request.line,
    });
  }

  /**
   * Relays one of the viewport overlay's requests - its poll, or an
   * interaction - and resolves to the panel state the bridge answers with.
   * The overlay used to fetch these over HTTP from the viewer's own port;
   * the webview has no such port (ADR-0017). A `timeline` action is answered
   * with the whole message: what could not be done, and what was pointed at.
   */
  async panel(cmd: PanelCommand, body: Record<string, unknown>): Promise<unknown> {
    if (cmd === "timeline") {
      const { notice, pick } = await this.send(cmd, body);
      return { notice, pick };
    }
    // The poll goes twice a second for as long as the viewport is open - not worth a log line each.
    return (await this.send(cmd, body, cmd === "panel")).state;
  }

  /**
   * Relays one of an agent's MCP tool calls (ADR-0018) and resolves to what
   * the bridge answered; rejects with what it said went wrong, an expression
   * that raised included.
   */
  agent(cmd: AgentCommand, body: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.send(cmd, body);
  }

  private send(cmd: string, payload: Record<string, unknown>, quiet = false): Promise<Record<string, unknown>> {
    if (this.disposed || !this.process.stdin) {
      return Promise.reject(new Error("joint-editor bridge is not running"));
    }
    const id = this.nextId++;
    const startedAt = Date.now();
    if (!quiet) {
      this.log.debug(`${cmd} #${id} ->`);
    }
    return new Promise<Record<string, unknown>>((resolve, reject) => {
      this.pending.set(id, {
        resolve: (message) => {
          if (!quiet) {
            this.log.debug(`${cmd} #${id} <- ${Date.now() - startedAt}ms`);
          }
          resolve(message);
        },
        reject: (error) => {
          this.log.warn(`${cmd} #${id} failed after ${Date.now() - startedAt}ms: ${error.message}`);
          reject(error);
        },
      });
      this.process.stdin!.write(JSON.stringify({ id, cmd, ...payload }) + "\n");
    });
  }

  dispose(): void {
    if (this.disposed) {
      return;
    }
    this.disposed = true;
    try {
      this.process.stdin?.write(JSON.stringify({ id: this.nextId++, cmd: "shutdown" }) + "\n");
    } catch {
      // The process may already be gone; killing it below covers that.
    }
    setTimeout(() => {
      if (!this.process.killed) {
        this.process.kill();
      }
    }, 1000);
  }
}
