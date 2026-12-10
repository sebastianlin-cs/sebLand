export const failurePage = 'data:text/html;charset=utf-8,' + encodeURIComponent(`<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>sebLand · 后端连接</title>
<style>
  :root { color: #292b24; background: #f8f7f3; font: 16px/1.55 -apple-system, BlinkMacSystemFont, sans-serif; }
  main { max-width: 38rem; margin: 14vh auto; padding: 0 2rem; }
  h1 { font-size: 1.75rem; margin: .5rem 0; }
  pre { background: #eeece5; padding: 1rem; border-radius: .5rem; white-space: pre-wrap; overflow-wrap: anywhere; }
  button { background: #235847; color: #fff; border: 0; border-radius: .5rem; padding: .65rem 1.1rem; font: inherit; cursor: pointer; }
  button:focus-visible { outline: 2px solid #235847; outline-offset: 3px; }
  button:disabled { opacity: .55; }
</style>
</head>
<body><main><p>sebLand</p><h1 id="heading">正在启动本地服务</h1><p id="reason"></p>
<pre id="stderr" hidden></pre><button id="retry" hidden>重试</button></main></body>
</html>`)
