// Optional Windows x64 package for the fixed Agent JSON validator.
import {execFileSync} from 'node:child_process';
import {copyFileSync, existsSync, mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';

if (process.platform !== 'win32' || process.arch !== 'x64') throw new Error('Windows x64 is required');
const desktop = fileURLToPath(new URL('..', import.meta.url));
const sidecar = join(desktop, 'src-tauri', 'sidecar-server');
const source = join(desktop, 'native', 'AgentJsonSandbox', 'main.cpp');
const build = realpathSync(mkdtempSync(join(realpathSync(tmpdir()), 'islechain-agent-json-build-')));
const target = join(build, 'agent-json-sandbox.exe');
const names = ['python.exe', 'python313.dll', 'python313.zip', 'vcruntime140.dll', 'vcruntime140_1.dll'];
const runtime = join(sidecar, 'python');

try {
  for (const name of names) if (!existsSync(join(runtime, name))) throw new Error(`Bundled Python missing ${name}`);
  const vswhere = join(process.env['ProgramFiles(x86)'], 'Microsoft Visual Studio', 'Installer', 'vswhere.exe');
  const install = execFileSync(vswhere, ['-latest', '-products', '*', '-requires',
    'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'],
  {encoding: 'utf8', windowsHide: true}).trim();
  const dev = join(install, 'Common7', 'Tools', 'VsDevCmd.bat');
  const batch = join(build, 'compile.cmd');
  // Copy the source to the build directory so cl.exe only consumes controlled relative paths.
  copyFileSync(source, join(build, 'main.cpp'));
  writeFileSync(batch, `@echo off\r\ncall "%ISLECHAIN_JSON_VS_DEV%" -arch=x64\r\nif errorlevel 1 exit /b %errorlevel%\r\ncl.exe /nologo /EHsc /std:c++17 /W4 /O2 /MT main.cpp /link /OUT:agent-json-sandbox.exe userenv.lib advapi32.lib\r\nexit /b %errorlevel%\r\n`);
  execFileSync('cmd.exe', ['/d', '/c', 'compile.cmd'], {cwd: build, stdio: 'inherit', windowsHide: true,
    env: {...process.env, ISLECHAIN_JSON_VS_DEV: dev}});
  const stage = join(sidecar, 'agent-json-sandbox');
  mkdirSync(stage, {recursive: true});
  for (const name of names) copyFileSync(join(runtime, name), join(stage, name));
  writeFileSync(join(stage, 'python313._pth'), 'python313.zip\n');
  copyFileSync(target, join(stage, 'agent-json-sandbox.exe'));
  console.log('Bundled optional fixed JSON AppContainer helper.');
} finally {
  if (dirname(build) === realpathSync(tmpdir())) rmSync(build, {recursive: true, force: true});
}
