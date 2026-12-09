import { createHash } from "node:crypto";
import { spawn } from "node:child_process";
import { closeSync, existsSync, openSync, readFileSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const projectRoot = fileURLToPath(new URL("..", import.meta.url));
const projectKey = createHash("sha256").update(projectRoot).digest("hex").slice(0, 16);
const lockPath = path.join(os.tmpdir(), `bhairav-web-dev-${projectKey}.lock`);
const nextCli = path.join(projectRoot, "node_modules", "next", "dist", "bin", "next");
const rawArgs = process.argv.slice(2);
const args = rawArgs[0] === "--" ? rawArgs.slice(1) : rawArgs;
const portArgument = args.findIndex((argument) => argument === "-p" || argument === "--port");
const portValue =
  portArgument >= 0
    ? args[portArgument + 1]
    : args.find((argument) => argument.startsWith("--port="))?.slice("--port=".length);
const port = Number(portValue ?? process.env.PORT ?? 3000);

function isProcessRunning(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    if (error.code === "ESRCH") {
      return false;
    }
    if (error.code === "EPERM") {
      return true;
    }
    throw error;
  }
}

function acquireLock() {
  for (;;) {
    try {
      const descriptor = openSync(lockPath, "wx");
      writeFileSync(descriptor, JSON.stringify({ pid: process.pid }));
      closeSync(descriptor);
      return true;
    } catch (error) {
      if (error.code !== "EEXIST") {
        throw error;
      }
      let existingPid;
      try {
        existingPid = JSON.parse(readFileSync(lockPath, "utf8")).pid;
      } catch (readError) {
        if (readError.code === "ENOENT") {
          continue;
        }
        if (readError instanceof SyntaxError) {
          throw new Error("Frontend dev-server lock is invalid; remove it and retry.", {
            cause: readError,
          });
        }
        throw readError;
      }
      if (Number.isInteger(existingPid) && isProcessRunning(existingPid)) {
        console.error(`Frontend dev server already running (guard PID ${existingPid}).`);
        return false;
      }
      if (existsSync(lockPath)) {
        unlinkSync(lockPath);
      }
    }
  }
}

function isPortAvailable(value) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(value, "127.0.0.1", () => {
      server.close((error) => (error ? reject(error) : resolve(true)));
    });
  });
}

function releaseLock() {
  try {
    const owner = JSON.parse(readFileSync(lockPath, "utf8"));
    if (owner.pid === process.pid) {
      unlinkSync(lockPath);
    }
  } catch (error) {
    if (error.code !== "ENOENT") {
      console.error("Could not release the frontend dev-server lock:", error);
    }
  }
}

if (!Number.isInteger(port) || port < 1 || port > 65535) {
  console.error(`Invalid frontend port: ${portValue ?? process.env.PORT}`);
  process.exitCode = 1;
} else if (!acquireLock()) {
  process.exitCode = 1;
} else {
  try {
    await isPortAvailable(port);
    rmSync(path.join(projectRoot, ".next"), { recursive: true, force: true });
    const child = spawn(process.execPath, [nextCli, "dev", ...args], {
      cwd: projectRoot,
      env: process.env,
      stdio: "inherit",
    });
    let shuttingDown = false;
    for (const signal of ["SIGINT", "SIGTERM"]) {
      process.on(signal, () => {
        if (!shuttingDown) {
          shuttingDown = true;
          child.kill(signal);
        }
      });
    }
    child.once("error", (error) => {
      console.error("Could not start Next.js:", error);
      releaseLock();
      process.exitCode = 1;
    });
    child.once("exit", (code, signal) => {
      releaseLock();
      process.exitCode = code ?? (signal ? 1 : 0);
    });
  } catch (error) {
    releaseLock();
    if (error.code === "EADDRINUSE") {
      console.error(
        `Port ${port} is already in use. Stop the other frontend server before starting this one.`,
      );
    } else {
      console.error("Could not prepare the frontend dev server:", error);
    }
    process.exitCode = 1;
  }
}
