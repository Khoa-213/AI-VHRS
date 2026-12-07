// Stop the headless browser a check script started when the script itself is stopped. A script's `finally` closes the
// browser on success or failure, but not on Ctrl-C, a timeout's SIGTERM or a closed terminal: the browser then stays
// open with the app page loaded, and that page keeps calling the API (seen 2026-12-07: 20 left over, some for 10 days,
// filling the Render log with refused CORS preflights from http://127.0.0.1:<port>). SIGKILL cannot be caught.
export function closeBrowserOnStop(child) {
  const kill = () => { try { child.kill() } catch { /* already gone */ } }
  process.once('exit', kill)
  for (const [signal, code] of [['SIGINT', 130], ['SIGTERM', 143], ['SIGHUP', 129]]) {
    process.once(signal, () => { kill(); process.exit(code) })
  }
}
