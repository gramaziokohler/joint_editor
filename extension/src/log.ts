/**
 * One place every line the extension and the bridge produce goes, so that
 * none of it is only ever visible in a panel someone has to be looking at.
 *
 * Two sinks, always both:
 *
 * - A `LogOutputChannel` ("Joint Editor"), which is what a *user* reads:
 *   levels, timestamps and per-channel filtering come from VS Code.
 * - An append-only file, which is what a *developer or an agent* reads:
 *   `tail -f`, `grep`, paste into a bug report. Off unless a path is
 *   configured - `JOINT_EDITOR_LOG_FILE` (set by the F5 launch config, see
 *   `.vscode/launch.json`) or the `jointEditor.logFile` setting.
 *
 * The Python bridge writes its own `logging` output to stderr rather than
 * to a second file, and `attachBridgeStderr` folds that stream into the
 * same two sinks tagged `py` - so one file holds both halves of a Run in
 * the order they actually happened, which is the whole point.
 */
import * as fs from "fs";
import * as path from "path";
import * as util from "util";
import * as vscode from "vscode";

/** Rotated rather than truncated: an extension host reload mid-investigation
 * should not be what loses the interesting part. One generation is enough -
 * anything older than the previous session has no reader. */
const MAX_FILE_BYTES = 5 * 1024 * 1024;

type Level = "debug" | "info" | "warn" | "error";

export class Logger implements vscode.Disposable {
  private readonly channel: vscode.LogOutputChannel;
  private file?: fs.WriteStream;
  private filePath?: string;
  /** stderr arrives in arbitrary chunks, not lines; this holds the tail of a
   * chunk that ended mid-line until the rest of it turns up. */
  private stderrRemainder = "";

  constructor(name: string) {
    this.channel = vscode.window.createOutputChannel(name, { log: true });
  }

  /**
   * Points the file sink at `logFilePath`, creating its directory. Failing to
   * open the file is logged and otherwise ignored: losing the convenience
   * sink must never be what stops the extension from running.
   */
  openFile(logFilePath: string): void {
    try {
      fs.mkdirSync(path.dirname(logFilePath), { recursive: true });
      this.rotateIfLarge(logFilePath);
      this.file = fs.createWriteStream(logFilePath, { flags: "a" });
      this.filePath = logFilePath;
      this.channel.info(`logging to ${logFilePath}`);
      this.writeToFile("info", `--- session started (pid ${process.pid}) ---`);
    } catch (error) {
      this.channel.warn(`could not open log file ${logFilePath}: ${(error as Error).message}`);
    }
  }

  private rotateIfLarge(logFilePath: string): void {
    try {
      if (fs.statSync(logFilePath).size < MAX_FILE_BYTES) {
        return;
      }
      fs.renameSync(logFilePath, `${logFilePath}.1`);
    } catch {
      // No file yet, or a rename we are not allowed to do - either way,
      // appending to whatever is there is the right next move.
    }
  }

  /** Where the file sink is writing, if anywhere. */
  get logFilePath(): string | undefined {
    return this.filePath;
  }

  debug(message: string): void {
    this.channel.debug(message);
    this.writeToFile("debug", message);
  }

  info(message: string): void {
    this.channel.info(message);
    this.writeToFile("info", message);
  }

  warn(message: string): void {
    this.channel.warn(message);
    this.writeToFile("warn", message);
  }

  error(message: string): void {
    this.channel.error(message);
    this.writeToFile("error", message);
  }

  /**
   * Folds the bridge's stderr into both sinks a line at a time. Everything
   * the Python side emits comes through here - its own `logging` output, and
   * the third-party banners `server._claim_protocol_stream` deliberately
   * redirects onto stderr to keep them off the wire protocol - so it is
   * logged verbatim under a `py` tag rather than re-levelled by guesswork.
   */
  attachBridgeStderr(stream: NodeJS.ReadableStream): void {
    stream.on("data", (chunk: Buffer) => {
      const text = this.stderrRemainder + chunk.toString();
      const lines = text.split(/\r?\n/);
      this.stderrRemainder = lines.pop() ?? "";
      for (const line of lines) {
        if (line.trim()) {
          this.info(`[py] ${line}`);
        }
      }
    });
    stream.on("end", () => this.flushStderrRemainder());
  }

  private flushStderrRemainder(): void {
    if (this.stderrRemainder.trim()) {
      this.info(`[py] ${this.stderrRemainder}`);
    }
    this.stderrRemainder = "";
  }

  private writeToFile(level: Level, message: string): void {
    if (!this.file) {
      return;
    }
    // A stack trace is one message but many lines. Only the first gets the
    // timestamped header; the rest are indented under it, so a `grep` for a
    // timestamp counts events rather than lines, and the trace still reads
    // as a trace.
    const [first, ...rest] = message.split("\n");
    const header = `${new Date().toISOString()} [${level}] `;
    const indent = " ".repeat(header.length);
    this.file.write(header + first + "\n" + rest.map((line) => indent + line + "\n").join(""));
  }

  show(): void {
    this.channel.show();
  }

  dispose(): void {
    this.flushStderrRemainder();
    this.file?.end();
    this.file = undefined;
    this.channel.dispose();
  }
}

/**
 * The log file's path, or `undefined` for channel-only logging.
 *
 * `JOINT_EDITOR_LOG_FILE` wins over the setting because it is what the F5
 * launch config sets: debugging the extension should produce a file at a
 * known path without anyone having to have configured anything, and without
 * that overriding what a real installation was told to do... which is why
 * the *setting* is the one a real installation sets.
 */
export function resolveLogFilePath(resource: vscode.Uri | undefined): string | undefined {
  const fromEnv = process.env.JOINT_EDITOR_LOG_FILE;
  if (fromEnv) {
    return fromEnv;
  }
  const configured = vscode.workspace.getConfiguration("jointEditor", resource).get<string>("logFile", "");
  if (!configured) {
    return undefined;
  }
  const folder = resource ? vscode.workspace.getWorkspaceFolder(resource) : vscode.workspace.workspaceFolders?.[0];
  const expanded = folder ? configured.replace(/\$\{workspaceFolder\}/g, folder.uri.fsPath) : configured;
  return path.resolve(expanded);
}

/**
 * Mirrors the *whole extension host's* console into `log`, and returns a
 * Disposable that puts the original `console` back.
 *
 * Every extension in a window shares one extension host process, and the
 * Debug Console attached to it during an F5 session shows that process's
 * console output undivided - our lines, other extensions' lines ("not found
 * in AST tracker"), and VS Code's own ("Failed to fetch remote embeddings
 * cache"). VS Code forwards all of it to the renderer, which persists it
 * with an `[Extension Host]` prefix, but it never reaches an extension's own
 * output channel. Wrapping the global `console` object is the hook: from
 * inside the process, calls made after this point are visible regardless of
 * which extension made them.
 *
 * Tagged `[exthost]`, because most of it belongs to code that is not ours:
 *
 *     grep -v '\[exthost\]' .joint-editor/extension.log   # just the loop
 *     grep    '\[exthost\]' .joint-editor/extension.log   # just the noise
 *
 * Patching a global that other extensions rely on is not something to do to
 * someone's real editor, so it is off unless explicitly asked for - see
 * `shouldCaptureConsole`. The originals are always called, so nothing that
 * used to appear in the Debug Console stops appearing there.
 *
 * Two things it cannot see: anything logged before this extension activates
 * (`onLanguage:python`), and anything written to the process's stdout or
 * stderr without going through `console`.
 */
export function installConsoleCapture(log: Logger): vscode.Disposable {
  const methods: ReadonlyArray<[keyof Console, Level]> = [
    ["log", "debug"],
    ["info", "debug"],
    ["debug", "debug"],
    ["warn", "warn"],
    ["error", "error"],
    ["trace", "debug"],
  ];

  const originals = new Map<string, (...args: unknown[]) => void>();
  // `util.format` rather than `String(...)`: it is what console itself uses,
  // so `%s` substitution works and an Error argument yields its stack rather
  // than the bare "Error: ...". Those stacks are most of the value here.
  const format = (args: unknown[]): string => util.format(...args);

  // A logger that ends up calling console - a sink throwing, say - would
  // otherwise recurse until the stack gives out.
  let reentrant = false;

  for (const [method, level] of methods) {
    const original = (console as unknown as Record<string, (...args: unknown[]) => void>)[method];
    if (typeof original !== "function") {
      continue;
    }
    originals.set(method as string, original);
    (console as unknown as Record<string, (...args: unknown[]) => void>)[method] = (
      ...args: unknown[]
    ): void => {
      original.apply(console, args);
      if (reentrant) {
        return;
      }
      reentrant = true;
      try {
        log[level](`[exthost] ${format(args)}`);
      } catch {
        // Never let a logging failure break the console call itself.
      } finally {
        reentrant = false;
      }
    };
  }

  // Errors that die without anyone logging them. VS Code's extension host
  // already registers handlers for both, so these listeners are additive:
  // they do not change whether the process survives, only whether the
  // reason is written down.
  const onUncaught = (error: Error): void => log.error(`[exthost] uncaught exception: ${util.inspect(error)}`);
  const onUnhandled = (reason: unknown): void =>
    log.error(`[exthost] unhandled rejection: ${util.inspect(reason)}`);
  process.on("uncaughtException", onUncaught);
  process.on("unhandledRejection", onUnhandled);

  log.info("capturing extension host console output (tagged [exthost])");

  return new vscode.Disposable(() => {
    for (const [method, original] of originals) {
      (console as unknown as Record<string, (...args: unknown[]) => void>)[method] = original;
    }
    process.off("uncaughtException", onUncaught);
    process.off("unhandledRejection", onUnhandled);
  });
}

/**
 * Whether to mirror the extension host's console, defaulting to off.
 *
 * `JOINT_EDITOR_CAPTURE_CONSOLE` wins over the setting for the same reason
 * `JOINT_EDITOR_LOG_FILE` does: the F5 launch config sets it, so debugging
 * this extension captures everything without configuration, while a real
 * installation is left alone unless its owner opts in.
 */
export function shouldCaptureConsole(resource: vscode.Uri | undefined): boolean {
  const fromEnv = process.env.JOINT_EDITOR_CAPTURE_CONSOLE;
  if (fromEnv !== undefined) {
    return fromEnv !== "" && fromEnv !== "0" && fromEnv.toLowerCase() !== "false";
  }
  return vscode.workspace
    .getConfiguration("jointEditor", resource)
    .get<boolean>("captureExtensionHostConsole", false);
}
