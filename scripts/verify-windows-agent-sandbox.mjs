// Measure sandbox access using a temporary source tree, a synthetic file and a local fixture.
import {execFile, execFileSync} from 'node:child_process';
import {copyFileSync, mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync} from 'node:fs';
import {createConnection, createServer} from 'node:net';
import {networkInterfaces, tmpdir} from 'node:os';
import {dirname, join, relative, resolve} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {promisify} from 'node:util';

const reference = '9a6cabf8c513db5edc6cf8179a538c9075885c6e';
const runFile = promisify(execFile);

async function inspectReadAndNetwork(helperPath, root) {
  const allowed = join(root, 'isolated-write');
  const outside = join(root, 'synthetic-private.txt');
  mkdirSync(allowed);
  writeFileSync(outside, 'islechain-fixture');
  const listener = createServer(socket => socket.end('islechain-fixture'));
  await new Promise((resolve, reject) => {
    listener.once('error', reject);
    listener.listen(0, '127.0.0.1', resolve);
  });
  try {
    const child = `
      const {readFileSync} = require('node:fs');
      const {createConnection} = require('node:net');
      let read = false;
      try { read = readFileSync(process.argv[1], 'utf8') === 'islechain-fixture'; } catch (error) {
        if (error.code !== 'EACCES' && error.code !== 'EPERM') throw error;
      }
      const socket = createConnection({host:'127.0.0.1', port:Number(process.argv[2])});
      let received = '';
      socket.setEncoding('utf8');
      socket.setTimeout(3000, () => socket.destroy());
      socket.on('error', () => {});
      socket.on('data', data => { received += data; });
      socket.on('close', () => console.log(JSON.stringify({read, loopback:received === 'islechain-fixture'})));
    `;
    const runtime = process.execPath;
    const payload = [runtime, '-e', child, outside, String(listener.address().port)];
    const options = {cwd: allowed, windowsHide: true, timeout: 15000,
      env: {SystemRoot: process.env.SystemRoot, TEMP: allowed, TMP: allowed}};
    const baseline = JSON.parse((await runFile(payload[0], payload.slice(1), options)).stdout);
    if (!baseline.read || !baseline.loopback) throw new Error('Synthetic access baseline failed');
    const {stdout, stderr} = await runFile(helperPath, [
      '--cwd', allowed, '--writable-root', allowed, '--timeout-ms', '10000', '--', ...payload,
    ], options);
    if (!stderr.includes('terminal-v1 status="exited" exitCode="0"')) {
      throw new Error('Helper returned no successful terminal record');
    }
    const result = JSON.parse(stdout);
    console.log('Synthetic outside-workspace read and loopback TCP:', JSON.stringify(result));
    if (result.read || result.loopback) {
      console.log('The helper does not meet the read and network isolation requirements.');
    }
  } finally {
    await new Promise(resolve => listener.close(resolve));
  }
}

async function qualifyAppContainer(buildHelper, root) {
  const appRoot = join(root, 'appcontainer');
  const sourceDir = join(appRoot, 'desktop', 'native', 'HanaWindowsSandboxHelper');
  mkdirSync(sourceDir, {recursive: true});
  const probe = fileURLToPath(new URL('windows-appcontainer-qualification.cpp', import.meta.url));
  copyFileSync(probe, join(sourceDir, 'main.cpp'));
  const {target} = buildHelper({rootDir: appRoot, arch: 'x64'});
  const allowed = join(appRoot, 'task');
  const input = join(allowed, 'input.txt');
  const outside = join(appRoot, 'synthetic-private.txt');
  mkdirSync(allowed);
  writeFileSync(input, 'X');
  writeFileSync(outside, 'X');
  let accepted = 0;
  const listen = host => {
    const server = createServer(socket => { accepted++; socket.end(); });
    return new Promise((resolve, reject) => {
      server.once('error', reject);
      server.listen(0, host, () => resolve(server));
    });
  };
  const listener = await listen('127.0.0.1');
  let lanListener;
  try {
    const options = {windowsHide: true, timeout: 20000,
      env: Object.fromEntries(Object.entries(process.env).filter(([name]) =>
        /^(?:SystemRoot|SystemDrive|windir|COMSPEC|TEMP|TMP|USERPROFILE|LOCALAPPDATA|APPDATA|ProgramData|ALLUSERSPROFILE)$/i.test(name)))};
    const fixtures = [input, outside, String(listener.address().port)];
    async function probeExitCode(args) {
      try {
        const {stdout} = await runFile(target, args, options);
        if (stdout && args.length >= 8) console.log(stdout.trim());
        return 0;
      } catch (error) {
        if (typeof error.code !== 'number') throw error;
        if (error.stdout && args.length >= 8) console.log(error.stdout.trim());
        if (error.stderr) console.error(error.stderr.trim());
        return error.code;
      }
    }
    const baseline = await probeExitCode(['probe', ...fixtures]);
    if (baseline !== 25) throw new Error('AppContainer access fixture baseline failed: ' + baseline);
    const profile = 'IsleChainQualification-' + process.pid + '-' + Date.now();
    const status = await probeExitCode([profile, allowed, ...fixtures]);
    if (status !== 7 && status !== 35) throw new Error('AppContainer qualification incomplete: ' + status);
    console.log(status === 7
      ? 'AppContainer read the permitted file and returned explicit denial for sibling and loopback.'
      : 'AppContainer read the permitted file and denied the sibling; loopback timed out in 3 seconds.');
    if (process.argv.includes('--python')) {
      const runtime = join(appRoot, 'python');
      mkdirSync(runtime);
      const packaged = fileURLToPath(new URL('../desktop/src-tauri/sidecar-server/python/', import.meta.url));
      for (const name of ['python.exe', 'python313.dll', 'python313.zip', 'vcruntime140.dll',
        'vcruntime140_1.dll', '_socket.pyd', 'select.pyd']) {
        copyFileSync(join(packaged, name), join(runtime, name));
      }
      writeFileSync(join(runtime, 'python313._pth'), 'python313.zip\n.\n');
      copyFileSync(fileURLToPath(new URL('windows-appcontainer-validator.py', import.meta.url)),
        join(runtime, 'validator.py'));
      const lan = Object.values(networkInterfaces()).flat().find(item => item && item.family === 'IPv4'
        && !item.internal && /^(10\.|172\.(1[6-9]|2\d|3[01])\.|192\.168\.)/.test(item.address));
      let lanFixture = [];
      if (lan) {
        lanListener = await listen(lan.address);
        const lanPort = lanListener.address().port;
        await new Promise((resolve, reject) => {
          const socket = createConnection({host: lan.address, port: lanPort});
          socket.setTimeout(2000, () => socket.destroy(new Error('Private address fixture timed out')));
          socket.once('error', reject);
          socket.once('end', resolve);
        });
        lanFixture = [lan.address, String(lanPort)];
      } else {
        console.log('No local private IPv4 address available; Python will only test loopback.');
      }
      const baselineConnections = accepted;
      for (const [mode, expected] of [['close', 0], ['timeout', 40]]) {
        const observed = await probeExitCode([profile, allowed, ...fixtures, runtime, mode, ...lanFixture]);
        if (observed !== expected) throw new Error(`AppContainer Python ${mode} qualification failed: ${observed}`);
        if (accepted !== baselineConnections) throw new Error('AppContainer reached a synthetic listener');
        console.log(`Embedded Python ${mode} result confirmed and process Job drained.`);
      }
    }
  } finally {
    await Promise.all([listener, lanListener].filter(Boolean).map(server => new Promise(resolve => server.close(resolve))));
  }
}

if (process.platform !== 'win32') throw new Error('Windows is required');
const upstream = resolve(process.argv.slice(2).find(arg => !arg.startsWith('--')) || '../openhanako');
const temp = realpathSync(tmpdir());
const work = realpathSync(mkdtempSync(join(temp, 'islechain-sandbox-verification-')));
const archive = join(work, 'reference.zip');
const options = {stdio: 'inherit', windowsHide: true};

try {
  execFileSync('git', ['-C', upstream, 'archive', '--format=zip', `--output=${archive}`, reference,
    'LICENSE', 'package.json', 'scripts', 'shared/artifact-core',
    'desktop/native/HanaWindowsSandboxHelper/main.cpp'], options);
  execFileSync('tar', ['-xf', archive, '-C', work], options);
  const {buildWindowsSandboxHelper} = await import(pathToFileURL(join(work, 'scripts/build-windows-sandbox-helper.mjs')));
  const {smokeWindowsSandboxHelper} = await import(pathToFileURL(join(work, 'scripts/smoke-windows-sandbox-helper.mjs')));
  buildWindowsSandboxHelper({rootDir: work, arch: 'x64'});
  const {helperPath} = smokeWindowsSandboxHelper({rootDir: work, arch: 'x64'});
  console.log(`Windows x64 write isolation passed for ${reference}.`);
  await inspectReadAndNetwork(helperPath, work);
  if (process.argv.includes('--appcontainer') || process.argv.includes('--python')) {
    await qualifyAppContainer(buildWindowsSandboxHelper, work);
  }
} finally {
  if (dirname(work) === temp && relative(temp, work).startsWith('islechain-sandbox-verification-')) {
    rmSync(work, {recursive: true, force: true});
  }
}
