/**
 * The Managed Environment (ADR-0016): the Python environment this extension
 * owns and, by default, runs every Joint Module in. Built with uv from what
 * the .vsix ships in `vendor/` - pinned requirements exported from the
 * repo's `uv.lock`, the two `joint_editor` wheels, and a Python version - so
 * which `compas_timber` a Run uses is decided by the extension's release,
 * not by whatever the developer's interpreter happens to hold.
 *
 * One environment per shipped bundle, named by a hash of it: an extension
 * update that changes any pinned version gets a fresh environment, and one
 * that changes none reuses the last. Built where it will live, and only
 * marked ready once the last step has succeeded - a venv records absolute
 * paths, so building elsewhere and moving it in is not an option.
 *
 * The interpreter handed out is `environments/current/...`, a link to the
 * ready one: VS Code keeps the interpreter it was given, and a hashed path
 * stops existing at the next update, leaving the editor with none that can
 * import `compas_timber`.
 */
import * as cp from "child_process";
import * as crypto from "crypto";
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { Logger } from "./log";
import { bundledWheels } from "./pythonPackage";
import { ensureUv } from "./uv";

const READY_MARKER = ".joint-editor-ready";
const CURRENT = "current";
// What VS Code and a terminal call it: otherwise the name of its folder, a hash or `current`.
const NAME = "joint-editor";

// Another window building the same environment holds this; how long before
// a lock left by a window that died mid-build is taken over.
const STALE_LOCK_MS = 20 * 60_000;
const LOCK_POLL_MS = 2_000;

interface Bundle {
  requirements: string;
  wheels: string[];
  python: string;
  id: string;
}

function readBundle(extensionUri: vscode.Uri): Bundle | undefined {
  const vendor = path.join(extensionUri.fsPath, "vendor");
  const requirements = path.join(vendor, "requirements.txt");
  const manifest = path.join(vendor, "environment.json");
  const wheels = bundledWheels(extensionUri).sort();
  if (!fs.existsSync(requirements) || !fs.existsSync(manifest) || wheels.length === 0) {
    return undefined;
  }
  const hash = crypto.createHash("sha256").update(NAME);
  for (const file of [requirements, manifest, ...wheels]) {
    hash.update(fs.readFileSync(file));
  }
  const { python } = JSON.parse(fs.readFileSync(manifest, "utf8")) as { python: string };
  return { requirements, wheels, python, id: hash.digest("hex").slice(0, 16) };
}

function pythonIn(environment: string): string {
  return process.platform === "win32"
    ? path.join(environment, "Scripts", "python.exe")
    : path.join(environment, "bin", "python");
}

/** Finished building, and its interpreter is still there to spawn. */
function isReady(environment: string): boolean {
  return fs.existsSync(path.join(environment, READY_MARKER)) && fs.existsSync(pythonIn(environment));
}

function pointsAt(link: string, target: string): boolean {
  try {
    return fs.realpathSync(link) === fs.realpathSync(target);
  } catch {
    return false; // missing, or left dangling by an environment that was removed
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export class ManagedEnvironment {
  private building: Promise<string> | undefined;
  // A build that failed stays failed until asked again, rather than being
  // retried by the next debounced Run every 300 ms.
  private failure: Error | undefined;

  constructor(
    private readonly storage: vscode.Uri,
    private readonly extensionUri: vscode.Uri,
    private readonly log: Logger,
  ) {}

  private get root(): string {
    return path.join(this.storage.fsPath, "environments");
  }

  /** The environment's interpreter if it is already built, without building it. */
  pythonIfReady(): string | undefined {
    const bundle = readBundle(this.extensionUri);
    if (!bundle) {
      return undefined;
    }
    const environment = path.join(this.root, bundle.id);
    return isReady(environment) ? this.linkCurrent(environment) : undefined;
  }

  /** Points `environments/current` at `environment`; its interpreter, through the link if that worked. */
  private linkCurrent(environment: string): string {
    const current = path.join(this.root, CURRENT);
    if (!pointsAt(current, environment)) {
      try {
        // The link only: `unlink` never touches what it points at, live or dangling.
        if (fs.lstatSync(current, { throwIfNoEntry: false })) {
          fs.unlinkSync(current);
        }
        // A junction on Windows: unlike a symlink, it needs no admin rights.
        fs.symlinkSync(environment, current, "junction");
        this.log.info(`${current} now points at ${environment}`);
        // Pylance looked up the interpreter's search paths under the old target.
        void vscode.commands.executeCommand("python.analysis.restartLanguageServer").then(undefined, () => undefined);
      } catch (error) {
        // Perhaps another window relinking at the same moment; it links the same bundle.
        this.log.warn(`could not link ${current}: ${(error as Error).message}`);
      }
    }
    // Spawning through a link that did not take is an ENOENT, or an environment an older bundle built.
    return pythonIn(pointsAt(current, environment) ? current : environment);
  }

  /** The environment's interpreter, building the environment first if it has to. */
  ensure(): Promise<string> {
    if (this.failure) {
      return Promise.reject(this.failure);
    }
    const ready = this.pythonIfReady();
    if (ready) {
      return Promise.resolve(ready);
    }
    if (!this.building) {
      this.building = this.buildWithProgress()
        .catch((error: Error) => {
          this.failure = error;
          throw error;
        })
        .finally(() => {
          this.building = undefined;
        });
    }
    return this.building;
  }

  /** Throws away the environment for this bundle and builds it again. */
  async rebuild(): Promise<string> {
    this.failure = undefined;
    const bundle = readBundle(this.extensionUri);
    if (bundle) {
      fs.rmSync(path.join(this.root, bundle.id), { recursive: true, force: true });
    }
    return this.ensure();
  }

  /** Lets the next `ensure()` try again after a failed build. */
  forgetFailure(): void {
    this.failure = undefined;
  }

  private buildWithProgress(): Promise<string> {
    return Promise.resolve(
      vscode.window.withProgress(
        {
          location: vscode.ProgressLocation.Notification,
          title: "Joint Editor: setting up its Python environment",
          cancellable: false,
        },
        (progress) => this.build((message) => progress.report({ message })),
      ),
    );
  }

  private async build(report: (message: string) => void): Promise<string> {
    const bundle = readBundle(this.extensionUri);
    if (!bundle) {
      throw new Error(
        "this build of the extension carries no environment to install - run `npm run package` to make one that does",
      );
    }
    fs.mkdirSync(this.root, { recursive: true });
    const environment = path.join(this.root, bundle.id);
    const lock = `${environment}.lock`;

    if (!(await this.acquire(lock, environment, report))) {
      // Another window finished it while this one waited.
      return this.linkCurrent(environment);
    }
    // A slow network can make a build outlast STALE_LOCK_MS; touching the
    // lock is what tells a waiting window this one is still at it.
    const heartbeat = setInterval(() => {
      const now = new Date();
      fs.utimesSync(lock, now, now);
    }, 60_000);
    try {

      report("downloading uv");
      const uv = await ensureUv(this.storage, this.log);
      fs.rmSync(environment, { recursive: true, force: true });

      report(`fetching Python ${bundle.python}`);
      await this.uv(uv, ["venv", "--no-config", "--prompt", NAME, "--python", bundle.python, environment]);
      const python = pythonIn(environment);

      // Bytecode now rather than on first import: otherwise the first bridge
      // and the first Worker compile the same few thousand modules while the
      // developer waits for a viewport.
      report("installing compas_timber and its dependencies - a few minutes, the first time only");
      await this.uv(uv, ["pip", "sync", "--no-config", "--compile-bytecode", "--python", python, bundle.requirements]);

      report("installing joint_editor");
      // Without dependencies: everything they need is already in from the
      // pinned requirements, which is what keeps `compas_timber` at the
      // commit the lock holds rather than wherever the wheel's own
      // requirement would resolve today.
      await this.uv(uv, [
        "pip",
        "install",
        "--no-config",
        "--no-deps",
        "--compile-bytecode",
        "--python",
        python,
        ...bundle.wheels,
      ]);

      // A fresh environment's first Run is slow however it was installed -
      // macOS checks each native library the first time it loads, OCCT
      // above all - so it is paid here, behind this notification, rather
      // than by the first Joint Module opened (`joint_editor.warm`).
      report("preparing the first run");
      try {
        await this.spawnLogged(python, ["-m", "joint_editor.warm"], "py");
      } catch (error) {
        // Not a reason to fail the build: whatever went wrong will go wrong
        // again on the first Run, which reports it far better than this can.
        this.log.warn(`warming the environment failed: ${(error as Error).message}`);
      }

      fs.writeFileSync(path.join(environment, READY_MARKER), `${new Date().toISOString()}\n`);
      this.log.info(`managed environment ready at ${environment}`);
      const linked = this.linkCurrent(environment);
      this.removeOthers(bundle.id);
      return linked;
    } finally {
      clearInterval(heartbeat);
      fs.rmSync(lock, { force: true });
    }
  }

  /**
   * Takes the build lock for `environment`, waiting while another window
   * holds it. False if that window finished the environment instead - in
   * which case there is nothing to build and no lock to release.
   */
  private async acquire(lock: string, environment: string, report: (message: string) => void): Promise<boolean> {
    for (;;) {
      if (isReady(environment)) {
        return false;
      }
      try {
        fs.writeFileSync(lock, String(process.pid), { flag: "wx" });
        return true;
      } catch (error) {
        if ((error as NodeJS.ErrnoException).code !== "EEXIST") {
          throw error;
        }
      }
      let age = 0;
      try {
        age = Date.now() - fs.statSync(lock).mtimeMs;
      } catch {
        continue; // released between the two calls
      }
      if (age > STALE_LOCK_MS) {
        this.log.warn(`taking over a stale environment build lock (${Math.round(age / 1000)}s old)`);
        fs.rmSync(lock, { force: true });
        continue;
      }
      report("waiting for another window that is setting it up");
      await sleep(LOCK_POLL_MS);
    }
  }

  private removeOthers(keep: string): void {
    for (const name of fs.readdirSync(this.root)) {
      if (name === keep || name === CURRENT || name.endsWith(".lock")) {
        continue;
      }
      try {
        fs.rmSync(path.join(this.root, name), { recursive: true, force: true });
        this.log.info(`removed an older managed environment, ${name}`);
      } catch (error) {
        // Most likely still in use by another window running an older
        // version of the extension; the next update cleans it up.
        this.log.debug(`could not remove ${name}: ${(error as Error).message}`);
      }
    }
  }

  private uv(uv: string, args: string[]): Promise<void> {
    this.log.info(`uv ${args.join(" ")}`);
    return this.spawnLogged(uv, args, "uv");
  }

  /** Runs `command` to completion, its output logged a line at a time under `tag`. */
  private spawnLogged(command: string, args: string[], tag: string): Promise<void> {
    // `VIRTUAL_ENV` from whatever launched VS Code would otherwise be a
    // second opinion on which environment to install into.
    const env = { ...process.env };
    delete env.VIRTUAL_ENV;
    return new Promise((resolve, reject) => {
      const child = cp.spawn(command, args, { cwd: this.storage.fsPath, env });
      const tail: string[] = [];
      const record = (line: string): void => {
        if (line.trim()) {
          this.log.info(`[${tag}] ${line}`);
          tail.push(line.trim());
          tail.splice(0, Math.max(0, tail.length - 3));
        }
      };
      // Chunks arrive cut anywhere, not at line ends; each stream keeps the
      // unfinished end of its last chunk until the rest of the line arrives.
      const lines = (stream: NodeJS.ReadableStream): (() => void) => {
        let rest = "";
        stream.on("data", (chunk: Buffer) => {
          const parts = (rest + chunk.toString()).split(/\r?\n/);
          rest = parts.pop() ?? "";
          parts.forEach(record);
        });
        return () => record(rest);
      };
      const flushOut = lines(child.stdout);
      const flushErr = lines(child.stderr);
      child.on("error", reject);
      child.on("close", (code) => {
        flushOut();
        flushErr();
        if (code === 0) {
          resolve();
        } else {
          reject(new Error(tail.join(" ") || `${path.basename(command)} ${args[0]} exited with code ${code}`));
        }
      });
    });
  }
}
