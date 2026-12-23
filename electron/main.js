const { app, BrowserWindow, ipcMain, dialog, shell } = require("electron");
const path = require("path");
const fs = require("fs");
const os = require("os");
const net = require("net");
const http = require("http");
const crypto = require("crypto");
const { spawn } = require("child_process");

let mainWindow = null;
let backendProcess = null;
let backendPort = 8765;
const apiToken = crypto.randomBytes(32).toString("hex");
const dataDir = path.resolve(process.env.KHMERDUB_DATA_DIR || path.join(os.homedir(), ".khmerdub_studio"));

function findFreePort(startPort = 8765) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.unref();
    server.on("error", () => resolve(findFreePort(startPort + 1)));
    server.listen(startPort, "127.0.0.1", () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

function resolvePythonExecutable(rootDir) {
  const candidates =
    process.platform === "win32"
      ? [path.join(rootDir, ".venv", "Scripts", "python.exe"), "python", "py"]
      : [path.join(rootDir, ".venv", "bin", "python"), "python3", "python"];

  for (const cand of candidates) {
    if (cand.includes(path.sep)) {
      if (fs.existsSync(cand)) return cand;
    } else {
      return cand;
    }
  }
  return process.platform === "win32" ? "python" : "python3";
}

function waitForBackend(port, timeoutMs = 30000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const check = () => {
      const req = http.get(`http://127.0.0.1:${port}/api/health`, (res) => {
        if (res.statusCode === 200) {
          resolve();
        } else if (Date.now() - start > timeoutMs) {
          reject(new Error("Backend healthcheck failed"));
        } else {
          setTimeout(check, 300);
        }
      });
      req.on("error", () => {
        if (Date.now() - start > timeoutMs) {
          reject(new Error("Timed out waiting for Python backend"));
        } else {
          setTimeout(check, 300);
        }
      });
    };
    check();
  });
}

async function startBackend() {
  const rootDir = path.resolve(__dirname, "..");
  backendPort = await findFreePort(8765);
  const py = resolvePythonExecutable(rootDir);

  backendProcess = spawn(
    py,
    ["-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", String(backendPort)],
    {
      cwd: rootDir,
      env: {
        ...process.env,
        KHMERDUB_API_TOKEN: apiToken,
        KHMERDUB_DATA_DIR: dataDir,
      },
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    }
  );

  backendProcess.stdout.on("data", (d) => process.stdout.write(`[backend] ${d}`));
  backendProcess.stderr.on("data", (d) => process.stderr.write(`[backend] ${d}`));

  await waitForBackend(backendPort);
}

function createWindow() {
  const originUrl = `http://127.0.0.1:${backendPort}`;
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1100,
    minHeight: 700,
    backgroundColor: "#101215",
    title: "KhmerDub Studio",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      allowRunningInsecureContent: false,
    },
  });

  // Restrict navigation and popups strictly to the local studio origin
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith(originUrl)) {
      event.preventDefault();
    }
  });

  mainWindow.loadURL(originUrl);
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

ipcMain.handle("auth:getToken", () => apiToken);

ipcMain.handle("dialog:pickVideoFile", async () => {
  if (!mainWindow) return null;
  const res = await dialog.showOpenDialog(mainWindow, {
    properties: ["openFile"],
    filters: [
      { name: "Video Files", extensions: ["mp4", "mkv", "mov", "avi", "webm", "m4v"] },
    ],
  });
  return res.canceled ? null : res.filePaths[0];
});

ipcMain.handle("shell:revealFile", async (_event, filePath) => {
  if (!filePath || typeof filePath !== "string") return false;
  const resolved = path.resolve(filePath);
  const rel = path.relative(dataDir, resolved);
  // Only reveal files inside the KhmerDub Studio data directory
  if (!rel || rel.startsWith("..") || path.isAbsolute(rel)) {
    return false;
  }
  if (fs.existsSync(resolved) && fs.statSync(resolved).isFile()) {
    shell.showItemInFolder(resolved);
    return true;
  }
  return false;
});

app.whenReady().then(async () => {
  try {
    await startBackend();
    createWindow();
  } catch (err) {
    dialog.showErrorBox("KhmerDub Studio Startup Error", err.message || String(err));
    app.quit();
  }
});

app.on("window-all-closed", () => {
  if (backendProcess) {
    backendProcess.kill();
    backendProcess = null;
  }
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => {
  if (backendProcess) {
    backendProcess.kill();
    backendProcess = null;
  }
});
