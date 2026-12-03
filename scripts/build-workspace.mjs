import {readFileSync, writeFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {resolve} from 'node:path';

// Classic scripts currently share lexical state and function hoisting. Keep one
// evaluation unit until those dependencies have explicit APIs; edit sources only.
export const parts = ['foundation', 'model-controls', 'references', 'local-generation', 'cloud-generation', 'gallery-bootstrap'];
export function buildWorkspace({check=false}={}) {
    const source=parts.map(name=>readFileSync(new URL('../static/app/workspace/'+name+'.js',import.meta.url),'utf8')).join('');
    const output=new URL('../static/app/workspace-runtime.js',import.meta.url);
    const stale=readFileSync(output,'utf8')!==source;
    if(stale&&!check)writeFileSync(output,source);
    return stale;
}
if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
    const check=process.argv.includes('--check');
    const stale=buildWorkspace({check});
    console.log('workspace runtime: '+(stale?(check?'stale':'rebuilt'):'current'));
    if(check&&stale)process.exitCode=1;
}
