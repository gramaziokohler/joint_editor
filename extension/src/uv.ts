/**
 * The uv the Managed Environment is built with (ADR-0016) - fetched on first
 * need rather than shipped, so there is one .vsix for every platform. The
 * environment build needs the network anyway; this is the first thing it
 * fetches.
 *
 * Pinned, and checked against checksums recorded here rather than ones
 * downloaded beside the archive: a binary this extension is about to run
 * should be the one it was released with, not whatever the URL serves today.
 * Never the uv on PATH, for the same reason - an environment that builds
 * differently depending on what else is installed is not one the extension
 * owns.
 */
import * as cp from "child_process";
import * as crypto from "crypto";
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { Logger } from "./log";

const UV_VERSION = "0.10.2";

interface UvAsset {
  archive: string;
  sha256: string;
}

// By `${process.platform}-${process.arch}`. Checksums are the release's own
// `.sha256` files for UV_VERSION; update both together.
const UV_ASSETS: Record<string, UvAsset> = {
  "darwin-arm64": {
    archive: "uv-aarch64-apple-darwin.tar.gz",
    sha256: "3828b2de196687f60e9d199aea8b504299629300831eea0935ff3fe339903d0a",
  },
  "darwin-x64": {
    archive: "uv-x86_64-apple-darwin.tar.gz",
    sha256: "3cdbd038333cfe861ce04f3d91678547bf2e726224acf5f42d3f0affa6740e19",
  },
  "linux-x64": {
    archive: "uv-x86_64-unknown-linux-gnu.tar.gz",
    sha256: "6aa4576c31f791c0b9d4739e256d07358d45e7535695287fec03cf6839e25512",
  },
  "linux-arm64": {
    archive: "uv-aarch64-unknown-linux-gnu.tar.gz",
    sha256: "4998f545234d52fc6f1280827d392f00a9278295050d59c53a776546dbf0124d",
  },
  "win32-x64": {
    archive: "uv-x86_64-pc-windows-msvc.zip",
    sha256: "493ebbe0e06128d6ee4905e1ed5e2a433fb0f7cfc08b0eaca9fab4ca76778ae1",
  },
  "win32-arm64": {
    archive: "uv-aarch64-pc-windows-msvc.zip",
    sha256: "826e4ee3a03ec245e54c449e272fdf8aab749e039cc49c950ad43cc13702221f",
  },
};

const UV_BINARY = process.platform === "win32" ? "uv.exe" : "uv";

function findBinary(directory: string): string | undefined {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name);
    if (entry.isFile() && entry.name === UV_BINARY) {
      return full;
    }
    if (entry.isDirectory()) {
      const nested = findBinary(full);
      if (nested) {
        return nested;
      }
    }
  }
  return undefined;
}

function extract(archive: string, into: string): Promise<void> {
  // `tar` reads both: the .tar.gz everywhere it ships, and the .zip on
  // Windows, whose tar.exe is bsdtar.
  return new Promise((resolve, reject) => {
    cp.execFile("tar", ["-xf", archive, "-C", into], (error, _stdout, stderr) => {
      if (error) {
        reject(new Error(`could not unpack ${path.basename(archive)}: ${stderr.trim() || error.message}`));
      } else {
        resolve();
      }
    });
  });
}

/**
 * The path of the pinned uv, downloading it into `storage` first if this
 * machine does not have it there yet.
 */
export async function ensureUv(storage: vscode.Uri, log: Logger): Promise<string> {
  fs.mkdirSync(storage.fsPath, { recursive: true });
  const home = path.join(storage.fsPath, "uv", UV_VERSION);
  const binary = path.join(home, UV_BINARY);
  if (fs.existsSync(binary)) {
    return binary;
  }

  const asset = UV_ASSETS[`${process.platform}-${process.arch}`];
  if (!asset) {
    throw new Error(
      `there is no uv build for ${process.platform}-${process.arch}, so Joint Editor cannot set up its environment ` +
        `here. Set jointEditor.environment to "custom" and point jointEditor.pythonPath at an interpreter with ` +
        `joint_editor installed.`,
    );
  }

  const url = `https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/${asset.archive}`;
  log.info(`downloading uv ${UV_VERSION} from ${url}`);
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`downloading uv failed: ${response.status} ${response.statusText} (${url})`);
  }
  const bytes = Buffer.from(await response.arrayBuffer());
  const digest = crypto.createHash("sha256").update(bytes).digest("hex");
  if (digest !== asset.sha256) {
    throw new Error(`the uv download did not match its checksum (got ${digest}), so it was not run`);
  }

  // Unpacked beside its final place and moved in last, so a half-finished
  // download is never mistaken for a uv.
  const staging = fs.mkdtempSync(path.join(storage.fsPath, "uv-download-"));
  try {
    const archive = path.join(staging, asset.archive);
    fs.writeFileSync(archive, bytes);
    await extract(archive, staging);
    const unpacked = findBinary(staging);
    if (!unpacked) {
      throw new Error(`${asset.archive} had no ${UV_BINARY} in it`);
    }
    fs.mkdirSync(home, { recursive: true });
    fs.chmodSync(unpacked, 0o755);
    fs.renameSync(unpacked, binary);
  } finally {
    fs.rmSync(staging, { recursive: true, force: true });
  }
  log.info(`uv ${UV_VERSION} is at ${binary}`);
  return binary;
}
