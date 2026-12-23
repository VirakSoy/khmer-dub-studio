const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("khmerDubDesktop", {
  isDesktop: true,
  getApiToken: () => ipcRenderer.invoke("auth:getToken"),
  pickVideoFile: () => ipcRenderer.invoke("dialog:pickVideoFile"),
  revealFile: (filePath) => ipcRenderer.invoke("shell:revealFile", filePath),
});
