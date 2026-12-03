// MediCole desktop shell (by Coledra Solutions).
// Starts the bundled FastAPI server on 127.0.0.1 with a local SQLite database (works offline),
// then opens the same React UI used by the web version. Sync with the central server is done
// by the local server in the background whenever internet is available.
const { app, BrowserWindow, ipcMain, Menu, dialog, shell } = require('electron')
const { spawn } = require('child_process')
const crypto = require('crypto')
const fs = require('fs')
const http = require('http')
const net = require('net')
const path = require('path')

let mainWindow = null
let server = null
let port = 8765
const desktopToken = crypto.randomBytes(24).toString('hex')

const userData = app.getPath('userData')
const dbFile = path.join(userData, 'rnmedical.db')
const logFile = path.join(userData, 'server.log')

function secretKey() {
  const f = path.join(userData, 'secret.key')
  if (!fs.existsSync(f)) fs.writeFileSync(f, crypto.randomBytes(48).toString('hex'))
  return fs.readFileSync(f, 'utf8').trim()
}

function freePort(start) {
  return new Promise((resolve) => {
    const tryPort = (p) => {
      const srv = net.createServer()
      srv.once('error', () => tryPort(p + 1))
      srv.once('listening', () => srv.close(() => resolve(p)))
      srv.listen(p, '127.0.0.1')
    }
    tryPort(start)
  })
}

function startServer() {
  const env = {
    ...process.env,
    APP_MODE: 'desktop',
    DATABASE_URL: `sqlite:///${dbFile.replace(/\\/g, '/')}`,
    SECRET_KEY: secretKey(),
    RN_DESKTOP_TOKEN: desktopToken,
    CORS_ORIGINS: `http://127.0.0.1:${port}`,
  }
  let cmd, args, cwd
  if (app.isPackaged) {
    const exe = process.platform === 'win32' ? 'rnmedical-server.exe' : 'rnmedical-server'
    cmd = path.join(process.resourcesPath, 'backend', exe)
    args = [String(port), '--local']
    cwd = path.join(process.resourcesPath, 'backend')
    env.FRONTEND_DIST = path.join(process.resourcesPath, 'frontend')
  } else {
    // development: uses Python from PATH (or RN_PYTHON) and the source folders
    cmd = process.env.RN_PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
    cwd = path.join(__dirname, '..', 'backend')
    args = ['run_server.py', String(port), '--local']
    env.FRONTEND_DIST = path.join(__dirname, '..', 'frontend', 'dist')
  }
  const log = fs.createWriteStream(logFile, { flags: 'a' })
  server = spawn(cmd, args, { cwd, env, windowsHide: true })
  server.stdout.pipe(log)
  server.stderr.pipe(log)
  server.on('exit', (code) => {
    server = null
    if (!app.isQuitting) {
      dialog.showErrorBox('MediCole', `The local billing server stopped (code ${code}).\nYour saved data is safe. Close MediCole and open it again.\nLog: ${logFile}`)
    }
  })
}

function waitForServer(timeoutMs = 60000) {
  const started = Date.now()
  return new Promise((resolve, reject) => {
    const ping = () => {
      http.get(`http://127.0.0.1:${port}/api/health`, (res) => {
        res.resume()
        if (res.statusCode === 200) resolve()
        else retry()
      }).on('error', retry)
    }
    const retry = () => (Date.now() - started > timeoutMs ? reject(new Error('timeout')) : setTimeout(ping, 400))
    ping()
  })
}

function callBackend(method, urlPath, body) {
  return new Promise((resolve, reject) => {
    const data = JSON.stringify(body || {})
    const req = http.request({ host: '127.0.0.1', port, path: urlPath, method,
      headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(data), 'X-Desktop-Token': desktopToken } },
    (res) => { let out = ''; res.on('data', c => (out += c)); res.on('end', () => (res.statusCode < 300 ? resolve(JSON.parse(out || '{}')) : reject(new Error(out)))) })
    req.on('error', reject)
    req.end(data)
  })
}

async function backupNow() {
  const stamp = new Date().toISOString().slice(0, 10)
  const { filePath, canceled } = await dialog.showSaveDialog(mainWindow, {
    title: 'Save backup of shop data', defaultPath: `medicole-backup-${stamp}.db`, filters: [{ name: 'Backup', extensions: ['db'] }],
  })
  if (canceled || !filePath) return
  try {
    await callBackend('POST', '/api/system/backup', { path: filePath })
    dialog.showMessageBox(mainWindow, { message: `Backup saved:\n${filePath}` })
  } catch (e) {
    dialog.showErrorBox('Backup failed', String(e.message || e))
  }
}

function buildMenu() {
  const template = [
    { label: 'File', submenu: [
      { label: 'Backup data…', click: backupNow },
      { label: 'Open data folder', click: () => shell.openPath(userData) },
      { type: 'separator' },
      { role: 'quit', label: 'Exit' },
    ] },
    { label: 'View', submenu: [{ role: 'reload' }, { role: 'togglefullscreen' }, { role: 'zoomIn' }, { role: 'zoomOut' }, { role: 'resetZoom' }, { type: 'separator' }, { role: 'toggleDevTools' }] },
    { label: 'Help', submenu: [{ label: 'Server log', click: () => shell.openPath(logFile) }, { label: `Version ${app.getVersion()}`, enabled: false }] },
  ]
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1366, height: 820, minWidth: 1024, minHeight: 640, show: false, title: 'MediCole', icon: path.join(__dirname, 'icon.png'), backgroundColor: '#0B3B32',
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false },
  })
  mainWindow.loadFile(path.join(__dirname, 'splash.html'))
  mainWindow.once('ready-to-show', () => { mainWindow.maximize(); mainWindow.show() })
  try {
    await waitForServer()
    mainWindow.loadURL(`http://127.0.0.1:${port}/`)
  } catch {
    dialog.showErrorBox('MediCole', `Could not start the local server.\nSee log: ${logFile}`)
  }
  // open external links in the normal browser
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('blob:')) return { action: 'allow' }
    shell.openExternal(url)
    return { action: 'deny' }
  })
}

// Bill printing: silent mode sends straight to the default printer (thermal POS printer)
ipcMain.handle('print-html', async (_e, html, opts = {}) => {
  const win = new BrowserWindow({ show: false, webPreferences: { javascript: false } })
  await win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html))
  return new Promise((resolve) => {
    win.webContents.print({ silent: !!opts.silent, printBackground: true, deviceName: opts.printer || '' }, (ok, reason) => {
      win.close()
      resolve({ ok, reason })
    })
  })
})
ipcMain.handle('list-printers', async () => (mainWindow ? mainWindow.webContents.getPrintersAsync() : []))

const gotLock = app.requestSingleInstanceLock()
if (!gotLock) app.quit()
else {
  app.on('second-instance', () => { if (mainWindow) { if (mainWindow.isMinimized()) mainWindow.restore(); mainWindow.focus() } })
  app.whenReady().then(async () => {
    fs.mkdirSync(userData, { recursive: true })
    port = await freePort(8765)
    buildMenu()
    startServer()
    createWindow()
  })
}

app.on('before-quit', () => {
  app.isQuitting = true
  if (server) {
    if (process.platform === 'win32') spawn('taskkill', ['/pid', String(server.pid), '/f', '/t'])
    else server.kill('SIGTERM')
  }
})
app.on('window-all-closed', () => app.quit())
