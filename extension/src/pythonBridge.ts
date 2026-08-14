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

interface PendingRequest {
  resolve: (response: RunResponse) => void;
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

  constructor(pythonPath: string, args: string[], cwd: string, private readonly output: vscode.OutputChannel) {
    this.process = cp.spawn(pythonPath, ["-m", "joint_editor.server", ...args], { cwd });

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

    if (this.process.stderr) {
      this.process.stderr.on("data", (chunk: Buffer) => this.output.append(chunk.toString()));
    }

    this.process.on("exit", (code, signal) => {
      this.output.appendLine(`[joint-editor] bridge process exited (code=${code}, signal=${signal})`);
      clearTimeout(startupTimer);
      const error = new Error(
        `joint-editor bridge process exited (code=${code}, signal=${signal}). ` +
          `Is 'joint_editor' installed in the interpreter selected in VS Code (${pythonPath})?`,
      );
      // A no-op once `ready` has settled; the message only reaches anyone
      // when the process died before ever announcing itself.
      rejectReady(error);
      for (const request of this.pending.values()) {
        request.reject(error);
      }
      this.pending.clear();
    });

    this.process.on("error", (error) => {
      this.output.appendLine(`[joint-editor] failed to start bridge: ${error.message}`);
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
      this.output.appendLine(`[joint-editor] malformed message from bridge: ${line}`);
      return;
    }

    if (message.event === "ready") {
      resolveReady();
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
      request.resolve({
        pushed: Boolean(message.pushed),
        diagnostics: (message.diagnostics as RunDiagnostic[] | undefined) ?? [],
      });
    } else {
      request.reject(new Error((message.error as string | undefined) ?? "unknown joint-editor bridge error"));
    }
  }

  async waitUntilReady(): Promise<void> {
    return this.ready;
  }

  run(request: RunRequest): Promise<RunResponse> {
    if (this.disposed || !this.process.stdin) {
      return Promise.reject(new Error("joint-editor bridge is not running"));
    }
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      const payload = {
        id,
        cmd: "run",
        module_path: request.modulePath,
        module_source: request.moduleSource,
        fixture_path: request.fixturePath,
        fuse_seconds: request.fuseSeconds,
      };
      this.process.stdin!.write(JSON.stringify(payload) + "\n");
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
