/**
 * The viewport, hosted the way vscode-compas-threejs hosts its live viewer
 * (ADR-0017): this extension owns the WebSocket the bridge's
 * `compas_threejs.Remote` pushes into, on a port the OS picks, and relays
 * every frame into a webview of its own over `postMessage`. The viewer in
 * that webview is `compas_threejs_ts` as a library (`media/viewer`), and the
 * Panel is our own overlay (`joint_editor/overlay`), drawn into the same page.
 *
 * Nothing here depends on a browser VS Code may or may not let hold a socket,
 * on a fixed port being free, or on a server the bridge has to bring up
 * before a tab can show anything - the three things that made the viewport
 * unreliable outside an F5 session.
 */
import * as crypto from "crypto";
import { AddressInfo } from "net";
import * as vscode from "vscode";
import { RawData, WebSocketServer } from "ws";
import { Logger } from "./log";

/** Where the bridge connects. Loopback only: nothing else should be pushing geometry into the viewport. */
export const VIEWER_HOST = "127.0.0.1";

// shortcut: the replay is every frame since the bridge started, oldest dropped past this cap - a viewport
// reopened after a very long session can miss early adds until the next Run. Key frames by object if that bites.
const REPLAY_LIMIT_BYTES = 256 * 1024 * 1024;

// How long the webview has to answer a snapshot, a page loading for the first time included.
const SNAPSHOT_TIMEOUT_MS = 15_000;

/**
 * What the webview may ask of the bridge: the overlay's poll and interactions, and the actions of
 * the panels around the view (`webview/timeline`).
 */
const PANEL_COMMANDS = ["panel", "panel_event", "timeline"] as const;
export type PanelCommand = (typeof PANEL_COMMANDS)[number];

/**
 * The WebSocket the bridge pushes geometry into. Started once and kept for
 * the extension's lifetime, so a bridge restart is a new client rather than
 * a new server - and the webview never has to find out about either.
 */
export class ViewerServer implements vscode.Disposable {
  private server: WebSocketServer | undefined;
  private starting: Promise<number> | undefined;
  private replay: Uint8Array[] = [];
  private replayBytes = 0;
  onFrame: ((bytes: Uint8Array) => void) | undefined;

  constructor(private readonly log: Logger) {}

  /** Listens, on the first call; resolves to the port the bridge should attach to. */
  start(): Promise<number> {
    this.starting ??= new Promise<number>((resolve, reject) => {
      const server = new WebSocketServer({ host: VIEWER_HOST, port: 0, maxPayload: REPLAY_LIMIT_BYTES });
      const failed = (error: Error): void => {
        this.starting = undefined;
        reject(error);
      };
      server.once("error", failed);
      server.once("listening", () => {
        server.off("error", failed);
        server.on("error", (error) => this.log.error(`viewer server: ${error.message}`));
        const { port } = server.address() as AddressInfo;
        this.log.info(`viewer server listening on ${VIEWER_HOST}:${port}`);
        resolve(port);
      });
      server.on("connection", (socket) => {
        this.log.debug("bridge connected to the viewer server");
        socket.on("message", (data, isBinary) => {
          // Text is what the viewer sends back (picks, stock UI), which nothing here produces.
          if (isBinary) {
            this.receive(toBytes(data));
          }
        });
        socket.on("error", (error) => this.log.warn(`viewer client: ${error.message}`));
      });
      this.server = server;
    });
    return this.starting;
  }

  /** Every frame since the last `clear`, for a webview opening after they were pushed. */
  frames(): readonly Uint8Array[] {
    return this.replay;
  }

  /** Forgets the scene - a new bridge pushes its own from scratch. */
  clear(): void {
    this.replay = [];
    this.replayBytes = 0;
  }

  dispose(): void {
    this.server?.close();
    this.server = undefined;
    this.starting = undefined;
  }

  private receive(bytes: Uint8Array): void {
    this.replay.push(bytes);
    this.replayBytes += bytes.byteLength;
    while (this.replay.length > 1 && this.replayBytes > REPLAY_LIMIT_BYTES) {
      this.replayBytes -= this.replay.shift()!.byteLength;
    }
    this.onFrame?.(bytes);
  }
}

/**
 * The webview the viewport lives in. At most one, opened beside the editor
 * without taking the focus, and kept alive while hidden so the camera and
 * the scene survive switching tabs.
 */
export class ViewerPanel implements vscode.Disposable {
  private panel: vscode.WebviewPanel | undefined;
  // Messages wait here until the page says it has a viewer to give them to.
  private ready = false;
  private pending: unknown[] = [];
  private nextSnapshot = 0;
  private readonly snapshots = new Map<number, (reply: { png?: string; error?: string }) => void>();

  constructor(
    private readonly extensionUri: vscode.Uri,
    private readonly server: ViewerServer,
    private readonly log: Logger,
    private readonly relay: (cmd: PanelCommand, body: Record<string, unknown>) => Promise<unknown>,
  ) {
    server.onFrame = (bytes) => this.post({ type: "dispatch", bytes: exactBuffer(bytes) });
  }

  /** The column it is open in, if it is. */
  get column(): vscode.ViewColumn | undefined {
    return this.panel?.viewColumn;
  }

  /** Whether it is open, but behind the tab shown in `column`. */
  coveredIn(column: vscode.ViewColumn | undefined): boolean {
    return this.panel !== undefined && !this.panel.visible && this.panel.viewColumn === column;
  }

  open(): void {
    if (this.panel) {
      this.panel.reveal(vscode.ViewColumn.Beside, true);
      return;
    }
    const media = vscode.Uri.joinPath(this.extensionUri, "media");
    const panel = vscode.window.createWebviewPanel(
      "jointEditor.viewport",
      "Joint Editor",
      { viewColumn: vscode.ViewColumn.Beside, preserveFocus: true },
      { enableScripts: true, retainContextWhenHidden: true, localResourceRoots: [media] },
    );
    this.panel = panel;
    this.ready = false;
    this.pending = this.server.frames().map((bytes) => ({ type: "dispatch", bytes: exactBuffer(bytes) }));

    panel.webview.onDidReceiveMessage((message) => this.receive(message));
    panel.onDidDispose(() => {
      this.panel = undefined;
      this.pending = [];
    });
    panel.webview.html = viewerHtml(panel.webview, media);
    this.log.info("viewport opened");
  }

  /**
   * The view as a PNG, base64-encoded, for an agent's `snapshot()` (ADR-0018).
   * Opens the viewport if it is not, since there is nothing to render otherwise.
   */
  snapshot(): Promise<string> {
    if (!this.panel) {
      this.open();
    }
    const id = ++this.nextSnapshot;
    return new Promise<string>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.snapshots.delete(id);
        reject(new Error("the viewport did not answer"));
      }, SNAPSHOT_TIMEOUT_MS);
      this.snapshots.set(id, (reply) => {
        clearTimeout(timer);
        this.snapshots.delete(id);
        reply.png ? resolve(reply.png) : reject(new Error(reply.error ?? "the viewport sent no image"));
      });
      this.post({ type: "snapshot", id });
    });
  }

  /**
   * What the panels around the view show, whole. One sent while the viewport is closed is not
   * kept: the page asks for it when it opens.
   */
  showTimeline(state: unknown): void {
    const expertMode = vscode.workspace.getConfiguration("jointEditor").get<boolean>("expertMode", false);
    this.post({ type: "timeline", state, expertMode });
  }

  /** Empties the scene, along with the replay a reopened webview would be filled from. */
  reset(): void {
    this.server.clear();
    this.post({ type: "reset" });
  }

  dispose(): void {
    this.panel?.dispose();
  }

  private post(message: unknown): void {
    if (!this.panel) {
      return;
    }
    if (!this.ready) {
      this.pending.push(message);
      return;
    }
    void this.panel.webview.postMessage(message);
  }

  private receive(message: {
    type?: string;
    id?: number;
    cmd?: string;
    body?: Record<string, unknown>;
    message?: string;
    png?: string;
    error?: string;
  }): void {
    if (message.type === "ready") {
      this.ready = true;
      const queued = this.pending;
      this.pending = [];
      queued.forEach((queuedMessage) => this.post(queuedMessage));
    } else if (message.type === "panel" && PANEL_COMMANDS.some((known) => known === message.cmd)) {
      const reply = (fields: Record<string, unknown>): void => {
        void this.panel?.webview.postMessage({ type: "panel-reply", id: message.id, ...fields });
      };
      this.relay(message.cmd as PanelCommand, message.body ?? {}).then(
        (state) => reply({ state }),
        (error: Error) => reply({ error: error.message }),
      );
    } else if (message.type === "snapshot-reply" && message.id !== undefined) {
      this.snapshots.get(message.id)?.(message);
    } else if (message.type === "viewer-error") {
      this.log.warn(`viewport: ${message.message}`);
    }
  }
}

function toBytes(data: RawData): Uint8Array {
  return Array.isArray(data) ? new Uint8Array(Buffer.concat(data)) : new Uint8Array(data as ArrayBuffer);
}

/** Its own buffer, exactly its length: a `Buffer` is usually a view into a larger shared pool. */
function exactBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.slice().buffer as ArrayBuffer;
}

function viewerHtml(webview: vscode.Webview, media: vscode.Uri): string {
  const asset = (...segments: string[]): string => webview.asWebviewUri(vscode.Uri.joinPath(media, ...segments)).toString();
  const nonce = crypto.randomBytes(16).toString("base64");
  return `<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${webview.cspSource} data: blob:; font-src ${webview.cspSource} data:; style-src ${webview.cspSource} 'unsafe-inline'; script-src ${webview.cspSource} 'nonce-${nonce}'; worker-src blob:;" />
    <link rel="stylesheet" href="${asset("viewer", "index.css")}" />
    <link rel="stylesheet" href="${asset("overlay", "overlay.css")}" />
    <style>
      html, body, #viewer { width: 100%; height: 100%; padding: 0; margin: 0; overflow: hidden; }
      #viewer-error { display: none; position: fixed; z-index: 100000; inset: 16px 16px auto 16px; padding: 12px 14px;
        color: var(--vscode-errorForeground); background: var(--vscode-inputValidation-errorBackground);
        border: 1px solid var(--vscode-inputValidation-errorBorder); font-family: var(--vscode-font-family); white-space: pre-wrap; }
    </style>
  </head>
  <body>
    <div id="viewer"></div>
    <div id="viewer-error" role="alert"></div>
    <script nonce="${nonce}">
      const vscode = acquireVsCodeApi();
      const errorElement = document.getElementById("viewer-error");
      const showError = (error) => {
        errorElement.textContent = String(error && error.message ? error.message : error);
        errorElement.style.display = "block";
        vscode.postMessage({ type: "viewer-error", message: errorElement.textContent });
      };

      // The overlay's line to the bridge (overlay.js reads this).
      let nextRequest = 0;
      const waiting = new Map();
      window.jointEditorHost = {
        request(cmd, body) {
          const id = ++nextRequest;
          vscode.postMessage({ type: "panel", id, cmd, body });
          return new Promise((resolve, reject) => waiting.set(id, { resolve, reject }));
        },
      };

      let viewer;
      let snapshot;
      window.addEventListener("message", ({ data: message }) => {
        if (message.type === "snapshot") {
          try {
            vscode.postMessage({ type: "snapshot-reply", id: message.id, png: snapshot() });
          } catch (error) {
            vscode.postMessage({ type: "snapshot-reply", id: message.id, error: String(error && error.message ? error.message : error) });
          }
          return;
        }
        if (message.type === "panel-reply") {
          const request = waiting.get(message.id);
          waiting.delete(message.id);
          if (request) message.error ? request.reject(new Error(message.error)) : request.resolve(message.state);
          return;
        }
        try {
          if (message.type === "reset") viewer.reset();
          else if (message.type === "dispatch") viewer.dispatch(new Uint8Array(message.bytes));
        } catch (error) {
          showError(error);
        }
      });

      import(${JSON.stringify(asset("viewer", "index.js"))})
        .then((module) => {
          const { createViewer } = module;
          snapshot = module.snapshot;
          viewer = createViewer(document.getElementById("viewer"), {
            mode: "embedded",
            defaultLighting: true,
            showToolbar: false,
            send: () => true,
            onError: showError,
          });
          vscode.postMessage({ type: "ready" });
        })
        .catch(showError);
      window.addEventListener("pagehide", () => viewer && viewer.dispose(), { once: true });
    </script>
    <script type="module" nonce="${nonce}" src="${asset("overlay", "overlay.js")}"></script>
  </body>
</html>`;
}
