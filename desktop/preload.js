const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('rnDesktop', {
  isDesktop: true,
  printHTML: (html, opts) => ipcRenderer.invoke('print-html', html, opts),
  listPrinters: () => ipcRenderer.invoke('list-printers'),
})
