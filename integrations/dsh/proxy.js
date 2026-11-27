/** Fixed same-origin bridge. DSH owns browser admission; worker keeps its Origin fence. */
import {readFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';

const assets = new Map(['index.html', 'app.js', 'style.css', 'state.mjs', 'workflow-ui.mjs'].map(name => [name,
  fileURLToPath(new URL(`../../harness/workbench/${name}`, import.meta.url))]));
const mime = {'index.html': 'text/html; charset=utf-8', 'app.js': 'text/javascript; charset=utf-8', 'state.mjs': 'text/javascript; charset=utf-8', 'workflow-ui.mjs':'text/javascript; charset=utf-8', 'style.css': 'text/css; charset=utf-8'};
export function allowedRoute(path, method) {
  if (path.includes('..') || path.includes('\\') || /%2f|%5c|%2e/i.test(path)) return false;
  if (/^\/api\/(projects|rules|settings)$/.test(path)) return method === 'GET' || (path === '/api/projects' && method === 'POST');
  const match = path.match(/^\/api\/projects\/[a-f0-9]{32}(.*)$/);
  if (!match) return false;
  if (method === 'GET') return /^(|\/workflow|\/stream|\/operations\/[a-f0-9]{32}|\/files|\/calls|\/events|\/reports|\/deliverables|\/reports\/[a-zA-Z0-9_-]+|\/(files|preview|dot|netron)\/[a-zA-Z0-9_./-]+)$/.test(match[1]);
  return method === 'POST' && /^\/(generate|execute|reference|reports|view-model|workflow\/actions)$/.test(match[1]);
}
export function mountWorkbench(ctx, endpoint, bridge) {
  const worker = new URL(endpoint);
  if (!['127.0.0.1', 'localhost', '[::1]'].includes(worker.hostname) || worker.protocol !== 'http:' || worker.pathname !== '/') throw new Error('MGV worker must be a fixed loopback HTTP origin');
  ctx.effect(() => ctx.webServer.register({kind: 'prefix', path: '/mgv', async handler(req, res) {
    let timer;
    let controller;
    const cancel = () => controller?.abort();
    try {
      const rejection = ctx.connection.requestRejection(req);
      if (rejection !== undefined) { res.writeHead(typeof rejection === 'number' ? rejection : 403); res.end('DSH admission required'); return; }
      const url = new URL(req.url, 'http://local');
      if(url.pathname==='/mgv/session') {
        if(req.method!=='POST'||!bridge){res.writeHead(405);res.end();return;}
        const chunks=[];let length=0;for await(const chunk of req){length+=chunk.length;if(length>65536){res.writeHead(413);res.end();return;}chunks.push(chunk);}
        let body;try{body=JSON.parse(Buffer.concat(chunks));}catch{res.writeHead(400);res.end('Invalid JSON');return;}
        const cancellation=new AbortController();req.on('aborted',()=>cancellation.abort());
        try{const result=await bridge.dispatch(body,cancellation.signal);res.writeHead(200,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(result));}
        catch(error){res.writeHead(409,{'Content-Type':'application/json'});res.end(JSON.stringify({error:error.message}));}return;
      }
      if (url.pathname.startsWith('/mgv/workbench')) {
        if (!['GET', 'HEAD'].includes(req.method)) { res.writeHead(405); res.end(); return; }
        const name = url.pathname.replace(/^\/mgv\/workbench\/?/, '') || 'index.html';
        if (!assets.has(name)) { res.writeHead(404); res.end(); return; }
        res.writeHead(200, {'Content-Type': mime[name], 'X-Content-Type-Options': 'nosniff',
          'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'none'"});
        res.end(req.method === 'HEAD' ? undefined : await readFile(assets.get(name))); return;
      }
      const path = url.pathname.slice('/mgv'.length);
      if (!allowedRoute(path, req.method)) {res.writeHead(403); res.end('Route not allowed'); return;}
      controller = new AbortController();
      timer = setTimeout(cancel, 60000);
      req.on('aborted', cancel);
      res.on?.('close', cancel);
      const chunks = []; let size = 0;
      for await (const chunk of req) {size += chunk.length; if (size > 32 * 1024 * 1024) {res.writeHead(413); res.end(); return;} chunks.push(chunk);}
      if(path.endsWith('/workflow/actions')&&req.method==='POST') {
        let command;try{command=JSON.parse(Buffer.concat(chunks));}catch{res.writeHead(400);res.end();return;}
        if(command.action==='import_design'){res.writeHead(403);res.end('Native design import requires a bound DSH tool call');return;}
      }
      const response = await fetch(new URL(path + url.search, worker), {method: req.method,
        headers: {'Content-Type': req.headers['content-type'] ?? 'application/json', Origin: worker.origin},
        ...(chunks.length ? {body: Buffer.concat(chunks)} : {}), signal: controller.signal, redirect: 'error'});
      res.writeHead(response.status, {'Content-Type': response.headers.get('content-type') ?? 'application/octet-stream',
        'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store',
        ...(response.headers.get('content-security-policy') ? {'Content-Security-Policy': response.headers.get('content-security-policy')} : {}),
        ...(response.headers.get('cross-origin-resource-policy') ? {'Cross-Origin-Resource-Policy': response.headers.get('cross-origin-resource-policy')} : {}),
        ...(response.headers.get('content-disposition') ? {'Content-Disposition': response.headers.get('content-disposition')} : {})});
      for await (const chunk of response.body ?? []) {if (res.destroyed) {controller.abort(); break;} res.write(chunk);} res.end();
    } catch {if (!res.headersSent) res.writeHead(502, {'Content-Type': 'application/json'}); res.end(JSON.stringify({error: '领域服务连接失败，请检查 worker 后重试'}));}
    finally {clearTimeout(timer);req.off?.('aborted',cancel);res.off?.('close',cancel);}
  }}), 'MGV protected workbench bridge');
}
