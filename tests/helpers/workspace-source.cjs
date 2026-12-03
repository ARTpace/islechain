const fs=require('node:fs'),path=require('node:path');
const root=path.resolve(__dirname,'../..');
// Source-inspection tests follow the real external entrypoints after extraction.
function readWorkspace(){
    return fs.readFileSync(path.join(root,'static/app/generation-workspace.html'),'utf8').replace(
        /<script\b[^>]*src=["'](\/static\/app\/(?:workspace-runtime\.js|workspace\/chat-controller\.js))(?:\?[^"']*)?["'][^>]*><\/script>/g,
        (_,url)=>'<script>'+fs.readFileSync(path.join(root,url.slice(1)),'utf8')+'</script>'
    );
}
module.exports={readWorkspace};
